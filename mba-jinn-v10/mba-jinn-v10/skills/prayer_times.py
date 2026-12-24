# MBA JINN skill — namaz ke auqat (Aladhan, free, no key).
"""Thin wrapper — asal logic ``core/free_apis.py`` me hai."""

SKILL_META = {
    "name": "prayer_times",
    "description": (
        "Namaz ke auqat batao — free, koi API key nahi chahiye. "
        "Misal: 'namaz ke auqat batao', 'Quetta me maghrib kab hai?'. "
        "Get today's prayer times for a city (Aladhan, no key). "
        "Args: city (sheher; khaali ho to config location.city)."
    ),
    "args": {
        "city": "Sheher ka naam, misal 'Quetta'. Khaali = config ka sheher.",
    },
}


def _run(args):
    from core import free_apis
    from core.config import load_config

    try:
        cfg = load_config()
    except Exception:
        cfg = {}
    args = args or {}
    try:
        return free_apis.prayer_times(args.get("city", "") or "", cfg)
    except Exception as exc:
        return f"Auqat nahi mil sakay: {exc}"


def register():
    return {"name": SKILL_META["name"], "description": SKILL_META["description"],
            "args": SKILL_META["args"], "run": _run}


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'prayer_times',
    'description': "Namaz ke auqat batao — free, koi API key nahi chahiye. Misal: 'namaz ke auqat batao', 'Quetta me maghrib kab hai?'. Get today's prayer times for a...",
    'color': '#0284C7',
    'emoji': '🌤️',
    'vibe': 'helpful, direct, plain-English',
    "services": ['city'],
}
