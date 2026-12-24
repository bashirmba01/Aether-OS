# MBA JINN skill — duplicate_finder
"""Find duplicate files in any folder by content hash."""

import os
import hashlib

SKILL_META = {
    "name": "duplicate_finder",
    "description": (
        "Scan any folder to find identical duplicate files by SHA-256 content hashes. "
        "Misal: 'Downloads mein duplicate files dhoondo', 'duplicate pictures scan karo'. "
        "Args: folder (path to scan, default Downloads), min_size_kb (default 100 KB)."
    ),
    "args": {
        "folder": "Directory path to scan (default Downloads).",
        "min_size_kb": "Minimum file size in KB to consider (default 100)."
    }
}

def _hash_file(path, block_size=65536):
    hasher = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            buf = f.read(block_size)
            while len(buf) > 0:
                hasher.update(buf)
                buf = f.read(block_size)
        return hasher.hexdigest()
    except Exception:
        return None

def _run(args=None):
    args = args or {}
    folder = (args.get("folder") or os.path.join(os.path.expanduser("~"), "Downloads")).strip('"').strip("'")
    
    if not os.path.isdir(folder):
        return f"Directory nahi mili: {folder}"
        
    try:
        min_bytes = int(args.get("min_size_kb") or 100) * 1024
    except Exception:
        min_bytes = 100 * 1024
        
    by_size = {}
    total_files = 0
    
    for root, _, files in os.walk(folder):
        for f in files:
            fp = os.path.join(root, f)
            try:
                sz = os.path.getsize(fp)
                if sz >= min_bytes:
                    total_files += 1
                    by_size.setdefault(sz, []).append(fp)
            except Exception:
                pass
                
    # Now check hashes for items with same size
    duplicates = {}
    for sz, paths in by_size.items():
        if len(paths) > 1:
            for p in paths:
                h = _hash_file(p)
                if h:
                    duplicates.setdefault(h, []).append(p)
                    
    real_dupes = {h: p_list for h, p_list in duplicates.items() if len(p_list) > 1}
    
    if not real_dupes:
        return f"✨ Folder '{folder}' mein koi duplicate files nahi mili (Scanned {total_files} files)."
        
    lines = [f"🔍 [Found {len(real_dupes)} Duplicate File Groups in '{folder}']:\n"]
    for i, (h, p_list) in enumerate(list(real_dupes.items())[:6], 1):
        sz_mb = round(os.path.getsize(p_list[0]) / (1024 * 1024), 2)
        lines.append(f"Group #{i} ({sz_mb} MB):")
        for p in p_list:
            lines.append(f"  • {p}")
            
    return "\n".join(lines)

def register():
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run
    }


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'duplicate_finder',
    'description': "Scan any folder to find identical duplicate files by SHA-256 content hashes. Misal: 'Downloads mein duplicate files dhoondo', 'duplicate pictures s...",
    'color': '#D97706',
    'emoji': '🗂️',
    'vibe': 'helpful, direct, plain-English',
    "services": ['folder', 'min_size_kb'],
}
