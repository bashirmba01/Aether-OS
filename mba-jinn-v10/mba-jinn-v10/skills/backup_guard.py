# MBA JINN skill — Backup Guard: zaroori folders ka versioned auto-backup ("muhafiz").
"""Thin wrapper — asal logic ``core/backup.py`` me hai."""

SKILL_META = {
    "name": "backup_guard",
    "description": (
        "Backup Guard — zaroori folders ka versioned backup (sirf copies, source ko "
        "kabhi haath nahi). Actions: 'now' (\"backup lo\"), 'status' (\"backup ka haal "
        "batao\"), 'list', 'restore' (name_or_stamp + dest + confirmed — \"backup wapas "
        "lao\"; confirmed=true SIRF user ke 'haan wapas lao' ke baad), "
        "'schedule' (roz raat 2 baje ka job). Config: backup.folders, "
        "backup.destination (default ~/MBA-JINN-Backups), backup.keep_versions (7)."
    ),
    "args": {
        "action": "now | status | list | restore | schedule",
        "name": "(restore) backup ka naam ya timestamp",
        "dest": "(restore) kahan wapas likhna hai",
        "confirmed": "(restore) true sirf user ke 'haan wapas lao' ke baad",
    },
}


def _run(args):
    from core import backup as b
    from core.config import load_config

    try:
        cfg = load_config()
    except Exception as exc:
        return f"Config load nahi hui: {exc}"
    args = args or {}
    action = (args.get("action") or "status").strip().lower()
    confirmed = str(args.get("confirmed", "")).lower() in ("true", "1", "yes", "haan")
    if action == "now":
        return b.backup_now(cfg)
    if action == "list":
        return b.list_backups(cfg)
    if action == "restore":
        return b.restore(args.get("name", ""), args.get("dest", ""), cfg,
                         confirmed=confirmed)
    if action == "schedule":
        return b.register_scheduler_tasks(cfg)
    return b.backup_status(cfg)


def register():
    return {"name": SKILL_META["name"], "description": SKILL_META["description"],
            "args": SKILL_META["args"], "run": _run}


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'backup_guard',
    'description': 'Backup Guard — zaroori folders ka versioned backup (sirf copies, source ko kabhi haath nahi). Actions: \'now\' ("backup lo"), \'status\' ("backup ka ha...',
    'color': '#059669',
    'emoji': '🛡️',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'name', 'dest', 'confirmed'],
}
