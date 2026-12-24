import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import agent_api
from core import desktop_pilot, instant_commands, llm as llm_mod, safety_gate, system_intel


class TestPcWorkflowsAndRouting(unittest.TestCase):
    def test_missing_target_app_fails_closed_without_foreground_typing(self):
        """Missing explicit target_app must fail closed and never type into another foreground window."""
        worker = MagicMock()
        worker.act_element.return_value = {"ok": False, "error": "no_target_app"}
        ks = desktop_pilot.ks_mod.GlobalKillSwitch()
        cmd = desktop_pilot.ParsedCommand(
            verb="type",
            args={"text": "SHOULD_NOT_TYPE"},
            raw='type "SHOULD_NOT_TYPE"',
        )
        with patch("core.desktop_skills.type_text_window") as mock_fallback:
            ok, msg, changed = desktop_pilot._execute_command(
                cmd,
                "background",
                {},
                {"target": {"process": "NoSuchWindowXYZ99", "hwnd": 0}, "target_missing": True},
                None,
                worker,
                {},
                ks,
                last_scroll_box=[None],
            )
        self.assertFalse(ok)
        self.assertFalse(changed)
        self.assertIn("NoSuchWindowXYZ99", msg)
        mock_fallback.assert_not_called()

    def test_file_creation_prompt_not_hijacked_by_last_imported_file(self):
        """'file mein save karo' with stale last_imported_files must not run analyze_imported_file."""
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
            tmp_img = tf.name
        try:
            fake_mem = MagicMock()
            def recall_side(key, default=None):
                if key == "last_imported_files":
                    return json.dumps([{"path": tmp_img, "name": Path(tmp_img).name}])
                return default
            fake_mem.recall.side_effect = recall_side
            fake_mem.recent.return_value = []
            fake_mem.list_all_kv.return_value = []
            fake_mem.list_episodes.return_value = []
            fake_mem.recall_smart.return_value = {}
            fake_mem.list_notes.return_value = []
            fake_mem.list_tasks.return_value = []
            fake_mem.load_identity.return_value = {}
            fake_mem.build_context.return_value = ""
            fake_llm = MagicMock()
            fake_llm.is_available.return_value = True
            fake_llm.chat.return_value = "script-done"
            fake_llm.chat_with_tools.return_value = {"content": "script-done", "tool_calls": []}
            fake_ctx = {
                "config": {"llm": {}},
                "memory": fake_mem,
                "llm": fake_llm,
                "skills": {},
                "license": None,
                "limited": False,
                "interactive": False,
                "assistant_name": "MIRA",
            }
            with (
                patch.object(agent_api, "get_agent_context", return_value=fake_ctx),
                patch.object(agent_api, "auto_learn_from_user", return_value=None),
                patch.object(agent_api, "update_dynamic_system_prompt"),
                patch.object(agent_api, "_ba_fast_chat_reply", return_value="script-done"),
                patch.object(agent_api, "run_autonomous_work_task", return_value={"ok": True, "report": "script-done"}) as mock_auto_task,
                patch("core.system_intel.analyze_imported_file", return_value="img-analysis") as mock_img_analyze,
                patch("core.system_intel.inspect_path_contents") as mock_path_inspect,
                patch("core.system_intel.open_youtube") as mock_yt,
            ):
                reply_save = agent_api.ask_agent(
                    r"Google par trending topic research karo aur C:\Users\bashi\Documents\trending_video_script.txt file mein save karo"
                )
                reply_yt_script = agent_api.ask_agent(
                    r"Google par search kar ke 2026 ke trending AI aur tech YouTube video topics research karo aur script likh kar C:\Users\bashi\Documents\trending_video_script.txt file mein save karo"
                )
                reply_img = agent_api.ask_agent("ye image kya hai")
            mock_path_inspect.assert_not_called()
            mock_yt.assert_not_called()
            self.assertEqual(mock_auto_task.call_count, 2)
            self.assertEqual(reply_save, "script-done")
            self.assertEqual(reply_yt_script, "script-done")
            self.assertEqual(reply_img, "img-analysis")
            mock_img_analyze.assert_called_once()
        finally:
            try:
                os.unlink(tmp_img)
            except OSError:
                pass

    def test_inspect_path_contents_handles_trailing_prose_and_space_underscore_variant(self):
        """Explicit Windows path extraction should trim trailing Roman Urdu and resolve BA Clip Studio."""
        with tempfile.TemporaryDirectory() as td:
            folder = Path(td) / "BA Clip Studio"
            folder.mkdir()
            (folder / "dub_studio.py").write_text("print('ok')\n", encoding="utf-8")
            prompt = rf"{td}\BA_Clip_Studio folder mein files list kar ke check karo aur main modules ki short summary do"
            out = system_intel.inspect_path_contents(prompt, prompt)
        self.assertIn("dub_studio.py", out)
        self.assertNotIn("Path maujood nahi", out)

    def test_open_youtube_instant_and_zero_cost_safety_gate(self):
        """'open youtube' maps to official URL and fast-allows via rules without LLM call."""
        intent = instant_commands.match_instant("open youtube")
        self.assertIsNotNone(intent)
        self.assertEqual(intent.lines, ('open "https://www.youtube.com/"',))
        gate = safety_gate.PilotSafetyGate()
        with patch.object(gate, "_ai_risk_score") as mock_ai:
            verdict = gate.assess(
                "open",
                {"target": "https://www.youtube.com/"},
                'open "https://www.youtube.com/"',
            )
        mock_ai.assert_not_called()
        self.assertEqual(verdict.action, "allow")
        self.assertTrue(verdict.fast)
        self.assertEqual(verdict.backend, "safe_skip")

    def test_select_relevant_tools_preserves_anchors_under_overflow(self):
        """Guaranteed anchors like mcp__fs_write/web_search/finish survive >100 matching tools."""
        decoy_tools = [
            {"name": f"video_script_topic_helper_{i}", "description": "video trending script topic tool"}
            for i in range(90)
        ]
        anchors = [
            {"name": n, "description": n}
            for n in ("mcp__fs_write", "mcp__fs_read", "web_search", "desktop_action", "finish")
        ]
        selected = llm_mod._select_relevant_tools(decoy_tools + anchors, "Goal: video trending script topic", limit=64)
        selected_names = {t["name"] for t in selected}
        self.assertLessEqual(len(selected), 64)
        for req in ("mcp__fs_write", "mcp__fs_read", "web_search", "desktop_action", "finish"):
            self.assertIn(req, selected_names)


if __name__ == "__main__":
    unittest.main()
