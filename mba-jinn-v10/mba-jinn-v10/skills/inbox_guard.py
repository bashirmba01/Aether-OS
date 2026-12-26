# MBA JINN skill — Inbox guard: Gmail parho, khulasa do, email bhejo.
"""Thin wrapper — asal logic ``core/inbox.py`` me hai."""

SKILL_META = {
    "name": "inbox_guard",
    "description": (
        "Gmail inbox: unread important emails, search, parhna, aur bhejna. "
        "Actions: 'unread' (n), 'search' (query), 'read' (uid), 'draft' (to, subject, body — draft reply, bhejta nahi), 'summarize' "
        "(Roman Urdu khulasa, urgent flag), 'send' (to, subject, body, confirmed). "
        "'send' PEHLI dafa confirmed=false (ya baghair) call karo — wo confirmation "
        "mangega; user ke 'haan bhejo' ke BAAD dobara confirmed=true ke saath call karo. "
        "'to' address-book (contacts) me hona lazmi hai, warna inkar. "
        "Misal: 'important emails batao', 'us ko ye bhejo: kal meeting hai'."
    ),
    "args": {
        "action": "unread | search | read | draft | summarize | send",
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

    def _oauth_client():
        """Gmail OAuth client when configured, else None (legacy IMAP path)."""
        from core import gmail_oauth
        if gmail_oauth.oauth_configured(cfg):
            return gmail_oauth.GmailOAuthClient(cfg)
        return None

    def _list(kind, n=10, query=""):
        oauth = _oauth_client()
        if oauth is not None:
            return oauth.unread_important(n) if kind == "unread" else oauth.search_inbox(query, n)
        client = ib.InboxClient(cfg)
        try:
            return client.unread_important(n) if kind == "unread" else client.search_inbox(query, n)
        finally:
            client.close()

    try:
        if action == "unread":
            try:
                n = int(args.get("n", 10))
            except (TypeError, ValueError):
                n = 10
            return _fmt(_list("unread", max(1, min(n, 50))))
        if action == "search":
            q = (args.get("query") or "").strip()
            if not q:
                return "query do — kya dhoondna hai?"
            return _fmt(_list("search", 10, q))
        if action == "read":
            uid = str(args.get("uid", "")).strip()
            if not uid:
                return "uid do."
            oauth = _oauth_client()
            if oauth is not None:
                e = oauth.read_message(uid)
            else:
                client = ib.InboxClient(cfg)
                try:
                    e = client.read_email(uid)
                finally:
                    client.close()
            if not e:
                return "Email nahi mili."
            body = e.get("body") or e.get("snippet") or ""
            return _fmt([e]) + (f"\n\n{body}" if body and body != e.get("snippet") else "")
        if action == "draft":
            # Draft reply: saves a Gmail draft, NEVER sends.
            to = str(args.get("to") or "").strip()
            if not to or "@" not in to:
                return "Draft ke liye sahi recipient email do (to)."
            oauth = _oauth_client()
            if oauth is None:
                from core.gmail_oauth import SETUP_HINT
                return f"Draft nahi ban saka — Gmail OAuth configured nahi. {SETUP_HINT}"
            res = oauth.create_draft(to, args.get("subject", "(no subject)"),
                                     args.get("body", ""))
            return (f"📝 Draft save ho gaya (id {res.get('id')}) — bheja NAHI gaya. "
                    f"Gmail Drafts me check kar ke khud bhejein ya 'send' confirmed=true se kahein.")
    except RuntimeError as exc:
        return f"Inbox tayyar nahi: {exc}"
    except Exception as exc:
        return f"Inbox action '{action}' fail: {exc}"
    if action in ("summarize", "summary"):
        try:
            n = int(args.get("n", 10))
        except (TypeError, ValueError):
            n = 10
        return ib.summarize_inbox(cfg, llm=None, n=n)
    if action == "send":
        from core.policy import is_confirmed
        confirmed = is_confirmed(args.get("confirmed"))
        return ib.send_email(args.get("to", ""), args.get("subject", "(no subject)"),
                             args.get("body", ""), cfg, confirmed=confirmed)
    return "Action samajh nahi aya. Ek chuno: unread, search, read, draft, summarize, send."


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
