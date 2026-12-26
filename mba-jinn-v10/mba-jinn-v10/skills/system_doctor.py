# MBA JINN skill — system_doctor
"""PC health & performance monitor — CPU, RAM, Disk, Battery, and Top Processes."""

import os
import sys

SKILL_META = {
    "name": "system_doctor",
    "description": (
        "PC health & performance monitor — CPU usage, RAM utilization, Disk space, "
        "Battery percentage, and top memory-hogging processes. "
        "Misal: 'PC ki health check karo', 'RAM kitni free hai?', 'top processes dekho'. "
        "Args: action ('check_all', 'cpu', 'ram', 'disk', 'top_processes')."
    ),
    "args": {
        "action": "Optional action: 'check_all' (default), 'cpu', 'ram', 'disk', 'top_processes'."
    }
}

def _run(args=None):
    args = args or {}
    action = (args.get("action") or "check_all").lower().strip()
    root = "C:\\" if os.name == "nt" else "/"

    try:
        import psutil
    except ImportError:
        psutil = None

    if psutil is None:
        # Stdlib-only fallback (works on Linux via /proc; Windows via ctypes).
        import shutil
        lines = ["💻 [PC Health & Performance Status]"]
        if os.name == "nt":
            import ctypes
            class _MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]
            mem = _MEMORYSTATUSEX()
            mem.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem))
            total_ram = round(mem.ullTotalPhys / (1024**3), 1)
            avail_ram = round(mem.ullAvailPhys / (1024**3), 1)
            lines.append(f"• RAM Usage: {mem.dwMemoryLoad}% (Free: {avail_ram} GB / Total: {total_ram} GB)")
        else:
            try:
                info = {}
                with open("/proc/meminfo", encoding="utf-8") as fh:
                    for line in fh:
                        k, _, v = line.partition(":")
                        if v.strip():
                            info[k] = int(v.split()[0])
                total_gb = round(info.get("MemTotal", 0) / (1024**2), 1)
                avail_gb = round(info.get("MemAvailable", 0) / (1024**2), 1)
                pct = round((1 - avail_gb / total_gb) * 100) if total_gb else 0
                lines.append(f"• RAM Usage: {pct}% (Free: {avail_gb} GB / Total: {total_gb} GB)")
            except Exception as exc:
                lines.append(f"• RAM: maloom nahi ho saka ({exc})")
            try:
                lines.append(f"• CPU: {os.cpu_count()} logical cores, load avg {os.getloadavg()[0]:.2f}")
            except Exception:
                pass
        try:
            total, used, free = shutil.disk_usage(root)
            lines.append(f"• Disk ({root}): {round(used/(1024**3),1)} GB used of "
                         f"{round(total/(1024**3),1)} GB ({round(free/(1024**3),1)} GB free)")
        except Exception as exc:
            lines.append(f"• Disk: maloom nahi ho saka ({exc})")
        if action in ("check_all", "top_processes") and os.name != "nt":
            procs = []
            try:
                for pid in os.listdir("/proc"):
                    if not pid.isdigit():
                        continue
                    try:
                        with open(f"/proc/{pid}/status", encoding="utf-8") as fh:
                            name = rss_kb = None
                            for line in fh:
                                if line.startswith("Name:"):
                                    name = line.split(":", 1)[1].strip()
                                elif line.startswith("VmRSS:"):
                                    rss_kb = int(line.split()[1])
                        if name and rss_kb:
                            procs.append((name, rss_kb / 1024))
                    except Exception:
                        continue
            except Exception:
                pass
            if procs:
                procs.sort(key=lambda x: x[1], reverse=True)
                lines.append("\n🔥 [Top Memory-Consuming Processes]:")
                for name, mem_mb in procs[:5]:
                    lines.append(f"  - {name}: {round(mem_mb, 1)} MB")
        return "\n".join(lines)

    lines = ["💻 [PC Health & Performance Status]"]
    if action in ("check_all", "cpu"):
        cpu_pct = psutil.cpu_percent(interval=0.2)
        cpu_count = psutil.cpu_count(logical=True)
        lines.append(f"• CPU Usage: {cpu_pct}% ({cpu_count} logical cores)")
    if action in ("check_all", "ram"):
        vm = psutil.virtual_memory()
        total_gb = round(vm.total / (1024**3), 1)
        used_gb = round(vm.used / (1024**3), 1)
        avail_gb = round(vm.available / (1024**3), 1)
        lines.append(f"• RAM Usage: {vm.percent}% (Used: {used_gb} GB / Total: {total_gb} GB, Free: {avail_gb} GB)")
    if action in ("check_all", "disk"):
        import shutil
        total, used, free = shutil.disk_usage(root)
        lines.append(f"• System Drive ({root}): {round(used/(1024**3), 1)} GB used of {round(total/(1024**3), 1)} GB ({round(free/(1024**3), 1)} GB free)")
    if action in ("check_all", "battery"):
        battery = psutil.sensors_battery()
        if battery:
            plugged = "Plugged in ⚡" if battery.power_plugged else "Running on Battery 🔋"
            lines.append(f"• Battery: {battery.percent}% ({plugged})")
    if action in ("check_all", "top_processes"):
        lines.append("\n🔥 [Top Memory-Consuming Processes]:")
        procs = []
        for p in psutil.process_iter(['name', 'memory_info']):
            try:
                mem = p.info['memory_info'].rss / (1024 * 1024) if p.info.get('memory_info') else 0
                procs.append((p.info['name'] or 'unknown', mem))
            except Exception:
                continue
        procs.sort(key=lambda x: x[1], reverse=True)
        for name, mem_mb in procs[:5]:
            lines.append(f"  - {name}: {round(mem_mb, 1)} MB")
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
    'name': 'system_doctor',
    'description': "PC health & performance monitor — CPU usage, RAM utilization, Disk space, Battery percentage, and top memory-hogging processes. Misal: 'PC ki healt...",
    'color': '#475569',
    'emoji': '🖥️',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'monitor'],
}
