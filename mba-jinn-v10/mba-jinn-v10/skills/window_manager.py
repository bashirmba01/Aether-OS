# MBA JINN skill — window_manager
"""Windows window controller — minimize all, bring to front, list open windows."""

import ctypes

SKILL_META = {
    "name": "window_manager",
    "description": (
        "Control open Windows application windows: minimize all, show desktop, focus window by title. "
        "Misal: 'show desktop', 'minimize all windows', 'bring Chrome to front'. "
        "Args: action ('show_desktop', 'focus', 'list'), title (window title for 'focus')."
    ),
    "args": {
        "action": "'show_desktop', 'focus', or 'list'.",
        "title": "Title substring of the window to bring to front (for 'focus')."
    }
}

def _run(args=None):
    args = args or {}
    action = (args.get("action") or "show_desktop").lower().strip()
    target_title = (args.get("title") or "").strip().lower()
    
    user32 = ctypes.windll.user32
    
    if action in ("show_desktop", "minimize_all"):
        # Minimize all: PostMessage to Shell window or simulate Win+D
        try:
            import win32gui
            import win32con
            win32gui.SendMessage(win32gui.FindWindow("Shell_TrayWnd", None), win32con.WM_COMMAND, 419, 0)
            return "🖥️ Desktop view restored (All windows minimized)."
        except Exception:
            # Fallback using keybd_event: Win+D
            VK_LWIN = 0x5B
            VK_D = 0x44
            KEYEVENTF_KEYUP = 0x0002
            user32.keybd_event(VK_LWIN, 0, 0, 0)
            user32.keybd_event(VK_D, 0, 0, 0)
            user32.keybd_event(VK_D, 0, KEYEVENTF_KEYUP, 0)
            user32.keybd_event(VK_LWIN, 0, KEYEVENTF_KEYUP, 0)
            return "🖥️ Show Desktop triggered."
            
    # List or Focus
    windows = []
    
    def enum_cb(hwnd, extra):
        if user32.IsWindowVisible(hwnd):
            length = user32.GetWindowTextLengthW(hwnd)
            if length > 0:
                buff = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buff, length + 1)
                title = buff.value
                if title and title not in ("Program Manager", "Settings", "Default IME"):
                    windows.append((hwnd, title))
        return True
        
    EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    user32.EnumWindows(EnumWindowsProc(enum_cb), 0)
    
    if action == "focus":
        if not target_title:
            return "Focus karne ke liye window title batayein (e.g. title='chrome')."
        found = False
        for hwnd, title in windows:
            if target_title in title.lower():
                user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                user32.SetForegroundWindow(hwnd)
                found = True
                return f"🔍 Focused window: '{title}'"
        return f"Window matching '{target_title}' nahi mili."
        
    # Default: list
    lines = ["🪟 [Open Application Windows]:"]
    for _, t in windows[:12]:
        lines.append(f"• {t}")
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
    'name': 'window_manager',
    'description': "Control open Windows application windows: minimize all, show desktop, focus window by title. Misal: 'show desktop', 'minimize all windows', 'bring...",
    'color': '#475569',
    'emoji': '🖥️',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'title'],
}
