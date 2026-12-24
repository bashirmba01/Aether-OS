"""Regression tests for local task endpoint failure reporting and auth defaults."""
import json
import os
import sys
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from unittest.mock import patch
from http.server import ThreadingHTTPServer

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import agent_server


class TaskEndpointTests(unittest.TestCase):
    def setUp(self):
        self.token = "a" * 64
        self.env_patch = patch.dict(os.environ, {"STONIC_VOICE_TOKEN": self.token})
        self.env_patch.start()
        # Warm up cached agent context so initial module loading doesn't exceed urlopen timeout
        try:
            agent_server.get_agent_context()
        except Exception:
            pass
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), agent_server.AgentRequestHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.env_patch.stop()

    def post_task(self, text):
        payload = json.dumps({"desk": "desk-test", "task": "task-test", "text": text}).encode()
        req = Request(
            f"http://127.0.0.1:{self.server.server_port}/work/task",
            data=payload,
            headers={
                "Content-Type": "application/json",
                "x-stonic-voice-token": self.token,
            },
            method="POST",
        )
        try:
            with urlopen(req, timeout=10) as response:
                return response.status, json.loads(response.read().decode())
        except HTTPError as exc:
            return exc.code, json.loads(exc.read().decode())

    def test_agent_exception_returns_failure_not_completion(self):
        with patch.object(agent_server, "ask_agent", side_effect=RuntimeError("private detail")):
            status, data = self.post_task("open a folder")
        self.assertEqual(status, 500)
        self.assertFalse(data["ok"])
        self.assertEqual(data["status"], "failed")
        self.assertNotIn("private detail", data["report"])

    def test_empty_task_is_rejected(self):
        with patch.object(agent_server, "ask_agent") as ask:
            status, data = self.post_task("   ")
        self.assertEqual(status, 400)
        self.assertEqual(data["status"], "failed")
        ask.assert_not_called()

    def test_nonempty_agent_result_is_returned(self):
        with patch.object(agent_server, "ask_agent", return_value="Folder opened."):
            status, data = self.post_task("open folder")
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["status"], "completed")
        self.assertEqual(data["report"], "Folder opened.")

    def test_server_refuses_missing_or_weak_token(self):
        for value in ("", "stonic_local_session_token"):
            with self.subTest(value_length=len(value)), patch.dict(os.environ, {"STONIC_VOICE_TOKEN": value}):
                with self.assertRaises(RuntimeError):
                    agent_server.run_server()


if __name__ == "__main__":
    unittest.main()
