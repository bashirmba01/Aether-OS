# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Phase 2 (v11) skill — agency-agents format (SKILL_FRONTMATTER + companion .md).
Offline-first: no live API calls unless a credential/client is explicitly configured.
"""

from __future__ import annotations

import json
import re

SKILL_META = {
    "name": 'browser_use_agent',
    "description": "Drive the user's own Chrome with browser-use (pinned 1.0.10): approved tasks only, domains allowlisted.",
    "args": {'action': 'run | dry_run', 'task': 'Task in plain words', 'url': 'Starting URL (must be on the allowlist)', 'confirmed': 'true only after user approval'},
}

def _run_task(args):
    from core.browser_use_client import BrowserUseClient
    client = BrowserUseClient.from_env()
    return client.run_task(
        str((args or {}).get("task") or ""),
        url=str((args or {}).get("url") or ""),
        confirmed=str((args or {}).get("confirmed") or "").lower() in ("true", "yes", "1"),
    )

def _run(args: dict) -> str:
        action = str((args or {}).get("action") or "run").strip().lower()
        if action == "dry_run":
            from core.browser_use_client import BrowserUseClient
            return BrowserUseClient.dry_run(str((args or {}).get("task") or ""),
                                            str((args or {}).get("url") or ""))
        res = _run_task(args)
        if isinstance(res, dict):
            return json.dumps(res, indent=2, ensure_ascii=False)
        return str(res)


def register() -> dict:
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run,
    }


SKILL_FRONTMATTER = {
    'name': 'browser_use_agent',
    'description': "Drive the user's own Chrome with browser-use (pinned 1.0.10): approved tasks only, domains allowlisted.",
    'color': '#7C3AED',
    'emoji': '💻',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'task', 'url', 'confirmed'],
}
