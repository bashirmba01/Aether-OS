# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Phase 2 (v11) skill — agency-agents format (SKILL_FRONTMATTER + companion .md).
Offline-first: no live API calls unless a credential/client is explicitly configured.
"""

from __future__ import annotations

import json
import re

SKILL_META = {
    "name": 'social_marketing',
    "description": 'Plan a week of social posts: hooks, formats and one CTA per day, from topic and audience.',
    "args": {'action': 'week', 'topic': 'Topic', 'audience': 'Audience', 'platform': 'Platform (e.g. Facebook, LinkedIn)'},
}

def _week(topic, audience, platform):
    days = ["Mon — myth vs reality", "Tue — how-to (3 steps)", "Wed — customer story",
            "Thu — behind the scenes", "Fri — quick tip", "Sat — question to the audience",
            "Sun — recap + one CTA"]
    out = [f"Social week on {platform or 'Facebook'} — {topic} for {audience}:"]
    out += [f"- {d}" for d in days]
    out.append("Rule: one idea per post, hook in the first line, one CTA only.")
    return "\n".join(out)

def _run(args: dict) -> str:
        return _week(str((args or {}).get("topic") or "your topic"),
                       str((args or {}).get("audience") or "your audience"),
                       str((args or {}).get("platform") or ""))


def register() -> dict:
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run,
    }


SKILL_FRONTMATTER = {
    'name': 'social_marketing',
    'description': 'Plan a week of social posts: hooks, formats and one CTA per day, from topic and audience.',
    'color': '#E11D48',
    'emoji': '📣',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'topic', 'audience', 'platform', 'plan'],
}
