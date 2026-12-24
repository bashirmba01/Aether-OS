# MBA JINN — (c) 2026 Bashir — MIT License.
"""Routine learning — repeated app-chains dhoondo, routine banao, schedule karo.

``detect_routines()``: activity log me same hour-bucket me same app sequence
jo ≥3 alag dino me doharayi gayi ho → routine candidate.
``create_routine()``: steps (sirf safe actions) ko v6 scheduler par lagata hai.
"""

from __future__ import annotations

import datetime as _dt
import json

from . import watcher as watcher_mod
from .config import get

# Routines sirf in safe, non-destructive actions ko chala sakti hain.
# (actions.py me destructive actions waise bhi confirm mangte hain.)
SAFE_ROUTINE_ACTIONS = {
    "open_app", "open_url", "web_search", "get_time", "get_date",
    "tell_joke", "screenshot", "list_desktop_folders", "open_desktop_folder",
    "add_note", "add_task", "list_tasks", "remember", "recall",
    "volume_up", "volume_down", "mute", "set_volume",
    "media_play_pause", "media_next", "media_previous",
}


def _rows_last_days(config: dict, days: int) -> list[dict]:
    cutoff = (_dt.datetime.now() - _dt.timedelta(days=days)).isoformat(
        timespec="seconds")
    conn = watcher_mod._connect(config)
    try:
        rows = conn.execute(
            "SELECT ts, app, title FROM activity"
            " WHERE kind = 'window' AND ts >= ? ORDER BY ts",
            (cutoff,)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def detect_routines(config: dict | None = None, days: int = 7,
                    min_days: int = 3) -> list[dict]:
    """Repeated (hour, app-chain) patterns dhoondo.

    Returns: [{hour: '09', apps: ['chrome.exe', ...], days: 4, sample: '...'}]
    """
    config = config or {}
    rows = _rows_last_days(config, days)
    # (date, hour) -> ordered unique apps
    buckets: dict[tuple[str, str], list[str]] = {}
    samples: dict[tuple[str, str], str] = {}
    for r in rows:
        try:
            ts = _dt.datetime.fromisoformat(r["ts"])
        except ValueError:
            continue
        key = (ts.date().isoformat(), f"{ts.hour:02d}")
        app = (r.get("app") or "unknown").strip()
        seq = buckets.setdefault(key, [])
        if not seq or seq[-1] != app:
            seq.append(app)
        if key not in samples and r.get("title"):
            samples[key] = r["title"][:60]
    # group by (hour, app-chain) across dates
    groups: dict[tuple[str, tuple], set[str]] = {}
    for (date, hour), seq in buckets.items():
        if len(seq) < 2:
            continue
        gkey = (hour, tuple(seq))
        groups.setdefault(gkey, set()).add(date)
    out = []
    for (hour, apps), dates in groups.items():
        if len(dates) >= min_days:
            sample_key = next((k for k in samples
                               if k[1] == hour), None)
            out.append({"hour": hour, "apps": list(apps),
                        "days": len(dates),
                        "sample": samples.get(sample_key or ("", ""), "")})
    out.sort(key=lambda x: (-x["days"], x["hour"]))
    return out


def _fmt_routine(r: dict) -> str:
    apps = " → ".join(r["apps"])
    return (f"Roz ~{r['hour']}:00 baje ({r['days']} din dekha): {apps}")


def suggest_routines(config: dict | None = None, llm=None) -> str:
    """Detected routines ka Roman Urdu khulasa + routine banane ki offer."""
    config = config or {}
    found = detect_routines(config)
    if not found:
        return ("Abhi koi clear routine nahi mili. Watcher ko kuch din chalne do "
                "(watcher.enabled: true) — phir \"meri routine batao\" kehna.")
    lines = [_fmt_routine(r) for r in found[:5]]
    body = "\n".join(f"{i + 1}. {l}" for i, l in enumerate(lines))
    if llm is not None:
        try:
            prompt = ("Neeche user ki computer routines hain. Inhe Roman Urdu me "
                      "dostana andaaz me sunao aur poocho ke kya in me se kisi ko "
                      "auto-routine bana dun:\n" + body)
            out = llm.chat(prompt) if hasattr(llm, "chat") else None
            if out:
                return str(out)
        except Exception:
            pass
    return ("Maine ye routines dekhi hain:\n" + body +
            "\n\nKisi ko auto-routine bana dun? Bolo: \"routine banao: subah ka kaam, daily@09:00\"")


def _validate_steps(steps: list) -> tuple[bool, str]:
    if not isinstance(steps, list) or not steps:
        return False, "steps khaali hain — kam az kam ek step do."
    for i, s in enumerate(steps):
        if not isinstance(s, dict) or not s.get("tool"):
            return False, f"Step {i + 1} me 'tool' missing hai."
        if s["tool"] not in SAFE_ROUTINE_ACTIONS:
            return False, (f"Step {i + 1}: '{s['tool']}' routine me allowed nahi "
                           f"(sirf safe actions: {', '.join(sorted(SAFE_ROUTINE_ACTIONS))}).")
    return True, ""


def create_routine(name: str, steps: list, spec: str,
                  config: dict | None = None) -> str:
    """Routine save karo + scheduler par lagao. Returns status string."""
    config = config or {}
    name = (name or "").strip()
    if not name:
        return "Routine ka naam do."
    ok, err = _validate_steps(steps)
    if not ok:
        return err
    from . import scheduler as sched_mod
    task_name = f"routine.{name.lower().replace(' ', '_')}"
    sched_mod.register_task(task_name, _task_run_routine)
    sched = sched_mod.Scheduler(config)
    msg = sched.schedule(name, spec, task_name, {"steps": steps})
    if msg.startswith("⏰"):
        conn = watcher_mod._connect(config)
        try:
            conn.execute(
                "INSERT OR REPLACE INTO routines (name, created_at, spec, steps_json)"
                " VALUES (?, ?, ?, ?)",
                (name, _dt.datetime.now().isoformat(timespec="seconds"),
                 spec, json.dumps(steps, ensure_ascii=False)))
            conn.commit()
        finally:
            conn.close()
        return (f"Routine '{name}' ban gayi ({len(steps)} steps, {spec}).\n{msg}\n"
                f"Steps sirf safe actions par chalenge.")
    return f"Schedule nahi ho saki: {msg}"


def _task_run_routine(config: dict, args: dict) -> str:
    """Scheduler task: routine ke steps chalao (fail-closed on destructive)."""
    from . import actions as actions_mod
    steps = args.get("steps") or []
    outs = []
    for i, s in enumerate(steps):
        tool = s.get("tool", "")
        sargs = dict(s.get("args") or {})
        entry = actions_mod.ACTIONS.get(tool)
        if entry is None:
            outs.append(f"Step {i + 1}: unknown tool '{tool}' — skip.")
            continue
        if entry.get("destructive") and sargs.get("confirm") is not True:
            outs.append(f"Step {i + 1}: '{tool}' destructive hai — "
                        f"confirm ke baghair skip (fail-closed).")
            continue
        res = actions_mod.dispatch(tool, sargs)
        outs.append(f"Step {i + 1} ({tool}): {res.get('result', res)}")
    return " | ".join(outs) if outs else "Koi step nahi chala."


def list_routines(config: dict | None = None) -> str:
    config = config or {}
    conn = watcher_mod._connect(config)
    try:
        rows = conn.execute(
            "SELECT name, spec, created_at FROM routines ORDER BY id").fetchall()
    finally:
        conn.close()
    if not rows:
        return "Koi routine nahi bani. \"meri routine batao\" se pehle detect karo."
    lines = [f"- {r['name']} ({r['spec'] or 'no schedule'}, {r['created_at'][:10]})"
             for r in rows]
    return f"{len(lines)} routines:\n" + "\n".join(lines)


def delete_routine(name: str, config: dict | None = None) -> str:
    config = config or {}
    conn = watcher_mod._connect(config)
    try:
        cur = conn.execute("DELETE FROM routines WHERE name = ?", (name.strip(),))
        conn.commit()
    finally:
        conn.close()
    if cur.rowcount:
        return (f"Routine '{name}' delete ho gayi. (Scheduler job bhi cancel karna ho to "
                f"scheduler skill se job cancel karo.)")
    return f"Routine nahi mili: {name}"
