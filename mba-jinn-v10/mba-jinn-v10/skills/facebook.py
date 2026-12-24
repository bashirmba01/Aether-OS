# MBA JINN skill — Facebook: page parho, post karo.
"""Thin wrapper — asal logic ``core/social.py`` me hai."""

SKILL_META = {
    "name": "facebook",
    "description": (
        "Facebook page: recent posts ka digest, post karna. Actions: 'recent' "
        "(page_id, n), 'post' (message, page_id), 'info' (page_id). "
        "page_id khaali ho to 'me' (token wala account/page). Setup: Meta app + "
        "access token (guide README me) — ek dafa ka kaam. "
        "Misal: 'Facebook par kya naya hai', 'Facebook par ye post karo'."
    ),
    "args": {
        "action": "recent | post | info",
        "message": "(post) post ka matn",
        "page_id": "(optional) page id, default 'me'",
        "n": "(recent, optional) kitni posts, default 5",
    },
}


def _run(args):
    from core import social as so
    from core.config import load_config

    try:
        cfg = load_config()
    except Exception as exc:
        return f"Config load nahi hui: {exc}"
    args = args or {}
    action = (args.get("action") or "").strip()
    page_id = (args.get("page_id") or "me").strip() or "me"

    if action == "recent":
        try:
            n = int(args.get("n", 5))
        except (TypeError, ValueError):
            n = 5
        return so.fb_recent(page_id, n, cfg)
    if action == "post":
        return so.fb_post(args.get("message", ""), page_id, cfg)
    if action == "info":
        return so.fb_page_info(page_id, cfg)
    return "Action samajh nahi aya. Ek chuno: recent, post, info."


def register():
    return {"name": SKILL_META["name"], "description": SKILL_META["description"],
            "args": SKILL_META["args"], "run": _run}


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'facebook',
    'description': "Facebook page: recent posts ka digest, post karna. Actions: 'recent' (page_id, n), 'post' (message, page_id), 'info' (page_id). page_id khaali ho t...",
    'color': '#2563EB',
    'emoji': '💬',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'message', 'page_id', 'n'],
}
