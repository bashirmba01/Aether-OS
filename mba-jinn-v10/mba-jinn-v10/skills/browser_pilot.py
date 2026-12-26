# MBA JINN / COPILOT PRO SKILL — Interactive Persistent Browser Pilot (Playwright MCP)
"""Autonomous Interactive Browser Agent (Grok Bot / Playwright Persistent Architecture).

Controls a live Chrome/Edge browser with persistent cookies/sessions across restarts:
open pages, inspect numbered interactive elements, click buttons/links, type into
inputs or Facebook/YouTube/blog contenteditable editors, upload files, and search web.
"""
from __future__ import annotations

import os
import webbrowser

SKILL_META = {
    "name": "browser_pilot",
    "description": (
        "Interactive Persistent Browser Agent — drive Facebook, YouTube, websites, blogs, and forms "
        "with saved session cookies. Actions:\n"
        "'navigate' (url), 'snapshot', 'click_element' (target ref/text), 'type_input' (target, text), "
        "'upload' (target, file_paths), 'select' (target, value), 'wait_idle', 'extract_structured' (url), "
        "'scroll' (direction), 'fill_login' (site), 'search_web' (query), 'autoplay_video' (query), 'screenshot' (filename), 'extract_text' (url)."
    ),
    "args": {
        "action": "navigate | snapshot | click_element | type_input | upload | select | wait_idle | extract_structured | extract_text | scroll | fill_login | search_web | autoplay_video | screenshot",
        "url": "(navigate | extract_structured) target webpage URL",
        "target": "(click_element | type_input | upload | select) element [ref] number, text, or selector",
        "text": "(type_input) text to enter",
        "value": "(select) option label or value",
        "file_paths": "(upload) local file path(s)",
        "direction": "(scroll) down | up | top | bottom",
        "site": "(fill_login) site domain for DPAPI vault autofill",
        "query": "(search_web | autoplay_video) search query",
    },
}


def _mcp_browser(tool_name: str, arguments: dict) -> str:
    try:
        from core.mcp_client import get_mcp_manager
        res = get_mcp_manager().call_tool("stonic-playwright", tool_name, arguments)
    except Exception as exc:
        return f"Browser pilot error ({tool_name}): {exc}"
    if isinstance(res, dict) and res.get("ok") is False and not res.get("result"):
        return f"Browser pilot error ({tool_name}): {res.get('error') or res}"
    return str(res.get("result") or res) if isinstance(res, dict) else str(res)


def _autoplay_video(query: str) -> str:
    from core.system_intel import open_youtube
    return open_youtube(query)


def _search_web(query: str) -> str:
    from core.actions import run_web_search
    res = run_web_search({"query": query}, dry_run=False)
    return str(res.get("result") or res)


def _run(args: dict) -> str:
    args = args or {}
    action = (args.get("action") or "snapshot").strip().lower()

    if action == "autoplay_video":
        return _autoplay_video(args.get("query", ""))
    if action == "search_web":
        return _search_web(args.get("query", ""))
    if action == "navigate":
        return _mcp_browser("web_open", {"url": args.get("url") or "https://www.google.com"})
    if action == "snapshot":
        return _mcp_browser("web_snapshot", {"filter_text": args.get("filter_text", "")})
    if action == "click_element":
        return _mcp_browser("web_click", {"target": args.get("target") or args.get("ref") or ""})
    if action == "type_input":
        return _mcp_browser("web_type", {
            "target": args.get("target") or args.get("ref") or "",
            "text": args.get("text") or "",
            "press_enter": bool(args.get("press_enter")),
        })
    if action == "upload":
        return _mcp_browser("web_upload", {
            "target": args.get("target") or 'input[type="file"]',
            "file_paths": args.get("file_paths") or args.get("path") or "",
        })
    if action == "scroll":
        return _mcp_browser("web_scroll", {"direction": args.get("direction") or "down"})
    if action == "select":
        return _mcp_browser("web_select", {"target": args.get("target") or "", "value": args.get("value") or ""})
    if action == "wait_idle":
        return _mcp_browser("web_wait_idle", {"timeout_seconds": args.get("timeout_seconds") or 5})
    if action == "extract_structured":
        return _mcp_browser("web_extract_structured", {"url": args.get("url") or ""})
    if action == "fill_login":
        return _mcp_browser("web_fill_saved_login", {"site": args.get("site") or ""})
    if action == "screenshot":
        return _mcp_browser("web_screenshot", {
            "filename": args.get("filename") or "",
            "full_page": bool(args.get("full_page")),
        })
    if action == "extract_text":
        return _mcp_browser("web_extract_text", {"url": args.get("url") or ""})
    return f"Unknown browser_pilot action '{action}'."


def register():
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run,
    }


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'browser_pilot',
    'description': "Interactive Persistent Browser Agent — drive Facebook, YouTube, websites, blogs, and forms with saved session cookies. Actions: 'navigate' (url), '...",
    'color': '#7C3AED',
    'emoji': '💻',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'url', 'target', 'text', 'value', 'file_paths', 'direction', 'site'],
}
