# MBA JINN / COPILOT PRO SKILL — Model Context Protocol (MCP) Bridge
"""Connects MBA Copilot Pro with built-in and external MCP Servers
(Filesystem, Windows PC Automation, Browser/Web & Edge CDP, Persistent Memory Graph,
or any Cursor/Claude/Playwright/GitHub stdio or HTTP MCP server).
"""
from __future__ import annotations

import json

from core.mcp_client import MCP_PRESETS, get_mcp_manager

SKILL_META = {
    "name": "mcp_bridge",
    "description": (
        "Model Context Protocol (MCP) Client & Tool Dispatcher — connect, inspect, and invoke "
        "tools on built-in or external MCP servers (filesystem, Windows PC, browser/web, memory, Playwright, etc.). "
        "Actions:\n"
        "- 'list_servers': list configured MCP servers\n"
        "- 'list_tools': discover all tools exposed by enabled MCP servers\n"
        "- 'call_tool': invoke an MCP tool (args: server, tool, arguments dict)\n"
        "- 'add_preset': install a famous MCP server preset (" + ", ".join(MCP_PRESETS) + ")\n"
        "- 'test_server': test MCP server connection and list its tools"
    ),
    "args": {
        "action": "list_servers | list_tools | call_tool | add_preset | test_server",
        "server": "(call_tool/test_server) MCP server name e.g. 'stonic-filesystem'",
        "tool": "(call_tool) MCP tool name e.g. 'fs_write', 'pc_exec', 'browser_fetch'",
        "arguments": "(call_tool) JSON object of tool arguments",
        "preset": "(add_preset) preset name",
    },
}


def _run(args: dict) -> str:
    args = args or {}
    mgr = get_mcp_manager()
    action = str(args.get("action") or "list_tools").strip().lower()

    if action == "list_servers":
        servers = mgr.list_servers()
        lines = [
            f"- {s['name']} ({s.get('transport', 'stdio')}, enabled={s.get('enabled', True)}): {s.get('description', '')}"
            for s in servers
        ]
        return "Configured MCP Servers:\n" + ("\n".join(lines) if lines else "(none)")

    if action == "list_tools":
        tools = mgr.list_all_tools()
        if not tools:
            return "No active MCP tools found."
        lines = [f"- [{t['server']}] {t['name']}: {t.get('description', '')[:120]}" for t in tools]
        return "Available MCP Tools:\n" + "\n".join(lines)

    if action == "add_preset":
        preset = str(args.get("preset") or "").strip()
        extra = args.get("extra_args")
        res = mgr.add_preset(preset, extra_args=extra if isinstance(extra, list) else None)
        return json.dumps(res, ensure_ascii=False)

    if action == "test_server":
        srv = str(args.get("server") or "").strip()
        res = mgr.test_server(srv)
        return json.dumps(res, ensure_ascii=False)

    if action == "call_tool":
        srv = str(args.get("server") or "").strip()
        tname = str(args.get("tool") or "").strip()
        targs = args.get("arguments") or {}
        if isinstance(targs, str):
            try:
                targs = json.loads(targs)
            except Exception:
                targs = {}
        res = mgr.call_tool(srv, tname, targs if isinstance(targs, dict) else {})
        return str(res.get("result") or "")

    return f"Unknown mcp_bridge action '{action}'."


def register():
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run,
    }


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'mcp_bridge',
    'description': '"Model Context Protocol (MCP) Client & Tool Dispatcher — connect, inspect, and invoke tools on built-in or external MCP servers (filesystem, Window...',
    'color': '#7C3AED',
    'emoji': '💻',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'server', 'tool', 'arguments', 'preset'],
}
