"""Standard MCP (Model Context Protocol) client, server registry, and bridge.

Supports stdio JSON-RPC 2.0 MCP servers (Node npx/node, Python builtin MCP,
Cursor/Claude/Grok mcpServers configs) and HTTP JSON-RPC MCP endpoints.
"""
from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import requests

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
MCP_CONFIG_PATH = DATA_DIR / "mcp_servers.json"
# APPDATA is Windows-only; fall back to ~/.mba-jinn elsewhere so the
# config is not written relative to the CWD on Linux/macOS.
_APPDATA_ROOT = (Path(os.environ["APPDATA"]) if os.environ.get("APPDATA")
                 else Path.home() / ".mba-jinn")
APPDATA_MCP_PATH = _APPDATA_ROOT / "MBACopilotPro" / "mcp_servers.json"
BUILTIN_SCRIPT = str(BASE_DIR / "mcp_servers" / "builtin_mcp.py")
BROWSER_MCP_SCRIPT = str(BASE_DIR / "mcp_servers" / "browser_mcp.py")
PYTHON_EXE = sys.executable

MCP_PRESETS: dict[str, dict[str, Any]] = {
    "filesystem-official": {
        "name": "filesystem-official",
        "description": "Official ModelContextProtocol Filesystem Server (npx)",
        "transport": "stdio",
        "command": "npx.cmd" if os.name == "nt" else "npx",
        "args": ["-y", "@modelcontextprotocol/server-filesystem", os.path.expanduser("~")],
    },
    "playwright": {
        "name": "playwright",
        "description": "Official Playwright Browser Automation MCP Server (npx)",
        "transport": "stdio",
        "command": "npx.cmd" if os.name == "nt" else "npx",
        "args": ["-y", "@playwright/mcp@latest"],
    },
    "memory-graph": {
        "name": "memory-graph",
        "description": "Official Knowledge Graph Persistent Memory MCP Server (npx)",
        "transport": "stdio",
        "command": "npx.cmd" if os.name == "nt" else "npx",
        "args": ["-y", "@modelcontextprotocol/server-memory"],
    },
    "sequential-thinking": {
        "name": "sequential-thinking",
        "description": "Official Sequential Thinking Reasoning MCP Server (npx)",
        "transport": "stdio",
        "command": "npx.cmd" if os.name == "nt" else "npx",
        "args": ["-y", "@modelcontextprotocol/server-sequential-thinking"],
    },
    "fetch": {
        "name": "fetch",
        "description": "Web Page Fetch & Markdown Extractor MCP Server (uvx)",
        "transport": "stdio",
        "command": "uvx",
        "args": ["mcp-server-fetch"],
    },
    "gmail-autoauth": {
        "name": "gmail-autoauth",
        "description": "Local OAuth Gmail MCP Server (@gongrzhe/server-gmail-autoauth-mcp)",
        "transport": "stdio",
        "command": "npx.cmd" if os.name == "nt" else "npx",
        "args": ["-y", "@gongrzhe/server-gmail-autoauth-mcp"],
    },
    "google-calendar": {
        "name": "google-calendar",
        "description": "Local OAuth Google Calendar MCP Server (@cocal/google-calendar-mcp)",
        "transport": "stdio",
        "command": "npx.cmd" if os.name == "nt" else "npx",
        "args": ["-y", "@cocal/google-calendar-mcp"],
    },
    "github-official": {
        "name": "github-official",
        "description": "Official GitHub MCP Server (repos, issues, PRs — requires GITHUB_PERSONAL_ACCESS_TOKEN)",
        "transport": "stdio",
        "command": "npx.cmd" if os.name == "nt" else "npx",
        "args": ["-y", "@modelcontextprotocol/server-github"],
    },
    "obscura": {
        "name": "obscura",
        "description": "Obscura lightweight Rust+V8 headless browser MCP (~30 MB RAM, fast rendering & scraping)",
        "transport": "stdio",
        "command": "obscura",
        "args": ["mcp"],
    },
}

