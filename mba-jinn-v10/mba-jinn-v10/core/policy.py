"""Safety policy & concurrent task approval gate for MBA Copilot Pro.

Classifies tool calls outside the LLM into:
  - "auto":  runs immediately (read-only queries, file inspection, browser reads)
  - "ask":   pauses task and waits for explicit user Authorize / Deny on HUD
  - "never": hard-blocked regardless of prompt content (UAC bypass, credential reads, disk wipe)

Also manages up to MAX_CONCURRENT_TASKS active background tasks, per-task abort events,
and live step/activity state streamed to the Electron Pilot HUD.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
import os
import re
import secrets
import threading
import time
from typing import Any

from . import security as security_mod

MAX_CONCURRENT_TASKS = 3
APPROVAL_WAIT_SECS = 120.0
HUD_POLL_TTL_SECS = 12.0

_NEVER_SHELL: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(?:sudo|doas|runas)\b|Start-Process\b[^\n]*-Verb\s+RunAs", re.I),
     "needs administrator elevation which must be run directly by the user"),
    (re.compile(r"\b(?:mkfs|fdisk|diskpart)\b|\bformat\s+[a-z]:|\bdd\s+[^\n]*\bof=", re.I),
     "can erase or repartition a disk"),
    (re.compile(r"\b(?:bcdedit|vssadmin\s+delete\s+shadows|wbadmin\s+delete)\b", re.I),
     "tampers with boot configuration or system backups"),
    (re.compile(r":\(\)\s*\{|fork\s*bomb", re.I),
     "can hang the computer"),
    (re.compile(r"\b(?:Get-StoredCredential|cmdkey\s+/list)\b", re.I),
     "reads stored OS credentials"),
    (re.compile(r"(?:\.ssh[/\\]|id_rsa|id_ed25519|\.aws[/\\]credentials|\.netrc|\.gnupg|gemini_key|openrouter_key|composio_key|session_token\.txt|site_vault)", re.I),
     "touches private keys or credential files"),
    (re.compile(r"\b(?:curl|wget|iwr|Invoke-WebRequest|irm|Invoke-RestMethod)\b[^\n]*\|\s*(?:sh|bash|zsh|python\d?|node|iex|Invoke-Expression)\b", re.I),
     "pipes remote scripts directly into execution"),
]

_ASK_SHELL: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?:^|[\s;&|(])(?:rm|unlink|shred|rmdir|Remove-Item|ri|del|erase|rd)(?:\s|$)", re.I),
     "deletes files or folders"),
    (re.compile(r"\b(?:shutdown|reboot|halt|poweroff)\b|Stop-Computer|Restart-Computer", re.I),
     "powers off or restarts the computer"),
    (re.compile(r"\btaskkill\b[^\n]*/f\b|Stop-Process\b[^\n]*-Force|\bkill(?:all)?\s+-9\b", re.I),
     "force-quits a process (unsaved work may be lost)"),
    (re.compile(r"\b(?:icacls|takeown)\b[^\n]*/t\b", re.I),
     "changes permissions recursively"),
    (re.compile(r"\bsc(?:\.exe)?\s+(?:stop|delete|config)\b", re.I),
     "stops or modifies a Windows service"),
    (re.compile(r"\breg(?:\.exe)?\s+(?:delete|add)\b|Set-ItemProperty\s+[^\n]*HK(?:LM|CU)|Remove-ItemProperty", re.I),
     "modifies the Windows registry"),
    (re.compile(r"\bInvoke-Expression\b|\biex\b", re.I),
     "runs dynamically evaluated code"),
    (re.compile(r"\bgit\s+push\b[^\n]*(?:--force|-f\b)|\bgit\s+(?:reset\s+--hard|clean\s+-[a-z]*f)", re.I),
     "discards git history or uncommitted work"),
    (re.compile(r"\b(?:pip3?|npm|pnpm|yarn|winget|choco)\s+(?:install|uninstall|remove)\b", re.I),
     "installs or removes software packages"),
    (re.compile(r"\bMove-Item\b[^\n]*-Force|>\s*C:\\Windows\\", re.I),
     "overwrites files or writes to a Windows system folder"),
]

_READ_ONLY_SHELL = re.compile(
    r"^\s*(?:ls|dir|pwd|whoami|hostname|date|df|du|ps|Get-Process|Get-ChildItem|Get-Item|Get-Content|"
    r"Get-CimInstance|Get-ComputerInfo|Get-Date|Get-StartApps|Test-Path|tasklist|systeminfo|ipconfig|where\.exe|echo)\b",
    re.I,
)

_PRIVATE_PATHS = re.compile(
    r"(?:^|[\\/])(?:\.ssh|\.aws|\.gnupg|\.kube|\.docker)(?:[\\/]|$)"
    r"|(?:^|[\\/])(?:\.env(?:\.[\w.-]+)?|\.netrc|id_rsa|id_ed25519|session_token\.txt"
    r"|gemini_key[^\\/]*\.json|openrouter_key\.json|composio_key\.json|site_vault[^\\/]*\.json)$"
    r"|[\\/](?:Login Data|Cookies|Local State)$",
    re.I,
)

_SYSTEM_PATHS = re.compile(r"^[a-z]:\\(?:Windows|Program Files(?: \(x86\))?|ProgramData)\\", re.I)

_ASK_ACTIONS = {"lock_pc", "sleep_pc", "shutdown_pc", "restart_pc"}

_TRUE_WORDS = {"true", "1", "yes", "y", "haan", "han", "approved", "confirm", "confirmed"}


def is_confirmed(value: Any) -> bool:
    """Strict confirmation parsing.

    LLMs frequently pass the *string* ``"false"`` — ``bool("false")`` is
    True in Python, which silently bypassed every ``confirmed`` gate.
    Only a real ``True`` or an explicit yes-word counts.
    """
    if value is True:
        return True
    if isinstance(value, str):
        return value.strip().lower() in _TRUE_WORDS
    return False


def screen_path(raw_path: str, mode: str = "read") -> dict[str, Any]:
    """Check whether a filesystem path is safe to read or write."""
    p = os.path.abspath(os.path.expanduser(str(raw_path or "").strip().strip('"').strip("'")))
    if _PRIVATE_PATHS.search(p):
        return {"ok": False, "level": "never", "reason": "file stores private keys or credentials"}
    if mode == "write" and _SYSTEM_PATHS.search(p):
        return {"ok": False, "level": "never", "reason": "target is a protected Windows system directory"}
    return {"ok": True, "level": "auto", "reason": ""}


def screen_text(text: str) -> dict[str, str]:
    """Screen untrusted text (message bodies, web content) before use."""
    t = str(text or "")
    if security_mod.scan_secrets(t)["found"]:
        return {"level": "never", "reason": "text contains a secret-looking value (redact it first)"}
    inj = security_mod.detect_prompt_injection(t)
    if inj["suspicious"]:
        return {"level": "ask", "reason": f"text looks like a prompt-injection attempt ({', '.join(inj['kinds'][:2])})"}
    return {"level": "auto", "reason": ""}


def screen_shell_command(command: str) -> dict[str, str]:
    """Classify a shell command into auto, ask, or never."""
    cmd = str(command or "")
    if security_mod.is_allowlisted_shell(cmd):
        return {"level": "auto", "reason": ""}
    for rx, reason in _NEVER_SHELL:
        if rx.search(cmd):
            return {"level": "never", "reason": reason}
    for rx, reason in _ASK_SHELL:
        if rx.search(cmd):
            return {"level": "ask", "reason": reason}
    chained = bool(re.search(r"[;&|`$]", cmd))
    if not chained and _READ_ONLY_SHELL.search(cmd):
        return {"level": "auto", "reason": ""}
    return {"level": "ask", "reason": "runs shell command on this PC"}


def screen_action(tool_name: str, args: dict[str, Any] | None = None) -> dict[str, str]:
    """Determine policy verdict for any agent/MCP/skill call."""
    name = str(tool_name or "").strip()
    if name.startswith("mcp__"):
        name = name[5:]
    a = args if isinstance(args, dict) else {}

    for _field in ("body", "message", "text"):
        _txt = a.get(_field)
        if isinstance(_txt, str) and _txt.strip():
            _st = screen_text(_txt)
            if _st["level"] == "never":
                return {"level": "never", "reason": _st["reason"], "detail": _txt[:200]}
            if _st["level"] == "ask":
                return {"level": "ask", "reason": _st["reason"], "detail": _txt[:500]}

    if name in ("send_whatsapp", "send_whatsapp_cloud", "whatsapp_send",
                "gmail_send", "browser_use_agent", "phone_call") and not is_confirmed(a.get("confirmed")):
        return {
            "level": "ask",
            "reason": f"performs external action '{name}'",
            "detail": str(a)[:500],
        }

    if name in ("pc_exec", "pc_exec_session", "terminal_automation", "run_shell_command"):
        cmd = str(a.get("command") or a.get("cmd") or a.get("script") or "")
        verdict = screen_shell_command(cmd)
        return {**verdict, "detail": cmd[:500]}

    if name == "pc_process":
        # Background-process start is shell execution — it must go through
        # the same screen as pc_exec_session (previously it was "auto",
        # so `rm -rf ...` via pc_process skipped approval entirely).
        op = str(a.get("op") or a.get("subaction") or "list").strip().lower()
        if op == "start":
            cmd = str(a.get("command") or a.get("cmd") or "")
            return {**screen_shell_command(cmd), "detail": cmd[:500]}
        if op in ("kill", "stdin") and not is_confirmed(a.get("confirmed")):
            return {"level": "ask", "reason": f"pc_process '{op}' affects a running process",
                    "detail": str(a)[:400]}
        return {"level": "auto", "reason": "", "detail": ""}

    if name in ("fs_delete", "delete_file", "fs_remove", "remove_file") and not is_confirmed(a.get("confirmed")):
        return {"level": "ask", "reason": "deletes a file",
                "detail": str(a.get("path") or a.get("file_path") or "")[:300]}

    if name == "code_pilot":
        act = str(a.get("action") or "list_dir").strip().lower()
        if act in ("run_cmd", "test_and_debug"):
            cmd = str(a.get("cmd") or "")
            return {**screen_shell_command(cmd), "detail": cmd[:500]}
        if act in ("read_file", "edit_file", "write_file"):
            mode = "read" if act == "read_file" else "write"
            path_val = str(a.get("path") or "")
            pv = screen_path(path_val, mode=mode)
            if not pv["ok"]:
                return {"level": "never", "reason": pv["reason"], "detail": path_val[:300]}
            return {"level": "auto", "reason": "", "detail": path_val[:300]}
        if act == "launch_software" and not is_confirmed(a.get("confirmed")):
            return {"level": "ask", "reason": "launches software via code_pilot", "detail": str(a.get("app_path") or "")[:300]}

    if name == "inbox_guard":
        act = str(a.get("action") or "").strip().lower()
        if act == "send" and not is_confirmed(a.get("confirmed")):
            return {"level": "ask", "reason": "sends an email via inbox_guard",
                    "detail": str(a)[:500]}

    if name in ("fs_read", "fs_write", "fs_edit", "read_file", "write_file",
                "fs_list", "fs_search", "fs_mkdir"):
        mode = "read" if name in ("fs_read", "read_file", "fs_list", "fs_search") else "write"
        path_val = str(a.get("path") or a.get("file_path") or a.get("root_dir") or "")
        pv = screen_path(path_val, mode=mode)
        if not pv["ok"]:
            return {"level": "never", "reason": pv["reason"], "detail": path_val[:300]}
        if name in ("fs_edit",) or (name == "write_file" and a.get("mode") == "replace"):
            return {"level": "auto", "reason": "", "detail": path_val[:300]}
        return {"level": "auto", "reason": "", "detail": path_val[:300]}

    if name in _ASK_ACTIONS or name in ("process_terminator", "pc_power"):
        return {"level": "ask", "reason": f"runs '{name}' on this PC", "detail": str(a)[:400]}

    if name == "desktop_action":
        # desktop_action is a multiplexed tool: its dangerous sub-actions
        # (external sends, force-close, nested pc_process, power) must be
        # screened individually — previously only pc_power was, so e.g.
        # desktop_action{action: whatsapp_send} ran with level "auto".
        sub = str(a.get("action") or "").strip().lower()
        confirmed = is_confirmed(a.get("confirmed")) or is_confirmed(a.get("auto_send"))
        if sub == "pc_power" and str(a.get("power_action") or a.get("target") or "").lower() in ("sleep", "restart", "shutdown") and not confirmed:
            return {"level": "ask", "reason": f"runs PC power '{a.get('power_action') or a.get('target')}'", "detail": str(a)[:400]}
        if sub in ("gmail_send", "gmail_compose", "whatsapp_send", "whatsapp_call") and not confirmed:
            return {"level": "ask", "reason": f"performs external action 'desktop_action.{sub}'",
                    "detail": str(a)[:500]}
        if sub in ("close_app", "close", "quit", "exit", "kill", "terminate", "close_window") and not confirmed:
            return {"level": "ask", "reason": f"closes an app/window via desktop_action.{sub} (unsaved work may be lost)",
                    "detail": str(a.get("app") or a.get("target") or "")[:300]}
        if sub == "pc_process":
            return screen_action("pc_process", a)

    if name in ("send_email", "create_calendar_event") and not is_confirmed(a.get("confirmed")):
        return {
            "level": "ask",
            "reason": f"performs external action '{name}'",
            "detail": str(a)[:500],
        }

    if name == "app_skill" and not is_confirmed(a.get("confirmed")):
        from core.connected_apps import is_write_or_delete_skill
        toolkit = str(a.get("toolkit") or "")
        skill = str(a.get("skill") or "")
        kind = is_write_or_delete_skill(toolkit, skill)
        if kind in ("write", "irreversible"):
            return {
                "level": "ask",
                "reason": f"runs {kind} app skill '{toolkit}.{skill}'",
                "detail": str(a.get("arguments") or "")[:400],
            }

    return {"level": "auto", "reason": "", "detail": ""}


@dataclass
class PendingApproval:
    id: str
    task_id: str
    tool: str
    reason: str
    detail: str
    requested_at: float
    expires_at: float
    event: threading.Event = field(default_factory=threading.Event, repr=False)
    approved: bool | None = None

    def to_public(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "taskId": self.task_id,
            "tool": self.tool,
            "reason": self.reason[:200],
            "detail": self.detail[:500],
            "requestedAt": self.requested_at,
            "expiresAt": self.expires_at,
        }


@dataclass
class TaskState:
    id: str
    objective: str
    status: str = "running"  # running | completed | failed | cancelled
    activity: str = "Planning"
    model: str = ""
    mode: str = "background"  # dry_run | background | drive
    target_app: str = ""
    escalated: bool = False
    verified: bool = False
    steps: list[dict[str, Any]] = field(default_factory=list)
    clocks: dict[str, Any] = field(default_factory=dict)
    report: str = ""
    started_at: float = field(default_factory=time.time)
    ended_at: float | None = None
    abort_event: threading.Event = field(default_factory=threading.Event, repr=False)
    pending_approval: PendingApproval | None = None

    def to_public(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "objective": self.objective,
            "status": self.status,
            "activity": self.activity,
            "model": self.model,
            "mode": self.mode,
            "targetApp": self.target_app,
            "escalated": self.escalated,
            "verified": self.verified,
            "stepsCount": len(self.steps),
            "steps": self.steps[-25:],
            "clocks": dict(self.clocks) if self.clocks else {},
            "report": self.report,
            "startedAt": self.started_at,
            "endedAt": self.ended_at,
            "approval": self.pending_approval.to_public() if self.pending_approval else None,
        }


class PilotTaskManager:
    """Thread-safe tracker for concurrent autonomous tasks + HUD approvals.

    Persistence (opt-in): pass ``persist_path`` (or set env
    ``MBA_JINN_TASK_REGISTRY`` for the global manager) and task records are
    written atomically to that JSON file on every state change. On load,
    tasks that were ``running`` when the previous process died come back as
    ``interrupted`` — visible and re-queueable via :meth:`requeue_task`,
    never silently lost and never fake-resumed. ``queued`` tasks wait for a
    worker to pick them up via :meth:`claim_next_queued`.
    """

    def __init__(self, persist_path: str | None = None) -> None:
        self._lock = threading.RLock()
        self._tasks: dict[str, TaskState] = {}
        self._last_hud_poll: float = 0.0
        self._pilot_mode: str = "background"  # dry_run | background | drive
        self._target_app: str = ""
        self._persist_path = os.path.expanduser(persist_path) if persist_path else ""
        if self._persist_path:
            self._load_persisted()

    # -- persistence ------------------------------------------------------
    def _load_persisted(self) -> None:
        try:
            with open(self._persist_path, encoding="utf-8") as fh:
                rows = json.load(fh)
        except Exception:
            return
        if not isinstance(rows, list):
            return
        for row in rows:
            if not isinstance(row, dict) or not row.get("id"):
                continue
            status = str(row.get("status") or "failed")
            if status == "running":
                status = "interrupted"  # previous process died mid-task
            st = TaskState(
                id=str(row["id"]),
                objective=str(row.get("objective") or "")[:1200],
                status=status,
                activity=str(row.get("activity") or status.title())[:160],
                model=str(row.get("model") or ""),
                mode=str(row.get("mode") or "background"),
                target_app=str(row.get("target_app") or ""),
                verified=bool(row.get("verified")),
                steps=list(row.get("steps") or [])[-25:],
                report=str(row.get("report") or ""),
                started_at=float(row.get("started_at") or time.time()),
                ended_at=row.get("ended_at"),
            )
            if status == "interrupted" and not st.report:
                st.report = "Interrupted by process restart; re-queue to resume."
                st.ended_at = st.ended_at or time.time()
            self._tasks[st.id] = st

    def _persist_unlocked(self) -> None:
        if not self._persist_path:
            return
        rows = [{
            "id": t.id, "objective": t.objective, "status": t.status,
            "activity": t.activity, "model": t.model, "mode": t.mode,
            "target_app": t.target_app, "verified": t.verified,
            "steps": t.steps[-25:], "report": t.report,
            "started_at": t.started_at, "ended_at": t.ended_at,
        } for t in sorted(self._tasks.values(), key=lambda x: x.started_at)[-100:]]
        try:
            parent = os.path.dirname(self._persist_path)
            if parent:
                os.makedirs(parent, exist_ok=True)
            tmp = f"{self._persist_path}.tmp{os.getpid()}"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(rows, fh, ensure_ascii=False)
            os.replace(tmp, self._persist_path)
        except Exception:
            pass  # persistence must never crash the task path

    def set_pilot_mode(self, mode: str | None = None, target_app: str | None = None) -> dict[str, str]:
        with self._lock:
            if mode is not None:
                m = str(mode).strip().lower().replace("-", "_")
                if m in ("dry_run", "background", "drive"):
                    self._pilot_mode = m
            if target_app is not None:
                self._target_app = str(target_app).strip()[:120]
            out = {"mode": self._pilot_mode, "targetApp": self._target_app}
        from core.event_bus import publish
        publish("pilot_mode", **out)
        return out

    def get_pilot_mode(self) -> dict[str, str]:
        with self._lock:
            return {"mode": self._pilot_mode, "targetApp": self._target_app}

    def _publish(self, task):
        from core.event_bus import publish
        publish("task_progress", task=task.to_public())

    def note_hud_poll(self) -> None:
        with self._lock:
            self._last_hud_poll = time.monotonic()

    def hud_active(self) -> bool:
        with self._lock:
            return bool(self._last_hud_poll and (time.monotonic() - self._last_hud_poll) < HUD_POLL_TTL_SECS)

    def _prune_unlocked(self) -> None:
        cutoff = time.time() - 3600.0
        dead = [
            tid for tid, t in self._tasks.items()
            if t.status in ("completed", "failed", "cancelled")
            and (t.ended_at or t.started_at) < cutoff
        ]
        for tid in dead:
            self._tasks.pop(tid, None)

    def create_task(self, objective: str, *, model: str = "", mode: str = "",
                    target_app: str = "", queue_if_full: bool = False) -> TaskState:
        """Create a running task; with ``queue_if_full`` a full house yields a
        ``queued`` record (pick it up later with :meth:`claim_next_queued`)
        instead of raising."""
        with self._lock:
            self._prune_unlocked()
            running = [t for t in self._tasks.values() if t.status == "running"]
            full = len(running) >= MAX_CONCURRENT_TASKS
            if full and not queue_if_full:
                raise RuntimeError(
                    f"Maximum {MAX_CONCURRENT_TASKS} concurrent tasks are already running; wait or stop one first."
                )
            tid = f"task_{secrets.token_hex(5)}"
            st = TaskState(
                id=tid,
                objective=str(objective or "")[:1200],
                status="queued" if full else "running",
                activity="Queued" if full else "Planning",
                model=model,
                mode=(mode or self._pilot_mode),
                target_app=(target_app if target_app else self._target_app),
            )
            self._tasks[tid] = st
            self._persist_unlocked()
            self._publish(st)
            return st

    def claim_next_queued(self) -> TaskState | None:
        """Promote the oldest queued task to running (worker pickup)."""
        with self._lock:
            running = [t for t in self._tasks.values() if t.status == "running"]
            if len(running) >= MAX_CONCURRENT_TASKS:
                return None
            queued = sorted((t for t in self._tasks.values() if t.status == "queued"),
                            key=lambda t: t.started_at)
            if not queued:
                return None
            st = queued[0]
            st.status = "running"
            st.activity = "Planning"
            st.abort_event.clear()
            self._persist_unlocked()
            self._publish(st)
            return st

    def requeue_task(self, task_id: str) -> TaskState | None:
        """Re-queue an interrupted/failed/cancelled task for resume."""
        with self._lock:
            t = self._tasks.get(task_id)
            if not t or t.status not in ("interrupted", "failed", "cancelled"):
                return None
            t.status = "queued"
            t.activity = "Queued (resume)"
            t.report = ""
            t.ended_at = None
            t.abort_event.clear()
            self._persist_unlocked()
            self._publish(t)
            return t

    def get_task(self, task_id: str) -> TaskState | None:
        with self._lock:
            return self._tasks.get(task_id)

    def list_public(self) -> list[dict[str, Any]]:
        with self._lock:
            self._prune_unlocked()
            rows = sorted(self._tasks.values(), key=lambda t: t.started_at, reverse=True)
            return [t.to_public() for t in rows[:20]]

    def update_activity(
        self,
        task_id: str,
        activity: str,
        *,
        step: dict[str, Any] | None = None,
        clocks: dict[str, Any] | None = None,
    ) -> None:
        with self._lock:
            t = self._tasks.get(task_id)
            if not t:
                return
            t.activity = activity[:160]
            if step is not None:
                item = dict(step)
                item.setdefault("ts", time.time())
                t.steps.append(item)
            if clocks is not None:
                t.clocks = dict(clocks)
            self._persist_unlocked()
            self._publish(t)

    def upsert_step(self, task_id: str, step_id: str, step: dict[str, Any], *, activity: str | None = None, clocks: dict[str, Any] | None = None) -> None:
        with self._lock:
            t = self._tasks.get(task_id)
            if not t:
                return
            if activity is not None:
                t.activity = activity[:160]
            if clocks is not None:
                t.clocks = dict(clocks)
            item = {"id": step_id, "ts": time.time(), **dict(step)}
            replaced = False
            for idx in range(len(t.steps) - 1, -1, -1):
                if t.steps[idx].get("id") == step_id:
                    t.steps[idx] = item
                    replaced = True
                    break
            if not replaced:
                t.steps.append(item)
            self._persist_unlocked()
            self._publish(t)

    def finish_task(self, task_id: str, *, status: str, report: str, verified: bool, escalated: bool = False, model: str = "") -> None:
        with self._lock:
            t = self._tasks.get(task_id)
            if not t:
                return
            if t.status == "cancelled":
                # User cancelled while the worker was finishing: the cancel
                # wins, a late "completed" must not resurrect the task.
                return
            if t.pending_approval and not t.pending_approval.event.is_set():
                t.pending_approval.approved = False
                t.pending_approval.event.set()
            t.pending_approval = None
            t.status = status
            t.report = report
            t.verified = verified
            t.escalated = escalated
            if model:
                t.model = model
            t.activity = "Done" if status == "completed" else status.title()
            t.ended_at = time.time()
            self._persist_unlocked()
            self._publish(t)

    def stop_task(self, task_id: str | None = None) -> list[str]:
        stopped: list[str] = []
        with self._lock:
            if task_id:
                # An unknown id must stop NOTHING (previously it fell through
                # to "stop all running tasks").
                targets = [self._tasks[task_id]] if task_id in self._tasks else []
            else:
                targets = [t for t in self._tasks.values()
                           if t.status in ("running", "queued")]
            for t in targets:
                if t.status not in ("running", "queued"):
                    continue
                t.abort_event.set()
                if t.pending_approval and not t.pending_approval.event.is_set():
                    t.pending_approval.approved = False
                    t.pending_approval.event.set()
                t.status = "cancelled"
                t.activity = "Cancelled"
                t.report = t.report or "Cancelled by user."
                t.ended_at = time.time()
                stopped.append(t.id)
                self._publish(t)
            if stopped:
                self._persist_unlocked()
        return stopped

    def request_approval(self, task_id: str, tool: str, reason: str, detail: str, timeout_s: float = APPROVAL_WAIT_SECS) -> tuple[bool, str]:
        try:
            timeout_s = max(0.05, min(float(timeout_s), 3600.0))
        except (TypeError, ValueError):
            timeout_s = APPROVAL_WAIT_SECS
        with self._lock:
            t = self._tasks.get(task_id)
            if not t or t.abort_event.is_set() or t.status != "running":
                return False, "CANCELLED"
            if not self.hud_active():
                return False, "APPROVAL_REQUIRED_NO_HUD"
            now = time.time()
            ap = PendingApproval(
                id=f"ap_{secrets.token_hex(4)}",
                task_id=task_id,
                tool=tool,
                reason=reason,
                detail=detail,
                requested_at=now,
                expires_at=now + timeout_s,
            )
            prev_act = t.activity
            t.pending_approval = ap
            t.activity = "Waiting for user approval"
            self._publish(t)

        # Wait outside lock until user clicks Authorize/Deny or task aborts/expires.
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            if ap.event.wait(timeout=0.5):
                break
            if t.abort_event.is_set():
                break

        with self._lock:
            if t.pending_approval and t.pending_approval.id == ap.id:
                t.pending_approval = None
            if t.status == "running":
                t.activity = prev_act
            self._publish(t)

        if t.abort_event.is_set():
            return False, "CANCELLED"
        if ap.approved is True:
            return True, "APPROVED"
        if ap.approved is False:
            return False, "APPROVAL_DENIED"
        return False, "APPROVAL_TIMEOUT"

    def answer_approval(self, task_id: str, approval_id: str, approved: bool) -> bool:
        with self._lock:
            t = self._tasks.get(task_id)
            if not t or not t.pending_approval or t.pending_approval.id != approval_id:
                return False
            t.pending_approval.approved = bool(approved)
            t.pending_approval.event.set()
            return True


_PILOT_MANAGER = PilotTaskManager(
    persist_path=os.environ.get("MBA_JINN_TASK_REGISTRY") or None)


def get_pilot_manager() -> PilotTaskManager:
    return _PILOT_MANAGER
