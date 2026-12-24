import ast
import importlib.util
import types
import os
import re
import requests
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

try:
    from core import hands, research, system_intel, vision
except ModuleNotFoundError as exc:
    # The patch bundle is an overlay and omits unchanged core/config.py.
    if exc.name != "core.config":
        raise
    config_stub = types.ModuleType("core.config")
    def _get(config, dotted, default=None):
        value = config or {}
        for part in dotted.split("."):
            if not isinstance(value, dict) or part not in value:
                return default
            value = value[part]
        return value
    config_stub.get = _get
    sys.modules["core.config"] = config_stub
    from core import hands, research, system_intel, vision


def load_router_helpers():
    tree = ast.parse((ROOT / "agent_api.py").read_text(encoding="utf-8"))
    names = {"_click_target", "_click_confirmation", "_click_cancel", "_research_query"}
    body = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names]
    module = ast.Module(body=body, type_ignores=[])
    env = {"re": re}
    exec(compile(module, "agent_api_helpers", "exec"), env)
    return env


HELPERS = load_router_helpers()


class RouterTests(unittest.TestCase):
    def test_only_direct_click_commands_route_to_click(self):
        target = HELPERS["_click_target"]
        self.assertEqual(target("click on Save"), "Save")
        self.assertEqual(target("Save pe click karo"), "Save")
        self.assertIsNone(target("How do I click Save?"))
        self.assertIsNone(target("Please explain the click button"))
        self.assertIsNone(target("click"))

    def test_confirmation_and_research_phrases(self):
        self.assertTrue(HELPERS["_click_confirmation"]("haan click karo"))
        self.assertFalse(HELPERS["_click_confirmation"]("maybe"))
        self.assertEqual(HELPERS["_research_query"]("Research about solar power"), "solar power")
        self.assertEqual(HELPERS["_research_query"]("AI par research karo"), "AI")
        self.assertIsNone(HELPERS["_research_query"]("What is research?"))


class MouseSafetyTests(unittest.TestCase):
    def test_mouse_coordinates_are_bounded(self):
        fake = SimpleNamespace(size=lambda: (100, 80))
        self.assertEqual(hands._screen_point(fake, 99, 79), (99, 79))
        with self.assertRaises(hands.HandsInvalidCoordinatesError):
            hands._screen_point(fake, 100, 79)
        with self.assertRaises(hands.HandsInvalidCoordinatesError):
            hands._screen_point(fake, -1, 0)

    def test_click_needs_matching_recent_preview(self):
        vision._PENDING_CLICK = None
        with patch.object(vision, "locate", return_value={"found": True, "x": 400, "y": 500}), \
             patch.object(vision, "_coords_to_pixels", return_value=(40, 50)), \
             patch.object(hands, "click", return_value="clicked") as click:
            blocked = vision.smart_click("Save", {}, confirmed=True)
            self.assertIn("Pehle", blocked)
            click.assert_not_called()
            preview = vision.smart_click("Save", {}, confirmed=False)
            self.assertIn("Abhi click nahi kiya", preview)
            self.assertEqual(vision.smart_click("Save", {}, confirmed=True), "clicked")
            click.assert_called_once_with(40, 50, {})
        vision._PENDING_CLICK = None


