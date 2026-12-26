# MBA JINN skill — clipboard_manager
"""Windows clipboard reader, cleaner, and inspector."""

import ctypes
import os

SKILL_META = {
    "name": "clipboard_manager",
    "description": (
        "Inspect and manage Windows clipboard: read text, clean whitespace, count words, or set text. "
        "Misal: 'clipboard par kya hai?', 'clipboard clean karo', 'clipboard word count'. "
        "Args: action ('read', 'clean', 'word_count', 'set'), text (optional string to set)."
    ),
    "args": {
        "action": "Action to perform: 'read' (default), 'clean', 'word_count', 'set'.",
        "text": "Text to write into clipboard if action is 'set'."
    }
}

CF_UNICODETEXT = 13

def _get_clipboard_text():
    if os.name != "nt":
        from core import desktop_skills as _ds
        res = _ds.get_clipboard()
        if not res.get("ok"):
            raise RuntimeError(res.get("result") or "Clipboard unavailable.")
        return res.get("text") or ""
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    
    if not user32.OpenClipboard(0):
        return ""
    try:
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return ""
        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            return ""
        try:
            return ctypes.c_wchar_p(ptr).value or ""
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()

def _set_clipboard_text(text):
    if os.name != "nt":
        from core import desktop_skills as _ds
        return bool(_ds.set_clipboard(text).get("ok"))
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    
    if not user32.OpenClipboard(0):
        return False
    try:
        user32.EmptyClipboard()
        data = text.encode("utf-16le") + b"\x00\x00"
        handle = kernel32.GlobalAlloc(0x0002, len(data))
        if not handle:
            return False
        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            return False
        try:
            ctypes.memmove(ptr, data, len(data))
        finally:
            kernel32.GlobalUnlock(handle)
        user32.SetClipboardData(CF_UNICODETEXT, handle)
        return True
    finally:
        user32.CloseClipboard()

def _run(args=None):
    args = args or {}
    action = (args.get("action") or "read").lower().strip()
    new_text = args.get("text") or ""
    
    if action == "set":
        if not new_text:
            return "Set karne ke liye text provide karein."
        ok = _set_clipboard_text(new_text)
        return "✅ Clipboard text set successfully." if ok else "Clipboard set nahi ho saka (Linux par wl-clipboard/xclip chahiye)."
        
    try:
        current = _get_clipboard_text()
    except RuntimeError as exc:
        return f"📋 {exc}"
    if not current:
        return "📋 Clipboard is currently empty (koi text copy nahi hai)."
        
    if action == "word_count":
        words = len(current.split())
        chars = len(current)
        lines = len(current.splitlines())
        return (
            f"📊 [Clipboard Metrics]:\n"
            f"• Characters: {chars}\n"
            f"• Words: {words}\n"
            f"• Lines: {lines}\n"
            f"• Snippet: {current[:150]}..."
        )
        
    if action == "clean":
        # Strip extraneous whitespace, carriage returns, trailing spaces
        cleaned = "\n".join([line.strip() for line in current.splitlines() if line.strip()])
        _set_clipboard_text(cleaned)
        return f"🧹 Clipboard cleaned & reformatted ({len(cleaned)} chars)."
        
    # Default: read
    preview = current[:1000] + ("\n[...truncated]" if len(current) > 1000 else "")
    return f"📋 [Current Clipboard Content]:\n{preview}"

def register():
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run
    }


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'clipboard_manager',
    'description': "Inspect and manage Windows clipboard: read text, clean whitespace, count words, or set text. Misal: 'clipboard par kya hai?', 'clipboard clean karo...",
    'color': '#0891B2',
    'emoji': '🖼️',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'text'],
}
