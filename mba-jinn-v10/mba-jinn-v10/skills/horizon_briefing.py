# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Phase 2 (v11) skill — agency-agents format (SKILL_FRONTMATTER + companion .md).
Offline-first: no live API calls unless a credential/client is explicitly configured.
"""

from __future__ import annotations

import json
import re

SKILL_META = {
    "name": 'horizon_briefing',
    "description": 'Daily Horizon briefing: score, filter, dedup, then enrich winners into a ranked briefing.',
    "args": {'action': 'briefing | score_and_dedup', 'domain': 'ai-ml | security | systems | science', 'items': 'JSON list of items (score_and_dedup)', 'limit': 'Max briefing items'},
}

def build_briefing(items, *, threshold=1.0, limit=8, enrich=None):
    """Horizon pipeline — order matters: score -> filter -> dedup -> enrich winners only.
    ``enrich`` (optional callable) is called ONLY for items that survive filter+dedup."""
    from core.news_horizon import deduplicate_items, score_items
    scored = score_items(list(items or []))
    for _it in scored:
        # Explicit input score wins (tests / callers); otherwise use the
        # computed signal_score from score_items().
        _it["score"] = float(_it.get("score") if _it.get("score") is not None
                             else (_it.get("signal_score") or 0))
    kept = [it for it in scored if float(it.get("score") or 0) >= threshold]
    deduped = deduplicate_items(kept)
    winners = deduped[:max(1, int(limit))]
    enriched = []
    for it in winners:
        item = dict(it)
        if enrich is not None:
            try:
                item["enrichment"] = enrich(item)
            except Exception as exc:
                item["enrichment"] = f"enrichment failed: {exc}"
        enriched.append(item)
    enriched.sort(key=lambda it: float(it.get("score") or 0), reverse=True)
    lines = ["Horizon daily briefing (ranked):"]
    for i, it in enumerate(enriched, 1):
        lines.append(f"{i}. [{float(it.get('score') or 0):.1f}] {it.get('title') or it.get('url') or '?'}")
        if it.get("enrichment"):
            lines.append(f"   {str(it['enrichment'])[:200]}")
    lines.append(f"Pipeline: {len(items or [])} in -> {len(kept)} after filter -> {len(deduped)} after dedup -> {len(enriched)} briefed.")
    return "\n".join(lines), enriched

def _run(args: dict) -> str:
        action = str((args or {}).get("action") or "briefing").strip().lower()
        if action == "score_and_dedup":
            try:
                items = json.loads(str((args or {}).get("items") or "[]"))
            except Exception:
                return "Pass items as a JSON list of {title, url, summary} objects."
            text, _ = build_briefing(items, limit=int((args or {}).get("limit") or 8))
            return text
        from core.news_horizon import fetch_horizon_signals
        domain = str((args or {}).get("domain") or "ai-ml").strip()
        res = fetch_horizon_signals(domain, limit=int((args or {}).get("limit") or 8))
        items = res.get("items") or []
        if not items:
            return f"Horizon: no signals fetched for '{domain}' (offline or source unreachable). " + str(res.get("note") or res.get("error") or "")
        text, _ = build_briefing(items, limit=int((args or {}).get("limit") or 8))
        return text


def register() -> dict:
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run,
    }


SKILL_FRONTMATTER = {
    'name': 'horizon_briefing',
    'description': 'Daily Horizon briefing: score, filter, dedup, then enrich winners into a ranked briefing.',
    'color': '#2563EB',
    'emoji': '💬',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'domain', 'items', 'limit', 'score'],
}
