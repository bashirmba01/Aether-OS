# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Phase 2 (v11) skill — agency-agents format (SKILL_FRONTMATTER + companion .md).
Offline-first: no live API calls unless a credential/client is explicitly configured.
"""

from __future__ import annotations

import json
import re

SKILL_META = {
    "name": 'video_marketing',
    "description": 'Outline a short marketing video: hook, 3 beats, CTA, and a thumbnail line.',
    "args": {'action': 'outline', 'topic': 'Video topic', 'audience': 'Audience', 'length': 'Length e.g. 60s'},
}

def _outline(topic, audience, length):
    return "\n".join([f"Video outline ({length or '60s'}) — {topic} for {audience}:",
                       "0-3s HOOK: the painful moment, on screen, no intro logo.",
                       "Beat 1: the problem, in the viewer's words.",
                       "Beat 2: the fix, shown — not described.",
                       "Beat 3: proof — one number, one face.",
                       "End: one CTA, spoken + on screen. Thumbnail line: the hook in 5 words."])

def _run(args: dict) -> str:
        return _outline(str((args or {}).get("topic") or "your topic"),
                          str((args or {}).get("audience") or "your audience"),
                          str((args or {}).get("length") or ""))


def register() -> dict:
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run,
    }


SKILL_FRONTMATTER = {
    'name': 'video_marketing',
    'description': 'Outline a short marketing video: hook, 3 beats, CTA, and a thumbnail line.',
    'color': '#E11D48',
    'emoji': '📣',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'topic', 'audience', 'length'],
}
