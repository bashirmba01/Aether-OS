# MBA JINN skill — Computer Memory: activity watcher (local only).
"""Thin wrapper — asal logic ``core/watcher.py`` me hai."""

SKILL_META = {
    "name": "computer_watcher",
    "description": (
        "Computer activity watcher (LOCAL only, koi cloud upload nahi). "
        "Actions: 'status' (watcher on/off, paused?, kitne events), "
        "'pause' (\"nazar band karo\" — logging roko, persisted), "
        "'resume' (\"nazar chalu karo\"), 'recent' (n: aakhri events dekho), "
        "'purge' (purana data delete). Exclude list (bank/easypaisa/jazzcash/"
        "password) kabhi log nahi hoti. Misal: 'nazar band karo', "
        "'watcher status batao'."
    ),
    "args": {
        "action": "status | pause | resume | recent | purge",
        "n": "(recent) kitne events, default 20",
    },
}


def _run(args):
    from core import watcher as w
    from core.config import load_config

    try:
        cfg = load_config()
    except Exception as exc:
        return f"Config load nahi hui: {exc}"
    args = args or {}
    action = (args.get("action") or "status").strip().lower()
    if action == "pause":
        return w.pause_watcher(cfg)
    if action == "resume":
        return w.resume_watcher(cfg)
    if action == "purge":
        n = w.Watcher(cfg).purge()
        return f"{n} purane events delete kar diye."
    if action == "recent":
        try:
            n = int(args.get("n", 20))
        except (TypeError, ValueError):
            n = 20
        rows = w.Watcher(cfg).recent(n)
        if not rows:
            return "Koi activity log nahi (watcher.enabled: true karo)."
        lines = [f"{r['ts'][11:16]} [{r['kind']}] {r['app']} — {r['title'][:60]}"
                 for r in rows]
        return "\n".join(lines)
    return w.watcher_status(cfg)


def register():
    return {"name": SKILL_META["name"], "description": SKILL_META["description"],
            "args": SKILL_META["args"], "run": _run}


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'watcher',
    'description': 'Computer activity watcher (LOCAL only, koi cloud upload nahi). Actions: \'status\' (watcher on/off, paused?, kitne events), \'pause\' ("nazar band karo...',
    'color': '#475569',
    'emoji': '🖥️',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'n'],
}