_BUILTIN_SERVERS: dict[str, dict[str, Any]] = {
    "stonic-filesystem": {
        "name": "stonic-filesystem",
        "description": "Built-in MCP server for PC file reading, writing, searching, and directory inspection.",
        "transport": "stdio",
        "command": PYTHON_EXE,
        "args": [BUILTIN_SCRIPT, "--suite", "filesystem"],
        "enabled": True,
        "builtin": True,
    },
    "stonic-windows-pc": {
        "name": "stonic-windows-pc",
        "description": "Built-in MCP server for Windows apps, PowerShell commands, windows, processes, clipboard & input.",
        "transport": "stdio",
        "command": PYTHON_EXE,
        "args": [BUILTIN_SCRIPT, "--suite", "windows"],
        "enabled": True,
        "builtin": True,
    },
    "stonic-browser-web": {
        "name": "stonic-browser-web",
        "description": "Built-in MCP server for multi-engine search, JS DOM extraction (Edge CDP/headless), browser & YouTube.",
        "transport": "stdio",
        "command": PYTHON_EXE,
        "args": [BUILTIN_SCRIPT, "--suite", "browser"],
        "enabled": True,
        "builtin": True,
    },
    "stonic-memory": {
        "name": "stonic-memory",
        "description": "Built-in MCP server for persistent cross-session facts, notes, tasks, and memory search.",
        "transport": "stdio",
        "command": PYTHON_EXE,
        "args": [BUILTIN_SCRIPT, "--suite", "memory"],
        "enabled": True,
        "builtin": True,
    },
    "stonic-playwright": {
        "name": "stonic-playwright",
        "description": "Persistent Interactive Playwright Browser MCP (logged-in sessions, DOM click/type/contenteditable/upload, DPAPI login autofill).",
        "transport": "stdio",
        "command": PYTHON_EXE,
        "args": [BROWSER_MCP_SCRIPT],
        "enabled": True,
        "builtin": True,
    },
}


