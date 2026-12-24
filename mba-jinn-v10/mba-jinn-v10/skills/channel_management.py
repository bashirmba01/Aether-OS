# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Phase 3 (v11) skill — agency-agents format (SKILL_FRONTMATTER + companion .md).
Offline-first: calendars, checklists, reply templates and growth math are all
computed locally from supplied inputs. It reuses the platform skills
(`facebook`, `youtube_seo`, `social_marketing`, `video_marketing`) for any
live work and NEVER posts itself: the `post` action only returns an approval
request with the draft — publishing happens through the platform skill with
its own approval, or in the platform app.
"""

from __future__ import annotations

SKILL_META = {
    "name": 'channel_management',
    "description": 'YouTube/Facebook/TikTok channel help: content calendar, posting checklist, replies, growth metrics.',
    "args": {'action': 'calendar | checklist | replies | metrics | example | post', 'platform': 'youtube | facebook | tiktok | all', 'topics': 'Comma-separated video/post topics', 'days': 'Calendar days (default 7)', 'kind': 'Reply kind: thanks | question | criticism | collab', 'current': 'Current subscribers/followers', 'previous': 'Previous subscribers/followers', 'views': 'Views in the period', 'message': 'Draft post text (post action)'},
}

_PLATFORMS = ("youtube", "facebook", "tiktok")

_FORMATS = {
    "youtube": ["long video", "Short", "community post", "live stream"],
    "facebook": ["video post", "Reel", "photo + caption", "live stream"],
    "tiktok": ["short video", "short video", "live stream", "photo carousel"],
}

_CHECKLISTS = {
    "youtube": ["Title under 70 chars, keyword near the start.",
                "Thumbnail: one clear subject, readable at small size.",
                "Description: first 2 lines say what the video gives.",
                "End screen + pinned comment with the next video.",
                "Check the video plays with sound off (captions on)."],
    "facebook": ["Hook in the first 3 seconds / first line of the caption.",
                 "Square or vertical video for the feed.",
                 "Caption asks one clear question to invite comments.",
                 "Page name and branding visible; no other brand's logo.",
                 "Reply plan ready for the first hour of comments."],
    "tiktok": ["Hook in the first 1-2 seconds.",
               "Vertical 9:16, captions burned in or on-screen text.",
               "Trending sound checked — only use sounds allowed for business use.",
               "Caption + 3-5 relevant hashtags, no hashtag stuffing.",
               "Post when your audience is awake; reply to early comments fast."],
}

_REPLIES = {
    "thanks": "Thank you so much — glad it helped! What should we cover next?",
    "question": "Great question! {answer} — we will cover this in more detail in an upcoming video, so stay tuned.",
    "criticism": "Thank you for the honest feedback — you are right, we will fix that in the next one. What would you like to see improved first?",
    "collab": "Thanks for reaching out! Please send your proposal to our business email and we will get back to you.",
}

_DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def _platforms(raw) -> list:
    p = str(raw or "all").strip().lower()
    if p in ("all", ""):
        return list(_PLATFORMS)
    if p in _PLATFORMS:
        return [p]
    return list(_PLATFORMS)


def _topics(raw) -> list:
    if isinstance(raw, list):
        topics = [str(t).strip() for t in raw]
    else:
        topics = [t.strip() for t in str(raw or "").split(",")]
    return [t for t in topics if t] or ["Your next video idea"]


def build_calendar(platforms: list, topics: list, days: int = 7) -> list:
    """Deterministic content calendar: rotate platform -> format -> topic."""
    days = max(1, min(int(days or 7), 31))
    rows = []
    for i in range(days):
        platform = platforms[i % len(platforms)]
        fmt = _FORMATS[platform][i % len(_FORMATS[platform])]
        topic = topics[i % len(topics)]
        rows.append({
            "day": _DAY_NAMES[i % 7],
            "slot": i + 1,
            "platform": platform,
            "format": fmt,
            "topic": topic,
            "hook": f"Hook: {topic} — the one thing most people get wrong.",
        })
    return rows


def _calendar_text(platforms, topics, days) -> str:
    rows = build_calendar(platforms, topics, days)
    lines = [f"Content calendar — {days} days, platforms: {', '.join(platforms)}",
             "Topics rotate in the order you gave them; swap any slot before you film."]
    for r in rows:
        lines.append(f"{r['day']} (slot {r['slot']}): {r['platform']} {r['format']} — "
                     f"{r['topic']} | {r['hook']}")
    return "\n".join(lines)


def _checklist_text(platforms) -> str:
    lines = ["Pre-post checklist (check each item before you publish):"]
    for p in platforms:
        lines.append(f"\n{p.title()}:")
        lines += [f"  [ ] {c}" for c in _CHECKLISTS[p]]
    lines.append("\nNothing is posted by this skill — publish from the platform "
                 "app or via the facebook / youtube skill with approval.")
    return "\n".join(lines)


def _num(x):
    try:
        return float(str(x).replace(",", ""))
    except Exception:
        return None


def growth_summary(current, previous, views=None) -> str:
    """Growth math from SUPPLIED numbers only — no live data is fetched."""
    cur, prev = _num(current), _num(previous)
    if cur is None or prev is None:
        return "Pass current= and previous= as numbers (subscribers/followers)."
    change = cur - prev
    pct = (change / prev * 100) if prev else 0.0
    direction = "grew" if change > 0 else ("shrank" if change < 0 else "stayed flat")
    lines = [f"Channel {direction}: {prev:g} -> {cur:g} "
             f"({change:+g}, {pct:+.1f}%)."]
    if views is not None:
        v = _num(views)
        if v is not None:
            lines.append(f"Views in the period: {v:g} — about {v / cur:.1f} views "
                         f"per subscriber (supplied figures only).")
    if change <= 0:
        lines.append("What to check first: which recent post underperformed, "
                     "and whether posting slowed down.")
    else:
        lines.append("What to check first: which post drove the growth — "
                     "make more like it this week.")
    lines.append("Note: these figures come from the numbers you supplied; "
                 "no live channel data was fetched.")
    return "\n".join(lines)


def _run(args: dict) -> str:
    args = args or {}
    action = str(args.get("action") or "calendar").strip().lower()
    platforms = _platforms(args.get("platform"))
    if action == "checklist":
        return _checklist_text(platforms)
    if action == "replies":
        kind = str(args.get("kind") or "thanks").strip().lower()
        if kind not in _REPLIES:
            return "Reply kind not recognised. Choose: " + ", ".join(sorted(_REPLIES))
        return f"Reply template ({kind}):\n{_REPLIES[kind]}"
    if action == "metrics":
        return growth_summary(args.get("current"), args.get("previous"), args.get("views"))
    if action == "example":
        return ("Worked example — ILLUSTRATIVE figures only, replace with your real numbers:\n"
                + growth_summary(12500, 12000, 85000))
    if action == "post":
        message = str(args.get("message") or "").strip()
        if not message:
            return "Pass message= with the draft text."
        if str(args.get("confirmed") or "").strip().lower() not in ("true", "yes", "1"):
            return ("APPROVAL_REQUIRED: nothing was posted.\n"
                    f"Draft ({', '.join(platforms)}):\n{message}\n"
                    "To publish, confirm with confirmed=true — this skill still "
                    "only hands you the approved draft; publishing goes through "
                    "the facebook / youtube skill with its own approval, or the "
                    "platform app.")
        return ("APPROVED draft — still NOT posted by this skill:\n"
                f"{message}\n"
                "Publish it via the facebook skill (action=post) or the youtube "
                "workflow, or paste it in the platform app yourself.")
    try:
        days = int(args.get("days") or 7)
    except (TypeError, ValueError):
        days = 7
    return _calendar_text(platforms, _topics(args.get("topics")), days)


def register() -> dict:
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run,
    }


SKILL_FRONTMATTER = {
    'name': 'channel_management',
    'description': 'YouTube/Facebook/TikTok channel help: content calendar, posting checklist, replies, growth metrics.',
    'color': '#DC2626',
    'emoji': '📺',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'platform', 'topics', 'days', 'kind', 'current', 'previous', 'views', 'message'],
}
