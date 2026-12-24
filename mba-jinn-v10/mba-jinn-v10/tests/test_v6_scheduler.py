# MBA JINN v6 tests — mini scheduler (offline, temp DB).
import datetime
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import scheduler as sch


class TestSchedulerSpec(unittest.TestCase):
    def test_intervals(self):
        kind, secs, nxt = sch.parse_spec("30s")
        self.assertEqual((kind, secs), ("interval", 30))
        kind, secs, _ = sch.parse_spec("1h30m")
        self.assertEqual(secs, 5400)
        kind, secs, _ = sch.parse_spec("2d")
        self.assertEqual(secs, 172800)

    def test_daily(self):
        now = datetime.datetime(2026, 9, 27, 10, 0, 0)
        kind, secs, nxt = sch.parse_spec("daily@09:00", now)
        self.assertEqual(kind, "daily")
        # 09:00 guzar chuki → kal
        self.assertEqual(nxt.day, 28)
        kind, secs, nxt = sch.parse_spec("daily@11:00", now)
        self.assertEqual(nxt.day, 27)

    def test_bad_specs(self):
        for bad in ["", "abc", "5x", "daily@9", "daily@25:00", "5s"]:
            with self.assertRaises(ValueError, msg=bad):
                sch.parse_spec(bad)


class TestSchedulerJobs(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.cfg = {"scheduler": {"db_path": os.path.join(self.tmp, "jobs.db")}}
        self.ran = []
        sch.register_task("test.echo",
                          lambda cfg, args: self.ran.append(args) or "echo-ok")

    def test_schedule_list_cancel(self):
        s = sch.Scheduler(self.cfg)
        out = s.schedule("meri job", "1h", "test.echo", {"x": 1})
        self.assertIn("lag gaya", out)
        self.assertIn("id 1", out)
        lst = s.list_jobs()
        self.assertIn("meri job", lst)
        self.assertIn("test.echo", lst)
        out = s.cancel_job(1)
        self.assertIn("cancel ho gaya", out)
        self.assertIn("Koi scheduled", s.list_jobs())
        out = s.cancel_job(999)
        self.assertIn("nahi mila", out)

    def test_schedule_unknown_task(self):
        s = sch.Scheduler(self.cfg)
        out = s.schedule("x", "1h", "nope.task")
        self.assertIn("nahi mila", out)

    def test_run_due_executes_and_reschedules(self):
        s = sch.Scheduler(self.cfg)
        s.schedule("echo job", "10s", "test.echo", {"k": "v"})
        # next_run future me hai → kuch nahi chalna chahiye
        self.assertEqual(s.run_due(), [])
        self.assertEqual(self.ran, [])
        # waqt ko aage barha kar due banao
        future = datetime.datetime.now() + datetime.timedelta(seconds=30)
        out = s.run_due(now=future)
        self.assertEqual(len(out), 1)
        self.assertIn("echo-ok", out[0])
        self.assertEqual(self.ran, [{"k": "v"}])
        # dobara foran nahi chalna chahiye (rescheduled)
        self.assertEqual(s.run_due(now=future), [])

    def test_persistence_across_instances(self):
        s1 = sch.Scheduler(self.cfg)
        s1.schedule("persist job", "daily@09:00", "test.echo")
        s2 = sch.Scheduler(self.cfg)
        self.assertIn("persist job", s2.list_jobs())

    def test_builtin_tasks_registered(self):
        for t in ("marketing.send_due", "inbox.daily_summary", "business.report"):
            self.assertIn(t, sch.TASK_REGISTRY)


if __name__ == "__main__":
    unittest.main()