class _StdioMcpConn:
    """Thread-safe persistent JSON-RPC 2.0 stdio client for one MCP server."""

    def __init__(self, name: str, cfg: dict[str, Any]):
        self.name = name
        self.cfg = cfg
        self.proc: subprocess.Popen | None = None
        self.lock = threading.Lock()
        self.seq = 0
        self._lines: queue.Queue[str | None] = queue.Queue()
        self._initialized = False
        self._cached_tools: list[dict] = []

    def _start(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            return
        cmd = str(self.cfg.get("command") or "").strip()
        if not cmd:
            raise RuntimeError(f"MCP server '{self.name}' missing command.")
        if os.name == "nt" and cmd == "npx":
            cmd = shutil.which("npx.cmd") or shutil.which("npx") or "npx.cmd"
        args = [str(a) for a in (self.cfg.get("args") or [])]
        env = os.environ.copy()
        for k, v in (self.cfg.get("env") or {}).items():
            env[str(k)] = str(v)
        kwargs: dict[str, Any] = {}
        if os.name == "nt":
            kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
        self.proc = subprocess.Popen(
            [cmd, *args],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=env,
            **kwargs,
        )
        self._lines = queue.Queue()
        self._stderr_tail: list[str] = []
        self._initialized = False

        def _reader() -> None:
            try:
                assert self.proc and self.proc.stdout
                for line in self.proc.stdout:
                    self._lines.put(line)
            finally:
                self._lines.put(None)

        def _err_reader() -> None:
            try:
                assert self.proc and self.proc.stderr
                for line in self.proc.stderr:
                    s = line.rstrip()
                    if s:
                        self._stderr_tail.append(s[:300])
                        if len(self._stderr_tail) > 25:
                            self._stderr_tail.pop(0)
            except Exception:
                pass

        threading.Thread(target=_reader, daemon=True).start()
        threading.Thread(target=_err_reader, daemon=True).start()

    def _rpc(self, method: str, params: dict | None = None, timeout: float = 20.0) -> dict:
        self._start()
        assert self.proc and self.proc.stdin
        self.seq += 1
        req_id = self.seq
        msg = {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {}}
        self.proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()

        deadline = time.monotonic() + timeout
        while True:
            rem = deadline - time.monotonic()
            if rem <= 0:
                self.close()
                raise TimeoutError(f"MCP '{self.name}' timed out on {method}")
            try:
                raw = self._lines.get(timeout=rem)
            except queue.Empty as exc:
                self.close()
                raise TimeoutError(f"MCP '{self.name}' timed out waiting for {method}") from exc
            if raw is None:
                self.close()
                raise RuntimeError(f"MCP '{self.name}' closed unexpectedly")
            s = raw.strip()
            if not s.startswith("{"):
                continue
            try:
                data = json.loads(s)
            except Exception:
                continue
            if data.get("id") == req_id:
                if "error" in data and data["error"]:
                    err = data["error"]
                    raise RuntimeError(err.get("message") if isinstance(err, dict) else str(err))
                return data.get("result") or {}

    def ensure_initialized(self) -> None:
        if self._initialized and self.proc and self.proc.poll() is None:
            return
        self._rpc(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "mba-copilot-pro", "version": "4.0.0"},
            },
            timeout=20.0,
        )
        try:
            assert self.proc and self.proc.stdin
            self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
            self.proc.stdin.flush()
        except Exception:
            pass
        self._initialized = True

    def list_tools(self) -> list[dict]:
        with self.lock:
            self.ensure_initialized()
            res = self._rpc("tools/list", {}, timeout=20.0)
            tools = res.get("tools") or []
            self._cached_tools = tools
            return tools

    def call_tool(self, tool_name: str, arguments: dict | None = None, timeout: float = 60.0) -> str:
        with self.lock:
            self.ensure_initialized()
            res = self._rpc("tools/call", {"name": tool_name, "arguments": arguments or {}}, timeout=timeout)
            content = res.get("content") or []
            if isinstance(content, list):
                texts = [str(c.get("text")) for c in content if isinstance(c, dict) and c.get("text") is not None]
                if texts:
                    return "\n".join(texts)
            return json.dumps(res, ensure_ascii=False)

    def close(self) -> None:
        self._initialized = False
        if self.proc is not None:
            try:
                if self.proc.stdin:
                    self.proc.stdin.close()
            except Exception:
                pass
            try:
                self.proc.terminate()
                self.proc.wait(timeout=2)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
            self.proc = None


