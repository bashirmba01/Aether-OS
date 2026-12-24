# MBA JINN skill — currency converter (Frankfurter, free, no key).
"""Thin wrapper — asal logic ``core/free_apis.py`` me hai."""

SKILL_META = {
    "name": "convert_currency",
    "description": (
        "Currency convert karo — free, koi API key nahi chahiye. "
        "Misal: '100 dollar kitne rupees?', '50 euro to pkr'. "
        "Convert an amount between currencies (Frankfurter, no key). "
        "Args: amount (raqim), from_cur (misal USD), to_cur (default PKR)."
    ),
    "args": {
        "amount": "Raqim, misal 100",
        "from_cur": "Kis currency se, misal USD / EUR / SAR",
        "to_cur": "(optional) Kis currency me, default PKR",
    },
}


def _run(args):
    from core import free_apis

    args = args or {}
    try:
        return free_apis.convert_currency(
            args.get("amount", 0),
            args.get("from_cur", ""),
            args.get("to_cur", "PKR") or "PKR",
        )
    except Exception as exc:
        return f"Convert nahi ho saka: {exc}"


def register():
    return {"name": SKILL_META["name"], "description": SKILL_META["description"],
            "args": SKILL_META["args"], "run": _run}


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'currency',
    'description': "Currency convert karo — free, koi API key nahi chahiye. Misal: '100 dollar kitne rupees?', '50 euro to pkr'. Convert an amount between currencies (...",
    'color': '#65A30D',
    'emoji': '🧮',
    'vibe': 'helpful, direct, plain-English',
    "services": ['amount', 'from_cur', 'to_cur'],
}
