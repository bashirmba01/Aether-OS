# MBA JINN skill — Mini scheduler: repeat wale kaam.
"""Thin wrapper — asal logic ``core/scheduler.py`` me hai."""

SKILL_META = {
    "name": "scheduler",
    "description": (
        "Repeat hone wale kaam schedule karo. Actions: 'schedule' "
        "(name, spec, task, args), 'list', 'cancel' (job_id). "
        "Spec: '30s', '10m', '1h', '1d' ya 'daily@09:00'. "
        "Tasks: 'marketing.send_due' (due email campaigns), "
        "'inbox.daily_summary' (args: {\"n\": 10}), "
        "'business.report' (args: {\"question\": \"aaj ki sale?\"}). "
        "Misal: 'roz subah 9 baje inbox summary ka kaam lagao', 'mere scheduled kaam dikhao'."
    ),
    "args": {
        "action": "schedule | list | cancel",
        "name": "(schedule) job ka naam, misal 'subah inbox summary'",
        "spec": "(schedule) '30s' | '10m' | '1h' | '1d' | 'daily@09:00'",
        "task": "(schedule) marketing.send_due | inbox.daily_summary | business.report",
        "args_json": "(schedule, optional) JSON args, misal '{\"n\": 10}'",
        "job_id": "(cancel) job id number",
    },
}


def _run(args):
    import json
    from core import scheduler as sch
    from core.config import load_config

    try:
        cfg = load_config()
    except Exception as exc:
        return f"Config load nahi hui: {exc}"
    args = args or {}
    action = (args.get("action") or "").strip()
    s = sch.Scheduler(cfg)

    if action == "schedule":
        raw = (args.get("args_json") or "").strip()
        try:
            jargs = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            return "args_json ghalat JSON hai."
        return s.schedule(args.get("name", ""), args.get("spec", ""),
                          args.get("task", ""), jargs)
    if action == "list":
        return s.list_jobs()
    if action == "cancel":
        try:
            jid = int(args.get("job_id", 0))
        except (TypeError, ValueError):
            return "job_id number me do."
        return s.cancel_job(jid)
    return "Action samajh nahi aya. Ek chuno: schedule, list, cancel."


def register():
    return {"name": SKILL_META["name"], "description": SKILL_META["description"],
            "args": SKILL_META["args"], "run": _run}


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'scheduler',
    'description': "Repeat hone wale kaam schedule karo. Actions: 'schedule' (name, spec, task, args), 'list', 'cancel' (job_id). Spec: '30s', '10m', '1h', '1d' ya 'da...",
    'color': '#65A30D',
    'emoji': '🧮',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'name', 'spec', 'task', 'args_json', 'job_id'],
}
