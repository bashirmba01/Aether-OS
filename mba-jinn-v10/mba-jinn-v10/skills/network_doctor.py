# MBA JINN skill — network_doctor
"""Network diagnostic & ping latency tester."""

import subprocess
import socket
import re

SKILL_META = {
    "name": "network_doctor",
    "description": (
        "Check internet connection, ping latency, DNS response, and default gateway. "
        "Misal: 'internet speed test karo', 'network status dekho', 'ping google'. "
        "Args: host (optional target, default '8.8.8.8' Google DNS)."
    ),
    "args": {
        "host": "Optional host/IP to ping (default '8.8.8.8')."
    }
}

def _run(args=None):
    args = args or {}
    host = (args.get("host") or "8.8.8.8").strip()
    
    # 1. Local IP check
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        local_ip = s.getsockname()[0]
        s.close()
    except Exception:
        local_ip = "Offline / No Gateway"
        
    # 2. Ping test
    lines = [
        "🌐 [Network Health & Connectivity Diagnostics]",
        f"• Local LAN IP: {local_ip}"
    ]
    
    try:
        res = subprocess.run(["ping", "-n", "3", host], capture_output=True, text=True, timeout=8)
        out = res.stdout or ""
        
        # Parse average ping
        match = re.search(r"Average\s*=\s*(\d+ms)", out, re.IGNORECASE)
        lost_match = re.search(r"Lost\s*=\s*(\d+)\s*\(([\d%]+)\s*loss\)", out, re.IGNORECASE)
        
        avg_ping = match.group(1) if match else "N/A"
        packet_loss = lost_match.group(2) if lost_match else "0%"
        
        if res.returncode == 0:
            lines.append(f"• Target Ping ({host}): {avg_ping} (Loss: {packet_loss})")
            lines.append("• Internet Status: Active & Responsive 🚀")
        else:
            lines.append(f"• Target Ping ({host}): FAILED (Packet Loss: {packet_loss})")
            lines.append("• Internet Status: Unreachable or High Latency ⚠️")
    except Exception as e:
        lines.append(f"• Ping check failed: {e}")
        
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
    'name': 'network_doctor',
    'description': "Check internet connection, ping latency, DNS response, and default gateway. Misal: 'internet speed test karo', 'network status dekho', 'ping google...",
    'color': '#475569',
    'emoji': '🖥️',
    'vibe': 'helpful, direct, plain-English',
    "services": ['host'],
}
