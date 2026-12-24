# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Phase 2 (v11) skill — agency-agents format (SKILL_FRONTMATTER + companion .md).
Offline-first: no live API calls unless a credential/client is explicitly configured.
"""

from __future__ import annotations

import json
import re

SKILL_META = {
    "name": 'email_sequences',
    "description": 'Write email sequences: welcome, nurture and re-engagement, from product and audience.',
    "args": {'action': 'welcome | nurture | winback', 'product': 'Product name', 'audience': 'Audience'},
}

def _seq(action, product, audience):
    seqs = {
        "welcome": ["Day 0: Welcome + the one thing to do first.",
                    "Day 2: Quick win — show the result in 5 minutes.",
                    "Day 5: Proof — one customer story, one number."],
        "nurture": ["Week 1: Teach the problem, not the product.",
                    "Week 2: Framework + worked example.",
                    "Week 3: Offer, with a reason to act now."],
        "winback": ["Day 0: 'We miss you' + what changed since you left.",
                    "Day 4: One useful thing, no pitch.",
                    "Day 10: Last call — stay or go, either is fine."],
    }
    lines = [f"{action.title()} sequence for {product} -> {audience}:"]
    lines += seqs.get(action, seqs["welcome"])
    return "\n".join(lines)

def _run(args: dict) -> str:
        action = str((args or {}).get("action") or "welcome").strip().lower()
        return _seq(action if action in ("welcome", "nurture", "winback") else "welcome",
                    str((args or {}).get("product") or "the product"),
                    str((args or {}).get("audience") or "new users"))


def register() -> dict:
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run,
    }


SKILL_FRONTMATTER = {
    'name': 'email_sequences',
    'description': 'Write email sequences: welcome, nurture and re-engagement, from product and audience.',
    'color': '#E11D48',
    'emoji': '📣',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'product', 'audience', 'write'],
}
