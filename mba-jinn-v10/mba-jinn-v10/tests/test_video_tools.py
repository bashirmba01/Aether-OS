# Tests for core/video_tools.py (LLM tool bridge).
"""Covers the registry shape, Roman-Urdu trigger keywords, path sandboxing,
confirmation flow, dry-run validation and auto output naming. No real ffmpeg
is needed here (probe runs are mocked)."""
import os
import tempfile
import unittest
from unittest import mock

from core import video_tools as vt


def _raw_cfg(tmp):
    working = os.path.join(tmp, "working")
    return {"video": {
        "working_dir": working,
        "output_dir": os.path.join(working, "output"),
        "ffmpeg_path": "",
        "font_path": "",
    }}


class _ToolsBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="stonic_vtools_")
        self.cfg = _raw_cfg(self.tmp)
        self.working = self.cfg["video"]["working_dir"]
        os.makedirs(self.working, exist_ok=True)

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def mk_clip(self, name="clip.mp4"):
        p = os.path.join(self.working, name)
        with open(p, "wb") as fh:
            fh.write(b"fake-video-bytes")
        return p


class TestRegistry(_ToolsBase):
    def test_list_tools_returns_12_with_shape(self):
        tools = vt.list_tools()
        self.assertEqual(len(tools), 12)
        for t in tools:
            self.assertIn("name", t)
            self.assertIn("description", t)
            self.assertIn("args", t)
            self.assertIsInstance(t["args"], dict)
            self.assertTrue(t["description"])
        names = {t["name"] for t in tools}
        self.assertEqual(names, vt.TOOL_NAMES)

    def test_descriptions_contain_roman_urdu_triggers(self):
        descs = {t["name"]: t["description"] for t in vt.list_tools()}
        expected = {
            "video_probe": ["probe karo"],
            "video_concat": ["jor do"],
            "video_trim": ["kaat do", "trim karo"],
            "video_remove_silence": ["khamoshi kaat do"],
            "video_mix_voiceover": ["voiceover lagao"],
            "video_add_text": ["text lagao", "caption dalo"],
            "video_to_vertical": ["vertical banao"],
            "video_loudnorm": ["awaz barabar karo", "awaz tez karo"],
            "video_extract_audio": ["audio nikalo", "awaz nikalo"],
            "video_thumbnail": ["thumbnail banao"],
            "video_documentary_short": ["documentary banao", "short banao"],
            "video_voiceover_merge": ["audio milao", "awaz milao"],
        }
        for tool, keywords in expected.items():
            self.assertIn(tool, descs, f"missing tool {tool}")
            self.assertTrue(
                any(k in descs[tool] for k in keywords),
                f"{tool} description lacks Roman-Urdu trigger: {descs[tool]!r}")

    def test_dispatch_unknown_tool(self):
        res = vt.dispatch("video_nope", {}, config=self.cfg)
        self.assertFalse(res["ok"])
        self.assertFalse(res["needs_confirmation"])


class TestSandboxing(_ToolsBase):
    def test_dispatch_nonexistent_file_ok_false(self):
        res = vt.dispatch("video_probe", {"path": "nope.mp4"},
                          config=self.cfg)
        self.assertFalse(res["ok"])
        self.assertFalse(res["needs_confirmation"])

    def test_relative_traversal_rejected(self):
        # Real file OUTSIDE working_dir: must be rejected, never probed.
        evil = os.path.realpath(os.path.join(self.working, "..", "..",
                                             "stonic_evil_traversal.mp4"))
        os.makedirs(os.path.dirname(evil), exist_ok=True)
        with open(evil, "wb") as fh:
            fh.write(b"x")
        self.addCleanup(lambda: os.path.exists(evil) and os.remove(evil))
        res = vt.dispatch("video_probe", {"path": "../../stonic_evil_traversal.mp4"},
                          config=self.cfg)
        self.assertFalse(res["ok"])
        self.assertIn("Path not allowed", res["result"])

    def test_absolute_outside_home_rejected(self):
        if os.path.exists("/etc/passwd"):
            target = "/etc/passwd"
        elif os.path.exists(r"C:\Windows\System32\drivers\etc\hosts"):
            target = r"C:\Windows\System32\drivers\etc\hosts"
        else:
            self.skipTest("no known absolute file outside home dir")
        res = vt.dispatch("video_probe", {"path": target}, config=self.cfg)
        self.assertFalse(res["ok"])
        self.assertIn("Path not allowed", res["result"])


