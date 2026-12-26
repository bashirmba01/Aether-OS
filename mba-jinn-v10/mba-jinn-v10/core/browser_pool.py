"""Per-agent isolated Playwright browser process pool with proxy, UA & live screen capture."""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import re
import sys
import threading
import time
from typing import Any

from core.mcp_client import _StdioMcpConn
from core import site_vault

BASE_DIR = Path(__file__).resolve().parent.parent
BROWSER_SCRIPT = str(BASE_DIR / "mcp_servers" / "browser_mcp.py")
# APPDATA is Windows-only; fall back to ~/.mba-jinn elsewhere so profiles
# are not created relative to the CWD on Linux/macOS.
PROFILES_ROOT = (Path(os.environ["APPDATA"]) / "MBACopilotPro" / "agent_profiles"
                 if os.environ.get("APPDATA")
                 else Path.home() / ".mba-jinn" / "MBACopilotPro" / "agent_profiles")

_LOCK = threading.Lock()
_PROCS: dict[str, tuple[str, _StdioMcpConn]] = {}


def _safe_id(agent_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "_", (agent_id or "default").strip().lower()) or "default"


def profile_dir_for(agent_id: str) -> Path:
    return PROFILES_ROOT / _safe_id(agent_id)


def _resolved_proxy(agent_id: str, b: dict[str, Any]) -> str:
    raw = str(b.get("proxy") or "").strip()
    if raw and ("***@" in raw or b.get("proxyVaulted")):
        cred = site_vault.resolve_for_browser("agent-proxy", agent_id=agent_id)
        if cred and cred.get("password"):
            return str(cred["password"]).strip()
    return raw


def _agent_sig(agent: dict[str, Any]) -> str:
    aid = _safe_id(str(agent.get("id") or "default"))
    b = agent.get("browser") if isinstance(agent.get("browser"), dict) else {}
    return json.dumps(
        {
            "proxy": _resolved_proxy(str(agent.get("id") or aid), b),
            "ua": b.get("user_agent", ""),
            "vp": b.get("viewport", "1366x840"),
            "loc": b.get("locale", ""),
            "tz": b.get("timezone", ""),
            "hl": bool(b.get("headless", False)),
            "eng": str(b.get("engine") or "auto").strip().lower(),
        },
        sort_keys=True,
    )


_INTERACTIVE_ONLY_TOOLS = frozenset({
    "web_upload",
    "web_social_post",
    "web_fill_saved_login",
    "web_vision_click",
    "web_wait_upload",
    "web_verify_screen",
    "web_wa_status",
    "web_live_frame",
    "web_click_xy",
    "web_type_active",
})
_OBSCURA_STATELESS_TOOLS = frozenset({
    "web_extract_text",
    "web_extract_structured",
    "web_screenshot",
})
_INTERACTIVE_HOSTS = (
    "web.whatsapp.com",
    "mail.google.com",
    "accounts.google.com",
    "facebook.com",
    "studio.youtube.com",
)


def resolve_engine(
    agent: dict[str, Any],
    *,
    tool_name: str = "",
    arguments: dict[str, Any] | None = None,
    interactive: bool = False,
) -> str:
    """Choose between ultra-light Obscura (~30 MB) and full Playwright Chromium per agent & task."""
    b = agent.get("browser") if isinstance(agent.get("browser"), dict) else {}
    pref = str(b.get("engine") or "auto").strip().lower()
    if pref == "chromium" or interactive or not b.get("headless", False):
        return "chromium"
    if tool_name in _INTERACTIVE_ONLY_TOOLS:
        return "chromium"

    from core import obscura_browser as ob
    if not ob.is_installed():
        return "chromium"

    target_url = str((arguments or {}).get("url") or "").lower()
    if any(h in target_url for h in _INTERACTIVE_HOSTS):
        return "chromium"

    if pref == "obscura":
        return "obscura"

    # Auto mode: route stateless headless read/extract/screenshot calls through Obscura
    # whenever this agent doesn't already have an active persistent Chrome/Edge window.
    aid = _safe_id(str(agent.get("id") or "default"))
    if tool_name in _OBSCURA_STATELESS_TOOLS and target_url and not is_browser_running(aid):
        return "obscura"
    return "chromium"


