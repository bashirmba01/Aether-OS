# Tests for core/memory.py (SQLite-backed, tempfile DBs)
import os
import tempfile
import unittest

from core.memory import Memory


class TestMemory(unittest.TestCase):
    def setUp(self):
        fd, self.db = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.mem = Memory(self.db)

    def tearDown(self):
        self.mem.close()
        os.unlink(self.db)

    def test_notes_crud(self):
        nid = self.mem.add_note("buy milk")
        notes = self.mem.list_notes()
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0]["id"], nid)
        self.assertEqual(notes[0]["text"], "buy milk")

    def test_tasks_crud(self):
        tid = self.mem.add_task("call supplier")
        tasks = self.mem.list_tasks()
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0]["text"], "call supplier")
        self.assertFalse(tasks[0]["done"])

        self.assertTrue(self.mem.complete_task(tid))
        self.assertEqual(self.mem.list_tasks(), [])  # done hidden by default
        done = self.mem.list_tasks(include_done=True)
        self.assertEqual(len(done), 1)
        self.assertTrue(done[0]["done"])

        self.assertTrue(self.mem.delete_task(tid))
        self.assertEqual(self.mem.list_tasks(include_done=True), [])

    def test_complete_missing_task(self):
        self.assertFalse(self.mem.complete_task(99999))

    def test_kv_remember_recall_forget(self):
        self.assertIsNone(self.mem.recall("birthday"))
        self.mem.remember("birthday", "5 May")
        self.assertEqual(self.mem.recall("birthday"), "5 May")
        self.mem.remember("birthday", "6 May")  # upsert
        self.assertEqual(self.mem.recall("birthday"), "6 May")
        self.assertTrue(self.mem.forget("birthday"))
        self.assertIsNone(self.mem.recall("birthday"))
        self.assertFalse(self.mem.forget("birthday"))

    def test_log_recent_clear(self):
        self.mem.log("user", "hello")
        self.mem.log("jinn", "hi there")
        recent = self.mem.recent(10)
        self.assertEqual(len(recent), 2)
        # recent() returns oldest -> newest
        self.assertEqual(recent[0]["role"], "user")
        self.assertEqual(recent[0]["text"], "hello")
        self.assertEqual(recent[1]["role"], "jinn")
        self.assertEqual(recent[1]["text"], "hi there")
        self.mem.clear_log()
        self.assertEqual(self.mem.recent(10), [])

    def test_log_rejects_bad_role(self):
        with self.assertRaises(ValueError):
            self.mem.log("system", "nope")


if __name__ == "__main__":
    unittest.main()
