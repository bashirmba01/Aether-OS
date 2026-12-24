# MBA JINN skill — Inbox guard: Gmail parho, khulasa do, email bhejo.
"""Thin wrapper — asal logic ``core/inbox.py`` me hai."""

SKILL_META = {
    "name": "inbox_guard",
    "description": (
        "Gmail inbox: unread important emails, search, parhna, aur bhejna. "
        "Actions: 'unread' (n), 'search' (query), 'read' (uid), 'summarize' "
        "(Roman Urdu khulasa, urgent flag), 'send' (to, subject, body, confirmed). "
        "'send' PEHLI dafa confirmed=false (ya baghair) call karo — wo confirmation "
        "mangega; user ke 'haan bhejo' ke BAAD dobara confirmed=true ke saath call karo. "
        "'to' address-book (contacts) me hona lazmi hai, warna inkar. "
        "Misal: 'important emails batao', 'us ko ye bhejo: kal meeting hai'."
    ),
    "args": {
        "action": "unread | search | read | summarize | send",
        "n": "(unread/summarize) kitni emails, default 10",
        "query": "(search) talash lafz",
        "uid": "(read) email uid",
        "to": "(send) contact ka naam ya email (address-book me lazmi)",
        "subject": "(send) mozua",
        "body": "(send) email ka matn",
        "confirmed": "(send) true sirf user ke 'haan bhejo' ke baad",
    },
}


def _fmt(emails):
    if not emails:
        return "Koi email nahi mili."
    lines = []
    for e in emails:
        lines.append(f"[{e['uid']}] {e['date']} — {e['from']}\n  {e['subject']}\n  {e['snippet']}")
    return "\n\n".join(lines)


def _run(args):
    from core import inbox as ib
    from core.config import load_config

    try:
        cfg = load_config()
    except Exception as exc:
        return f"Config load nahi hui: {exc}"
    args = args or {}
    action = (args.get("action") or "").strip()

    def _client():
        return ib.InboxClient(cfg)

    if action == "unread":
        try:
            n = int(args.get("n", 10))
        except (TypeError, ValueError):
            n = 10
        client = _client()
        try:
            return _fmt(client.unread_important(n))
        finally:
            client.close()
    if action == "search":
        q = (args.get("query") or "").strip()
        if not q:
            return "query do — kya dhoondna hai?"
        client = _client()
        try:
            return _fmt(client.search_inbox(q))
        finally:
            client.close()
    if action == "read":
        uid = str(args.get("uid", "")).strip()
        if not uid:
            return "uid do."
        client = _client()
        try:
            e = client.read_email(uid)
        finally:
            client.close()
        return _fmt([e]) if e else "Email nahi mili."
    if action in ("summarize", "summary"):
        try:
            n = int(args.get("n", 10))
        except (TypeError, ValueError):
            n = 10
        # LLM available ho to khulasa, warna plain list — yahan simple rakhte hain
        return ib.summarize_inbox(cfg, llm=None, n=n)
    if action == "send":
        confirmed = str(args.get("confirmed", "")).lower() in ("true", "1", "yes", "haan")
        return ib.send_email(args.get("to", ""), args.get("subject", "(no subject)"),
                             args.get("body", ""), cfg, confirmed=confirmed)
    return "Action samajh nahi aya. Ek chuno: unread, search, read, summarize, send."


def register():
    return {"name": SKILL_META["name"], "description": SKILL_META["description"],
            "args": SKILL_META["args"], "run": _run}


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'inbox_guard',
    'description': "Gmail inbox: unread important emails, search, parhna, aur bhejna. Actions: 'unread' (n), 'search' (query), 'read' (uid), 'summarize' (Roman Urdu kh...",
    'color': '#059669',
    'emoji': '🛡️',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'n', 'query', 'uid', 'to', 'subject', 'body', 'confirmed'],
}