class TestConfirmationFlow(_ToolsBase):
    def test_rendering_op_needs_confirmation(self):
        self.mk_clip()
        res = vt.dispatch("video_trim",
                          {"path": "clip.mp4", "start": 0, "end": 1},
                          config=self.cfg)  # confirmed=False (default)
        self.assertTrue(res["ok"])
        self.assertTrue(res["needs_confirmation"])
        self.assertIn("haan banao", res["result"])

    def test_probe_runs_without_confirmation(self):
        self.mk_clip()
        info = {"duration": 2.5, "width": 640, "height": 480,
                "vcodec": "h264", "acodec": "aac"}
        with mock.patch("core.video.probe", return_value=info), \
             mock.patch("core.video.resolve_ffmpeg",
                        return_value="/usr/bin/ffmpeg"):
            res = vt.dispatch("video_probe", {"path": "clip.mp4"},
                              config=self.cfg)
        self.assertTrue(res["ok"])
        self.assertFalse(res["needs_confirmation"])
        self.assertIn("2.5", res["result"])

    def test_dry_run_validates_only(self):
        self.mk_clip()
        # Valid args + dry_run: no confirmation needed, nothing rendered.
        res = vt.dispatch("video_trim",
                          {"path": "clip.mp4", "start": 0, "end": 1},
                          dry_run=True, config=self.cfg)
        self.assertTrue(res["ok"])
        self.assertFalse(res["needs_confirmation"])
        self.assertIn("Would cut", res["result"])
        # Dry-run still validates: missing file -> ok False.
        res = vt.dispatch("video_trim",
                          {"path": "missing.mp4", "start": 0, "end": 1},
                          dry_run=True, config=self.cfg)
        self.assertFalse(res["ok"])
        # Dry-run still validates ranges.
        res = vt.dispatch("video_trim",
                          {"path": "clip.mp4", "start": 5, "end": 1},
                          dry_run=True, config=self.cfg)
        self.assertFalse(res["ok"])


class TestAutoOutput(_ToolsBase):
    def test_auto_output_lands_in_output_dir(self):
        cfg = vt._video_cfg(self.cfg)  # noqa: SLF001 - internal contract
        out, err = vt._auto_out(cfg, "trim", "/some/dir/clip.mp4",  # noqa: SLF001
                                ".mp4", {})
        self.assertIsNone(err)
        self.assertEqual(out, os.path.join(cfg["output_dir"],
                                           "clip_trim.mp4"))

    def test_user_out_escaping_working_dir_rejected(self):
        cfg = vt._video_cfg(self.cfg)  # noqa: SLF001
        out, err = vt._auto_out(cfg, "trim", "/some/dir/clip.mp4",  # noqa: SLF001
                                ".mp4", {"out": "../../evil.mp4"})
        self.assertIsNone(out)
        self.assertIn("not allowed", err)

    def test_existing_auto_output_needs_overwrite(self):
        self.mk_clip()
        out_path = os.path.join(self.cfg["video"]["output_dir"],
                                "clip_trim.mp4")
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        with open(out_path, "wb") as fh:
            fh.write(b"x")
        res = vt.dispatch("video_trim",
                          {"path": "clip.mp4", "start": 0, "end": 1},
                          dry_run=True, config=self.cfg)
        self.assertFalse(res["ok"])
        self.assertIn("already exists", res["result"])


if __name__ == "__main__":
    unittest.main()
