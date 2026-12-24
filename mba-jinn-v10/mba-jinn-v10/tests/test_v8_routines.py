# MBA JINN tests — v8 routines (offline, seeded activity).
import datetime as dt
import os
import tempfile
import unittest

from core import routines as rt
from core import watcher as w


def _cfg(tmp):
    return {"watcher": {
        "enabled": True, "interval_sec": 10, "retain_days": 30,
        "db_path": os.path.join(tmp, "mba-jinn.db"),
        "exclude": [], "folders": [],
    }, "scheduler": {"db_path": os.path.join(tmp, "jobs.db")}}


def _recent_dates(count):
    today = dt.date.today()
    return [(today - dt.timedelta(days=offset)).isoformat()
            for offset in range(count - 1, -1, -1)]


def _seed_chain(cfg, dates, hour, apps):
    conn = w._connect(cfg)
    try:
        for d in dates:
            for i, app in enumerate(apps):
                ts = f"{d}T{hour:02d}:{10 + i:02d}:00"
                conn.execute(
                    "INSERT INTO activity (ts, kind, app, title)"
                    " VALUES (?, 'window', ?, ?)", (ts, app, f"{app} win"))
        conn.commit()
    finally:
        conn.close()


class TestDetectRoutines(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.cfg = _cfg(self.tmp)

    def test_detects_repeated_chain(self):
        dates = _recent_dates(4)
        _seed_chain(self.cfg, dates, 9, ["chrome.exe", "excel.exe", "whatsapp.exe"])
        found = rt.detect_routines(self.cfg, days=10, min_days=3)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["hour"], "09")
        self.assertEqual(found[0]["apps"], ["chrome.exe", "excel.exe", "whatsapp.exe"])
        self.assertEqual(found[0]["days"], 4)

    def test_ignores_rare_chain(self):
        _seed_chain(self.cfg, _recent_dates(2), 9,
                    ["chrome.exe", "excel.exe"])
        found = rt.detect_routines(self.cfg, days=10, min_days=3)
        self.assertEqual(found, [])

    def test_different_hours_not_merged(self):
        dates = _recent_dates(3)
        _seed_chain(self.cfg, dates, 9, ["chrome.exe", "excel.exe"])
        _seed_chain(self.cfg, dates, 15, ["chrome.exe", "excel.exe"])
        found = rt.detect_routines(self.cfg, days=10, min_days=3)
        self.assertEqual(len(found), 2)

    def test_suggest_no_data(self):
        out = rt.suggest_routines(self.cfg)
        self.assertIn("koi clear routine nahi", out)

    def test_suggest_with_data(self):
        dates = _recent_dates(3)
        _seed_chain(self.cfg, dates, 9, ["chrome.exe", "excel.exe"])
        out = rt.suggest_routines(self.cfg)
        self.assertIn("chrome.exe", out)


class TestCreateRoutine(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.cfg = _cfg(self.tmp)

    def test_rejects_unsafe_tool(self):
        out = rt.create_routine("x", [{"tool": "shutdown", "args": {}}],
                                "daily@09:00", self.cfg)
        self.assertIn("allowed nahi", out)

    def test_rejects_empty_steps(self):
        out = rt.create_routine("x", [], "daily@09:00", self.cfg)
        self.assertIn("khaali", out)

    def test_rejects_unknown_tool(self):
        out = rt.create_routine("x", [{"tool": "hack_nasa", "args": {}}],
                                "daily@09:00", self.cfg)
        self.assertIn("allowed nahi", out)

    def test_create_ok(self):
        steps = [{"tool": "open_app", "args": {"app": "chrome"}},
                 {"tool": "open_app", "args": {"app": "excel"}}]
        out = rt.create_routine("subah ka kaam", steps, "daily@09:00", self.cfg)
        self.assertIn("ban gayi", out)
        self.assertIn("routine", rt.list_routines(self.cfg))

    def test_delete(self):
        steps = [{"tool": "open_app", "args": {"app": "chrome"}}]
        rt.create_routine("temp", steps, "daily@09:00", self.cfg)
        self.assertIn("delete ho gayi", rt.delete_routine("temp", self.cfg))
        self.assertIn("nahi mili", rt.delete_routine("temp", self.cfg))

    def test_task_run_routine(self):
        from unittest import mock
        with mock.patch("core.actions.dispatch",
                        return_value={"ok": True, "result": "Opened chrome."}) as d:
            out = rt._task_run_routine(
                {}, {"steps": [{"tool": "open_app", "args": {"app": "chrome"}}]})
        self.assertIn("Opened chrome.", out)
        d.assert_called_once()

    def test_task_run_routine_destructive_fail_closed(self):
        out = rt._task_run_routine(
            {}, {"steps": [{"tool": "shutdown", "args": {}}]})
        self.assertIn("fail-closed", out)


if __name__ == "__main__":
    unittest.main()