def _build_conn(agent: dict[str, Any]) -> _StdioMcpConn:
    raw_aid = str(agent.get("id") or "default")
    aid = _safe_id(raw_aid)
    pdir = profile_dir_for(aid)
    pdir.mkdir(parents=True, exist_ok=True)
    b = agent.get("browser") if isinstance(agent.get("browser"), dict) else {}
    proxy_val = _resolved_proxy(raw_aid, b)
    eng = resolve_engine(agent, interactive=not bool(b.get("headless", False)))
    cdp_url = ""
    if eng == "obscura":
        try:
            from core import obscura_browser as ob
            st = ob.get_daemon().start(workers=2, proxy=proxy_val)
            if st.get("ok") and (st.get("cdp_http") or st.get("cdp_ws")):
                cdp_url = str(st.get("cdp_http") or st.get("cdp_ws"))
        except Exception:
            cdp_url = ""
    env = {
        "MBA_AGENT_ID": aid,
        "MBA_AGENT_PROFILE_DIR": str(pdir),
        "MBA_AGENT_SCREEN_PATH": str(pdir / "live_screen.jpg"),
        "MBA_AGENT_PROXY": proxy_val,
        "MBA_AGENT_UA": str(b.get("user_agent") or "").strip(),
        "MBA_AGENT_VIEWPORT": str(b.get("viewport") or "1366x840").strip(),
        "MBA_AGENT_LOCALE": str(b.get("locale") or "").strip(),
        "MBA_AGENT_TIMEZONE": str(b.get("timezone") or "").strip(),
        "MBA_AGENT_CDP_URL": cdp_url,
        "STONIC_BROWSER_HEADLESS": "1" if b.get("headless") else "0",
    }
    return _StdioMcpConn(
        f"agent-browser-{aid}",
        {
            "transport": "stdio",
            "command": sys.executable,
            "args": [BROWSER_SCRIPT, "--profile", aid],
            "env": env,
        },
    )


def _get_conn(agent: dict[str, Any]) -> _StdioMcpConn:
    aid = _safe_id(str(agent.get("id") or "default"))
    sig = _agent_sig(agent)
    with _LOCK:
        cur = _PROCS.get(aid)
        if cur is not None:
            cur_sig, cur_conn = cur
            alive = cur_conn.proc is not None and cur_conn.proc.poll() is None
            if cur_sig == sig and (alive or cur_conn.proc is None):
                return cur_conn
            try:
                cur_conn.close()
            except Exception:
                pass
            _PROCS.pop(aid, None)
        conn = _build_conn(agent)
        _PROCS[aid] = (sig, conn)
        return conn


def is_browser_running(agent_id: str) -> bool:
    aid = _safe_id(agent_id)
    with _LOCK:
        cur = _PROCS.get(aid)
        if not cur:
            return False
        _, conn = cur
        return conn.proc is not None and conn.proc.poll() is None


def close_browser(agent_id: str) -> bool:
    aid = _safe_id(agent_id)
    with _LOCK:
        cur = _PROCS.pop(aid, None)
    if cur:
        try:
            cur[1].close()
        except Exception:
            pass
        return True
    return False


