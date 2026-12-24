# MBA JINN skill — Teach mode (GUI): click-by-click seekhna aur dohrana.
"""Thin wrapper — asal logic ``core/teach_gui.py`` me hai."""

SKILL_META = {
    "name": "teach_gui",
    "description": (
        "Teach mode (GUI): user ek kaam MOUSE/KEYBOARD se karke dikhata hai, JINN "
        "har click/key note karta hai (har click ki tasveer bhi save hoti hai taake "
        "replay button pehchan kar kare). Actions: 'start' (name — \"dekho main kya "
        "karta hun\"), 'stop' (\"sikhana band karo\"), 'list', 'replay' (name — "
        "\"wahi kaam kar do\"), 'dry_run' (pehle dekho kya hoga). 'replay' me "
        "confirmed=true SIRF user ke \"haan chalao\" ke baad — warna sirf preview "
        "milega. Safety: `hands.enabled: true` zaroori; WhatsApp/remote par replay "
        "mana hai; bank/password window par koi action nahi; \"ruko\" se beech me roko."
    ),
    "args": {
        "action": "start | stop | list | replay | dry_run",
        "name": "(start/replay/dry_run) kaam ka naam",
        "confirmed": "(replay) true sirf user ke 'haan chalao' ke baad",
    },
}


def _run(args):
    from core import teach_gui as t
    from core.config import load_config

    try:
        cfg = load_config()
    except Exception as exc:
        return f"Config load nahi hui: {exc}"
    args = args or {}
    action = (args.get("action") or "list").strip().lower()
    name = args.get("name", "")
    confirmed = str(args.get("confirmed", "")).lower() in ("true", "1", "yes", "haan")
    if action == "start":
        return t.start_gui_teaching(name, cfg)
    if action == "stop":
        return t.stop_gui_teaching(cfg)
    if action == "replay":
        return t.replay_gui(name, cfg, confirmed=confirmed, interactive=True)
    if action == "dry_run":
        return t.replay_gui(name, cfg, dry_run=True)
    return t.list_gui_teachings(cfg)


def register():
    return {"name": SKILL_META["name"], "description": SKILL_META["description"],
            "args": SKILL_META["args"], "run": _run}


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'teach_gui',
    'description': 'Teach mode (GUI): user ek kaam MOUSE/KEYBOARD se karke dikhata hai, JINN har click/key note karta hai (har click ki tasveer bhi save hoti hai taake...',
    'color': '#65A30D',
    'emoji': '🧮',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'name', 'confirmed'],
}
