# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Phase 2 (v11) skill — agency-agents format (SKILL_FRONTMATTER + companion .md).
Offline-first: no live API calls unless a credential/client is explicitly configured.
"""

from __future__ import annotations

import json
import re

SKILL_META = {
    "name": 'prospecting',
    "description": 'Score and prioritise prospects: build an ICP, score a list, rank who to contact first.',
    "args": {'action': 'score | icp', 'prospects': 'Comma-separated prospect names/notes', 'icp': 'Ideal customer profile (industry, size, role)'},
}

def _score(prospects, icp):
    rows = []
    for i, p in enumerate([x.strip() for x in str(prospects or "").split(",") if x.strip()]):
        score = 50
        low = p.lower()
        for kw in ("ceo", "founder", "director", "manager", "owner"):
            if kw in low:
                score += 10
        for kw in ("saas", "shop", "store", "agency", "clinic"):
            if kw in low:
                score += 5
        rows.append((min(100, score), p))
    rows.sort(reverse=True)
    if not rows:
        return "No prospects given. Pass prospects as a comma-separated list."
    out = [f"ICP: {icp}", "Ranked prospects (highest first):"]
    out += [f"{s}/100 — {p}" for s, p in rows]
    out.append("Contact the top 3 first; verify each business email on the channel About page before sending.")
    return "\n".join(out)

def _run(args: dict) -> str:
        action = str((args or {}).get("action") or "score").strip().lower()
        if action == "icp":
            icp = str((args or {}).get("icp") or "").strip()
            return ("ICP checklist — industry, company size, buyer role, budget signal, pain, "
                    f"where they hang out. Draft ICP: {icp or '(not given — ask the user)'}")
        return _score((args or {}).get("prospects"), str((args or {}).get("icp") or "not specified"))


def register() -> dict:
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run,
    }


SKILL_FRONTMATTER = {
    'name': 'prospecting',
    'description': 'Score and prioritise prospects: build an ICP, score a list, rank who to contact first.',
    'color': '#E11D48',
    'emoji': '📣',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'prospects', 'icp', 'score', 'build'],
}
