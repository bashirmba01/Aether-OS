# Tests for core/actions.py (dispatcher + tool shapes)
import os
import tempfile
import unittest

from core import actions
from core.memory import Memory


class TestActions(unittest.TestCase):
    def test_list_tools_shape(self):
        tools = actions.list_tools()
        self.assertIsInstance(tools, list)
        self.assertGreater(len(tools), 10)
        names = {t["name"] for t in tools}
        self.assertIn("get_time", names)
        self.assertIn("shutdown", names)
        for t in tools:
            self.assertIn("name", t)
            self.assertIn("description", t)
            self.assertIn("args", t)
            self.assertIsInstance(t["args"], dict)

    def test_dry_run_get_time(self):
        res = actions.dispatch("get_time", {}, dry_run=True)
        self.assertTrue(res["ok"])
        self.assertIn("time", res["result"].lower())
        self.assertFalse(res["needs_confirmation"])

    def test_shutdown_needs_confirmation(self):
        res = actions.dispatch("shutdown", {}, dry_run=False)
        self.assertFalse(res["ok"])
        self.assertTrue(res["needs_confirmation"])

    def test_shutdown_with_confirm_dry_run_is_safe(self):
        # dry_run always simulates, never touches the system
        res = actions.dispatch("shutdown", {"confirm": True}, dry_run=True)
        self.assertTrue(res["ok"])
        self.assertFalse(res["needs_confirmation"])

    def test_unknown_action(self):
        res = actions.dispatch("launch_rockets", {}, dry_run=True)
        self.assertFalse(res["ok"])
        self.assertIn("Unknown action", res["result"])

    def test_memory_backed_note_roundtrip(self):
        fd, db = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        mem = Memory(db)
        try:
            r1 = actions.dispatch("add_note", {"text": "test note"},
                                  dry_run=False, memory=mem)
            self.assertTrue(r1["ok"])
            notes = mem.list_notes()
            self.assertEqual(len(notes), 1)
            self.assertEqual(notes[0]["text"], "test note")

            r2 = actions.dispatch("add_task", {"text": "test task"},
                                  dry_run=False, memory=mem)
            self.assertTrue(r2["ok"])
            r3 = actions.dispatch("list_tasks", {}, dry_run=False,
                                  memory=mem)
            self.assertTrue(r3["ok"])
            self.assertIn("test task", r3["result"])
        finally:
            mem.close()
            os.unlink(db)

    def test_memory_action_without_memory(self):
        res = actions.dispatch("add_note", {"text": "x"},
                               dry_run=False, memory=None)
        self.assertFalse(res["ok"])
        self.assertIn("memory", res["result"].lower())


if __name__ == "__main__":
    unittest.main()
