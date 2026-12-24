# MBA JINN skill — mausam (Open-Meteo, free, no key).
"""Thin wrapper — asal logic ``core/free_apis.py`` me hai."""

SKILL_META = {
    "name": "weather",
    "description": (
        "Kisi sheher ka taaza mausam batao — free, koi API key nahi chahiye. "
        "Misal: 'Quetta ka mausam batao', 'Lahore me barish hai?'. "
        "Get current weather for a city (Open-Meteo, no key). "
        "Args: city (sheher ka naam; khaali ho to config location.city)."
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
        return free_apis.weather(args.get("city", "") or "", cfg)
    except Exception as exc:
        return f"Mausam nahi mil saka: {exc}"


def register():
    return {"name": SKILL_META["name"], "description": SKILL_META["description"],
            "args": SKILL_META["args"], "run": _run}


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'weather',
    'description': "Kisi sheher ka taaza mausam batao — free, koi API key nahi chahiye. Misal: 'Quetta ka mausam batao', 'Lahore me barish hai?'. Get current weather f...",
    'color': '#0284C7',
    'emoji': '🌤️',
    'vibe': 'helpful, direct, plain-English',
    "services": ['city'],
}
