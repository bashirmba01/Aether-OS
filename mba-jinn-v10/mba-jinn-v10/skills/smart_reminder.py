# MBA JINN skill — smart_reminder
"""Set Windows desktop notification reminders with timer alerts."""

import os
import shutil
import subprocess
import threading
import time
import ctypes

FIRED_REMINDERS: list[str] = []

SKILL_META = {
    "name": "smart_reminder",
    "description": (
        "Set a timed desktop popup reminder with audio alert for meetings, tasks, habits. "
        "Misal: '10 minute baad reminder lagao: call Bashir', 'aadhe ghante baad yaad dilao'. "
        "Args: minutes (number of minutes), message (reminder text)."
    ),
    "args": {
        "minutes": "Minutes to wait before triggering the alert (default 5).",
        "message": "The reminder note/message to display."
    }
}

def _trigger_popup(msg):
    FIRED_REMINDERS.append(msg)
    if os.name != "nt":
        if shutil.which("notify-send"):
            try:
                subprocess.run(["notify-send", "⏰ MBA Reminder Alert", msg], timeout=5)
                return True
            except Exception:
                return False
        return False
    # Beep alert
    try:
        import winsound
        winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
    except Exception:
        pass
        
    # Windows native MessageBox
    try:
        user32 = ctypes.windll.user32
        MB_TOPMOST = 0x00040000
        MB_ICONASTERISK = 0x00000040
        user32.MessageBoxW(0, msg, "⏰ MBA Reminder Alert", MB_TOPMOST | MB_ICONASTERISK)
    except Exception:
        pass

def _timer_worker(delay_seconds, message):
    time.sleep(delay_seconds)
    _trigger_popup(message)

def _run(args=None):
    args = args or {}
    msg = (args.get("message") or "Time to check your scheduled task!").strip()
    
    try:
        mins = float(args.get("minutes") if args.get("minutes") is not None else 5)
    except Exception:
        return "Reminder ke liye minutes number me dein (misal: 10)."
    if mins <= 0:
        return "Reminder ka waqt 0 se zyada hona chahiye (misal: 10 minute)."
    delay_sec = max(1, int(mins * 60))
    t = threading.Thread(target=_timer_worker, args=(delay_sec, msg), daemon=True)
    t.start()
    if os.name != "nt" and not shutil.which("notify-send"):
        return (f"⏰ Reminder set for {mins} minutes from now:\n' {msg} '\n"
                "(Note: is Linux machine par desktop popup ke liye notify-send nahi hai, "
                "is liye waqt par popup nahi aayega — reminder sirf record hoga.)")
    return f"⏰ Reminder set for {mins} minutes from now:\n' {msg} '\n(Jab waqt hoga to popup alert screen par aayega)."

def register():
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run
    }


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'smart_reminder',
    'description': "Set a timed desktop popup reminder with audio alert for meetings, tasks, habits. Misal: '10 minute baad reminder lagao: call Bashir', 'aadhe ghante...",
    'color': '#65A30D',
    'emoji': '🧮',
    'vibe': 'helpful, direct, plain-English',
    "services": ['minutes', 'message'],
}
