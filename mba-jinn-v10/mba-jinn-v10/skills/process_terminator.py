# MBA JINN skill — process_terminator
"""Find and safely kill hanging or unwanted processes."""

import os
import subprocess

SKILL_META = {
    "name": "process_terminator",
    "description": (
        "Find and safely terminate stuck, frozen, or background applications by name "
        "(e.g. chrome, node, python, taskmgr, notepad). "
        "Misal: 'chrome close kardo', 'hanging process kill karo'. "
        "Args: name (process name like 'chrome.exe' or 'notepad'), force ('true'/'false')."
    ),
    "args": {
        "name": "Name of the process to terminate (e.g. 'notepad', 'chrome.exe').",
        "force": "Optional: 'true' to force kill (/F), default 'false'."
    }
}

PROTECTED_PROCESSES = {
    "explorer.exe", "svchost.exe", "system", "csrss.exe", "smss.exe",
    "services.exe", "lsass.exe", "winlogon.exe",
    # Linux core processes
    "systemd", "init", "kthreadd", "sshd",
}

def _run(args=None):
    args = args or {}
    name = (args.get("name") or "").strip().lower()
    force = str(args.get("force", "false")).lower() in ("true", "1", "yes")
    
    if not name:
        return "Process ka naam batayein jisko band karna hai (e.g. 'notepad', 'chrome')."
    if any(c in name for c in "/\\*?|;&$`"):
        return f"⚠️ Security Block: '{name}' valid process naam nahi hai."

    if not name.endswith(".exe"):
        exe_name = name + ".exe"
    else:
        exe_name = name
        
    if exe_name in PROTECTED_PROCESSES or name in PROTECTED_PROCESSES:
        return f"⚠️ Security Block: '{name}' core system process hai; isko terminate nahi kiya ja sakta."

    if os.name != "nt":
        # Linux: exact-name match only (pkill -x), never a pattern kill.
        import shutil as _sh
        if not _sh.which("pkill"):
            return "Process terminate nahi ho saka: is Linux machine par pkill available nahi."
        cmd = ["pkill", "-9" if force else "-TERM", "-x", name]
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        except Exception as e:
            return f"Process terminate karne mein error: {e}"
        if res.returncode == 0:
            return f"✅ '{name}' ko kamyabi se close kar diya gaya hai."
        if res.returncode == 1:
            return f"ℹ️ '{name}' is waqt chal nahi raha (no active process found)."
        return f"⚠️ pkill response for '{name}': {(res.stdout or res.stderr or '').strip()}"

    cmd = ["taskkill"]
    if force:
        cmd.append("/F")
    cmd.extend(["/IM", exe_name, "/T"])
    
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        out = (res.stdout or res.stderr or "").strip()
        if res.returncode == 0:
            return f"✅ '{exe_name}' ko kamyabi se close kar diya gaya hai.\n{out}"
        elif "not found" in out.lower() or "nahi mila" in out.lower():
            return f"ℹ️ '{exe_name}' is waqt chal nahi raha (no active process found)."
        else:
            return f"⚠️ Taskkill response for '{exe_name}': {out}"
    except Exception as e:
        return f"Process terminate karne mein error: {e}"

def register():
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run
    }


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'process_terminator',
    'description': "Find and safely terminate stuck, frozen, or background applications by name (e.g. chrome, node, python, taskmgr, notepad). Misal: 'chrome close kar...",
    'color': '#475569',
    'emoji': '🖥️',
    'vibe': 'helpful, direct, plain-English',
    "services": ['name', 'force'],
}
