# MBA JINN skill — file_organizer
"""Auto-organize messy folders into categorized subfolders."""

import os
import shutil

SKILL_META = {
    "name": "file_organizer",
    "description": (
        "Messy folder (jaise Downloads ya Desktop) ko neat categories me organize karo: "
        "Images, Documents, Videos, Audio, Archives, Installers. "
        "Misal: 'Downloads folder organize kardo', 'Desktop clean karo'. "
        "Args: folder (optional path, default Downloads), simulate ('true'/'false')."
    ),
    "args": {
        "folder": "Folder path to organize. Default: user's Downloads folder.",
        "simulate": "'true' to preview without moving files, 'false' to move."
    }
}

CATEGORIES = {
    "Images": [".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".svg", ".ico", ".psd", ".clip"],
    "Documents": [".pdf", ".docx", ".doc", ".txt", ".xlsx", ".xls", ".pptx", ".ppt", ".csv", ".md"],
    "Videos": [".mp4", ".mkv", ".mov", ".avi", ".webm", ".flv"],
    "Audio": [".mp3", ".wav", ".aac", ".flac", ".ogg", ".m4a"],
    "Archives": [".zip", ".rar", ".7z", ".tar", ".gz", ".bz2"],
    "Installers": [".exe", ".msi", ".iso", ".bat", ".cmd"]
}

def _run(args=None):
    args = args or {}
    folder = args.get("folder") or os.path.join(os.path.expanduser("~"), "Downloads")
    simulate = str(args.get("simulate", "false")).lower() in ("true", "1", "yes")
    
    if not os.path.isdir(folder):
        return f"Error: Folder nahi mila: {folder}"
        
    counts = {}
    moved = []
    errors = []

    try:
        entries = os.listdir(folder)
    except Exception as e:
        return f"Folder read error: {e}"

    for item in entries:
        full_path = os.path.join(folder, item)
        if not os.path.isfile(full_path):
            continue

        ext = os.path.splitext(item)[1].lower()
        if not ext:
            continue

        target_cat = "Others"
        for cat, ext_list in CATEGORIES.items():
            if ext in ext_list:
                target_cat = cat
                break

        target_dir = os.path.join(folder, target_cat)
        if simulate:
            counts[target_cat] = counts.get(target_cat, 0) + 1
            moved.append(f"{item} -> {target_cat}")
            continue
        try:
            os.makedirs(target_dir, exist_ok=True)
            dest_path = os.path.join(target_dir, item)
            if os.path.exists(dest_path):
                # Collision: never silently skip (that left loose files while
                # reporting "already organized") and never overwrite — rename
                # to "name (1).ext", "name (2).ext", ...
                stem, suffix = os.path.splitext(item)
                n = 1
                while os.path.exists(dest_path):
                    dest_path = os.path.join(target_dir, f"{stem} ({n}){suffix}")
                    n += 1
            shutil.move(full_path, dest_path)
            counts[target_cat] = counts.get(target_cat, 0) + 1
            moved.append(f"{item} -> {target_cat}/{os.path.basename(dest_path)}")
        except Exception as exc:
            errors.append(f"{item}: {exc}")

    if not moved and not errors:
        return f"📁 Folder '{folder}' pehle se organized hai; koi loose files nahi mili."

    mode_text = "[Simulate / Preview Only]" if simulate else "[Files Moved Successfully]"
    summary = "\n".join([f"• {cat}: {n} files" for cat, n in counts.items()])
    out = (
        f"🧹 {mode_text} for '{folder}':\n"
        f"Total Organized: {len(moved)} files\n"
        f"{summary}\n"
        f"(Folder neatly sorted into subdirectories)."
    )
    if errors:
        out += f"\n⚠️ {len(errors)} file(s) move nahi ho sakin:\n" + "\n".join(
            f"• {e}" for e in errors)
    return out

def register():
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run
    }


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'file_organizer',
    'description': "Messy folder (jaise Downloads ya Desktop) ko neat categories me organize karo: Images, Documents, Videos, Audio, Archives, Installers. Misal: 'Down...",
    'color': '#D97706',
    'emoji': '🗂️',
    'vibe': 'helpful, direct, plain-English',
    "services": ['folder', 'simulate'],
}
