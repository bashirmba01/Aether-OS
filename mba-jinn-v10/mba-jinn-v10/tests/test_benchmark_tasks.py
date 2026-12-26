# MBA JINN — (c) 2026 Bashir — MIT License.
"""Benchmark task set: representative agent tasks with a scripted mock LLM.

Measures task-completion reliability of the ReAct loop (core/agent.run_goal)
without any live LLM/API key: file ops, calculation, multi-step chains,
tool-error recovery, verification gate, memory persistence, repeat guard,
step budget, and graceful LLM-unavailable handling.

Run: python -m pytest tests/test_benchmark_tasks.py -q
Each test is one benchmark task; pass rate = completion rate.
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.agent import run_goal  # noqa: E402


class FakeLLM:
    def __init__(self, decisions=None, available=True):
        self.decisions = list(decisions or [])
        self.available = available

    def is_available(self):
        return self.available

    def chat(self, messages):
        return "1. step one\n2. step two"

    def plan(self, prompt, tools):
        if self.decisions:
            return self.decisions.pop(0)
        return {"action": "finish", "args": {"summary": "all done"}}


TOOLS = [
    {"name": "write_file", "description": "write", "args": {"path": "p", "text": "t"}},
    {"name": "read_file", "description": "read", "args": {"path": "p"}},
    {"name": "calculate", "description": "calc", "args": {"expr": "e"}},
    {"name": "flaky", "description": "fails once", "args": {}},
]


class BenchmarkTasks(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.config = {"agent": {"max_steps": 10, "step_timeout": 30},
                       "paths": {"data_dir": self.tmp}}
        self.calls = []

    def dispatch(self, name, args):
        self.calls.append((name, dict(args or {})))
        if name == "write_file":
            path = os.path.join(self.tmp, os.path.basename(args["path"]))
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(args.get("text", ""))
            return f"wrote {path}"
        if name == "read_file":
            path = os.path.join(self.tmp, os.path.basename(args["path"]))
            with open(path, encoding="utf-8") as fh:
                return fh.read()
        if name == "calculate":
            return str(eval(args["expr"], {"__builtins__": {}}, {}))  # noqa: S307 - test fixture, literal exprs only
        if name == "flaky":
            if sum(1 for c in self.calls if c[0] == "flaky") < 2:
                raise RuntimeError("temporary failure")
            return "flaky ok"
        return f"unknown tool {name}"

    def run_task(self, decisions, **kw):
        return run_goal("benchmark goal", config=self.config,
                        llm=FakeLLM(decisions, **{k: v for k, v in kw.items() if k == "available"}),
                        list_tools_fn=lambda: TOOLS, dispatch_fn=self.dispatch,
                        interactive=False,
                        **{k: v for k, v in kw.items() if k != "available"})

    # 1. Single file-write task completes and file exists with content.
    def test_01_write_file(self):
        r = self.run_task([
            {"action": "write_file", "args": {"path": "note.txt", "text": "salam"}},
            {"action": "finish", "args": {"summary": "written"}},
        ])
        self.assertTrue(r["ok"], r)
        with open(os.path.join(self.tmp, "note.txt"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "salam")

    # 2. Multi-step: write then read back then finish.
    def test_02_write_then_read(self):
        r = self.run_task([
            {"action": "write_file", "args": {"path": "a.txt", "text": "42"}},
            {"action": "read_file", "args": {"path": "a.txt"}},
            {"action": "finish", "args": {"summary": "read 42"}},
        ])
        self.assertTrue(r["ok"], r)
        self.assertEqual([c[0] for c in self.calls], ["write_file", "read_file"])

    # 3. Calculation task.
    def test_03_calculate(self):
        r = self.run_task([
            {"action": "calculate", "args": {"expr": "1250*4+500"}},
            {"action": "finish", "args": {"summary": "5500"}},
        ])
        self.assertTrue(r["ok"], r)

    # 4. Tool error recovery: flaky tool fails once, agent retries and finishes.
    def test_04_error_recovery(self):
        r = self.run_task([
            {"action": "flaky", "args": {}},
            {"action": "flaky", "args": {}},
            {"action": "finish", "args": {"summary": "recovered"}},
        ])
        self.assertTrue(r["ok"], r)

    # 5. Unknown tool does not crash the loop.
    def test_05_unknown_tool(self):
        r = self.run_task([
            {"action": "no_such_tool", "args": {}},
            {"action": "finish", "args": {"summary": "handled"}},
        ])
        self.assertIn("ok", r)

    # 6. LLM unavailable: graceful failure, no crash, honest message.
    def test_06_llm_unavailable(self):
        r = self.run_task([], available=False)
        self.assertFalse(r["ok"])
        self.assertIn("LLM", r["result"])

    # 7. Step budget respected: endless tool calls terminate.
    def test_07_step_budget(self):
        decisions = [{"action": "calculate", "args": {"expr": str(i)}} for i in range(50)]
        r = self.run_task(decisions, max_steps=5)
        self.assertIn("ok", r)
        self.assertLessEqual(len(self.calls), 6)

    # 8. Run log is written for audit.
    def test_08_run_log_written(self):
        r = self.run_task([{"action": "finish", "args": {"summary": "done"}}])
        self.assertTrue(os.path.isfile(os.path.join(r["run_dir"], "log.md")))

    # 9. Memory persistence across instances (core.memory).
    def test_09_memory_persistence(self):
        from core.memory import Memory
        db = os.path.join(self.tmp, "mem.db")
        m1 = Memory(db)
        m1.remember("shop_name", "Humraz Rice")
        del m1
        m2 = Memory(db)
        self.assertEqual(m2.recall("shop_name"), "Humraz Rice")

    # 10. All 89 bundled skills load.
    def test_10_skills_load(self):
        from core.skills import load_skills
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        skills = load_skills(os.path.join(root, "skills"))
        self.assertGreaterEqual(len(skills), 89)

    # 11. Abilities registry builds without context.
    def test_11_abilities_registry(self):
        from core.abilities_registry import list_all_abilities
        r = list_all_abilities()
        self.assertTrue(r["ok"])
        self.assertGreater(r["total"], 100)

    # 12. SSRF guard blocks private targets, allows public (mocked DNS).
    def test_12_ssrf_guard(self):
        from unittest.mock import patch
        from core import obscura_browser as ob
        public_dns = [(2, 1, 6, "", ("93.184.216.34", 443))]
        with patch.object(ob.socket, "getaddrinfo", return_value=public_dns):
            self.assertTrue(ob.validate_public_url("example.com")[0])
        self.assertFalse(ob.validate_public_url("http://127.0.0.1:8765")[0])
        self.assertFalse(ob.validate_public_url("http://169.254.169.254/")[0])


if __name__ == "__main__":
    unittest.main()
