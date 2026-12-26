# Local-only tests for the computer-use skill's task approval and NDJSON lifetime.
import json
import os
import unittest
from unittest import mock

from skills import computer_use_agent as skill


class _FakeStdin:
    def __init__(self):
        self.writes = []
        self.closed = False

    def write(self, text):
        self.writes.append(text)

    def flush(self):
        pass

    def close(self):
        self.closed = True


class _FakeProcess:
    def __init__(self):
        self.stdin = _FakeStdin()
        self.stdout = iter([
            '{"event":"ready"}\n',
            '{"event":"task_started","id":"demo"}\n',
            '{"event":"task_done","id":"demo","status":"done","steps":1,"summary":"Finished."}\n',
        ])
        self.returncode = None
        self.killed = False

    def wait(self, timeout=None):
        self.returncode = 0
        return self.returncode

    def poll(self):
        return self.returncode

    def kill(self):
        self.killed = True
        self.returncode = -9


class TestComputerUseAgent(unittest.TestCase):
    def setUp(self):
        with skill._PENDING_TASK_LOCK:
            skill._PENDING_TASK = None

    def tearDown(self):
        with skill._PENDING_TASK_LOCK:
            skill._PENDING_TASK = None

    def test_run_task_requires_matching_user_approval(self):
        with mock.patch.object(skill.subprocess, "Popen") as popen:
            preview = skill._run_agent_s_task("open Notepad", max_steps=3)
            self.assertIn("abhi run nahi hua", preview)
            mismatch = skill._run_agent_s_task("open Calculator", max_steps=3, confirmed=True)
        self.assertIn("taza preview", mismatch)
        popen.assert_not_called()

    def test_confirmed_task_waits_for_completion_then_shuts_down(self):
        fake = _FakeProcess()
        with mock.patch.dict(os.environ, {
            "STONIC_COMPUTER_API_URL": "https://local-test.invalid/v1",
            "STONIC_COMPUTER_API_KEY": "unit-test-only",
        }), mock.patch.object(skill, "_resolve_runner", return_value=("/tmp", "/tmp/runner.py", True)), \
                mock.patch.object(skill.subprocess, "Popen", return_value=fake) as popen:
            skill._run_agent_s_task("open Notepad", max_steps=1)
            result = skill._run_agent_s_task("open Notepad", max_steps=1, confirmed=True)

        self.assertIn("Task Status: done", result)
        self.assertIn("Summary: Finished.", result)
        popen.assert_called_once()
        messages = [json.loads(line)
                    for chunk in fake.stdin.writes for line in chunk.splitlines()]
        self.assertEqual([message["cmd"] for message in messages], ["run", "shutdown"])
        self.assertIs(messages[0]["confirmed"], True)
        self.assertEqual(messages[0]["task"], "open Notepad")
        self.assertEqual(fake.returncode, 0)
        self.assertFalse(fake.killed)

    def test_missing_credentials_never_launches_runner(self):
        env = {key: value for key, value in os.environ.items()
               if key not in ("STONIC_COMPUTER_API_URL", "STONIC_COMPUTER_API_KEY")}
        with mock.patch.dict(os.environ, env, clear=True), \
             mock.patch.object(skill.subprocess, "Popen") as popen:
            skill._run_agent_s_task("open Notepad", max_steps=1)
            result = skill._run_agent_s_task("open Notepad", max_steps=1, confirmed=True)
        self.assertIn("configure nahi hai", result)
        popen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
