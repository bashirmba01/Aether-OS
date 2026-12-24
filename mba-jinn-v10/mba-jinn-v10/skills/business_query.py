# MBA JINN skill — Dukaan Brain: apni dukaan ka hisab-kitab poocho (read-only).
"""Thin wrapper — asal logic ``core/business.py`` me hai (SELECT-only, read-only)."""

SKILL_META = {
    "name": "business_query",
    "description": (
        "Dukaan/business ka hisab-kitab poocho — read-only, kabhi write nahi. "
        "Misal: 'aaj ki sale kitni hui?', 'sab se zyada udhar kis ka hai?', "
        "'konsa stock khatm honay wala hai?'. "
        "Ask about the shop's sales, dues (udhar), stock — read-only, never writes. "
        "Args: question (sawal). Optional: sql (apna SELECT — sirf SELECT/WITH allowed), "
        "source (kaunsa source; default pehla)."
    ),
    "args": {
        "question": "Sawal Roman Urdu ya English me, misal 'aaj ki sale kitni hui?'",
        "sql": "(optional) Khud likha hua SELECT statement — sirf SELECT/WITH allowed, write reject.",
        "source": "(optional) Kaunsa business source — default config ka pehla source.",
    },
}


def _run(args):
    from core import business as biz
    from core.config import load_config

    try:
        cfg = load_config()
    except Exception as exc:
        return f"Config load nahi hui: {exc}"
    args = args or {}
    sql = (args.get("sql") or "").strip()
    source = (args.get("source") or "").strip() or None
    if sql:
        return biz.run_custom_sql(sql, cfg, source_name=source)
    return biz.answer_question(args.get("question", ""), cfg)


def register():
    return {"name": SKILL_META["name"], "description": SKILL_META["description"],
            "args": SKILL_META["args"], "run": _run}


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'business_query',
    'description': "Dukaan/business ka hisab-kitab poocho — read-only, kabhi write nahi. Misal: 'aaj ki sale kitni hui?', 'sab se zyada udhar kis ka hai?', 'konsa stoc...",
    'color': '#65A30D',
    'emoji': '🧮',
    'vibe': 'helpful, direct, plain-English',
    "services": ['question', 'sql', 'source', 'write'],
}