class FolderTests(unittest.TestCase):
    def test_exact_folder_opens_but_ambiguous_names_do_not(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            desktop = home / "Desktop"
            docs = home / "Documents"
            desktop.mkdir(); docs.mkdir()
            (desktop / "UniqueReports").mkdir()
            (desktop / "Reports").mkdir()
            (docs / "Reports").mkdir()
            with patch.dict(os.environ, {"USERPROFILE": str(home)}), \
                 patch.object(system_intel, "_folder_search_roots", return_value=[desktop, docs]), \
                 patch.object(system_intel, "_launch_folder", side_effect=lambda p, n=None: {"ok": True, "path": str(p), "name": n, "message": "opened"}) as launch:
                self.assertEqual(system_intel.open_pc_folder("UniqueReports folder open")["message"], "opened")
                self.assertEqual(launch.call_count, 1)
                ambiguous = system_intel.open_pc_folder("Reports folder open")
                self.assertFalse(ambiguous["ok"])
                self.assertIn("kai", ambiguous["message"])
                self.assertEqual(launch.call_count, 1)

    def test_new_folder_rejects_traversal_and_duplicate(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / "Desktop").mkdir()
            with patch.dict(os.environ, {"USERPROFILE": str(home)}), \
                 patch.object(system_intel, "_launch_folder", side_effect=lambda p, n=None: {"ok": True, "path": str(p), "message": "opened"}):
                self.assertFalse(system_intel.create_pc_folder("../outside")["ok"])
                self.assertTrue(system_intel.create_pc_folder("Reports")["ok"])
                self.assertFalse(system_intel.create_pc_folder("Reports")["ok"])


class ResearchSafetyTests(unittest.TestCase):
    def test_local_and_credentialed_urls_are_rejected(self):
        self.assertIsNotNone(research._ssrf_check("http://127.0.0.1/admin")[1])
        self.assertIsNotNone(research._ssrf_check("https://user:pass@example.com/")[1])

    def test_cloud_screen_transfer_requires_opt_in(self):
        with patch.object(vision, "_resolve_backend", return_value=("openrouter", {"url": "https://example.invalid", "key": "unused", "model": "model", "extra_headers": {}})), \
             patch.object(requests, "post") as post:
            with self.assertRaises(vision.VisionNotConfigured):
                vision._ask_vision("locate button", b"image", {})
            post.assert_not_called()

    def test_redirect_to_loopback_is_rejected_before_second_request(self):
        class Response:
            status = 302
            def getheader(self, name):
                return "http://127.0.0.1/private" if name == "Location" else None
            def close(self):
                pass
        class Connection:
            def __init__(self):
                self.sock = SimpleNamespace(settimeout=lambda _seconds: None)
            def connect(self):
                pass
            def request(self, *args, **kwargs):
                pass
            def getresponse(self):
                return Response()
            def close(self):
                pass
        def resolve(host, port, type=None):
            address = "93.184.216.34" if host == "example.com" else "127.0.0.1"
            return [(None, None, None, None, (address, port))]
        with patch.object(research.socket, "getaddrinfo", side_effect=resolve), \
             patch.object(research, "_open_pinned_connection", return_value=Connection()) as opener:
            result = research.fetch_page("https://example.com/")
        self.assertFalse(result["ok"])
        self.assertIn("private", result["result"].lower())
        self.assertEqual(opener.call_count, 1)


class ServerHardeningTests(unittest.TestCase):
    def load_server(self):
        agent_api = types.ModuleType("agent_api")
        agent_api.get_agent_context = lambda: {}
        agent_api.ask_agent = lambda *a, **k: ""
        switch_brain = types.ModuleType("switch_brain")
        switch_brain.save_cfg_provider = lambda *a, **k: None
        switch_brain.get_all_brain_settings = lambda *a, **k: {}
        with patch.dict(sys.modules, {"agent_api": agent_api, "switch_brain": switch_brain}):
            spec = importlib.util.spec_from_file_location("review_agent_server", ROOT / "agent_server.py")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        return module

    def test_server_uses_token_and_no_wildcard_cors_or_fake_credits(self):
        source = (ROOT / "agent_server.py").read_text(encoding="utf-8")
        self.assertIn("STONIC_VOICE_TOKEN", source)
        self.assertIn("hmac.compare_digest", source)
        self.assertNotIn('Access-Control-Allow-Origin", "*"', source)
        self.assertNotIn("99999.0", source)
        self.assertNotIn("lifetime-device-key", source)

    def test_server_rejects_missing_or_wrong_token(self):
        module = self.load_server()
        handler = object.__new__(module.AgentRequestHandler)
        handler.headers = {"Host": "127.0.0.1:8765", "Origin": "null", "x-stonic-voice-token": "wrong"}
        with patch.dict(os.environ, {"STONIC_VOICE_TOKEN": "correct"}):
            self.assertFalse(handler._request_allowed())
            handler.headers["x-stonic-voice-token"] = "correct"
            self.assertTrue(handler._request_allowed())
            handler.headers["Origin"] = "https://attacker.example"
            self.assertFalse(handler._request_allowed())


if __name__ == "__main__":
    unittest.main(verbosity=2)
