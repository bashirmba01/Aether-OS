# MBA JINN skill — Dukaan Brain schema: sources/tables/columns dekho (read-only).
"""Thin wrapper — asal logic ``core/business.py`` me hai."""

SKILL_META = {
    "name": "business_schema",
    "description": (
        "Dukaan data sources ka schema dekho: kaunse sources hain, un me kaunsi "
        "tables aur columns hain (read-only). Custom SELECT likhne se pehle ye "
        "dekho. No args."
    ),
    "args": {},
}


def _run(args):
    from core import business as biz
    from core.config import load_config

    try:
        cfg = load_config()
    except Exception as exc:
        return f"Config load nahi hui: {exc}"
    return biz.describe_schema(cfg)


def register():
    return {"name": SKILL_META["name"], "description": SKILL_META["description"],
            "args": SKILL_META["args"], "run": _run}


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'business_schema',
    'description': 'Dukaan data sources ka schema dekho: kaunse sources hain, un me kaunsi tables aur columns hain (read-only). Custom SELECT likhne se pehle ye dekho....',
    'color': '#65A30D',
    'emoji': '🧮',
    'vibe': 'helpful, direct, plain-English',
    "services": ['business_schema'],
}
