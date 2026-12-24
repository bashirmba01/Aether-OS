# MBA JINN — (c) 2026 Bashir — MIT License.
"""Teach mode — "dekho main kya karta hun", phir "wahi kaam kar do".

``start_teaching(name)`` → watcher high-frequency (2s) par har window/file
event record karta hai. ``stop_teaching()`` → steps ka khulasa (LLM optional)
aur save. ``replay(name)`` → steps dobara chalata hai — sirf safe opens
(open_app / open file); destructive ya unknown steps fail-closed (skip +
report, confirm ke baghair kuch nahi).
"""

from __future__ import annotations

import datetime as _dt
import json
import os

from . import watcher as watcher_mod
from .config import get

# Replay me sirf ye kaam allowed hain (bina confirm ke).
REPLAY_SAFE_KINDS = {"window", "file"}

# Title/app me ye lafz hon to step destructive mana jayega.
_DESTRUCTIVE_HINTS = ["delete", "format", "shutdown", "uninstall", "remove ",
                      "erase", "wipe"]


def _now() -> str:
    return _dt.datetime.now().isoformat(timespec="seconds")


def start_teaching(name: str, config: dict | None = None) -> str:
    """Teaching session shuru karo. Returns status."""
    config = config or {}
    name = (name or "").strip()
    if not name:
        return "Sikhane wale kaam ka naam do, misal: start_teaching('subah ka hisab')."
    conn = watcher_mod._connect(config)
    try:
        row = conn.execute(
            "SELECT id FROM teach_sessions WHERE name = ? AND status = 'recording'",
            (name,)).fetchone()
        if row:
            return f"'{name}' pehle se record ho raha hai — pehle stop karo."
        conn.execute(
            "INSERT INTO teach_sessions (name, started_at, status)"
            " VALUES (?, ?, 'recording')", (name, _now()))
        conn.commit()
    finally:
        conn.close()
    return (f"Seekh raha hun: '{name}'. Ab apna kaam karo — main har step note "
            f"karunga. Khatam ho to bolo \"sikhana band karo\". (Watcher high-frequency mode.)")


def _active_recording(config: dict) -> dict | None:
    conn = watcher_mod._connect(config)
    try:
        r = conn.execute(
            "SELECT * FROM teach_sessions WHERE status = 'recording'"
            " ORDER BY id DESC LIMIT 1").fetchone()
        return dict(r) if r else None
    finally:
        conn.close()


def record_tick(config: dict | None = None, event: dict | None = None) -> None:
    """Ek teaching event record karo (watcher on_tick se ya manual)."""
    config = config or {}
    rec = _active_recording(config)
    if not rec or not event:
        return
    steps = json.loads(rec["steps_json"] or "[]")
    steps.append({"ts": event.get("ts") or _now(),
                  "kind": event.get("kind", "window"),
                  "app": event.get("app", ""),
                  "title": (event.get("title", "") or "")[:200],
                  "path": event.get("path", "")})
    # lagatar duplicate app steps hatao (noise kam)
    if len(steps) >= 2 and steps[-1]["app"] == steps[-2]["app"] \
            and steps[-1]["kind"] == steps[-2]["kind"] == "window":
        steps.pop(-2)
    conn = watcher_mod._connect(config)
    try:
        conn.execute("UPDATE teach_sessions SET steps_json = ? WHERE id = ?",
                     (json.dumps(steps, ensure_ascii=False), rec["id"]))
        conn.commit()
    finally:
        conn.close()


