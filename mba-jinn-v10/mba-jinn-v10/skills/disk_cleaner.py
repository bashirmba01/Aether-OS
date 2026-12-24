# MBA JINN skill — disk_cleaner
"""Scan and clean Windows temporary junk files safely."""

import os
import shutil

SKILL_META = {
    "name": "disk_cleaner",
    "description": (
        "Scan and safely remove temporary junk files (%TEMP%, Windows temp) to reclaim disk space. "
        "Misal: 'temp files clean karo', 'junk files saaf karo', 'space free karo'. "
        "Args: dry_run ('true' to scan only, 'false' to delete, default 'true')."
    ),
    "args": {
        "dry_run": "Optional: 'true' (default, report only) or 'false' (actually delete)."
    }
}

def _run(args=None):
    args = args or {}
    dry_run = str(args.get("dry_run", "true")).lower() in ("true", "1", "yes")
    
    temp_dirs = [
        os.environ.get("TEMP"),
        os.environ.get("TMP"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Temp")
    ]
    
    scanned_dirs = set(d for d in temp_dirs if d and os.path.isdir(d))
    
    total_bytes = 0
    file_count = 0
    deleted_count = 0
    deleted_bytes = 0
    
    for t_dir in scanned_dirs:
        try:
            for root, dirs, files in os.walk(t_dir):
                for f in files:
                    fp = os.path.join(root, f)
                    try:
                        sz = os.path.getsize(fp)
                        total_bytes += sz
                        file_count += 1
                        if not dry_run:
                            try:
                                os.remove(fp)
                                deleted_count += 1
                                deleted_bytes += sz
                            except Exception:
                                pass
                    except Exception:
                        pass
        except Exception:
            pass
            
    mb_scanned = round(total_bytes / (1024 * 1024), 1)
    
    if dry_run:
        return (
            f"🔍 [Disk Junk Scan Completed — Simulation Mode]:\n"
            f"• Found Junk Files: {file_count} files\n"
            f"• Reclaimable Space: {mb_scanned} MB\n"
            f"• Target Directories: {', '.join(scanned_dirs)}\n"
            f"Tip: 'clean temp files dry_run=false' bol kar inhe delete karein."
        )
    else:
        mb_deleted = round(deleted_bytes / (1024 * 1024), 1)
        return (
            f"🧹 [Disk Cleanup Finished]:\n"
            f"• Successfully Removed: {deleted_count} junk files\n"
            f"• Space Reclaimed: {mb_deleted} MB\n"
            f"(Locked or active files were safely skipped)."
        )

def register():
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run
    }


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'disk_cleaner',
    'description': "Scan and safely remove temporary junk files (%TEMP%, Windows temp) to reclaim disk space. Misal: 'temp files clean karo', 'junk files saaf karo', '...",
    'color': '#D97706',
    'emoji': '🗂️',
    'vibe': 'helpful, direct, plain-English',
    "services": ['dry_run'],
}
