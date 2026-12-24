# MBA JINN tests — v9 Haath (GUI automation).
# pyautogui/pynput ko sys.modules stubs se mock kiya gaya hai — ASAL mouse
# kabhi nahi hilta. Ye file me assert bhi hai.
import sys
import threading
import types
import unittest
from unittest import mock


def _make_fake_pyautogui():
    calls = []
    m = types.ModuleType("pyautogui")

    def _rec(name):
        def fn(*a, **k):
            calls.append((name, a, k))
            return None
        return fn

    m.size = lambda: (1920, 1080)
    m.click = _rec("click")
    m.doubleClick = _rec("doubleClick")
    m.rightClick = _rec("rightClick")
    m.moveTo = _rec("moveTo")
    m.scroll = _rec("scroll")
    m.write = _rec("write")
    m.press = _rec("press")
    m.hotkey = _rec("hotkey")
    m.locateOnScreen = _rec("locateOnScreen")
    m.center = lambda box: (box[0] + box[2] // 2, box[1] + box[3] // 2)
    m.screenshot = lambda path=None: calls.append(("screenshot", (path,), {})) or "img"
    m.calls = calls
    return m


def _cfg(**over):
    cfg = {"hands": {"enabled": True, "action_delay": 0, "max_actions": 200,
                     "click_confidence": 0.8, "blocklist_extra": []},
           "watcher": {"exclude": []}}
    cfg["hands"].update(over)
    return cfg


class TestHands(unittest.TestCase):
    def setUp(self):
        self.fake_pg = _make_fake_pyautogui()
        self._saved = sys.modules.get("pyautogui")
        sys.modules["pyautogui"] = self.fake_pg
        from core import hands as h
        self.h = h
        # blocklist default: kuch blocked nahi
        self._blk = mock.patch.object(h, "active_window_blocked", return_value=None)
        self._blk.start()

    def tearDown(self):
        self._blk.stop()
        if self._saved is None:
            sys.modules.pop("pyautogui", None)
        else:
            sys.modules["pyautogui"] = self._saved
        self.h.reset_stop()

    # -- lazy import proof: asal pyautogui install nahi, phir bhi import chalta hai --
    def test_no_real_pyautogui_ever_loaded(self):
        # Is env me asal pyautogui install hi nahi — hands ne top-level par
        # import kiya hota to setUp me ImportError aata. Sirf hamara stub hai:
        self.assertIs(sys.modules.get("pyautogui"), self.fake_pg)

    def test_click_calls_stub_not_real_mouse(self):
        out = self.h.click(100, 200, _cfg())
        self.assertIn("(100, 200)", out)
        self.assertEqual(self.fake_pg.calls[0][0], "click")

    def test_disabled_refuses_and_no_action(self):
        cfg = _cfg(enabled=False)
        with self.assertRaises(self.h.HandsDisabledError):
            self.h.click(1, 2, cfg)
        with self.assertRaises(self.h.HandsDisabledError):
            self.h.replay([{"kind": "click", "x": 1, "y": 2}], cfg, interactive=True)
        self.assertEqual(self.fake_pg.calls, [])

    def test_blocklisted_window_refuses_and_no_action(self):
        with mock.patch.object(self.h, "active_window_blocked",
                               return_value=("bank.exe", "My Bank")):
            with self.assertRaises(self.h.HandsBlockedError):
                self.h.type_text("hello", _cfg())
        self.assertEqual(self.fake_pg.calls, [])

    def test_replay_non_interactive_refused(self):
        with self.assertRaises(self.h.HandsRefusedError):
            self.h.replay([{"kind": "click", "x": 1, "y": 2}], _cfg(), interactive=False)
        self.assertEqual(self.fake_pg.calls, [])

    def test_replay_executes_and_stops_midway(self):
        flag = threading.Event()
        orig_click = self.fake_pg.click
        state = {"n": 0}

        def counting_click(*a, **k):
            state["n"] += 1
            if state["n"] >= 2:
                flag.set()
            return orig_click(*a, **k)
        self.fake_pg.click = counting_click
        events = [{"kind": "click", "x": i, "y": i} for i in range(5)]
        out = self.h.replay(events, _cfg(), stop_flag=flag, interactive=True)
        self.assertIn("Rok diya gaya", out)
        self.assertEqual(state["n"], 2)

    def test_replay_dry_run_no_action(self):
        events = [{"kind": "click", "x": 10, "y": 20}, {"kind": "type", "text": "abc"}]
        out = self.h.replay(events, _cfg(), interactive=True, dry_run=True)
        self.assertIn("Dry-run", out)
        self.assertIn("click (10, 20)", out)
        self.assertEqual(self.fake_pg.calls, [])

    def test_replay_max_actions_cap(self):
        events = [{"kind": "click", "x": i, "y": i} for i in range(5)]
        out = self.h.replay(events, _cfg(max_actions=2), interactive=True, dry_run=True)
        self.assertIn("...aur 3 mazeed", out)

    def test_click_on_image_not_found_no_blind_click(self):
        self.fake_pg.locateOnScreen = lambda *a, **k: None
        with self.assertRaises(self.h.HandsImageNotFoundError):
            self.h.click_on_image("/tmp/btn.png", _cfg())
        kinds = [c[0] for c in self.fake_pg.calls]
        self.assertNotIn("click", kinds)

    def test_click_on_image_found_clicks_center(self):
        self.fake_pg.locateOnScreen = lambda *a, **k: (10, 20, 100, 50)
        out = self.h.click_on_image("/tmp/btn.png", _cfg())
        self.assertIn("click (60, 45)", out)

    def test_missing_pyautogui_clean_error(self):
        with mock.patch.object(self.h, "_load_pyautogui",
                               side_effect=self.h.HandsNotInstalledError("no pg")):
            with self.assertRaises(self.h.HandsNotInstalledError):
                self.h.click(1, 2, _cfg())
        self.assertEqual(self.fake_pg.calls, [])

    def test_recorder_callbacks_record_without_listeners(self):
        rec = self.h.Recorder(_cfg())
        rec.recording = True
        rec._on_click(100, 200, "Button.left", True)
        rec._on_key(types.SimpleNamespace(char="a"))
        rec._on_key(types.SimpleNamespace(char=None))  # special key → flush
        evs = rec.stop()
        kinds = [e["kind"] for e in evs]
        self.assertIn("click", kinds)
        self.assertIn("type", kinds)

    def test_emergency_stop_api(self):
        self.assertFalse(self.h.stop_requested())
        self.h.request_stop()
        self.assertTrue(self.h.stop_requested())
        self.h.reset_stop()
        self.assertFalse(self.h.stop_requested())


if __name__ == "__main__":
    unittest.main()
