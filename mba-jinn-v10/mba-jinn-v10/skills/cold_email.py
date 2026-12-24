# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Phase 2 (v11) skill — agency-agents format (SKILL_FRONTMATTER + companion .md).
Offline-first: no live API calls unless a credential/client is explicitly configured.
"""

from __future__ import annotations

import json
import re

SKILL_META = {
    "name": 'cold_email',
    "description": 'Write B2B cold-email sequences that get replies: ICP, hooks, 3-step sequence, follow-ups.',
    "args": {'action': 'sequence | subject_lines', 'product': 'Product/service name', 'audience': 'Target persona', 'pain': 'Main pain point', 'offer': 'Offer / CTA'},
}

def _sequence(product, audience, pain, offer):
    lines = [
        f"Step 1 — Opener (to {audience}):",
        f"Subject: Quick question about {pain}",
        f"Hi {{{{first_name}}}}, most {audience} I speak to struggle with {pain}.",
        f"{product} fixes that by {offer}. Worth a 10-min look this week?",
        "",
        "Step 2 — Value (day 3): one concrete result + one-line proof, same thread.",
        "Step 3 — Break-up (day 7): 'Should I close your file?' — reply either way.",
    ]
    return "\n".join(lines)


def _subjects(pain, product):
    return "\n".join([
        f"1. Quick question about {pain}",
        f"2. {product} for {pain}?",
        "3. Should I close your file?",
        "4. 10 minutes this week?",
    ])

def _run(args: dict) -> str:
        action = str((args or {}).get("action") or "sequence").strip().lower()
        product = str((args or {}).get("product") or "your product").strip()
        audience = str((args or {}).get("audience") or "your buyers").strip()
        pain = str((args or {}).get("pain") or "the problem").strip()
        offer = str((args or {}).get("offer") or "solving it").strip()
        if action == "subject_lines":
            return _subjects(pain, product)
        return _sequence(product, audience, pain, offer)


def register() -> dict:
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run,
    }


SKILL_FRONTMATTER = {
    'name': 'cold_email',
    'description': 'Write B2B cold-email sequences that get replies: ICP, hooks, 3-step sequence, follow-ups.',
    'color': '#E11D48',
    'emoji': '📣',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'product', 'audience', 'pain', 'offer', 'write'],
}
