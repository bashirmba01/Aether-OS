# MBA JINN tests — v8 teach mode (offline, mocked launch).
import os
import tempfile
import unittest
from unittest import mock

from core import teach as t
from core import watcher as w


def _cfg(tmp):
    return {"watcher": {
        "enabled": True, "interval_sec": 10, "retain_days": 30,
        "db_path": os.path.join(tmp, "mba-jinn.db"),
        "exclude": [], "folders": [],
    }}


class TestTeach(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.cfg = _cfg(self.tmp)

    def test_start_stop(self):
        out = t.start_teaching("subah ka hisab", self.cfg)
        self.assertIn("Seekh raha hun", out)
        # dobara start → mana
        out2 = t.start_teaching("subah ka hisab", self.cfg)
        self.assertIn("pehle se record", out2)
        # kuch events record karo
        t.record_tick(self.cfg, {"kind": "window", "app": "chrome.exe",
                                 "title": "Gmail", "path": "", "ts": "2026-09-27T09:00:00"})
        t.record_tick(self.cfg, {"kind": "window", "app": "excel.exe",
                                 "title": "hisab", "path": "", "ts": "2026-09-27T09:01:00"})
        out3 = t.stop_teaching(self.cfg)
        self.assertIn("Sikhana khatam", out3)
        self.assertIn("subah ka hisab", t.list_teachings(self.cfg))

    def test_stop_without_recording(self):
        self.assertIn("nahi rahi", t.stop_teaching(self.cfg))

    def test_replay_opens_apps(self):
        t.start_teaching("demo", self.cfg)
        t.record_tick(self.cfg, {"kind": "window", "app": "chrome.exe",
                                 "title": "x", "path": "", "ts": "2026-09-27T09:00:00"})
        t.record_tick(self.cfg, {"kind": "window", "app": "excel.exe",
                                 "title": "y", "path": "", "ts": "2026-09-27T09:01:00"})
        t.stop_teaching(self.cfg)
        with mock.patch("core.inventory.launch_app",
                        return_value="Opened chrome.") as m:
            out = t.replay("demo", self.cfg)
        self.assertIn("2 steps chalaye", out)
        self.assertEqual(m.call_count, 2)

    def test_replay_destructive_fail_closed(self):
        t.start_teaching("danger", self.cfg)
        t.record_tick(self.cfg, {"kind": "window", "app": "explorer.exe",
                                 "title": "Delete all files", "path": "",
                                 "ts": "2026-09-27T09:00:00"})
        t.stop_teaching(self.cfg)
        out = t.replay("danger", self.cfg)
        self.assertIn("0 steps chalaye", out)
        self.assertIn("confirm", out)
        # confirmed=True par chal jaye
        with mock.patch("core.inventory.launch_app", return_value="ok"):
            out2 = t.replay("danger", self.cfg, confirmed=True)
        self.assertIn("1 steps chalaye", out2)

    def test_replay_unknown(self):
        out = t.replay("koi-naam-nahi", self.cfg)
        self.assertIn("nahi mila", out)

    def test_list_empty(self):
        self.assertIn("kuch sikhaya nahi", t.list_teachings(self.cfg))


if __name__ == "__main__":
    unittest.main()
