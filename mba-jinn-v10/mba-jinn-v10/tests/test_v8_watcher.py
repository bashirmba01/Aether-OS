# MBA JINN tests — v8 Computer Memory: watcher (all offline, window fn faked).
import os
import tempfile
import unittest
from unittest.mock import patch

from core import watcher as w


def _cfg(tmp):
    return {"watcher": {
        "enabled": True, "interval_sec": 10, "retain_days": 30,
        "db_path": os.path.join(tmp, "mba-jinn.db"),
        "exclude": ["bank", "easypaisa", "jazzcash", "password"],
        "folders": [],
    }}


def _fake_window(app="chrome.exe", title="YouTube"):
    return lambda: {"app": app, "title": title}


class TestWatcherCapture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def test_capture_logs_event(self):
        wt = w.Watcher(_cfg(self.tmp), window_fn=_fake_window())
        ev = wt.capture_once()
        self.assertIsNotNone(ev)
        self.assertEqual(ev["app"], "chrome.exe")
        rows = wt.recent(5)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["app"], "chrome.exe")

    def test_excluded_never_logged(self):
        wt = w.Watcher(_cfg(self.tmp),
                       window_fn=_fake_window("app.exe", "Easypaisa login"))
        ev = wt.capture_once()
        self.assertTrue(ev.get("excluded"))
        self.assertEqual(wt.count(), 0)

    def test_excluded_app_name(self):
        wt = w.Watcher(_cfg(self.tmp),
                       window_fn=_fake_window("1password.exe", "vault"))
        ev = wt.capture_once()
        self.assertTrue(ev.get("excluded"))
        self.assertEqual(wt.count(), 0)

    def test_no_window_graceful(self):
        wt = w.Watcher(_cfg(self.tmp), window_fn=lambda: None)
        self.assertIsNone(wt.capture_once())
        self.assertEqual(wt.count(), 0)

    def test_window_fn_raises(self):
        def boom():
            raise RuntimeError("nope")
        wt = w.Watcher(_cfg(self.tmp), window_fn=boom)
        self.assertIsNone(wt.capture_once())

    def test_real_capture_fn_nonwindows_safe(self):
        # Is Linux box par ctypes windows capture None de — crash nahi.
        with patch("ctypes.windll", None, create=True):
            self.assertIsNone(w._active_window_windows())


class TestWatcherPause(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def test_pause_resume_persisted(self):
        cfg = _cfg(self.tmp)
        wt = w.Watcher(cfg, window_fn=_fake_window())
        self.assertFalse(wt.is_paused())
        wt.pause()
        self.assertTrue(wt.is_paused())
        # naya instance — persisted hona chahiye
        wt2 = w.Watcher(cfg, window_fn=_fake_window())
        self.assertTrue(wt2.is_paused())
        self.assertIsNone(wt2.capture_once())
        wt2.resume()
        self.assertFalse(w.Watcher(cfg).is_paused())


class TestWatcherPurge(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def test_purge_old_rows(self):
        cfg = _cfg(self.tmp)
        conn = w._connect(cfg)
        try:
            conn.execute("INSERT INTO activity (ts, kind, app) VALUES (?, 'window', 'old.exe')",
                         ("2020-01-01T10:00:00",))
            conn.execute("INSERT INTO activity (ts, kind, app) VALUES (?, 'window', 'new.exe')",
                         ("2099-01-01T10:00:00",))
            conn.commit()
        finally:
            conn.close()
        wt = w.Watcher(cfg)
        deleted = wt.purge()
        self.assertEqual(deleted, 1)
        rows = wt.recent(10)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["app"], "new.exe")


class TestWatcherFolders(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def test_folder_change_logged(self):
        folder = os.path.join(self.tmp, "docs")
        os.makedirs(folder)
        cfg = _cfg(self.tmp)
        cfg["watcher"]["folders"] = [folder]
        wt = w.Watcher(cfg, window_fn=lambda: None)
        self.assertEqual(wt.poll_folders(), [])  # pehli dafa sirf snapshot
        p = os.path.join(folder, "hisab.xlsx")
        with open(p, "w") as f:
            f.write("x")
        os.utime(p, (0, 2000000000))  # mtime aage
        events = wt.poll_folders()
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["kind"], "file")
        self.assertIn("hisab.xlsx", events[0]["path"])

    def test_tick_paused(self):
        cfg = _cfg(self.tmp)
        wt = w.Watcher(cfg, window_fn=_fake_window())
        wt.pause()
        self.assertEqual(wt.tick(), "paused")


if __name__ == "__main__":
    unittest.main()
