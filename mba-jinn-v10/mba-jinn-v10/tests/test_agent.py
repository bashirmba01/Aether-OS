# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Offline unit tests for core/agent.py (ReAct autonomous goal loop)."""
from __future__ import annotations

import os
import shutil
import tempfile
import time
import unittest
from unittest.mock import patch

import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.agent import FINISH_TOOL, dispatch, list_tools, run_goal  # noqa: E402


class FakeLLM:
    """Scripted stand-in for the project's LLM clients."""

    def __init__(self, decisions=None, plan_text="1. step one\n2. step two"):
        """Create the fake with a queue of plan() returns and a chat() plan."""
        self.decisions = list(decisions or [])
        self.plan_text = plan_text
        self.chat_calls = []
        self.plan_calls = []

    def is_available(self):
        """Pretend the LLM is always available."""
        return True

    def chat(self, messages):
        """Return the scripted numbered plan."""
        self.chat_calls.append(messages)
        return self.plan_text

    def plan(self, prompt, tools):
        """Pop the next scripted decision; default to finishing."""
        self.plan_calls.append((prompt, tools))
        if self.decisions:
            return self.decisions.pop(0)
        return {"action": "finish", "args": {"summary": "all done"}}


def make_config(tmp, step_timeout=120, max_steps=10):
    """Build a minimal config pointing data_dir at a temp folder."""
    return {
        "agent": {"max_steps": max_steps, "step_timeout": step_timeout},
        "paths": {"data_dir": tmp},
    }


def recording_dispatch(results=None, sleep_secs=0):
    """Build a dispatch_fn that records calls and returns queued results."""
    calls = []
    queue = list(results or [])

    def fn(name, args):
        calls.append((name, args))
        if sleep_secs:
            time.sleep(sleep_secs)
        if queue:
            return queue.pop(0)
        return {"ok": True, "result": f"{name} worked"}

    fn.calls = calls
    return fn


class AgentTestBase(unittest.TestCase):
    """Temp-dir setup shared by the agent tests."""

    def setUp(self):
        """Create a scratch data dir."""
        self.tmp = tempfile.mkdtemp(prefix="stonic-agent-test-")

    def tearDown(self):
        """Remove the scratch data dir."""
        shutil.rmtree(self.tmp, ignore_errors=True)


class PlanConfirmationTest(AgentTestBase):
    """Interactive confirmation behaviour."""

    def test_confirm_n_cancels(self):
        """Answering 'n' at the plan prompt cancels the run."""
        llm = FakeLLM()
        disp = recording_dispatch()
        with patch("builtins.input", return_value="n"):
            res = run_goal(
                "do stuff",
                config=make_config(self.tmp),
                llm=llm,
                list_tools_fn=lambda: [],
                dispatch_fn=disp,
                interactive=True,
            )
        self.assertFalse(res["ok"])
        self.assertEqual(res["result"], "Cancelled by user.")
        self.assertIn("run_dir", res)
        self.assertEqual(disp.calls, [])  # no tool ran


class FlaggedPlanTest(AgentTestBase):
    """Non-interactive safety gate for flagged actions."""

    def test_flagged_plan_refuses_non_interactive(self):
        """A plan mentioning a flagged word stops before any tool runs."""
        llm = FakeLLM(plan_text="1. delete the old database\n2. finish")
        disp = recording_dispatch()
        res = run_goal(
            "clean up",
            config=make_config(self.tmp),
            llm=llm,
            list_tools_fn=lambda: [],
            dispatch_fn=disp,
            interactive=False,
        )
        self.assertFalse(res["ok"])
        self.assertIn("flagged", res["result"])
        self.assertEqual(disp.calls, [])


class FinishLoopTest(AgentTestBase):
    """Happy-path loop reaching the finish tool."""

    def test_loop_reaches_finish_and_writes_log(self):
        """Two tool steps then finish -> ok True, log.md has the steps."""
        llm = FakeLLM(
            decisions=[
                {"action": "calc", "args": {"x": 1}},
                {"action": "calc", "args": {"x": 2}},
                {"action": "finish", "args": {"summary": "sum done"}},
            ],
            plan_text="1. calc once\n2. calc twice\n3. finish",
        )
        tools = [{"name": "calc", "description": "calc", "args": {}}]
        disp = recording_dispatch(
            [{"ok": True, "result": "1"}, {"ok": True, "result": "2"}]
        )
        res = run_goal(
            "add numbers",
            config=make_config(self.tmp),
            llm=llm,
            list_tools_fn=lambda: tools,
            dispatch_fn=disp,
            interactive=False,
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["result"], "sum done")
        self.assertEqual(len(disp.calls), 2)
        # The finish tool must be in the tools offered to llm.plan.
        offered = [t["name"] for t in llm.plan_calls[0][1]]
        self.assertIn("finish", offered)
        self.assertEqual(FINISH_TOOL["name"], "finish")
        log_path = os.path.join(res["run_dir"], "log.md")
        self.assertTrue(os.path.isfile(log_path))
        with open(log_path, encoding="utf-8") as fh:
            log = fh.read()
        self.assertIn("Step 1: calc", log)
        self.assertIn("Step 2: calc", log)
        self.assertIn("sum done", log)


