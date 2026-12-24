# MBA JINN tests — v9 teach_gui (offline, mocked hands).
import json
import os
import tempfile
import unittest
from unittest import mock

from core import teach_gui as t
from core import hands as h


def _cfg(tmp, **over):
    cfg = {"hands": {"enabled": True, "action_delay": 0, "max_actions": 200,
                     "click_confidence": 0.8,
                     "template_dir": os.path.join(tmp, "teach_gui"),
                     "blocklist_extra": []},
           "watcher": {"exclude": [],
                       "db_path": os.path.join(tmp, "mba-jinn.db")}}
    cfg["hands"].update(over)
    return cfg


class FakeRecorder:
    def __init__(self, config):
        self.config = config
        self.events = []
        self.recording = False
        self._on_click = lambda *a: None

    def start(self):
        self.recording = True
        return "recording"

    def stop(self):
        self.recording = False
        return self.events


class TestTeachGUI(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        t._SESSIONS.clear()
        h.reset_stop()
        self._window_guard = mock.patch.object(h, "active_window_blocked", return_value=None)
        self._window_guard.start()

    def tearDown(self):
        self._window_guard.stop()
        t._SESSIONS.clear()
        h.reset_stop()

    def test_start_stop_saves_session(self):
        cfg = _cfg(self.tmp)
        with mock.patch.object(h, "Recorder", FakeRecorder):
            out = t.start_gui_teaching("bill banana", cfg)
        self.assertIn("Seekh raha hun (GUI)", out)
        with mock.patch.object(h, "Recorder", FakeRecorder):
            out2 = t.start_gui_teaching("bill banana", cfg)
        self.assertIn("pehle se record", out2)
        # fake events daal kar stop karo
        sess = t._SESSIONS["bill banana"]
        sess["recorder"].events = [
            {"ts": 1, "kind": "click", "x": 10, "y": 20},
            {"ts": 2, "kind": "type", "text": "hello"},
        ]
        out3 = t.stop_gui_teaching(cfg)
        self.assertIn("Sikhana khatam", out3)
        self.assertIn("2 actions", out3)
        path = t._session_path(cfg, "bill banana")
        self.assertTrue(os.path.exists(path))
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertEqual(len(data["events"]), 2)
        self.assertIn("bill_banana", t.list_gui_teachings(cfg))

    def test_start_disabled_refuses(self):
        cfg = _cfg(self.tmp, enabled=False)
        out = t.start_gui_teaching("x", cfg)
        self.assertIn("OFF hai", out)

    def test_stop_without_session(self):
        self.assertIn("nahi ho rahi", t.stop_gui_teaching(_cfg(self.tmp)))

    def test_replay_needs_confirmation(self):
        cfg = _cfg(self.tmp)
        with mock.patch.object(h, "Recorder", FakeRecorder):
            t.start_gui_teaching("demo", cfg)
        t._SESSIONS["demo"]["recorder"].events = [
            {"ts": 1, "kind": "click", "x": 5, "y": 5}]
        t.stop_gui_teaching(cfg)
        with mock.patch.object(h, "replay",
                               side_effect=AssertionError("replay nahi chalna chahiye")):
            out = t.replay_gui("demo", cfg, confirmed=False, interactive=True)
        self.assertIn("haan chalao", out)

    def test_replay_confirmed_calls_hands_replay(self):
        cfg = _cfg(self.tmp)
        with mock.patch.object(h, "Recorder", FakeRecorder):
            t.start_gui_teaching("demo2", cfg)
        t._SESSIONS["demo2"]["recorder"].events = [
            {"ts": 1, "kind": "click", "x": 5, "y": 5}]
        t.stop_gui_teaching(cfg)
        with mock.patch.object(h, "replay", return_value="REPLAY-OK") as m:
            out = t.replay_gui("demo2", cfg, confirmed=True, interactive=True)
        self.assertEqual(out, "REPLAY-OK")
        self.assertTrue(m.called)

    def test_replay_unknown_name(self):
        out = t.replay_gui("na-maloom", _cfg(self.tmp), confirmed=True)
        self.assertIn("nahi mila", out)

    def test_list_empty(self):
        self.assertIn("Koi GUI teaching", t.list_gui_teachings(_cfg(self.tmp)))

    def test_click_with_template_becomes_click_image(self):
        cfg = _cfg(self.tmp)
        tdir = t._templates_dir(cfg, "tpl")
        tpath = os.path.join(tdir, "click001.png")
        with open(tpath, "w") as fh:
            fh.write("fake")
        with mock.patch.object(h, "Recorder", FakeRecorder):
            t.start_gui_teaching("tpl", cfg)
        t._SESSIONS["tpl"]["recorder"].events = [
            {"ts": 1, "kind": "click", "x": 5, "y": 5, "template": tpath}]
        t.stop_gui_teaching(cfg)
        seen = {}

        def fake_replay(actions, config, **kw):
            seen["actions"] = actions
            return "ok"
        with mock.patch.object(h, "replay", side_effect=fake_replay):
            t.replay_gui("tpl", cfg, confirmed=True, interactive=True)
        self.assertEqual(seen["actions"][0]["kind"], "click_image")


if __name__ == "__main__":
    unittest.main()
