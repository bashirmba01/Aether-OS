# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Phase 2 (v11) skill — agency-agents format (SKILL_FRONTMATTER + companion .md).
Offline-first: no live API calls unless a credential/client is explicitly configured.
"""

from __future__ import annotations

import json
import re

SKILL_META = {
    "name": 'openseo_schema_generator',
    "description": 'Generate valid JSON-LD schema offline; DataForSEO optional for validation.',
    "args": {'schema_type': 'Organization | Product | LocalBusiness | FAQPage | Article | SoftwareApplication', 'name': 'Entity name', 'url': 'Canonical URL'},
}

def _client(args):
    """Injectable client for tests (args['client']); else DataForSEO from env."""
    c = (args or {}).get("client")
    if c is not None:
        return c
    from core.dataforseo import DataForSEOClient
    return DataForSEOClient.from_env()


def _not_configured():
    return ("DATAFORSEO_NOT_CONFIGURED: this skill needs a DataForSEO account. "
            "Set DATAFORSEO_LOGIN and DATAFORSEO_PASSWORD (env vars) — no key is "
            "stored in this repo. Use action='dry_run' to see the exact request "
            "that would be sent, with no network call.")

def _run(args: dict) -> str:
        action = str((args or {}).get("action") or "run").strip().lower()
        if action == "dry_run":
            from core.dataforseo import DataForSEOClient
            payload = DataForSEOClient.dry_run_payload('schema', {k: v for k, v in (args or {}).items() if k not in ("action", "client")})
            return "DRY RUN (no network, no key used):\n" + json.dumps(payload, indent=2, ensure_ascii=False)
        client = _client(args)
        if client is None or not getattr(client, "configured", lambda: False)():
            return _not_configured()
        try:
            method_fn = getattr(client, 'schema')
            result = method_fn({k: v for k, v in (args or {}).items() if k not in ("action", "client")})
        except Exception as exc:
            return f"DataForSEO call failed: {exc}"
        if isinstance(result, dict):
            return json.dumps(result, indent=2, ensure_ascii=False)[:4000]
        return str(result)


def register() -> dict:
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run,
    }


SKILL_FRONTMATTER = {
    'name': 'openseo_schema_generator',
    'description': 'Generate valid JSON-LD schema offline; DataForSEO optional for validation.',
    'color': '#0EA5E9',
    'emoji': '🔍',
    'vibe': 'helpful, direct, plain-English',
    "services": ['schema_type', 'name', 'url', 'generate'],
}
