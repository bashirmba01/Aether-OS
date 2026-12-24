# MBA JINN / COPILOT PRO SKILL — Autonomous Daily Radar & Tech Horizon
"""Intelligence Radar Skill powered by core.news_horizon (Thysrael/Horizon pipeline).
Aggregates multi-source tech/AI/security/science signals, deduplicates & ranks them,
and merges live local PC telemetry + open tasks into an executive morning briefing.
"""
from __future__ import annotations

import datetime

SKILL_META = {
    "name": "daily_radar",
    "description": (
        "Autonomous Intelligence Radar (Horizon pipeline) — generate daily morning briefings, "
        "fetch live deduplicated AI/security/systems news signals, and report local system readiness. "
        "Actions: 'morning_briefing', 'tech_radar', 'security_radar', 'science_radar', 'system_pulse'."
    ),
    "args": {
        "action": "morning_briefing | tech_radar | security_radar | science_radar | system_pulse",
        "domain": "ai-ml | security | systems | science (optional)",
        "live": "true (default) to fetch online RSS/Reddit feeds, false for offline/system-only pulse",
    },
}


def _pc_telemetry_lines() -> list[str]:
    lines: list[str] = []
    try:
        from core.system_intel import get_live_cpu_ram
        cr = get_live_cpu_ram()
        if cr.get("ram_total_gb"):
            lines.append(f"- CPU Load: {cr.get('cpu_pct', 0)}% | RAM Used: {cr['ram_used_gb']}/{cr['ram_total_gb']} GB ({cr.get('ram_pct', 0)}%)")
    except Exception:
        pass
    try:
        from core.harness import get_process_supervisor
        procs = get_process_supervisor().list_processes()
        running = sum(1 for p in procs if p.get("running"))
        lines.append(f"- Supervised Background Jobs: {running} running / {len(procs)} total")
    except Exception:
        pass
    return lines or ["- Core Intelligence Engine: Ready"]


def _format_horizon_signals(domain: str, limit: int = 6) -> list[str]:
    from core.news_horizon import fetch_horizon_signals
    res = fetch_horizon_signals(domain=domain, limit=limit, timeout_s=4.0)
    items = res.get("items") or []
    if not items:
        return [
            f"- Offline / network unavailable for live {res['domain_name']} feeds.",
            "- Local skills ready: @cybersecurity_guard, @seo_analyzer, @marketing_suite, @scientific_research, @visual_designer.",
        ]
    out = []
    for it in items:
        out.append(f"- [{it['source']} | score {it['signal_score']}] {it['title'][:110]} ({it.get('canonical_url') or it.get('url', '')})")
    return out


def _run(args: dict) -> str:
    args = args or {}
    action = (args.get("action") or "morning_briefing").strip().lower()
    domain = str(args.get("domain") or "").strip().lower()
    live_arg = str(args.get("live", "true")).strip().lower() not in ("false", "0", "no")

    now = datetime.datetime.now()
    if action == "system_pulse":
        return "\n".join([
            f"MBA Copilot Pro — System Pulse ({now.strftime('%Y-%m-%d %H:%M')})",
            *_pc_telemetry_lines(),
        ])

    if not domain:
        if "sec" in action:
            domain = "security"
        elif "sci" in action:
            domain = "science"
        elif "sys" in action:
            domain = "systems"
        else:
            domain = "ai-ml"

    signals = _format_horizon_signals(domain, limit=6) if live_arg else ["- Offline mode selected (live=false)."]
    lines = [
        "MBA Copilot Pro — Horizon Executive Radar",
        f"Date: {now.strftime('%A, %d %B %Y')} | Time: {now.strftime('%I:%M %p')} | Domain: {domain}",
        "Top Signals:",
        *signals,
        "",
        "PC & Agent Telemetry:",
        *_pc_telemetry_lines(),
    ]
    return "\n".join(lines)


def register():
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run,
    }


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'daily_radar',
    'description': 'Autonomous Intelligence Radar (Horizon pipeline) — generate daily morning briefings, fetch live deduplicated AI/security/systems news signals, and...',
    'color': '#2563EB',
    'emoji': '💬',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'domain', 'live', 'generate'],
}