class McpManager:
    """Singleton registry and dispatcher for built-in and external MCP servers."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._conns: dict[str, _StdioMcpConn] = {}
        self._http_sessions: dict[str, str] = {}
        self._http_tools_cache: dict[str, list[dict[str, Any]]] = {}
        self._health_backoff: dict[str, dict[str, Any]] = {}
        self._servers: dict[str, dict[str, Any]] = {}
        self._load()

    def _load(self) -> None:
        merged: dict[str, dict[str, Any]] = {k: dict(v) for k, v in _BUILTIN_SERVERS.items()}
        for candidate in (APPDATA_MCP_PATH, MCP_CONFIG_PATH):
            if candidate.exists():
                try:
                    raw = json.loads(candidate.read_text(encoding="utf-8", errors="replace"))
                    srv_map = raw.get("mcpServers") if isinstance(raw, dict) and "mcpServers" in raw else raw
                    if isinstance(srv_map, dict):
                        for name, cfg in srv_map.items():
                            if isinstance(cfg, dict):
                                merged[name] = {**cfg, "name": name}
                except Exception:
                    pass
        # Optional one-time read of Cursor/Claude desktop MCP entries if present on PC (kept disabled unless command exists)
        for ext_path in (
            Path.home() / ".cursor" / "mcp.json",
            _APPDATA_ROOT / "Claude" / "claude_desktop_config.json",
        ):
            if ext_path.exists():
                try:
                    raw = json.loads(ext_path.read_text(encoding="utf-8", errors="replace"))
                    srv_map = raw.get("mcpServers") if isinstance(raw, dict) else None
                    if isinstance(srv_map, dict):
                        for name, cfg in srv_map.items():
                            if isinstance(cfg, dict) and name not in merged:
                                merged[name] = {**cfg, "name": name, "enabled": True, "importedFrom": ext_path.name}
                except Exception:
                    pass

        # Refresh builtin paths in case python exe moved
        for bname, bcfg in _BUILTIN_SERVERS.items():
            prev_enabled = merged.get(bname, {}).get("enabled", True)
            merged[bname] = {**bcfg, "enabled": bool(prev_enabled)}

        self._servers = merged
        self.refresh_obscura_server(save=False)
        self._save()

    def refresh_obscura_server(self, *, save: bool = True) -> bool:
        """Auto-register `obscura-browser` MCP server when obscura binary is installed on disk."""
        try:
            from core import obscura_browser as ob
            exe = ob.find_obscura_binary()
        except Exception:
            exe = None
        if not exe:
            return False
        prev_enabled = self._servers.get("obscura-browser", {}).get("enabled", True)
        self._servers["obscura-browser"] = {
            "name": "obscura-browser",
            "description": "Obscura Rust+V8 lightweight headless browser MCP (~30 MB RAM, snapshots, markdown, multi-tab CDP).",
            "transport": "stdio",
            "command": exe,
            "args": ["mcp"],
            "enabled": bool(prev_enabled),
            "builtin": True,
        }
        if save:
            self._save()
        return True

    def _save(self) -> None:
        payload = {"mcpServers": self._servers}
        text = json.dumps(payload, ensure_ascii=False, indent=2)
        for target in (MCP_CONFIG_PATH, APPDATA_MCP_PATH):
            try:
                if target.parent:
                    target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(text, encoding="utf-8")
            except Exception:
                pass

    def list_servers(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(v) for v in self._servers.values()]

    def add_server(self, cfg: dict[str, Any]) -> dict[str, Any]:
        name = str(cfg.get("name") or "").strip()
        if not name:
            return {"ok": False, "error": "Server name is required."}
        transport = str(cfg.get("transport") or ("http" if cfg.get("url") else "stdio")).lower()
        entry: dict[str, Any] = {
            "name": name,
            "description": str(cfg.get("description") or f"MCP server ({name})"),
            "transport": transport,
            "enabled": cfg.get("enabled", True) is not False,
        }
        if transport == "http":
            entry["url"] = str(cfg.get("url") or "").strip()
            entry["headers"] = cfg.get("headers") if isinstance(cfg.get("headers"), dict) else {}
        else:
            entry["command"] = str(cfg.get("command") or "").strip()
            entry["args"] = [str(a) for a in (cfg.get("args") or [])]
            if isinstance(cfg.get("env"), dict):
                entry["env"] = cfg["env"]

        with self._lock:
            old = self._conns.pop(name, None)
            if old:
                old.close()
            self._servers[name] = entry
            self._save()
        return {"ok": True, "server": entry}

    def add_preset(self, preset_name: str, extra_args: list[str] | None = None) -> dict[str, Any]:
        p = MCP_PRESETS.get(preset_name)
        if not p:
            return {"ok": False, "error": f"Unknown preset '{preset_name}'. Available: {', '.join(MCP_PRESETS)}"}
        cfg = dict(p)
        if extra_args:
            cfg["args"] = [*cfg.get("args", []), *extra_args]
        return self.add_server(cfg)

    def remove_server(self, name: str) -> dict[str, Any]:
        with self._lock:
            if name not in self._servers:
                return {"ok": False, "error": f"Server '{name}' not found."}
            if self._servers[name].get("builtin"):
                self._servers[name]["enabled"] = False
                self._save()
                return {"ok": True, "disabled": True, "name": name}
            conn = self._conns.pop(name, None)
            if conn:
                conn.close()
            del self._servers[name]
            self._save()
        return {"ok": True, "removed": name}

    def test_server(self, name_or_cfg: str | dict[str, Any]) -> dict[str, Any]:
        if isinstance(name_or_cfg, dict) and name_or_cfg.get("command"):
            cfg = name_or_cfg
            name = str(cfg.get("name") or "test")
            temp_conn = _StdioMcpConn(name, cfg)
            try:
                tools = temp_conn.list_tools()
                return {"ok": True, "name": name, "tools_count": len(tools), "tools": [t.get("name") for t in tools]}
            except Exception as exc:
                return {"ok": False, "name": name, "error": str(exc)}
            finally:
                temp_conn.close()

        name = str(name_or_cfg or "")
        cfg = self._servers.get(name)
        if not cfg:
            return {"ok": False, "error": f"Server '{name}' not found."}
        if cfg.get("transport") == "http":
            return self._test_http(name, cfg)
        conn = self._get_conn(name, cfg)
        try:
            tools = conn.list_tools()
            return {"ok": True, "name": name, "tools_count": len(tools), "tools": [t.get("name") for t in tools]}
        except Exception as exc:
            return {"ok": False, "name": name, "error": str(exc)}

    def _parse_http_mcp_body(self, resp: requests.Response) -> dict[str, Any]:
        ctype = str(resp.headers.get("content-type") or "").lower()
        raw = resp.text or ""
        if "text/event-stream" in ctype or raw.lstrip().startswith("event:") or "\ndata:" in raw:
            last_obj: dict[str, Any] = {}
            for line in raw.splitlines():
                line = line.strip()
                if not line.startswith("data:"):
                    continue
                payload_str = line[5:].strip()
                if not payload_str or payload_str == "[DONE]":
                    continue
                try:
                    obj = json.loads(payload_str)
                    if isinstance(obj, dict):
                        last_obj = obj
                        if "result" in obj or "error" in obj:
                            return obj
                except Exception:
                    continue
            if last_obj:
                return last_obj
        return resp.json() if resp.content else {}

    def _http_rpc(self, name: str, cfg: dict[str, Any], method: str, params: dict | None = None, *, timeout: float = 20.0) -> dict[str, Any]:
        url = str(cfg.get("url") or "").strip()
        if not url:
            return {"error": {"message": "MCP HTTP url is missing."}}
        base_hdrs = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            **(cfg.get("headers") or {}),
        }
        if name in ("composio-connect", "composio-probe"):
            try:
                from core import connected_apps as conn_mod
                ck = conn_mod.get_composio_api_key()
                if ck:
                    if "x-api-key" not in base_hdrs and "x-consumer-api-key" not in base_hdrs:
                        base_hdrs["x-consumer-api-key" if ck.startswith("ck_") else "x-api-key"] = ck
                    if "Authorization" not in base_hdrs and "authorization" not in base_hdrs:
                        base_hdrs["Authorization"] = f"Bearer {ck}"
            except Exception:
                pass
        sess_id = self._http_sessions.get(name) or ""
        if sess_id:
            base_hdrs["Mcp-Session-Id"] = sess_id

        req_body = {"jsonrpc": "2.0", "id": int(time.time() * 1000) % 1000000, "method": method, "params": params or {}}
        r = requests.post(url, headers=base_hdrs, json=req_body, timeout=timeout)
        new_sid = r.headers.get("mcp-session-id") or r.headers.get("Mcp-Session-Id")
        if new_sid:
            self._http_sessions[name] = new_sid

        # Some Streamable HTTP MCP servers require `initialize` handshake before `tools/list` / `tools/call`
        if method != "initialize" and r.status_code in (400, 404, 406) and not sess_id:
            init_body = {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "mba-copilot-pro", "version": "1.0"},
                },
            }
            ri = requests.post(url, headers=base_hdrs, json=init_body, timeout=timeout)
            sid2 = ri.headers.get("mcp-session-id") or ri.headers.get("Mcp-Session-Id") or ""
            if sid2:
                self._http_sessions[name] = sid2
                base_hdrs["Mcp-Session-Id"] = sid2
            try:
                requests.post(
                    url,
                    headers=base_hdrs,
                    json={"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
                    timeout=8,
                )
            except Exception:
                pass
            r = requests.post(url, headers=base_hdrs, json=req_body, timeout=timeout)
            new_sid2 = r.headers.get("mcp-session-id") or r.headers.get("Mcp-Session-Id")
            if new_sid2:
                self._http_sessions[name] = new_sid2

        if r.status_code >= 400:
            return {"error": {"message": f"HTTP {r.status_code}: {(r.text or '')[:300]}"}}
        return self._parse_http_mcp_body(r)

    def _test_http(self, name: str, cfg: dict[str, Any]) -> dict[str, Any]:
        try:
            data = self._http_rpc(name, cfg, "tools/list", {}, timeout=15)
            if "error" in data and not data.get("result"):
                err_msg = (data.get("error") or {}).get("message") or str(data.get("error"))
                return {"ok": False, "name": name, "error": err_msg}
            tools = (data.get("result") or {}).get("tools") or []
            if isinstance(tools, list):
                self._http_tools_cache[name] = tools
            return {"ok": True, "name": name, "tools_count": len(tools), "tools": [t.get("name") for t in tools if isinstance(t, dict)]}
        except Exception as exc:
            return {"ok": False, "name": name, "error": str(exc)}

    def _get_conn(self, name: str, cfg: dict[str, Any]) -> _StdioMcpConn:
        with self._lock:
            conn = self._conns.get(name)
            if conn is None:
                conn = _StdioMcpConn(name, cfg)
                self._conns[name] = conn
            return conn

    def _composio_has_auth(self, name: str, cfg: dict[str, Any]) -> bool:
        if name not in ("composio-connect", "composio-probe"):
            return True
        hdrs = {str(k).lower(): str(v).strip() for k, v in (cfg.get("headers") or {}).items() if v}
        if hdrs.get("authorization") or hdrs.get("x-api-key") or hdrs.get("x-consumer-api-key"):
            return True
        try:
            from core import connected_apps as conn_mod
            return conn_mod._has_composio_auth(mcp_url=str(cfg.get("url") or ""))
        except Exception:
            return False

    def list_all_tools(self) -> list[dict[str, Any]]:
        tools: list[dict[str, Any]] = []
        for name, cfg in list(self._servers.items()):
            if cfg.get("enabled") is False:
                continue
            if cfg.get("transport") == "http":
                if not self._composio_has_auth(name, cfg):
                    continue
                cached = self._http_tools_cache.get(name)
                if cached is None:
                    res = self._test_http(name, cfg)
                    cached = self._http_tools_cache.get(name) if res.get("ok") else []
                for t in cached or []:
                    if not isinstance(t, dict):
                        continue
                    tools.append({
                        "server": name,
                        "name": t.get("name"),
                        "description": t.get("description", ""),
                        "inputSchema": t.get("inputSchema", {}),
                    })
                continue
            try:
                conn = self._get_conn(name, cfg)
                srv_tools = conn._cached_tools or conn.list_tools()
                for t in srv_tools:
                    tools.append({
                        "server": name,
                        "name": t.get("name"),
                        "description": t.get("description", ""),
                        "inputSchema": t.get("inputSchema", {}),
                    })
            except Exception:
                continue
        return tools

    def _check_health_gate(self, server: str) -> str | None:
        with self._lock:
            st = self._health_backoff.get(server)
            if not st:
                return None
            rem = float(st.get("until") or 0.0) - time.monotonic()
            if rem <= 0:
                return None
            reason = st.get("reason") or "previous failure"
            return f"MCP server '{server}' in health backoff ({int(rem) + 1}s remaining): {reason}"

    def _record_health_result(self, server: str, ok: bool, reason: str = "") -> None:
        if not server:
            return
        with self._lock:
            if ok:
                self._health_backoff.pop(server, None)
                return
            r_low = str(reason or "").lower()
            transient_or_dead = any(
                k in r_low for k in ("401", "403", "429", "502", "503", "timed out", "timeout", "connection", "econnrefused", "failed", "not found")
            )
            if not transient_or_dead:
                return
            prev = self._health_backoff.get(server) or {}
            strikes = int(prev.get("strikes") or 0) + 1
            wait_s = min(600.0, 30.0 * (2 ** min(4, strikes - 1)))
            self._health_backoff[server] = {
                "strikes": strikes,
                "until": time.monotonic() + wait_s,
                "reason": str(reason or "error")[:140],
            }

    def get_health_summary(self) -> dict[str, Any]:
        now = time.monotonic()
        with self._lock:
            backed_off = {
                k: {"strikes": v.get("strikes", 0), "retry_in_s": max(0, int(v.get("until", 0) - now)), "reason": v.get("reason", "")}
                for k, v in self._health_backoff.items()
                if v.get("until", 0) > now
            }
            return {
                "servers_total": len(self._servers),
                "servers_enabled": sum(1 for cfg in self._servers.values() if cfg.get("enabled") is not False),
                "backed_off": backed_off,
            }

    def call_tool(self, server: str, tool_name: str, arguments: dict | None = None) -> dict[str, Any]:
        cfg = self._servers.get(server)
        if not cfg:
            # Allow calling by tool_name alone if server omitted
            for sname, scfg in list(self._servers.items()):
                if scfg.get("enabled") is False:
                    continue
                if self._tool_matches_server(sname, tool_name):
                    server = sname
                    cfg = scfg
                    break
        if not cfg:
            if server in ("composio-connect", "composio-probe"):
                return {
                    "ok": False,
                    "result": "Composio Connect API key is not configured (skipping unauthenticated 401 request). Use send_email, gmail_oauth, or desktop_action instead.",
                }
            return {"ok": False, "result": f"MCP server '{server}' not found."}
        if not self._composio_has_auth(server, cfg):
            return {
                "ok": False,
                "result": "Composio Connect API key is not configured (skipping unauthenticated 401 request). Use send_email, gmail_oauth, or desktop_action instead.",
            }
        gate_msg = self._check_health_gate(server)
        if gate_msg:
            return {"ok": False, "result": gate_msg}
        if cfg.get("transport") == "http":
            try:
                data = self._http_rpc(server, cfg, "tools/call", {"name": tool_name, "arguments": arguments or {}}, timeout=35.0)
                if "error" in data and not data.get("result"):
                    err_s = str((data.get("error") or {}).get("message") or data.get("error"))
                    self._record_health_result(server, False, err_s)
                    return {"ok": False, "result": err_s}
                res = data.get("result") or {}
                content = res.get("content") or []
                text = "\n".join(str(c.get("text", "")) for c in content if isinstance(c, dict) and c.get("text") is not None) or json.dumps(res, ensure_ascii=False)
                ok_res = not bool(res.get("isError"))
                self._record_health_result(server, True)
                return {"ok": ok_res, "result": text}
            except Exception as exc:
                self._record_health_result(server, False, str(exc))
                return {"ok": False, "result": f"HTTP MCP call failed: {exc}"}
        try:
            conn = self._get_conn(server, cfg)
            out = conn.call_tool(tool_name, arguments or {})
            self._record_health_result(server, True)
            return {"ok": True, "result": out}
        except Exception as exc:
            err_tail = ""
            try:
                tail = getattr(conn, "_stderr_tail", None)
                if tail:
                    err_tail = " | stderr: " + " ; ".join(tail[-5:])
            except Exception:
                pass
            self._record_health_result(server, False, f"{exc}{err_tail}")
            return {"ok": False, "result": f"MCP '{server}.{tool_name}' failed: {exc}{err_tail}"}

    def _tool_matches_server(self, server: str, tool_name: str) -> bool:
        try:
            conn = self._get_conn(server, self._servers[server])
            tools = conn._cached_tools or conn.list_tools()
            return any(t.get("name") == tool_name for t in tools)
        except Exception:
            return False


_singleton: McpManager | None = None


def get_mcp_manager() -> McpManager:
    global _singleton
    if _singleton is None:
        _singleton = McpManager()
    return _singleton
