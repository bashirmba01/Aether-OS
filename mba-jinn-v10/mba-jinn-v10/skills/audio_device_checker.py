# MBA JINN skill — audio_device_checker
"""Inspect Windows audio input/output devices and default endpoint."""

import subprocess

SKILL_META = {
    "name": "audio_device_checker",
    "description": (
        "Check audio input (microphones) and output (speakers/headphones) devices on PC. "
        "Misal: 'mic check karo', 'audio devices list karo', 'speaker status'. "
        "Args: action ('list', 'status')."
    ),
    "args": {
        "action": "'list' (default) or 'status'."
    }
}

def _run(args=None):
    args = args or {}
    
    # Use PowerShell Get-PnpDevice or WMIC for sound devices
    cmd = [
        "powershell", "-NoProfile", "-Command",
        "Get-CimInstance Win32_SoundDevice | Select-Object Name, Status, Manufacturer | Format-List"
    ]
    
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=8)
        out = res.stdout.strip()
        if res.returncode == 0 and out:
            return f"🔊 [Windows Audio & Sound Devices]:\n\n{out}"
        else:
            return "Audio devices inspect nahi ho sakein."
    except Exception as e:
        return f"Audio device check failed: {e}"

def register():
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run
    }


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'audio_device_checker',
    'description': "Check audio input (microphones) and output (speakers/headphones) devices on PC. Misal: 'mic check karo', 'audio devices list karo', 'speaker status...",
    'color': '#475569',
    'emoji': '🖥️',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action'],
}
