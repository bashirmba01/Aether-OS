# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Phase 2 (v11) skill — agency-agents format (SKILL_FRONTMATTER + companion .md).
Offline-first: no live API calls unless a credential/client is explicitly configured.
"""

from __future__ import annotations

import json
import re

SKILL_META = {
    "name": 'ai_seo',
    "description": 'AI-search readiness check: E-E-A-T signals, direct answers, schema, and cited facts for AI overviews.',
    "args": {'action': 'checklist', 'topic': 'Topic/page', 'facts': 'Key facts the page states'},
}

def _check(topic, facts):
    items = [
        "Direct answer in the first 2 sentences (40-60 words).",
        "Author + date + sources visible on the page.",
        "FAQ schema + one FAQ block answering the exact question.",
        "Numbers cited with a source; no uncited claims.",
        "Short paragraphs, one H1, descriptive H2s matching real queries.",
        "Original data, screenshot or example — not only rewritten text.",
    ]
    out = [f"AI-search checklist for: {topic}", "Facts supplied: " + (facts or "(none)")]
    out += [f"[ ] {it}" for it in items]
    out.append("Score: count the boxes you can honestly tick; below 4/6 is not AI-overview ready.")
    return "\n".join(out)

def _run(args: dict) -> str:
        return _check(str((args or {}).get("topic") or "the page"),
                        str((args or {}).get("facts") or ""))


def register() -> dict:
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run,
    }


SKILL_FRONTMATTER = {
    'name': 'ai_seo',
    'description': 'AI-search readiness check: E-E-A-T signals, direct answers, schema, and cited facts for AI overviews.',
    'color': '#0EA5E9',
    'emoji': '🔍',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'topic', 'facts', 'search'],
}
