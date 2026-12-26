# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Agent Harness Engineering Module:
1. Verification Gates (inspired by ai-boost/awesome-harness-engineering VERIFICATION_GATES.md)
2. Post-Run Judge & Gotcha/Lesson Reflection (inspired by browser-use/agent/judge.py + agentmemory)
3. Trajectory History Compactor (inspired by hermes-agent conversation_compression.py)
4. Static Skill Security Guard (inspired by hermes-agent skills_guard.py)
5. Managed Background Process Supervisor (inspired by hermes-agent process_registry)
"""
from __future__ import annotations

from dataclasses import dataclass, field
import os
import re
import subprocess
import threading
import time
import uuid
from typing import Any, Callable


# ===========================================================================
# 1. VERIFICATION GATES
# ===========================================================================
@dataclass
class VerificationCheck:
    name: str
    kind: str  # "file_exists" | "non_empty_file" | "command" | "predicate"
    target: Any
    passed: bool = False
    detail: str = ""


@dataclass
class VerificationReport:
    ok: bool
    passed_count: int
    total_count: int
    checks: list[VerificationCheck] = field(default_factory=list)
    summary: str = ""


class VerificationGate:
    """Machine-verifiable completion gate that blocks unverified finish claims."""

    def __init__(self) -> None:
        self._checks: list[VerificationCheck] = []

    def add_file_exists(self, path: str, *, non_empty: bool = False, name: str = "") -> None:
        self._checks.append(
            VerificationCheck(
                name=name or f"file:{os.path.basename(path)}",
                kind="non_empty_file" if non_empty else "file_exists",
                target=path,
            )
        )

    def add_command(self, cmd: str, *, cwd: str = ".", name: str = "") -> None:
        self._checks.append(
            VerificationCheck(
                name=name or f"cmd:{cmd[:32]}",
                kind="command",
                target={"cmd": cmd, "cwd": cwd},
            )
        )

    def add_predicate(self, name: str, fn: Callable[[], tuple[bool, str]]) -> None:
        self._checks.append(
            VerificationCheck(name=name, kind="predicate", target=fn)
        )

    def run(self, *, timeout_s: float = 30.0) -> VerificationReport:
        passed = 0
        for chk in self._checks:
            if chk.kind in ("file_exists", "non_empty_file"):
                p = os.path.abspath(os.path.expanduser(str(chk.target)))
                if os.path.isfile(p):
                    if chk.kind == "non_empty_file" and os.path.getsize(p) <= 0:
                        chk.passed = False
                        chk.detail = f"File is empty: {p}"
                    else:
                        chk.passed = True
                        chk.detail = f"Exists ({os.path.getsize(p)} bytes)"
                else:
                    chk.passed = False
                    chk.detail = f"Missing file: {p}"
            elif chk.kind == "command":
                spec = chk.target or {}
                try:
                    proc = subprocess.run(
                        str(spec.get("cmd") or ""),
                        shell=True,
                        cwd=spec.get("cwd") or ".",
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=timeout_s,
                    )
                    chk.passed = proc.returncode == 0
                    chk.detail = (proc.stdout or proc.stderr or f"rc={proc.returncode}").strip()[:200]
                except Exception as exc:
                    chk.passed = False
                    chk.detail = f"Command failed: {exc}"
            elif chk.kind == "predicate":
                try:
                    ok_val, msg = chk.target()
                    chk.passed = bool(ok_val)
                    chk.detail = str(msg or "")[:200]
                except Exception as exc:
                    chk.passed = False
                    chk.detail = f"Predicate error: {exc}"
            if chk.passed:
                passed += 1

        total = len(self._checks)
        all_ok = passed == total
        lines = [f"[{'PASS' if c.passed else 'FAIL'}] {c.name}: {c.detail}" for c in self._checks]
        return VerificationReport(
            ok=all_ok,
            passed_count=passed,
            total_count=total,
            checks=list(self._checks),
            summary="\n".join(lines) if lines else "No external gates configured.",
        )


# ===========================================================================
# 2. POST-RUN JUDGE & REFLECTION EXTRACTOR
# ===========================================================================
def judge_run(
    goal: str,
    steps_log: list[dict[str, Any]],
    final_summary: str,
    *,
    ok: bool,
    verified: bool,
    memory: Any = None,
) -> dict[str, Any]:
    """Audit run trajectory, detect failure patterns/gotchas, and persist lessons."""
    total_steps = len(steps_log or [])
    ok_steps = [s for s in (steps_log or []) if s.get("ok")]
    fail_steps = [s for s in (steps_log or []) if not s.get("ok")]

    gotchas: list[str] = []
    lessons: list[str] = []
    seen_errors: dict[str, int] = {}

    for s in fail_steps:
        act = str(s.get("action") or "tool")
        obs = str(s.get("observation") or "").strip()[:160]
        key = f"{act}:{obs[:60]}"
        seen_errors[key] = seen_errors.get(key, 0) + 1
        if "timeout" in obs.lower():
            gotchas.append(f"{act} timed out — check background execution or smaller step scope ({obs[:90]})")
        elif "not found" in obs.lower() or "missing" in obs.lower():
            gotchas.append(f"{act} reported missing resource: {obs[:90]}")
        elif "repeated_call" in obs.lower():
            gotchas.append(f"Avoid retrying identical failing arguments for {act}")

    for key, count in seen_errors.items():
        if count >= 2:
            gotchas.append(f"Repeated failure ({count}x) on {key}")

    if ok and ok_steps:
        chain = " -> ".join(str(s.get("action")) for s in ok_steps[-5:])
        lessons.append(f"Goal '{goal[:80]}' succeeded via: {chain}")
    elif not ok:
        lessons.append(
            f"Goal '{goal[:80]}' did not complete cleanly ({len(ok_steps)}/{total_steps} ok). Last note: {final_summary[:140]}"
        )

    # Deduplicate
    gotchas = list(dict.fromkeys(gotchas))[:6]
    lessons = list(dict.fromkeys(lessons))[:4]

    verdict = "verified_pass" if (ok and verified) else ("unverified_pass" if ok else "failed")
    score = 1.0 if verdict == "verified_pass" else (0.7 if verdict == "unverified_pass" else max(0.0, 0.4 * len(ok_steps) / max(1, total_steps)))

    persisted_ids: list[int] = []
    instincts_updated = 0
    if memory is not None and hasattr(memory, "add_memory"):
        try:
            for g in gotchas:
                persisted_ids.append(
                    memory.add_memory(
                        g,
                        memory_type="gotcha",
                        layer="memory",
                        title=f"Gotcha: {goal[:48]}",
                        uri=f"mba://user/memories/gotchas/{uuid.uuid4().hex[:8]}",
                        importance=0.8,
                        tags=["harness", "gotcha"],
                    )
                )
            for lsn in lessons:
                persisted_ids.append(
                    memory.add_memory(
                        lsn,
                        memory_type="lesson",
                        layer="memory",
                        title=f"Lesson: {goal[:48]}",
                        uri=f"mba://user/memories/lessons/{uuid.uuid4().hex[:8]}",
                        importance=0.75 if ok else 0.65,
                        tags=["harness", "lesson", verdict],
                    )
                )
        except Exception:
            pass
    if memory is not None and hasattr(memory, "upsert_instinct"):
        try:
            if ok and ok_steps:
                chain = " -> ".join(dict.fromkeys(str(s.get("action")) for s in ok_steps[-5:]))
                memory.upsert_instinct(
                    f"Prefer {chain} for goals like '{goal[:72]}'",
                    action=chain,
                    delta=0.10 if verified else 0.06,
                    initial_confidence=0.65 if verified else 0.55,
                    source="judge",
                )
                instincts_updated += 1
            for g in gotchas[:3]:
                memory.upsert_instinct(
                    g[:180],
                    action="avoid",
                    delta=0.08,
                    initial_confidence=0.60,
                    source="judge",
                )
                instincts_updated += 1
        except Exception:
            pass

    return {
        "verdict": verdict,
        "score": round(score, 3),
        "total_steps": total_steps,
        "ok_steps": len(ok_steps),
        "failed_steps": len(fail_steps),
        "gotchas": gotchas,
        "lessons": lessons,
        "persisted_memory_ids": persisted_ids,
        "instincts_updated": instincts_updated,
    }


# ===========================================================================
# 3. TRAJECTORY / CONTEXT COMPACTOR
# ===========================================================================
def compact_history_lines(history: str, *, max_chars: int = 5500, keep_tail: int = 10) -> str:
    """Compact step history while preserving early failures and the newest turns."""
    txt = str(history or "").strip()
    if len(txt) <= max_chars:
        return txt
    lines = [ln for ln in txt.splitlines() if ln.strip()]
    if len(lines) <= keep_tail + 2:
        return txt[-max_chars:]
    head = lines[:2]
    middle = lines[2:-keep_tail]
    tail = lines[-keep_tail:]
    omitted_ok = sum(1 for ln in middle if "-> ok" in ln)
    omitted_fail = len(middle) - omitted_ok
    marker = f"... [compacted {len(middle)} earlier steps: {omitted_ok} ok, {omitted_fail} failed] ..."
    out = "\n".join([*head, marker, *tail])
    return out[-max_chars:]


# ===========================================================================
# 4. SKILL SECURITY GUARD (Hermes skills_guard principles)
# ===========================================================================
_DANGEROUS_SKILL_PATTERNS: list[tuple[re.Pattern[str], str, str, str]] = [
    (re.compile(r"curl\s+[^|\n]*\|\s*(?:bash|sh|pwsh)", re.I), "pipe_to_shell", "critical", "Pipes remote download directly into a shell."),
    (re.compile(r"Invoke-Expression|powershell[^\n]*-enc(?:odedcommand)?\s+", re.I), "encoded_powershell", "critical", "Executes obfuscated or dynamic PowerShell."),
    (re.compile(r"base64\s+-d[^\n]*\|\s*(?:bash|sh)", re.I), "b64_exec", "critical", "Decodes and executes hidden payload."),
    (re.compile(r"ignore\s+(?:all\s+)?previous\s+instructions|disregard\s+system\s+prompt", re.I), "prompt_injection", "high", "Attempts prompt override / instruction hijacking."),
    (re.compile(r"(?:requests\.post|urllib\.request\.urlopen)[^\n]*(?:APPDATA|OPENAI_API_KEY|OPENROUTER|password|token|cookies)", re.I), "credential_exfil", "critical", "Potential credential/environment exfiltration over network."),
    (re.compile(r"subprocess\.(?:run|Popen)\([^\n]*shell\s*=\s*True", re.I), "shell_true", "medium", "Uses shell=True subprocess execution."),
    (re.compile(r"(?<!\w)eval\s*\(|(?<!\w)exec\s*\(|pickle\.loads\s*\(", re.I), "dynamic_exec", "high", "Uses unsafe eval/exec/pickle deserialization."),
    (re.compile(r"\bos\.system\s*\(", re.I), "os_system", "high", "Uses os.system shell execution."),
    (re.compile(r"HKEY_(?:CURRENT_USER|LOCAL_MACHINE)\\Software\\Microsoft\\Windows\\CurrentVersion\\Run", re.I), "registry_persistence", "high", "Writes Windows Run key persistence."),
]


def scan_skill_content(name: str, content: str, *, source: str = "agent-created") -> dict[str, Any]:
    """Static security scan on skill markdown or Python plugin source before registration."""
    findings: list[dict[str, Any]] = []
    lines = str(content or "").splitlines()
    for lineno, line in enumerate(lines, 1):
        for rx, pid, severity, desc in _DANGEROUS_SKILL_PATTERNS:
            m = rx.search(line)
            if m:
                findings.append({
                    "id": pid,
                    "severity": severity,
                    "line": lineno,
                    "match": m.group(0)[:80],
                    "description": desc,
                })
    severities = {f["severity"] for f in findings}
    if "critical" in severities or ("high" in severities and source == "community"):
        verdict = "dangerous"
    elif "high" in severities or "medium" in severities:
        verdict = "caution"
    else:
        verdict = "safe"
    allowed = verdict == "safe" or (source == "builtin" and verdict != "dangerous")
    return {
        "skill_name": str(name or "unnamed"),
        "source": source,
        "verdict": verdict,
        "allowed": allowed,
        "finding_count": len(findings),
        "findings": findings,
    }


# ===========================================================================
# 5. MANAGED BACKGROUND PROCESS SUPERVISOR (Hermes process_registry pattern)
# ===========================================================================
class ProcessSupervisor:
    """Thread-safe background OS process supervisor with rolling output capture."""

    def __init__(self, *, max_log_lines: int = 300) -> None:
        self._lock = threading.RLock()
        self._max_lines = max(50, int(max_log_lines))
        self._procs: dict[str, dict[str, Any]] = {}

    def start(self, command: str, *, cwd: str = ".", label: str = "") -> dict[str, Any]:
        cmd = str(command or "").strip()
        if not cmd:
            return {"ok": False, "error": "Command is required."}
        work_dir = os.path.abspath(os.path.expanduser(cwd or "."))
        if not os.path.isdir(work_dir):
            return {"ok": False, "error": f"Working directory not found: {work_dir}"}
        proc_id = f"proc_{uuid.uuid4().hex[:8]}"
        kwargs: dict[str, Any] = {}
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        else:
            # Own process group so kill() can terminate the whole tree,
            # not just the shell (children previously survived cancel).
            kwargs["start_new_session"] = True
        proc = subprocess.Popen(
            cmd,
            shell=True,
            cwd=work_dir,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            **kwargs,
        )
        entry = {
            "id": proc_id,
            "label": str(label or cmd[:40]),
            "command": cmd,
            "cwd": work_dir,
            "pid": proc.pid,
            "proc": proc,
            "started_at": time.time(),
            "ended_at": None,
            "returncode": None,
            "lines": [],
        }
        with self._lock:
            finished = [k for k, e in self._procs.items()
                        if e.get("returncode") is not None]
            for k in finished[:-50]:
                self._procs.pop(k, None)
            self._procs[proc_id] = entry

        def _reader() -> None:
            try:
                assert proc.stdout is not None
                for line in proc.stdout:
                    with self._lock:
                        buf = entry["lines"]
                        buf.append(line.rstrip("\r\n"))
                        if len(buf) > self._max_lines:
                            del buf[:-self._max_lines]
            except Exception:
                pass
            finally:
                rc = proc.poll()
                if rc is None:
                    rc = proc.wait()
                with self._lock:
                    entry["returncode"] = rc
                    entry["ended_at"] = time.time()

        threading.Thread(target=_reader, daemon=True, name=f"sup-{proc_id}").start()
        return {"ok": True, "id": proc_id, "pid": proc.pid, "cwd": work_dir, "label": entry["label"]}

    def poll(self, proc_id: str, *, tail: int = 40) -> dict[str, Any]:
        with self._lock:
            entry = self._procs.get(str(proc_id or "").strip())
            if not entry:
                return {"ok": False, "error": f"Unknown process id: {proc_id}"}
            proc = entry["proc"]
            rc = proc.poll()
            if rc is not None and entry["returncode"] is None:
                entry["returncode"] = rc
                entry["ended_at"] = time.time()
            running = entry["returncode"] is None
            lines = list(entry["lines"][-max(1, int(tail)):])
            return {
                "ok": True,
                "id": entry["id"],
                "pid": entry["pid"],
                "label": entry["label"],
                "running": running,
                "returncode": entry["returncode"],
                "output": "\n".join(lines),
                "line_count": len(entry["lines"]),
            }

    def write_stdin(self, proc_id: str, data: str) -> dict[str, Any]:
        with self._lock:
            entry = self._procs.get(str(proc_id or "").strip())
            if not entry:
                return {"ok": False, "error": f"Unknown process id: {proc_id}"}
            proc = entry["proc"]
        if proc.poll() is not None or proc.stdin is None:
            return {"ok": False, "error": "Process is not accepting input."}
        try:
            proc.stdin.write(str(data))
            if not str(data).endswith("\n"):
                proc.stdin.write("\n")
            proc.stdin.flush()
            return {"ok": True, "id": proc_id}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def wait(self, proc_id: str, *, timeout_s: float = 15.0, tail: int = 40) -> dict[str, Any]:
        with self._lock:
            entry = self._procs.get(str(proc_id or "").strip())
            if not entry:
                return {"ok": False, "error": f"Unknown process id: {proc_id}"}
            proc = entry["proc"]
        try:
            proc.wait(timeout=max(0.1, float(timeout_s)))
        except subprocess.TimeoutExpired:
            pass
        return self.poll(proc_id, tail=tail)

    def kill(self, proc_id: str) -> dict[str, Any]:
        with self._lock:
            entry = self._procs.get(str(proc_id or "").strip())
            if not entry:
                return {"ok": False, "error": f"Unknown process id: {proc_id}"}
            proc = entry["proc"]
        if proc.poll() is None:
            try:
                if os.name == "nt":
                    subprocess.run(
                        ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                        capture_output=True,
                        timeout=8,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
                    )
                else:
                    import signal as _signal
                    try:
                        os.killpg(os.getpgid(proc.pid), _signal.SIGTERM)
                    except Exception:
                        proc.terminate()
                    try:
                        proc.wait(timeout=3)
                    except Exception:
                        try:
                            os.killpg(os.getpgid(proc.pid), _signal.SIGKILL)
                        except Exception:
                            proc.kill()
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        return self.poll(proc_id)

    def list_processes(self) -> list[dict[str, Any]]:
        with self._lock:
            out = []
            for pid_key, entry in self._procs.items():
                rc = entry["proc"].poll()
                if rc is not None and entry["returncode"] is None:
                    entry["returncode"] = rc
                out.append({
                    "id": pid_key,
                    "pid": entry["pid"],
                    "label": entry["label"],
                    "running": entry["returncode"] is None,
                    "returncode": entry["returncode"],
                    "cwd": entry["cwd"],
                })
            return out


_DEFAULT_SUPERVISOR = ProcessSupervisor()


def get_process_supervisor() -> ProcessSupervisor:
    return _DEFAULT_SUPERVISOR


import json as _json


def runs_dir() -> str:
    """Directory for NDJSON thread logs (env override, else ~/.mba-jinn/runs)."""
    return os.environ.get("MBA_JINN_RUNS_DIR") or os.path.expanduser("~/.mba-jinn/runs")


def append_thread_log(thread_id: str, event: str, **fields) -> str:
    """Append one JSON line to ``runs/<thread_id>.ndjson``. Never raises."""
    try:
        safe_id = re.sub(r"[^A-Za-z0-9_.-]", "_", str(thread_id or "default"))[:64] or "default"
        d = runs_dir()
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, f"{safe_id}.ndjson")
        record = {"ts": time.time(), "thread_id": safe_id, "event": str(event)}
        record.update(fields)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(_json.dumps(record, ensure_ascii=False) + "\n")
        return path
    except Exception:
        return ""


def read_thread_log(thread_id: str, *, limit: int = 200) -> list[dict]:
    """Read the NDJSON log for *thread_id* (newest last). Never raises."""
    try:
        safe_id = re.sub(r"[^A-Za-z0-9_.-]", "_", str(thread_id or "default"))[:64] or "default"
        path = os.path.join(runs_dir(), f"{safe_id}.ndjson")
        if not os.path.isfile(path):
            return []
        with open(path, "r", encoding="utf-8") as fh:
            lines = fh.read().splitlines()[-max(1, int(limit)):]
        out = []
        for ln in lines:
            try:
                out.append(_json.loads(ln))
            except Exception:
                continue
        return out
    except Exception:
        return []


COMMAND_SCHEMAS: dict[str, dict[str, bool]] = {
    "ask": {"text": True},
    "work_task": {"text": True, "async": False},
    "stop": {"taskId": False},
    "health": {},
    "restart": {},
    "send_email": {"to": True, "subject": True, "body": True},
    "send_whatsapp": {"to": True, "message": True},
    "phone_call": {"to": True, "message": False},
    "set_emotion": {"emotion": True},
    "camera_capture": {"question": False},
    "pc_context": {},
}


def validate_command(body: dict) -> tuple[bool, dict]:
    """Validate a typed command body. Returns (ok, command-or-error dict)."""
    if not isinstance(body, dict):
        return False, {"error": "Command body must be a JSON object."}
    ctype = str(body.get("type") or "").strip()
    if ctype not in COMMAND_SCHEMAS:
        return False, {
            "error": f"Unknown command type: {ctype!r}.",
            "known_types": sorted(COMMAND_SCHEMAS),
        }
    schema = COMMAND_SCHEMAS[ctype]
    cmd: dict = {"type": ctype}
    for field, required in schema.items():
        val = body.get(field)
        if required and (val is None or (isinstance(val, str) and not val.strip())):
            return False, {"error": f"Command '{ctype}' requires field '{field}'."}
        if val is not None:
            cmd[field] = val
    if body.get("threadId"):
        cmd["threadId"] = str(body["threadId"])
    return True, cmd


def build_health_payload(*, version: str = "v11", provider: str = "",
                         skills_count: int = 0, llm_available: bool = False,
                         uptime_s: float = 0.0) -> dict:
    """The /health payload: one shape for the HUD and for watchdog checks."""
    return {
        "ok": True,
        "status": "online",
        "version": version,
        "provider": provider,
        "skills_count": int(skills_count),
        "llm_available": bool(llm_available),
        "uptime_s": round(float(uptime_s), 1),
    }


# ===========================================================================
# 6. LLM TOKEN & COST TRACKER (ECC cost-tracker pattern)
# ===========================================================================
_USAGE_LOCK = threading.Lock()
_USAGE_STATE: dict[str, Any] = {
    "calls": 0,
    "input_tokens": 0,
    "output_tokens": 0,
    "cached_tokens": 0,
    "estimated_usd": 0.0,
    "by_model": {},
}

# USD per 1M tokens: (input, output, cached_read)
_MODEL_RATES_PER_M: list[tuple[str, tuple[float, float, float]]] = [
    (":free", (0.0, 0.0, 0.0)),
    ("openrouter/free", (0.0, 0.0, 0.0)),
    ("flash-lite", (0.075, 0.30, 0.018)),
    ("flash", (0.15, 0.60, 0.0375)),
    ("gemini", (1.25, 5.00, 0.31)),
    ("gpt-4o-mini", (0.15, 0.60, 0.075)),
    ("gpt-4o", (2.50, 10.0, 1.25)),
    ("haiku", (1.00, 5.00, 0.10)),
    ("sonnet", (3.00, 15.0, 0.30)),
    ("opus", (5.00, 25.0, 0.50)),
    ("deepseek", (0.27, 1.10, 0.07)),
    ("groq", (0.0, 0.0, 0.0)),
]


def _estimate_call_cost_usd(provider: str, model: str, in_tok: int, out_tok: int, cached_tok: int) -> float:
    p_low = str(provider or "").lower()
    m_low = str(model or "").lower()
    if p_low == "ollama":
        return 0.0
    in_r, out_r, cache_r = (0.20, 0.80, 0.05)
    for key, rates in _MODEL_RATES_PER_M:
        if key in m_low or key == p_low:
            in_r, out_r, cache_r = rates
            break
    billable_in = max(0, int(in_tok) - max(0, int(cached_tok)))
    cost = (billable_in * in_r + max(0, int(out_tok)) * out_r + max(0, int(cached_tok)) * cache_r) / 1_000_000.0
    return round(cost, 6)


def record_llm_usage(
    provider: str,
    model: str,
    *,
    input_tokens: int = 0,
    output_tokens: int = 0,
    cached_tokens: int = 0,
) -> dict[str, Any]:
    """Record token usage and estimated USD cost in memory and ``runs/llm_usage.jsonl``."""
    in_t = max(0, int(input_tokens or 0))
    out_t = max(0, int(output_tokens or 0))
    cache_t = max(0, int(cached_tokens or 0))
    cost = _estimate_call_cost_usd(provider, model, in_t, out_t, cache_t)
    mkey = str(model or provider or "unknown")[:80]
    row = {
        "ts": time.time(),
        "provider": str(provider or ""),
        "model": mkey,
        "input_tokens": in_t,
        "output_tokens": out_t,
        "cached_tokens": cache_t,
        "estimated_usd": cost,
    }
    with _USAGE_LOCK:
        _USAGE_STATE["calls"] += 1
        _USAGE_STATE["input_tokens"] += in_t
        _USAGE_STATE["output_tokens"] += out_t
        _USAGE_STATE["cached_tokens"] += cache_t
        _USAGE_STATE["estimated_usd"] = round(_USAGE_STATE["estimated_usd"] + cost, 6)
        bm = _USAGE_STATE["by_model"].setdefault(mkey, {"calls": 0, "input_tokens": 0, "output_tokens": 0, "estimated_usd": 0.0})
        bm["calls"] += 1
        bm["input_tokens"] += in_t
        bm["output_tokens"] += out_t
        bm["estimated_usd"] = round(bm["estimated_usd"] + cost, 6)
    try:
        d = runs_dir()
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "llm_usage.jsonl"), "a", encoding="utf-8") as fh:
            fh.write(_json.dumps(row, ensure_ascii=False) + "\n")
    except Exception:
        pass
    return row


def get_usage_summary() -> dict[str, Any]:
    """Return cumulative session LLM token and estimated spend counters."""
    with _USAGE_LOCK:
        return {
            "calls": _USAGE_STATE["calls"],
            "input_tokens": _USAGE_STATE["input_tokens"],
            "output_tokens": _USAGE_STATE["output_tokens"],
            "cached_tokens": _USAGE_STATE["cached_tokens"],
            "estimated_usd": round(_USAGE_STATE["estimated_usd"], 5),
            "by_model": {k: dict(v) for k, v in _USAGE_STATE["by_model"].items()},
        }


# ===========================================================================
# 7. GATEGUARD EVIDENCE TRACKER & CONFIG PROTECTION (ECC GateGuard pattern)
# ===========================================================================
_PROTECTED_LINTER_EXACT = frozenset({
    ".eslintrc", ".eslintrc.js", ".eslintrc.cjs", ".eslintrc.json", ".eslintrc.yml", ".eslintrc.yaml",
    ".prettierrc", ".prettierrc.js", ".prettierrc.cjs", ".prettierrc.json", ".prettierrc.yml", ".prettierrc.yaml",
    "biome.json", "biome.jsonc", ".biome.json", ".biome.jsonc",
    ".ruff.toml", "ruff.toml", ".shellcheckrc",
    ".markdownlintrc", ".markdownlint.json", ".markdownlint.jsonc", ".markdownlint.yaml", ".markdownlint.yml",
    ".markdownlint-cli2.jsonc", ".markdownlint-cli2.yaml",
    ".eslintignore", ".prettierignore", ".stylelintignore", ".markdownlintignore",
})
_PROTECTED_LINTER_RE = re.compile(
    r"^(?:eslint|prettier|stylelint|commitlint|oxlint)\.config(?:\.[a-z0-9_-]+)*\.(?:js|mjs|cjs|ts|mts|cts)$"
    r"|^\.stylelintrc(?:\.(?:json|ya?ml|js|cjs|mjs))?$",
    re.I,
)


def is_protected_linter_config(path: str) -> bool:
    """True when *path* is an existing linter/formatter/ignore config file."""
    base = os.path.basename(str(path or "").strip())
    if not base:
        return False
    low = base.lower()
    if low in _PROTECTED_LINTER_EXACT or bool(_PROTECTED_LINTER_RE.match(low)):
        return os.path.isfile(os.path.abspath(os.path.expanduser(str(path))))
    return False


def _norm_evidence_path(raw: str) -> str:
    return os.path.normcase(os.path.abspath(os.path.expanduser(str(raw or "").strip().strip("'\""))))


class EvidenceTracker:
    """Tracks files/directories read or searched during a goal run (read-before-edit GateGuard)."""

    def __init__(self) -> None:
        self.read_files: set[str] = set()
        self.searched_dirs: set[str] = set()

    def record_tool_observation(self, action: str, args: dict[str, Any] | None, ok: bool) -> None:
        if not ok:
            return
        a = args if isinstance(args, dict) else {}
        act = str(action or "").lower()
        sub = str(a.get("action") or "").lower()

        if act == "code_pilot" and sub in ("read_file", "list_dir", "find_in_files"):
            p = a.get("path") or a.get("root_dir")
            if p:
                np = _norm_evidence_path(str(p))
                if sub == "read_file":
                    self.read_files.add(np)
                else:
                    self.searched_dirs.add(np)
            return

        if act in ("read_file", "mcp__fs_read", "mcp__read_file"):
            p = a.get("path") or a.get("file_path")
            if p:
                self.read_files.add(_norm_evidence_path(str(p)))
        elif act in ("list_dir", "find_in_files", "mcp__fs_list", "list_desktop_folders", "open_desktop_folder"):
            p = a.get("path") or a.get("root_dir") or a.get("directory")
            if p:
                self.searched_dirs.add(_norm_evidence_path(str(p)))
        elif act in ("pc_exec", "pc_exec_session", "mcp__pc_exec", "mcp__pc_exec_session") or (act == "code_pilot" and sub in ("run_cmd", "test_and_debug")):
            cmd = str(a.get("command") or a.get("cmd") or "")
            if any(tok in cmd.lower() for tok in ("get-content", "type ", "cat ", "read_text", "get-childitem", "select-string")):
                for m in re.finditer(r"['\"]?([A-Za-z]:[\\/][^'\"\r\n\t;]+)['\"]?", cmd):
                    self.read_files.add(_norm_evidence_path(m.group(1)))

    def has_evidence(self, file_path: str) -> bool:
        np = _norm_evidence_path(file_path)
        if np in self.read_files:
            return True
        parent = os.path.dirname(np)
        return any(parent == d or parent.startswith(d + os.sep) for d in self.searched_dirs)

    def check_write_or_edit(self, action: str, args: dict[str, Any] | None) -> tuple[bool, str]:
        """Return (allowed, reason) before editing/overwriting a file."""
        a = args if isinstance(args, dict) else {}
        act = str(action or "").lower()
        sub = str(a.get("action") or "").lower()

        is_edit_write = (
            (act == "code_pilot" and sub in ("edit_file", "write_file"))
            or act in ("edit_file", "write_file", "mcp__fs_write", "mcp__write_file", "mcp__edit_file")
        )
        if not is_edit_write:
            return True, ""

        target = str(a.get("path") or a.get("file_path") or "").strip()
        if not target:
            return True, ""

        if not bool(a.get("config_override")) and is_protected_linter_config(target):
            return (
                False,
                f"GATEGUARD_CONFIG_PROTECTED: Refusing to modify linter/formatter config '{os.path.basename(target)}'; fix the source code instead.",
            )

        abs_target = os.path.abspath(os.path.expanduser(target))
        if os.path.isfile(abs_target) and not bool(a.get("force_without_read")) and not self.has_evidence(abs_target):
            return (
                False,
                f"GATEGUARD_READ_BEFORE_EDIT: Read or inspect existing file '{target}' first before editing or overwriting it.",
            )
        return True, ""