class ConsecutiveFailuresTest(AgentTestBase):
    """The 3-strikes stop rule."""

    def test_three_consecutive_failures_stop_non_interactive(self):
        """Three failing steps in a row stop the run without finishing."""
        llm = FakeLLM(
            decisions=[
                {"action": "bad", "args": {}},
                {"action": "bad", "args": {}},
                {"action": "bad", "args": {}},
                {"action": "finish", "args": {"summary": "never"}},
            ]
        )
        disp = recording_dispatch([{"ok": False, "result": "boom"}] * 5)
        res = run_goal(
            "doomed",
            config=make_config(self.tmp),
            llm=llm,
            list_tools_fn=lambda: [],
            dispatch_fn=disp,
            interactive=False,
        )
        self.assertFalse(res["ok"])
        self.assertIn("3 steps lagatar fail", res["result"])
        self.assertEqual(len(disp.calls), 3)


class TimeoutTest(AgentTestBase):
    """Per-step timeout enforcement."""

    def test_step_timeout_records_observation(self):
        """A slow tool yields a TIMEOUT observation, then the run continues."""
        llm = FakeLLM(
            decisions=[
                {"action": "slow", "args": {}},
                {"action": "finish", "args": {"summary": "done after timeout"}},
            ]
        )
        disp = recording_dispatch(
            [{"ok": True, "result": "late"}], sleep_secs=3
        )
        start = time.monotonic()
        res = run_goal(
            "slow job",
            config=make_config(self.tmp, step_timeout=1),
            llm=llm,
            list_tools_fn=lambda: [],
            dispatch_fn=disp,
            interactive=False,
        )
        elapsed = time.monotonic() - start
        self.assertTrue(res["ok"])
        self.assertEqual(res["result"], "done after timeout")
        log_path = os.path.join(res["run_dir"], "log.md")
        with open(log_path, encoding="utf-8") as fh:
            log = fh.read()
        self.assertIn("TIMEOUT after 1s", log)
        self.assertLess(elapsed, 3.5)  # did not wait for the 3s sleep


class DispatchTest(AgentTestBase):
    """The module-level dispatch() router."""

    def test_unknown_tool(self):
        """An unknown tool name returns an unknown-tool dict, no raise."""
        res = dispatch(
            "not_a_tool", {}, make_config(self.tmp), llm=FakeLLM()
        )
        self.assertFalse(res["ok"])
        self.assertIn("Unknown tool", res["result"])

    def test_dispatch_without_llm(self):
        """run_goal without an LLM is refused, never raised."""
        res = dispatch(
            "run_goal", {"goal": "x"}, make_config(self.tmp), llm=None
        )
        self.assertFalse(res["ok"])
        self.assertIn("LLM", res["result"])

    def test_dispatch_routes_to_run_goal(self):
        """dispatch('run_goal', ...) runs the loop and returns its dict."""
        llm = FakeLLM(
            decisions=[{"action": "finish", "args": {"summary": "via dispatch"}}]
        )
        res = dispatch(
            "run_goal",
            {"goal": "quick"},
            make_config(self.tmp),
            llm=llm,
            list_tools_fn=lambda: [],
            dispatch_fn=recording_dispatch(),
            interactive=False,
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["result"], "via dispatch")

    def test_list_tools_schema(self):
        """list_tools() exposes run_goal with goal arg and Urdu triggers."""
        tools = list_tools()
        self.assertEqual(len(tools), 1)
        self.assertEqual(tools[0]["name"], "run_goal")
        self.assertIn("goal", tools[0]["args"])
        self.assertIn("khud kar do", tools[0]["description"])


class LlmUnavailableTest(AgentTestBase):
    """Guard when no LLM is available."""

    def test_llm_none_returns_message(self):
        """run_goal with llm=None refuses with the bilingual message."""
        res = run_goal(
            "x",
            config=make_config(self.tmp),
            llm=None,
            list_tools_fn=lambda: [],
            dispatch_fn=recording_dispatch(),
            interactive=False,
        )
        self.assertFalse(res["ok"])
        self.assertIn("Ollama", res["result"])


if __name__ == "__main__":
    unittest.main()
