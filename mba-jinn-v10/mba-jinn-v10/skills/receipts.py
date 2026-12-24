# MBA JINN skill — Receipt Scanner: kharchon ka hisaab ("munshi ka register").
"""Thin wrapper — asal logic ``core/receipts.py`` me hai."""

SKILL_META = {
    "name": "receipts",
    "description": (
        "Receipt Scanner — kharcha darj karo aur hisaab dekho. Actions: 'scan' "
        "(image_path — receipt ki photo se vendor/date/amount nikalo, \"receipt scan "
        "karo\"; vision model chahiye), 'add' (amount + vendor + note — \"kharcha "
        "likho\"), 'report' (period=aaj/hafta/maheena — \"kharcha batao\", \"aaj kitna "
        "kharcha hua\"), 'export' (path — Formal Accounts ke liye CSV). Sab Roman Urdu."
    ),
    "args": {
        "action": "scan | add | report | export",
        "image_path": "(scan) receipt ki photo ka path",
        "amount": "(add) raqam",
        "vendor": "(add) dukaan/naam",
        "note": "(add) tafseel",
        "period": "(report) aaj | hafta | maheena",
        "path": "(export) CSV kahan save ho",
    },
}


def _run(args):
    from core import receipts as r
    from core.config import load_config

    try:
        cfg = load_config()
    except Exception as exc:
        return f"Config load nahi hui: {exc}"
    args = args or {}
    action = (args.get("action") or "report").strip().lower()
    if action == "scan":
        return r.scan_receipt(args.get("image_path", ""), cfg)
    if action == "add":
        return r.add_expense(args.get("amount", 0), args.get("vendor", ""),
                            args.get("note", ""), config=cfg)
    if action == "export":
        return r.export_expenses_csv(args.get("path", ""), cfg)
    return r.expense_report(args.get("period", "aaj"), cfg)


def register():
    return {"name": SKILL_META["name"], "description": SKILL_META["description"],
            "args": SKILL_META["args"], "run": _run}


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'receipts',
    'description': 'Receipt Scanner — kharcha darj karo aur hisaab dekho. Actions: \'scan\' (image_path — receipt ki photo se vendor/date/amount nikalo, "receipt scan ka...',
    'color': '#D97706',
    'emoji': '🗂️',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'image_path', 'amount', 'vendor', 'note', 'period', 'path'],
}
