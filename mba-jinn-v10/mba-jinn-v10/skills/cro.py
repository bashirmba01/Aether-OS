# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Phase 2 (v11) skill — agency-agents format (SKILL_FRONTMATTER + companion .md).
Offline-first: no live API calls unless a credential/client is explicitly configured.
"""

from __future__ import annotations

import json
import re

SKILL_META = {
    "name": 'cro',
    "description": 'Landing-page CRO teardown from supplied copy/HTML: friction, clarity, trust, CTA score.',
    "args": {'action': 'teardown', 'copy': 'Headline + page copy (or URL label)', 'goal': 'Desired action'},
}

def _teardown(copy, goal):
    txt = str(copy or "")
    score, notes = 100, []
    if len(txt.split()) < 30:
        notes.append("Too little copy to judge — paste the headline + first screen."); score -= 20
    if not re.search(r"(try|start|book|get|buy|join|download)", txt, re.I):
        notes.append("No clear CTA verb on the page."); score -= 25
    if not re.search(r"(\$|rs|%|free|trial|guarantee|review|\d+)", txt):
        notes.append("No proof, price or risk-reversal visible."); score -= 15
    if len(re.findall(r"!", txt)) > 3:
        notes.append("Too many exclamation marks — reads as hype."); score -= 5
    return "\n".join([f"CRO teardown (goal: {goal or 'convert'}): {max(0, score)}/100",
                       "Notes: " + ("; ".join(notes) if notes else "headline + CTA + proof all present — test the order next.")])

def _run(args: dict) -> str:
        return _teardown((args or {}).get("copy"), str((args or {}).get("goal") or ""))


def register() -> dict:
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run,
    }


SKILL_FRONTMATTER = {
    'name': 'cro',
    'description': 'Landing-page CRO teardown from supplied copy/HTML: friction, clarity, trust, CTA score.',
    'color': '#E11D48',
    'emoji': '📣',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'copy', 'goal', 'score'],
}
