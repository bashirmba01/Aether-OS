# MBA JINN skill — Teach mode: "dekho main kya karta hun", phir "wahi kar do".
"""Thin wrapper — asal logic ``core/teach.py`` me hai."""

SKILL_META = {
    "name": "teach_mode",
    "description": (
        "Teach mode: user ek kaam karke dikhata hai, JINN seekh kar dohrata hai. "
        "Actions: 'start' (name — \"dekho main kya karta hun\"), 'stop' "
        "(\"sikhana band karo\" — khulasa + save), 'list', 'replay' (name — "
        "\"wahi kaam kar do\"; sirf safe app/file opens, destructive steps "
        "confirm ke baghair skip). 'replay' me confirmed=true sirf user ke "
        "\"haan kar do\" ke baad. Misal: 'ye kaam seekh lo: subah ka hisab'."
    ),
    "args": {
        "action": "start | stop | list | replay",
        "name": "(start/replay) kaam ka naam",
        "confirmed": "(replay) true sirf user ke 'haan kar do' ke baad",
    },
}


def _run(args):
    from core import teach as t
    from core.config import load_config

    try:
        cfg = load_config()
    except Exception as exc:
        return f"Config load nahi hui: {exc}"
    args = args or {}
    action = (args.get("action") or "list").strip().lower()
    if action == "start":
        return t.start_teaching(args.get("name", ""), cfg)
    if action == "stop":
        return t.stop_teaching(cfg)
    if action == "replay":
        confirmed = str(args.get("confirmed", "")).lower() in ("true", "1", "yes", "haan")
        return t.replay(args.get("name", ""), cfg, confirmed=confirmed)
    return t.list_teachings(cfg)


def register():
    return {"name": SKILL_META["name"], "description": SKILL_META["description"],
            "args": SKILL_META["args"], "run": _run}


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'teach',
    'description': 'Teach mode: user ek kaam karke dikhata hai, JINN seekh kar dohrata hai. Actions: \'start\' (name — "dekho main kya karta hun"), \'stop\' ("sikhana band...',
    'color': '#65A30D',
    'emoji': '🧮',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'name', 'confirmed'],
}
