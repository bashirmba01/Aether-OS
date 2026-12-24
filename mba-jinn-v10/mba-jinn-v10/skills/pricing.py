# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Phase 2 (v11) skill — agency-agents format (SKILL_FRONTMATTER + companion .md).
Offline-first: no live API calls unless a credential/client is explicitly configured.
"""

from __future__ import annotations

import json
import re

SKILL_META = {
    "name": 'pricing',
    "description": 'Price a product: cost-plus floor, competitor anchor, and 3-tier packaging from given numbers.',
    "args": {'action': 'tiers', 'cost': 'Cost per customer per month (number)', 'competitor': 'Competitor price (number)', 'value': 'Value delivered (one line)'},
}

def _tiers(cost, comp, value):
    def _n(x):
        try:
            return float(str(x).replace(",", ""))
        except Exception:
            return 0.0
    c, k = _n(cost), _n(comp)
    base = max(c * 3, k * 0.8) if (c or k) else 0.0
    return "\n".join([f"Value: {value or '(not stated)'}",
                       f"Starter ${base:.0f}/mo — core only.",
                       f"Growth ${base * 2:.0f}/mo — most popular, everything most buyers need.",
                       f"Scale ${base * 4:.0f}/mo — teams, priority support.",
                       "Rule: price on value, never below 3x cost; test one price change at a time."])

def _run(args: dict) -> str:
        return _tiers((args or {}).get("cost"), (args or {}).get("competitor"),
                        str((args or {}).get("value") or ""))


def register() -> dict:
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run,
    }


SKILL_FRONTMATTER = {
    'name': 'pricing',
    'description': 'Price a product: cost-plus floor, competitor anchor, and 3-tier packaging from given numbers.',
    'color': '#E11D48',
    'emoji': '📣',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'cost', 'competitor', 'value'],
}
