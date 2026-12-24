# MBA JINN tests — v8 inventory (offline).
import os
import tempfile
import unittest

from core import inventory as inv
from core import watcher as w


def _cfg(tmp, folders=()):
    return {"watcher": {
        "enabled": True, "interval_sec": 10, "retain_days": 30,
        "db_path": os.path.join(tmp, "mba-jinn.db"),
        "exclude": [], "folders": list(folders),
    }}


class TestFindFile(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.folder = os.path.join(self.tmp, "docs")
        os.makedirs(self.folder)
        for name in ["hisab-2026.xlsx", "notes.txt", "tashkeel.pdf"]:
            open(os.path.join(self.folder, name), "w").close()

    def test_substring_match(self):
        cfg = _cfg(self.tmp, [self.folder])
        out = inv.find_file(cfg, "hisab")
        self.assertTrue(any("hisab-2026.xlsx" in p for p in out))

    def test_fuzzy_match(self):
        cfg = _cfg(self.tmp, [self.folder])
        out = inv.find_file(cfg, "tashkel")  # typo
        self.assertTrue(any("tashkeel.pdf" in p for p in out))

    def test_no_match(self):
        cfg = _cfg(self.tmp, [self.folder])
        self.assertEqual(inv.find_file(cfg, "zzzzqqq"), [])

    def test_empty_query(self):
        cfg = _cfg(self.tmp, [self.folder])
        self.assertEqual(inv.find_file(cfg, ""), [])


class TestFrequentRecent(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.cfg = _cfg(self.tmp)
        conn = w._connect(self.cfg)
        try:
            for i in range(3):
                conn.execute(
                    "INSERT INTO activity (ts, kind, app, title, path)"
                    " VALUES ('2026-09-2%dT10:00:00', 'file', '', 'a.xlsx', '/tmp/a.xlsx')" % i)
            conn.execute(
                "INSERT INTO activity (ts, kind, app, title, path)"
                " VALUES ('2026-09-27T11:00:00', 'file', '', 'b.xlsx', '/tmp/b.xlsx')")
            conn.commit()
        finally:
            conn.close()

    def test_frequent_order(self):
        out = inv.frequent_files(self.cfg, 5)
        self.assertEqual(out[0]["path"], "/tmp/a.xlsx")
        self.assertEqual(out[0]["uses"], 3)

    def test_recent_order(self):
        out = inv.recent_files(self.cfg, 5)
        self.assertEqual(out[0]["path"], "/tmp/b.xlsx")


class TestInstalledApps(unittest.TestCase):
    def test_nonwindows_empty(self):
        import sys
        if sys.platform == "win32":
            self.skipTest("Windows-only check")
        tmp = tempfile.mkdtemp()
        out = inv.installed_apps(_cfg(tmp))
        self.assertEqual(out, [])


if __name__ == "__main__":
    unittest.main()
