# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Phase 2 (v11) skill — agency-agents format (SKILL_FRONTMATTER + companion .md).
Offline-first: no live API calls unless a credential/client is explicitly configured.
"""

from __future__ import annotations

import json
import re

SKILL_META = {
    "name": 'marketing_loops',
    "description": 'Map a growth loop: input, action, output, and the compounding step, from a one-line idea.',
    "args": {'action': 'map', 'loop': 'Loop idea (e.g. users invite friends)', 'metric': 'North-star metric'},
}

def _map(loop, metric):
    return "\n".join([f"Loop: {loop or '(not given)'}",
                       f"North star: {metric or 'weekly active users'}",
                       "1. INPUT: new user arrives. 2. ACTION: user gets value fast.",
                       "3. OUTPUT: user creates something shareable. 4. COMPOUND: shares bring new users.",
                       "Measure the loop weekly: if output per user < 1, the loop leaks — fix step 2 first."])

def _run(args: dict) -> str:
        return _map(str((args or {}).get("loop") or ""),
                      str((args or {}).get("metric") or ""))


def register() -> dict:
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run,
    }


SKILL_FRONTMATTER = {
    'name': 'marketing_loops',
    'description': 'Map a growth loop: input, action, output, and the compounding step, from a one-line idea.',
    'color': '#E11D48',
    'emoji': '📣',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'loop', 'metric'],
}
