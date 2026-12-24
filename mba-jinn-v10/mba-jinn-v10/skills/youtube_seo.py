# MBA JINN skill — YouTube autopilot: SEO + upload + stats.
"""Thin wrapper — asal logic ``core/youtube.py`` me hai."""

SKILL_META = {
    "name": "youtube_seo",
    "description": (
        "YouTube channel: SEO aur upload. Actions: 'latest' (nayi video ki info), "
        "'seo' (video_id ya khaali=latest → SEO diff; confirmed=true par live update), "
        "'upload' (file, title?, description?, tags?, privacy), 'stats' (channel khulasa). "
        "'seo' PEHLI dafa confirmed=false (ya baghair) call karo — wo before/after diff "
        "dega; user ke 'haan update karo' ke BAAD dobara confirmed=true ke saath call karo. "
        "Setup: Google Cloud me YouTube Data API + OAuth (guide README me) — ek dafa ka kaam. "
        "Misal: 'meri last video ka SEO karo', 'channel kaisa chal raha hai'."
    ),
    "args": {
        "action": "latest | seo | upload | stats",
        "video_id": "(seo, optional) khaali ho to latest video",
        "confirmed": "(seo) true sirf user ke 'haan update karo' ke baad",
        "file": "(upload) video file ka path",
        "title": "(upload, optional) khaali ho to auto-generate",
        "description": "(upload, optional)",
        "tags": "(upload, optional) comma-separated",
        "privacy": "(upload, optional) unlisted | private | public, default unlisted",
    },
}


def _run(args):
    from core import youtube as yt
    from core.config import load_config

    try:
        cfg = load_config()
    except Exception as exc:
        return f"Config load nahi hui: {exc}"
    args = args or {}
    action = (args.get("action") or "").strip()

    if action == "latest":
        try:
            v = yt.latest_video(cfg)
        except RuntimeError as exc:
            return str(exc)
        if not v.get("ok"):
            return v.get("error", "Video nahi mili.")
        return (f"📺 Latest video:\nTitle: {v['title']}\n{v['url']}\n"
                f"Published: {v['published_at']}\nTags: {', '.join(v['tags'][:8])}")
    if action == "seo":
        confirmed = str(args.get("confirmed", "")).lower() in ("true", "1", "yes", "haan")
        try:
            return yt.seo_optimize(args.get("video_id", "") or "", cfg,
                                   llm=None, confirmed=confirmed)
        except RuntimeError as exc:
            return str(exc)
    if action == "upload":
        try:
            return yt.upload_video(args.get("file", ""), cfg, llm=None,
                                   title=args.get("title", ""),
                                   description=args.get("description", ""),
                                   tags=args.get("tags", ""),
                                   privacy=args.get("privacy", "unlisted") or "unlisted")
        except RuntimeError as exc:
            return str(exc)
    if action == "stats":
        try:
            return yt.channel_stats(cfg)
        except RuntimeError as exc:
            return str(exc)
    return "Action samajh nahi aya. Ek chuno: latest, seo, upload, stats."


def register():
    return {"name": SKILL_META["name"], "description": SKILL_META["description"],
            "args": SKILL_META["args"], "run": _run}


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'youtube_seo',
    'description': "YouTube channel: SEO aur upload. Actions: 'latest' (nayi video ki info), 'seo' (video_id ya khaali=latest → SEO diff; confirmed=true par live updat...",
    'color': '#0EA5E9',
    'emoji': '🔍',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'video_id', 'confirmed', 'file', 'title', 'description', 'tags', 'privacy'],
}
