# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Phase 2 (v11) skill — agency-agents format (SKILL_FRONTMATTER + companion .md).
Offline-first: no live API calls unless a credential/client is explicitly configured.
"""

from __future__ import annotations

import json
import re

SKILL_META = {
    "name": 'conversion_tracking',
    "description": 'Plan conversion tracking: events, triggers and a QA checklist for GA4 / GTM setups.',
    "args": {'action': 'plan | qa', 'events': 'Comma-separated events (e.g. signup, purchase)', 'platform': 'GA4, GTM, Meta Pixel'},
}

def _plan(events, platform):
    evs = [e.strip() for e in str(events or "").split(",") if e.strip()] or ["signup", "purchase"]
    out = [f"Tracking plan ({platform or 'GA4'}):"]
    out += [f"- Event '{e}': fire once per completed action, with value + currency where money changes hands." for e in evs]
    out += ["QA: Tag Assistant / debug view, one test conversion per event, dedupe check (no double fires).",
            "Never track passwords, card numbers or full addresses as event parameters."]
    return "\n".join(out)

def _run(args: dict) -> str:
        return _plan((args or {}).get("events"), str((args or {}).get("platform") or "GA4"))


def register() -> dict:
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run,
    }


SKILL_FRONTMATTER = {
    'name': 'conversion_tracking',
    'description': 'Plan conversion tracking: events, triggers and a QA checklist for GA4 / GTM setups.',
    'color': '#6366F1',
    'emoji': '🎛️',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'events', 'platform', 'plan'],
}
