# MBA JINN skill — clip_studio_helper
"""Clip Studio Paint & Digital Art workspace helper."""

import os
import subprocess

SKILL_META = {
    "name": "clip_studio_helper",
    "description": (
        "Clip Studio Paint & Digital Art Assistant: canvas size presets, shortcut reference, "
        "layer organization guidelines, and CELSYS auto-backup recovery folder locator. "
        "Misal: 'Clip Studio canvas size batao', 'brush shortcuts kya hain?', 'Clip Studio open karo'. "
        "Args: query (topic or question), action ('shortcuts', 'presets', 'backup_path', 'launch')."
    ),
    "args": {
        "query": "Optional query or topic (e.g. 'webtoon', 'manga', 'shortcuts').",
        "action": "'shortcuts', 'presets', 'backup_path', or 'launch'."
    }
}

CANVAS_PRESETS = {
    "Webtoon / Vertical Scroll": "800 x 12800 px | 300 DPI | RGB (Standard Webtoon / Tapas)",
    "Manga Page (Print)": "A4 (210 x 297 mm) | 600 DPI | Monochrome / Grayscale (Standard Manga)",
    "Digital Illustration": "A4 (2480 x 3508 px) | 350 DPI | RGB (High-Res Portfolio Art)",
    "YouTube Thumbnail": "1920 x 1080 px | 72-150 DPI | 16:9 Landscape RGB",
    "Instagram / Square Art": "2048 x 2048 px | 300 DPI | 1:1 Square RGB",
    "Wallpaper 4K": "3840 x 2160 px | 300 DPI | 16:9 RGB"
}

HOTKEYS = [
    ("P", "Pen / Pencil Tool"),
    ("B", "Brush / Airbrush"),
    ("E", "Eraser Tool"),
    ("G", "Gradient / Paint Fill Bucket"),
    ("M", "Marquee Selection Tool"),
    ("Alt + Click", "Eyedropper / Color Picker"),
    ("[ and ]", "Decrease / Increase Brush Size"),
    ("Ctrl + Z", "Undo"),
    ("Ctrl + Y", "Redo"),
    ("Space + Drag", "Pan Canvas (Hand tool)"),
    ("R + Drag", "Rotate Canvas smoothly"),
    ("H", "Flip Canvas Horizontally (Check Anatomy)"),
    ("Ctrl + Shift + N", "New Raster Layer")
]

def _run(args=None):
    args = args or {}
    action = (args.get("action") or "presets").lower().strip()
    query = (args.get("query") or "").lower().strip()
    
    if action == "launch" or "open" in query or "launch" in query:
        possible_paths = [
            r"C:\Program Files\CELSYS\CLIP STUDIO 1.5\CLIP STUDIO PAINT\CLIPStudioPaint.exe",
            r"C:\Program Files\CELSYS\CLIP STUDIO 1.5\CLIP STUDIO\CLIPStudio.exe",
            r"C:\Program Files\CELSYS\CLIP STUDIO PAINT\CLIPStudioPaint.exe"
        ]
        for p in possible_paths:
            if os.path.exists(p):
                try:
                    os.startfile(p)
                    return f"🎨 Clip Studio Paint launch ho raha hai: {p}"
                except Exception as e:
                    return f"Launch error: {e}"
        return "Clip Studio Paint default path par nahi mila. Settings me custom path specify karein."

    if action == "backup_path" or "backup" in query or "recover" in query:
        docs = os.path.join(os.path.expanduser("~"), "Documents", "CELSYS", "ClipStudioPaintData")
        appdata = os.path.join(os.environ.get("APPDATA", ""), "CELSYS", "CLIPStudioPaintData")
        found = []
        for p in (docs, appdata):
            if os.path.exists(p):
                found.append(p)
        if found:
            return (
                f"🛡️ [Clip Studio Auto-Recovery & Backup Locations]:\n"
                f"• {found[0]}\n"
                f"(Agar file crash hui ho, to is folder mein recent .clip backup mil sakta hai)."
            )
        return f"CELSYS auto-backup default path: {docs}"

    if action == "shortcuts" or "shortcut" in query or "keys" in query or "brush" in query:
        lines = ["🎨 [Clip Studio Paint Essential Hotkeys]:"]
        for key, desc in HOTKEYS:
            lines.append(f"• {key.ljust(18)} : {desc}")
        lines.append("\nTip: Press 'H' frequently to flip canvas horizontally and check facial proportions!")
        return "\n".join(lines)

    # Default: presets
    lines = ["📐 [Recommended Clip Studio Canvas Dimension Presets]:"]
    for title, spec in CANVAS_PRESETS.items():
        lines.append(f"• {title}:\n  {spec}")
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
    'name': 'clip_studio_helper',
    'description': 'Clip Studio Paint & Digital Art Assistant: canvas size presets, shortcut reference, layer organization guidelines, and CELSYS auto-backup recovery...',
    'color': '#0891B2',
    'emoji': '🖼️',
    'vibe': 'helpful, direct, plain-English',
    "services": ['query', 'action'],
}