def stop_teaching(config: dict | None = None, llm=None) -> str:
    """Recording khatam karo, khulasa banao, save karo."""
    config = config or {}
    rec = _active_recording(config)
    if not rec:
        return "Koi recording chal nahi rahi."
    steps = json.loads(rec["steps_json"] or "[]")
    apps = []
    for s in steps:
        a = s.get("app") or ""
        if a and (not apps or apps[-1] != a):
            apps.append(a)
    summary = (f"{len(steps)} steps, apps: {', '.join(apps) if apps else 'koi nahi'}.")
    if llm is not None and steps:
        try:
            prompt = ("User ne computer par ye kaam kiya (har step: app - title):\n"
                      + "\n".join(f"- {s['app']} — {s['title']}" for s in steps[:40])
                      + "\nIs kaam ka 2-line Roman Urdu khulasa do.")
            out = llm.chat(prompt) if hasattr(llm, "chat") else None
            if out:
                summary = str(out)
        except Exception:
            pass
    conn = watcher_mod._connect(config)
    try:
        conn.execute(
            "UPDATE teach_sessions SET status = 'done', ended_at = ?, summary = ?"
            " WHERE id = ?", (_now(), summary, rec["id"]))
        conn.commit()
    finally:
        conn.close()
    return (f"Sikhana khatam: '{rec['name']}' — {summary}\n"
            f"Ab bolo \"wahi kaam kar do ({rec['name']})\" to dohra dun.")


def list_teachings(config: dict | None = None) -> str:
    config = config or {}
    conn = watcher_mod._connect(config)
    try:
        rows = conn.execute(
            "SELECT name, status, started_at, summary FROM teach_sessions"
            " ORDER BY id DESC").fetchall()
    finally:
        conn.close()
    if not rows:
        return "Abhi kuch sikhaya nahi. Bolo: \"dekho main kya karta hun (kaam ka naam)\"."
    lines = []
    for r in rows:
        s = (r["summary"] or "")[:80]
        lines.append(f"- {r['name']} [{r['status']}] {r['started_at'][:16]} {s}")
    return f"{len(lines)} sikhaye hue kaam:\n" + "\n".join(lines)


def _is_destructive_step(step: dict) -> bool:
    hay = f"{step.get('app', '')} {step.get('title', '')}".lower()
    return any(h in hay for h in _DESTRUCTIVE_HINTS)


def replay(name: str, config: dict | None = None, confirmed: bool = False) -> str:
    """Sikhaya hua kaam dohrao. Fail-closed: sirf safe opens, bina confirm ke destructive skip."""
    config = config or {}
    conn = watcher_mod._connect(config)
    try:
        r = conn.execute(
            "SELECT steps_json FROM teach_sessions WHERE name = ? AND status = 'done'"
            " ORDER BY id DESC LIMIT 1", ((name or "").strip(),)).fetchone()
    finally:
        conn.close()
    if not r:
        return f"'{name}' nahi mila ya recording adhuri hai."
    steps = json.loads(r["steps_json"] or "[]")
    if not steps:
        return f"'{name}' me koi steps nahi hain."
    from . import inventory as inv_mod
    done, skipped = [], []
    seen_apps: set[str] = set()
    for s in steps:
        kind = s.get("kind", "window")
        if kind not in REPLAY_SAFE_KINDS:
            skipped.append(f"unknown kind '{kind}'")
            continue
        if _is_destructive_step(s) and not confirmed:
            skipped.append(f"destructive-ish step '{s.get('title', '')[:40]}' — confirm chahiye")
            continue
        if kind == "window":
            app = (s.get("app") or "").strip()
            if not app or app in seen_apps or app.lower() == "unknown":
                continue
            seen_apps.add(app)
            base = os.path.splitext(os.path.basename(app))[0]
            done.append(f"open_app({base}): " + inv_mod.launch_app(base))
        elif kind == "file":
            path = s.get("path", "")
            if path and os.path.exists(path):
                done.append(f"open_file: " + inv_mod.open_path(path))
    report = [f"Replay '{name}': {len(done)} steps chalaye, {len(skipped)} skip."]
    report.extend(done[:10])
    if skipped:
        report.append("Skip hue: " + " | ".join(skipped[:5]))
        if any("confirm" in x for x in skipped):
            report.append("Destructive steps ke liye bolo: \"haan, wahi kaam kar do\" (confirm).")
    return "\n".join(report)
