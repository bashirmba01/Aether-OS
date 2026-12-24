# MBA JINN skill — archive_compressor
"""Compress files/folders into ZIP archives or extract them."""

import os
import zipfile
import shutil

SKILL_META = {
    "name": "archive_compressor",
    "description": (
        "Zip files/folders into compressed archives, or unzip/extract existing archives. "
        "Misal: 'is folder ko zip karo', 'archive extract karo'. "
        "Args: action ('zip' / 'unzip'), source (path), destination (optional output path)."
    ),
    "args": {
        "action": "'zip' to compress, 'unzip' to extract.",
        "source": "Path to folder/file to zip, or zip file to extract.",
        "destination": "Optional output path."
    }
}

def _run(args=None):
    args = args or {}
    action = (args.get("action") or "zip").lower().strip()
    source = (args.get("source") or "").strip().strip('"').strip("'")
    dest = (args.get("destination") or "").strip().strip('"').strip("'")
    
    if not source:
        return "Source file ya folder ka path batayein."
        
    if not os.path.exists(source):
        return f"Path nahi mila: {source}"
        
    if action == "zip":
        if not dest:
            dest = source.rstrip("\\/") + ".zip"
        try:
            with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
                if os.path.isdir(source):
                    for root, _, files in os.walk(source):
                        for f in files:
                            p = os.path.join(root, f)
                            arcname = os.path.relpath(p, source)
                            z.write(p, arcname)
                else:
                    z.write(source, os.path.basename(source))
            sz = round(os.path.getsize(dest) / (1024 * 1024), 2)
            return f"✅ Archive created successfully:\n• Path: {dest}\n• Size: {sz} MB"
        except Exception as e:
            return f"Zip compress karne mein error: {e}"
            
    elif action == "unzip":
        if not zipfile.is_zipfile(source):
            return f"Error: '{source}' valid ZIP archive nahi hai."
        if not dest:
            dest = os.path.splitext(source)[0]
        try:
            os.makedirs(dest, exist_ok=True)
            with zipfile.ZipFile(source, "r") as z:
                z.extractall(dest)
            count = len(os.listdir(dest))
            return f"✅ Extracted successfully:\n• Destination: {dest}\n• Extracted Items: {count}"
        except Exception as e:
            return f"Zip extract karne mein error: {e}"
            
    return "Action 'zip' ya 'unzip' specify karein."

def register():
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run
    }


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'archive_compressor',
    'description': "Zip files/folders into compressed archives, or unzip/extract existing archives. Misal: 'is folder ko zip karo', 'archive extract karo'. Args: actio...",
    'color': '#D97706',
    'emoji': '🗂️',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'source', 'destination'],
}
