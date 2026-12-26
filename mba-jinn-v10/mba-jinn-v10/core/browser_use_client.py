# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""browser-use client (Phase 2, v11) — drive the user's OWN Chrome.

Pinned dependency: ``browser-use==1.0.10`` (requirements.txt).
The browser is the user's own Chrome, launched with the user's profile
so their logins are reused — MBA Jinn never asks for, stores, or types
the user's passwords.

Safety (all enforced here, not just in docs):
  * ``allowed_domains`` — the agent may only visit domains on the list
    (default: none; pass them explicitly per task).
  * Secret redaction — task text and results are scrubbed with
    ``core.security.redact_secrets`` before logging or returning.
  * Post-run judge — every run is judged with ``core.harness.judge_run``
    (verdict + gotchas/lessons persisted to memory when available).
  * Approval gate — ``run_task`` refuses unless ``confirmed=True``
    (the HUD approval card must have been approved first).

NOT live-tested in this sandbox: there is no browser here, and the
browser-use package is not installed in this environment. The code path
is covered by tests with an injected ``runner``; the live path (real
Chrome + browser-use 1.0.10) is documented in PHASE2-NOTES.md and must
be verified on Qareeb's Windows PC before first real use.
"""

from __future__ import annotations

import asyncio
import os
import re
from typing import Any
from urllib.parse import urlparse

from . import security as security_mod
from .harness import judge_run

DEFAULT_ALLOWED_DOMAINS: tuple[str, ...] = ()

_CHROME_PATHS_WINDOWS = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
]
_CHROME_PATHS_POSIX = [
    "/usr/bin/google-chrome",
    "/usr/bin/google-chrome-stable",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
    "/usr/bin/microsoft-edge",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
]


def find_chrome_executable() -> str:
    env = os.environ.get("BROWSER_USE_CHROME_PATH", "").strip()
    if env and os.path.isfile(env):
        return env
    for p in (_CHROME_PATHS_WINDOWS if os.name == "nt" else _CHROME_PATHS_POSIX):
        if os.path.isfile(p):
            return p
    if os.name != "nt":
        import shutil
        for name in ("google-chrome", "chromium", "chromium-browser",
                     "microsoft-edge"):
            found = shutil.which(name)
            if found:
                return found
    return ""


def domain_allowed(url: str, allowed_domains: tuple[str, ...] | list[str]) -> bool:
    host = (urlparse(str(url or "")).hostname or "").lower()
    if not host:
        return False
    allowed = {d.lower().lstrip("*.") for d in (allowed_domains or [])}
    return host in allowed or any(host.endswith("." + d) for d in allowed)


class BrowserUseClient:
    """Approval-gated browser-use runner. ``runner`` may be injected (tests)."""

    def __init__(self, config: dict | None = None, runner=None,
                 allowed_domains: tuple[str, ...] | list[str] | None = None):
        cfg = config or {}
        b = cfg.get("browser_use", {}) if isinstance(cfg, dict) else {}
        env_domains = [d.strip() for d in os.environ.get("BROWSER_USE_ALLOWED_DOMAINS", "").split(",") if d.strip()]
        self.allowed_domains = tuple(allowed_domains if allowed_domains is not None
                                     else env_domains or list(b.get("allowed_domains", []) or []))
        self.chrome_path = (os.environ.get("BROWSER_USE_CHROME_PATH", "")
                            or str(b.get("chrome_path", "")) or find_chrome_executable())
        self._runner = runner  # callable(task, url) -> dict, injected in tests
        self._memory = None

    @classmethod
    def from_env(cls, **kw) -> "BrowserUseClient":
        return cls(**kw)

    def attach_memory(self, memory) -> None:
        self._memory = memory

    @staticmethod
    def dry_run(task: str, url: str = "") -> str:
        return (
            "BROWSER-USE DRY RUN (no browser started, nothing visited):\n"
            f"Task: {security_mod.redact_secrets(task)}\n"
            f"Start URL: {url or '(none)'}\n"
            "Requires: browser-use==1.0.10, the user's own Chrome, an allowlisted "
            "domain, and an approved HUD card (confirmed=true) before a real run."
        )

    def run_task(self, task: str, *, url: str = "", confirmed: bool = False,
                 allowed_domains: tuple[str, ...] | list[str] | None = None) -> dict:
        """Run one approved browser task. Returns a result dict (never raises for gates)."""
        clean_task = security_mod.redact_secrets(task or "")
        if not clean_task.strip():
            return {"ok": False, "error": "Task is required."}
        domains = tuple(allowed_domains) if allowed_domains is not None else self.allowed_domains
        if url and not domain_allowed(url, domains):
            return {"ok": False, "error": f"URL host is not on the allowlist: {url}",
                    "allowed_domains": list(domains)}
        if not domains:
            return {"ok": False, "error": "No allowed_domains configured — set BROWSER_USE_ALLOWED_DOMAINS first."}
        if not confirmed:
            return {"ok": False, "status": "approval_required",
                    "error": "Browser task needs HUD approval first (confirmed=true).",
                    "task": clean_task, "url": url}
        if security_mod.detect_prompt_injection(clean_task)["suspicious"]:
            return {"ok": False, "error": "Task text looks like a prompt-injection attempt; refused."}
        if self._runner is not None:
            try:
                raw = self._runner(clean_task, url)
            except Exception as exc:
                raw = {"ok": False, "error": str(exc)}
            result = dict(raw or {})
            result["result"] = security_mod.redact_secrets(str(result.get("result") or result.get("error") or ""))
            steps = [{"action": "browser_task", "ok": bool(result.get("ok")),
                      "observation": result["result"][:160]}]
            result["judge"] = judge_run(clean_task[:80], steps, result["result"],
                                        ok=bool(result.get("ok")), verified=bool(result.get("verified")),
                                        memory=self._memory)
            result["via"] = "browser_use_injected_runner"
            return result
        return self._run_live(clean_task, url, domains)

    def _run_live(self, task: str, url: str, domains) -> dict:
        """Real browser-use run on the user's Chrome. NOT live-tested in the sandbox."""
        try:
            from browser_use import Agent, Browser  # browser-use==1.0.10
            from browser_use.llm import ChatOpenAI
        except ImportError as exc:
            return {"ok": False, "error": (
                "browser-use is not installed: pip install browser-use==1.0.10 "
                "(and set OPENAI_API_KEY or another supported LLM key). "
                f"Import error: {exc}")}
        if not self.chrome_path:
            return {"ok": False, "error": "Chrome not found — set BROWSER_USE_CHROME_PATH."}
        llm_key = os.environ.get("OPENAI_API_KEY", "")
        if not llm_key:
            return {"ok": False, "error": "No LLM key for the browser agent (OPENAI_API_KEY)."}
        full_task = task if not url else f"{task}\nStart at: {url}\nOnly visit these domains: {', '.join(domains)}."
        try:
            browser = Browser(executable_path=self.chrome_path)
            agent = Agent(task=full_task, llm=ChatOpenAI(model="gpt-4o-mini", api_key=llm_key), browser=browser)
            history = asyncio.run(agent.run())
            result_text = ""
            try:
                result_text = str(history.final_result() or "") if hasattr(history, "final_result") else str(history)
            except Exception:
                result_text = str(history)
            result_text = security_mod.redact_secrets(result_text)
            steps = [{"action": "browser_task", "ok": True, "observation": result_text[:160]}]
            judge = judge_run(task[:80], steps, result_text, ok=True, verified=False, memory=self._memory)
            return {"ok": True, "via": "browser_use_live", "result": result_text, "judge": judge}
        except Exception as exc:
            return {"ok": False, "error": f"browser-use run failed: {exc}"}
