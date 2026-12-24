# MBA JINN v10 tests — Backup Guard (real temp dirs, sirf /tmp me).
import os
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import backup as b


class TestBackup(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.src = os.path.join(self.tmp, "docs")
        os.makedirs(self.src)
        with open(os.path.join(self.src, "a.txt"), "w") as fh:
            fh.write("hello")
        os.makedirs(os.path.join(self.src, "node_modules"))  # excluded hona chahiye
        with open(os.path.join(self.src, "node_modules", "x.js"), "w") as fh:
            fh.write("junk" * 1000)
        self.dest = os.path.join(self.tmp, "backups")
        self.cfg = {
            "paths": {"data_dir": os.path.join(self.tmp, "data")},
            "backup": {
                "folders": [self.src],
                "destination": self.dest,
                "compress": True,
                "keep_versions": 2,
                "schedule": False,
            },
        }

    def test_backup_now_zip(self):
        out = b.backup_now(self.cfg)
        self.assertIn("Backup ho gaya", out)
        zips = [f for f in os.listdir(self.dest) if f.endswith(".zip")]
        self.assertEqual(len(zips), 1)
        with zipfile.ZipFile(os.path.join(self.dest, zips[0])) as zf:
            names = zf.namelist()
        self.assertIn("a.txt", names)
        self.assertFalse(any("node_modules" in n for n in names), "exclude kaam kare")

    def test_backup_no_folders(self):
        cfg = {"paths": {"data_dir": os.path.join(self.tmp, "d2")},
               "backup": {"folders": []}}
        out = b.backup_now(cfg)
        self.assertIn("koi folder set nahi", out)

    def test_backup_missing_folder(self):
        cfg = {"paths": {"data_dir": os.path.join(self.tmp, "d3")},
               "backup": {"folders": ["/no/such/dir/xyz"]}}
        out = b.backup_now(cfg)
        self.assertIn("nahi mile", out)

    def test_source_untouched(self):
        b.backup_now(self.cfg)
        self.assertTrue(os.path.isfile(os.path.join(self.src, "a.txt")))
        self.assertTrue(os.path.isfile(os.path.join(self.src, "node_modules", "x.js")))

    def test_prune_keeps_versions(self):
        for _ in range(4):
            b.backup_now(self.cfg)
        import sqlite3
        con = sqlite3.connect(b._db_path(self.cfg))
        n = con.execute("SELECT COUNT(*) FROM backups").fetchone()[0]
        con.close()
        self.assertLessEqual(n, 2)
        zips = [f for f in os.listdir(self.dest) if f.endswith(".zip")]
        self.assertLessEqual(len(zips), 2)

    def test_status(self):
        out = b.backup_status(self.cfg)
        self.assertIn("koi backup nahi", out)
        b.backup_now(self.cfg)
        out = b.backup_status(self.cfg)
        self.assertIn("Aakhri backup", out)

    def test_restore_needs_confirm(self):
        b.backup_now(self.cfg)
        out = b.restore("kuch", os.path.join(self.tmp, "r"), self.cfg, confirmed=False)
        self.assertIn("haan wapas lao", out)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "r")))

    def test_restore_roundtrip(self):
        b.backup_now(self.cfg)
        import sqlite3
        con = sqlite3.connect(b._db_path(self.cfg))
        name = con.execute("SELECT name FROM backups LIMIT 1").fetchone()[0]
        con.close()
        rdir = os.path.join(self.tmp, "restored")
        out = b.restore(name, rdir, self.cfg, confirmed=True)
        self.assertIn("Restore ho gaya", out)
        self.assertTrue(os.path.isfile(os.path.join(rdir, "a.txt")))

    def test_restore_unknown(self):
        out = b.restore("nope", os.path.join(self.tmp, "r2"), self.cfg, confirmed=True)
        self.assertIn("nahi mila", out)

    def test_list_backups(self):
        self.assertIn("koi backup nahi", b.list_backups(self.cfg))
        b.backup_now(self.cfg)
        self.assertIn("Backups:", b.list_backups(self.cfg))


if __name__ == "__main__":
    unittest.main()
