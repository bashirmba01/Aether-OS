"""Unified Abilities Registry & Runtime Enable/Disable Enforcement.

Keeps LLM tool schemas stable for prompt caching while enforcing user toggles
(Settings -> Abilities) cleanly at dispatch time across Built-in, Desktop Skills,
Connected Apps, MCP Servers, and Python Skills.
"""
from __future__ import annotations

import json
from pathlib import Path
import threading
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent
DISABLED_PATH = BASE_DIR / "data" / "disabled_abilities.json"
_LOCK = threading.Lock()


def _load_disabled_unlocked() -> set[str]:
    if not DISABLED_PATH.is_file():
        return set()
    try:
        raw = json.loads(DISABLED_PATH.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            raw = raw.get("disabled") or []
        if isinstance(raw, list):
            return {str(x).strip() for x in raw if str(x).strip()}
    except Exception:
        pass
    return set()


def _save_disabled_unlocked(disabled: set[str]) -> None:
    DISABLED_PATH.parent.mkdir(parents=True, exist_ok=True)
    DISABLED_PATH.write_text(
        json.dumps({"disabled": sorted(disabled)}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def get_disabled_set() -> set[str]:
    with _LOCK:
        return _load_disabled_unlocked()


def is_ability_disabled(name: str) -> bool:
    key = str(name or "").strip()
    if not key:
        return False
    bare = key[5:] if key.startswith("mcp__") else key
    disabled = get_disabled_set()
    return key in disabled or bare in disabled


def set_ability_enabled(name: str, enabled: bool) -> dict[str, Any]:
    key = str(name or "").strip()
    if not key:
        return {"ok": False, "error": "Ability name is required."}
    bare = key[5:] if key.startswith("mcp__") else key
    with _LOCK:
        disabled = _load_disabled_unlocked()
        if enabled:
            disabled.discard(key)
            disabled.discard(bare)
        else:
            disabled.add(bare)
        _save_disabled_unlocked(disabled)
        return {"ok": True, "name": bare, "enabled": bool(enabled), "disabled": sorted(disabled)}


def list_all_abilities(ctx: dict[str, Any] | None = None) -> dict[str, Any]:
    """Return unified catalog of Built-in, Desktop, Connected Apps, MCP, and Skills abilities."""
    from core import actions as actions_mod
    from core import agents_studio as agents_mod
    from core import connected_apps as conn_mod
    from core import desktop_skills as desk_mod
    from core import mcp_client as mcp_mod
    from core import mba_erp_tools as erp_mod
    from core import news_horizon as news_mod
    from core import research as research_mod
    from core import scheduler as sched_mod
    from core import media as media_mod
    from core import video_tools as video_tools_mod

    disabled = get_disabled_set()
    items: list[dict[str, Any]] = []
    seen: set[str] = set()

    def _add(aid: str, desc: str, category: str, source: str) -> None:
        if not aid or aid in seen:
            return
        seen.add(aid)
        items.append({
            "id": aid,
            "name": aid.replace("_", " ").title(),
            "description": str(desc or "").strip()[:180],
            "category": category,
            "source": source,
            "enabled": aid not in disabled,
        })

    for t in desk_mod.list_tools():
        _add(t["name"], t.get("description", ""), "Desktop & OS", "builtin")
    for t in agents_mod.list_tools():
        _add(t["name"], t.get("description", ""), "Agent Studio", "builtin")
    for t in conn_mod.list_tools():
        _add(t["name"], t.get("description", ""), "Connected Apps", "builtin")
    for t in actions_mod.list_tools():
        _add(t["name"], t.get("description", ""), "Core Actions", "builtin")
    for t in research_mod.list_tools():
        _add(t["name"], t.get("description", ""), "Web & Research", "builtin")
    for t in news_mod.list_tools():
        _add(t["name"], t.get("description", ""), "News & Briefings", "builtin")
    for t in erp_mod.list_tools():
        _add(t["name"], t.get("description", ""), "MBA SoftHub ERP", "builtin")
    for t in sched_mod.list_tools():
        _add(t["name"], t.get("description", ""), "Daily Briefings & Scheduler", "builtin")
    for t in media_mod.list_tools() + video_tools_mod.list_tools():
        _add(t["name"], t.get("description", ""), "Media & Video", "builtin")

    try:
        mgr = mcp_mod.get_mcp_manager()
        for t in mgr.list_all_tools():
            tname = str(t.get("name") or "")
            srv = str(t.get("server") or "mcp")
            _add(tname, f"[{srv}] {t.get('description', '')}", f"MCP · {srv}", "mcp")
    except Exception:
        pass

    skills_map = (ctx or {}).get("skills") or {}
    if isinstance(skills_map, dict):
        for sname, meta in sorted(skills_map.items()):
            desc = meta.get("description", "") if isinstance(meta, dict) else ""
            _add(str(sname), desc, "Python Skills", "skill")

    builtin_count = sum(1 for x in items if x["source"] == "builtin")
    return {
        "ok": True,
        "total": len(items),
        "builtin_count": builtin_count,
        "disabled_count": sum(1 for x in items if not x["enabled"]),
        "abilities": items,
    }
