# MBA JINN v10 tests — Vision (sab mocked, koi network nahi).
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import vision as v

_FAKE_PNG = b"\x89PNG\r\n\x1a\nfakepngbytes"


def _cfg(**kw):
    base = {"vision": {"provider": "gemini", "gemini_api_key": "test-key"}}
    base["vision"].update(kw)
    return base


class TestVisionBackend(unittest.TestCase):
    def test_unknown_provider(self):
        with self.assertRaises(v.VisionNotConfigured):
            v._resolve_backend({"vision": {"provider": "nope"}})

    def test_missing_key_clean(self):
        with self.assertRaises(v.VisionNotConfigured):
            v._resolve_backend({"vision": {"provider": "openai"}})

    def test_ollama_no_key_ok(self):
        _, b = v._resolve_backend({"vision": {"provider": "ollama"}})
        self.assertEqual(b["model"], "moondream")

    def test_status_not_configured(self):
        msg = v.vision_status({"vision": {"provider": "openai"}})
        self.assertIn("not configured", msg)

    def test_status_configured(self):
        msg = v.vision_status(_cfg())
        self.assertIn("gemini", msg)


class TestVisionFunctions(unittest.TestCase):
    def setUp(self):
        self._cap = v._capture
        self._ask = v._ask_vision
        v._PENDING_CLICK = None
        v._capture = lambda: _FAKE_PNG

    def tearDown(self):
        v._capture = self._cap
        v._ask_vision = self._ask

    def test_describe_screen(self):
        v._ask_vision = lambda prompt, img, cfg, max_tokens=500: "Screen par Chrome khula hai."
        out = v.describe_screen(_cfg())
        self.assertIn("Chrome", out)

    def test_describe_not_configured(self):
        out = v.describe_screen({"vision": {"provider": "openai"}})
        self.assertIn("key", out.lower())

    def test_locate_found(self):
        v._ask_vision = lambda p, i, c, max_tokens=150: '{"found": true, "x": 500, "y": 250}'
        r = v.locate("Save button", _cfg())
        self.assertEqual(r, {"found": True, "x": 500, "y": 250})

    def test_locate_not_found(self):
        v._ask_vision = lambda p, i, c, max_tokens=150: '{"found": false, "reason": "nahi dikha"}'
        r = v.locate("Save button", _cfg())
        self.assertFalse(r["found"])

    def test_locate_bad_json(self):
        v._ask_vision = lambda p, i, c, max_tokens=150: "koi json nahi"
        r = v.locate("Save button", _cfg())
        self.assertFalse(r["found"])

    def test_locate_rejects_out_of_range(self):
        v._ask_vision = lambda p, i, c, max_tokens=150: '{"found": true, "x": 9999, "y": -5}'
        r = v.locate("x", _cfg())
        self.assertFalse(r["found"])
        self.assertIn("coordinates", r["reason"].lower())

    def test_locate_empty_desc(self):
        r = v.locate("", _cfg())
        self.assertFalse(r["found"])

    def test_smart_click_dry_run_no_click(self):
        v._ask_vision = lambda p, i, c, max_tokens=150: '{"found": true, "x": 100, "y": 100}'
        out = v.smart_click("Save", _cfg(), dry_run=True)
        self.assertIn("Dry-run", out)
        self.assertIn("click nahi kiya", out)

    def test_smart_click_needs_confirm(self):
        v._ask_vision = lambda p, i, c, max_tokens=150: '{"found": true, "x": 100, "y": 100}'
        out = v.smart_click("Save", _cfg(), confirmed=False)
        self.assertIn("haan dabao", out)

    def test_smart_click_confirmed_uses_hands_after_preview(self):
        v._ask_vision = lambda p, i, c, max_tokens=150: '{"found": true, "x": 100, "y": 100}'
        calls = []
        import core.hands as h
        orig = h.click
        h.click = lambda x, y, config=None: calls.append((x, y)) or "clicked"
        try:
            preview = v.smart_click("Save", _cfg(), confirmed=False)
            self.assertIn("Abhi click nahi kiya", preview)
            with unittest.mock.patch.object(v, "_coords_to_pixels", return_value=(100, 100)):
                out = v.smart_click("Save", _cfg(), confirmed=True)
        finally:
            h.click = orig
        self.assertEqual(len(calls), 1)
        self.assertIn("clicked", out)

    def test_smart_click_confirmation_without_preview_does_not_click(self):
        v._ask_vision = lambda p, i, c, max_tokens=150: '{"found": true, "x": 100, "y": 100}'
        calls = []
        import core.hands as h
        orig = h.click
        h.click = lambda x, y, config=None: calls.append((x, y)) or "clicked"
        try:
            out = v.smart_click("Save", _cfg(), confirmed=True)
        finally:
            h.click = orig
        self.assertEqual(calls, [])
        self.assertIn("fresh preview", out)


if __name__ == "__main__":
    unittest.main()
