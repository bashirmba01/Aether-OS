# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Phase 2 (v11) skill — agency-agents format (SKILL_FRONTMATTER + companion .md).
Offline-first: no live API calls unless a credential/client is explicitly configured.
"""

from __future__ import annotations

import json
import re

SKILL_META = {
    "name": 'launch',
    "description": 'Launch checklist: pre-launch, launch-day and post-launch tasks with owners and dates.',
    "args": {'action': 'checklist', 'product': 'Product name', 'date': 'Launch date'},
}

def _launch(product, date):
    return "\n".join([f"Launch plan: {product} — {date or '(date not set)'}",
                       "PRE: landing page live, pricing set, 3 proof assets, support inbox ready.",
                       "DAY: announce (email + social + partners), monitor signups hourly, fix top bug first.",
                       "POST (day 1-7): thank-you + ask for feedback, fix top 3 complaints, publish recap."])

def _run(args: dict) -> str:
        return _launch(str((args or {}).get("product") or "the product"),
                         str((args or {}).get("date") or ""))


def register() -> dict:
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run,
    }


SKILL_FRONTMATTER = {
    'name': 'launch',
    'description': 'Launch checklist: pre-launch, launch-day and post-launch tasks with owners and dates.',
    'color': '#E11D48',
    'emoji': '📣',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'product', 'date'],
}
