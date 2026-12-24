# MBA JINN skill — API Doctor: sab APIs ka health check.
"""Thin wrapper — asal logic ``core/api_doctor.py`` me hai."""

SKILL_META = {
    "name": "check_apis",
    "description": (
        "Sab configured APIs ka live health check — kaunsi chal rahi, kaunsi "
        "fail, kaunsi configure hi nahi (LLM, STT, TTS providers + free tools). "
        "Misal: 'apis check karo', 'kaunsi api kaam kar rahi hai?'. "
        "Run a live smoke test of every configured API and report status. "
        "Args: none."
    ),
    "args": {},
}


def _run(args):
    from core import api_doctor
    from core.config import load_config

    try:
        cfg = load_config()
    except Exception as exc:
        return f"Config load nahi hui: {exc}"
    results = api_doctor.check_apis(cfg)
    return api_doctor.format_report(results)


def register():
    return {"name": SKILL_META["name"], "description": SKILL_META["description"],
            "args": SKILL_META["args"], "run": _run}


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'api_doctor',
    'description': "Sab configured APIs ka live health check — kaunsi chal rahi, kaunsi fail, kaunsi configure hi nahi (LLM, STT, TTS providers + free tools). Misal: '...",
    'color': '#7C3AED',
    'emoji': '💻',
    'vibe': 'helpful, direct, plain-English',
    "services": ['api_doctor'],
}
