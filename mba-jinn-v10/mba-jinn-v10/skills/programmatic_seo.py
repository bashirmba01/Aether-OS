# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Phase 2 (v11) skill — agency-agents format (SKILL_FRONTMATTER + companion .md).
Offline-first: no live API calls unless a credential/client is explicitly configured.
"""

from __future__ import annotations

import json
import re

SKILL_META = {
    "name": 'programmatic_seo',
    "description": 'Plan programmatic SEO pages: URL patterns, template fields, and quality gates before publishing.',
    "args": {'action': 'plan', 'topic': 'Page type (e.g. best CRM for dentists)', 'entities': 'Comma-separated entities (cities, niches)', 'template': 'Fields per page'},
}

def _plan(topic, entities, template):
    ents = [e.strip() for e in str(entities or "").split(",") if e.strip()][:20]
    out = [f"Programmatic plan: {topic}",
           f"Template fields: {template or 'title, intro, comparison table, FAQ, CTA'}",
           f"Pages planned: {len(ents)}"]
    out += [f"- /{re.sub(r'[^a-z0-9]+', '-', topic.lower()).strip('-')}/{re.sub(r'[^a-z0-9]+', '-', e.lower()).strip('-')}/" for e in ents]
    out.append("Quality gate: every page needs unique data (not spun text) or do not publish it.")
    return "\n".join(out)

def _run(args: dict) -> str:
        return _plan(str((args or {}).get("topic") or "topic"),
                       (args or {}).get("entities"),
                       str((args or {}).get("template") or ""))


def register() -> dict:
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run,
    }


SKILL_FRONTMATTER = {
    'name': 'programmatic_seo',
    'description': 'Plan programmatic SEO pages: URL patterns, template fields, and quality gates before publishing.',
    'color': '#0EA5E9',
    'emoji': '🔍',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'topic', 'entities', 'template', 'plan'],
}
