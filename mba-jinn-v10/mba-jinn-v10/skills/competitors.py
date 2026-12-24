# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Phase 2 (v11) skill — agency-agents format (SKILL_FRONTMATTER + companion .md).
Offline-first: no live API calls unless a credential/client is explicitly configured.
"""

from __future__ import annotations

import json
import re

SKILL_META = {
    "name": 'competitors',
    "description": 'Compare competitors from supplied facts: positioning, strengths, gaps, and what to say instead.',
    "args": {'action': 'compare', 'us': 'Our product + one-line strength', 'them': "Competitor facts, separated by ';'"},
}

def _compare(us, them):
    rivals = [x.strip() for x in str(them or "").split(";") if x.strip()]
    out = [f"Us: {us}", "", "Competitors (from supplied facts only — nothing invented):"]
    for r in rivals:
        out.append(f"- {r}")
    out += ["", "Gaps to probe (verify before claiming): pricing, onboarding time, support, integrations.",
            "Say instead: lead with the one strength rivals cannot match, then proof, then price."]
    return "\n".join(out)

def _run(args: dict) -> str:
        return _compare(str((args or {}).get("us") or "our product"),
                          str((args or {}).get("them") or ""))


def register() -> dict:
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run,
    }


SKILL_FRONTMATTER = {
    'name': 'competitors',
    'description': 'Compare competitors from supplied facts: positioning, strengths, gaps, and what to say instead.',
    'color': '#6366F1',
    'emoji': '🎛️',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'us', 'them'],
}
