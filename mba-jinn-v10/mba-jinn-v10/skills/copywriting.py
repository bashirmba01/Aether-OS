# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Phase 2 (v11) skill — agency-agents format (SKILL_FRONTMATTER + companion .md).
Offline-first: no live API calls unless a credential/client is explicitly configured.
"""

from __future__ import annotations

import json
import re

SKILL_META = {
    "name": 'copywriting',
    "description": 'Write conversion copy in PAS, AIDA or BAB frameworks from product, audience and pain.',
    "args": {'action': 'pas | aida | bab', 'product': 'Product name', 'audience': 'Audience', 'problem': 'Pain point', 'offer': 'Offer'},
}

def _copy(action, product, audience, problem, offer):
    if action == "aida":
        return "\n".join([f"ATTENTION {audience}: {problem} is costing you every week.",
                           f"INTEREST: {product} was built for exactly this.",
                           f"DESIRE: {offer}.",
                           "ACTION: Try it today — no card needed to start."])
    if action == "bab":
        return "\n".join([f"BEFORE: {audience} dealing with {problem}.",
                           f"AFTER: the same work done, without {problem}.",
                           f"BRIDGE: {product} — {offer}."])
    return "\n".join([f"PROBLEM: {audience} — {problem}.",
                       f"AGITATE: every week it stays, it costs time and money.",
                       f"SOLVE: {product}. {offer}."])

def _run(args: dict) -> str:
        action = str((args or {}).get("action") or "pas").strip().lower()
        return _copy(action if action in ("pas", "aida", "bab") else "pas",
                     str((args or {}).get("product") or "the product"),
                     str((args or {}).get("audience") or "you"),
                     str((args or {}).get("problem") or "the problem"),
                     str((args or {}).get("offer") or "Start today."))


def register() -> dict:
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run,
    }


SKILL_FRONTMATTER = {
    'name': 'copywriting',
    'description': 'Write conversion copy in PAS, AIDA or BAB frameworks from product, audience and pain.',
    'color': '#E11D48',
    'emoji': '📣',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'product', 'audience', 'problem', 'offer', 'write'],
}