def _run_obscura_stateless(agent: dict[str, Any], tool_name: str, args: dict[str, Any]) -> dict[str, Any] | None:
    """Execute lightweight read/extract/screenshot tool via Obscura (~30 MB, no Chromium launch)."""
    from core import obscura_browser as ob

    raw_aid = str(agent.get("id") or "default")
    b = agent.get("browser") if isinstance(agent.get("browser"), dict) else {}
    proxy_val = _resolved_proxy(raw_aid, b)
    url = str(args.get("url") or "").strip()
    if not url:
        return None
    if tool_name == "web_extract_text":
        res = ob.fetch_page(url, dump="text", proxy=proxy_val)
        if res.get("ok"):
            return {"ok": True, "engine": "obscura", "result": f"URL: {res['url']}\n\n{res['content'][:6500]}"}
        return None
    if tool_name == "web_extract_structured":
        res = ob.fetch_page(url, dump="markdown", proxy=proxy_val)
        if res.get("ok"):
            return {"ok": True, "engine": "obscura", "result": res["content"][:7000]}
        return None
    if tool_name == "web_screenshot":
        fn = str(args.get("filename") or "").strip()
        out_p = str(ob.DEFAULT_SCREENSHOT_DIR / os.path.basename(fn)) if fn else ""
        res = ob.screenshot_url(url, out_p, proxy=proxy_val)
        if res.get("ok") and res.get("screenshot_exists"):
            return {"ok": True, "engine": "obscura", "result": f"Obscura screenshot saved at: {res['screenshot']} (URL: {res['url']})"}
        return None
    return None


def call_tool(agent: dict[str, Any], tool_name: str, arguments: dict[str, Any] | None = None, *, timeout: float = 65.0) -> dict[str, Any]:
    """Execute any browser_mcp tool via dual-engine routing (Obscura fast lane or persistent Chrome/Edge)."""
    aid = _safe_id(str(agent.get("id") or "default"))
    args_dict = dict(arguments or {})
    if resolve_engine(agent, tool_name=tool_name, arguments=args_dict) == "obscura":
        fast = _run_obscura_stateless(agent, tool_name, args_dict)
        if fast is not None:
            return fast
    last_exc: Exception | None = None
    for attempt in range(2):
        try:
            conn = _get_conn(agent)
            out = conn.call_tool(tool_name, args_dict, timeout=timeout)
            return {"ok": True, "result": out}
        except Exception as exc:
            last_exc = exc
            close_browser(aid)
            if attempt == 0:
                time.sleep(0.35)
                continue
    return {"ok": False, "result": f"Agent browser '{agent.get('id')}' error: {last_exc}"}


def open_login_browser(agent: dict[str, Any], url: str = "") -> dict[str, Any]:
    """Open the agent's isolated visible browser window so the user can sign in once."""
    target = (url or "").strip()
    if not target:
        targets = agent.get("target_urls") or []
        target = str(targets[0]) if targets else "https://www.google.com/"
    return call_tool(agent, "web_open", {"url": target})


def get_live_frame(agent: dict[str, Any], *, force_refresh: bool = False) -> dict[str, Any]:
    """Return latest live JPEG data URL + URL/title metadata for Visual Hub Agent Monitor."""
    aid = _safe_id(str(agent.get("id") or "default"))
    pdir = profile_dir_for(aid)
    img_path = pdir / "live_screen.jpg"
    meta_path = pdir / "live_meta.json"

    if force_refresh and is_browser_running(aid):
        try:
            call_tool(agent, "web_live_frame", {}, timeout=8.0)
        except Exception:
            pass

    meta: dict[str, Any] = {}
    if meta_path.is_file():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            meta = {}

    data_url = ""
    if img_path.is_file():
        try:
            raw = img_path.read_bytes()
            if raw:
                data_url = "data:image/jpeg;base64," + base64.b64encode(raw).decode("ascii")
        except Exception:
            data_url = ""

    return {
        "ok": True,
        "agentId": aid,
        "browserRunning": is_browser_running(aid),
        "hasFrame": bool(data_url),
        "imageDataUrl": data_url,
        "url": str(meta.get("url") or ""),
        "title": str(meta.get("title") or ""),
        "hasCaptcha": bool(meta.get("hasCaptcha")),
        "proxyError": bool(meta.get("proxyError")) or str(meta.get("url") or "").startswith("chrome-error://"),
        "proxy": str(meta.get("proxy") or ""),
        "error": str(meta.get("error") or ""),
        "aiCursor": meta.get("aiCursor") if isinstance(meta.get("aiCursor"), dict) else None,
        "elements": meta.get("elements") if isinstance(meta.get("elements"), list) else [],
        "updatedAt": meta.get("ts") or 0,
    }
