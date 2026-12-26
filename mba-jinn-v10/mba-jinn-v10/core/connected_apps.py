"""Connected Apps Hub (Composio v3 BYOK + Native Local App Connectors).

Mirrors Jarvis V5's Connected Apps design:
  1. Catalog of major apps (Gmail, Composio, GitHub, Google Calendar, Notion,
     Google Sheets, Slack, Supabase, Facebook, YouTube).
  2. Browser OAuth via Composio v3 (`/api/v3/connected_accounts/link`) when a
     Composio API key is set, plus built-in local connectors / MCP presets
     when working offline/zero-cloud.
  3. Per-skill risk classification & defaults:
       - read ("Can look"):          ON by default
       - write ("Can change"):       OFF by default (user enables in Settings)
       - irreversible ("Can delete"): OFF by default
  4. Universal LLM meta-tools (`list_app_skills`, `app_skill`) + high-frequency
     shortcuts (`search_email`, `read_email`, `create_email_draft`, `send_email`,
     `list_calendar_events`, `create_calendar_event`, `compose_writing`).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import time
import threading
from typing import Any
from urllib.parse import urlparse

import requests

BASE_DIR = Path(__file__).resolve().parent.parent
PREFS_PATH = BASE_DIR / "data" / "connected_apps_prefs.json"
_APPDATA_ROOT = (Path(os.environ["APPDATA"]) if os.environ.get("APPDATA")
                 else Path.home() / ".mba-jinn")
TOKENS_PATH = _APPDATA_ROOT / "MBACopilotPro" / "connected_apps_local.json"
COMPOSIO_BASE = "https://backend.composio.dev/api/v3"
COMPOSIO_BASE_V31 = "https://backend.composio.dev/api/v3.1"
COMPOSIO_MCP_DEFAULT = "https://connect.composio.dev/mcp"
_LOCK = threading.Lock()
_COMPOSIO_KEY_MEM: str = ""
_COMPOSIO_LAST_DIAG: dict[str, Any] = {}
_MCP_ACCS_CACHE: dict[str, Any] = {"ts": 0.0, "sig": "", "items": []}


def _invalidate_composio_cache() -> None:
    _MCP_ACCS_CACHE["ts"] = 0.0
    _MCP_ACCS_CACHE["sig"] = ""
    _MCP_ACCS_CACHE["items"] = []

APP_CATALOG: list[dict[str, Any]] = [
    {
        "slug": "gmail",
        "name": "Gmail",
        "blurb": "Search, read, draft, and send emails from your Gmail account.",
        "mark": "M",
        "skills": [
            {"id": "GMAIL_FETCH_EMAILS", "name": "Search & list emails", "description": "Read or search emails in inbox", "kind": "read", "args": {"query": "Gmail query string", "max_results": "int 1-10"}},
            {"id": "GMAIL_GET_MESSAGE", "name": "Read full email", "description": "Read full body of an email by message_id", "kind": "read", "args": {"message_id": "id from search"}},
            {"id": "GMAIL_CREATE_EMAIL_DRAFT", "name": "Create email draft", "description": "Save a draft without sending", "kind": "write", "args": {"recipient_email": "to email", "subject": "subject", "body": "body"}},
            {"id": "GMAIL_SEND_EMAIL", "name": "Send email", "description": "Send email (requires confirmation)", "kind": "write", "args": {"recipient_email": "to email", "subject": "subject", "body": "body"}},
            {"id": "GMAIL_DELETE_MESSAGE", "name": "Delete email", "description": "Move email to trash", "kind": "irreversible", "args": {"message_id": "id"}},
        ],
    },
    {
        "slug": "googlecalendar",
        "name": "Google Calendar",
        "blurb": "View schedule, find events, create or delete calendar meetings.",
        "mark": "31",
        "skills": [
            {"id": "GOOGLECALENDAR_LIST_EVENTS", "name": "List calendar events", "description": "Read upcoming calendar schedule", "kind": "read", "args": {"timeMin": "RFC3339 start", "timeMax": "RFC3339 end", "q": "optional filter"}},
            {"id": "GOOGLECALENDAR_CREATE_EVENT", "name": "Create calendar event", "description": "Schedule a new meeting", "kind": "write", "args": {"summary": "title", "start_datetime": "YYYY-MM-DDTHH:MM:SS", "end_datetime": "YYYY-MM-DDTHH:MM:SS"}},
            {"id": "GOOGLECALENDAR_DELETE_EVENT", "name": "Delete calendar event", "description": "Cancel and remove an event", "kind": "irreversible", "args": {"event_id": "calendar event id"}},
        ],
    },
    {
        "slug": "composio",
        "name": "Composio",
        "blurb": "Connect 250+ cloud apps with one Composio BYOK API key and browser OAuth.",
        "mark": "C",
        "skills": [
            {"id": "COMPOSIO_LIST_TOOLKITS", "name": "List available toolkits", "description": "Browse connected and supported toolkits", "kind": "read", "args": {}},
        ],
    },
    {
        "slug": "github",
        "name": "GitHub",
        "blurb": "Inspect repos, issues, pull requests, and automate code workflows.",
        "mark": "GH",
        "skills": [
            {"id": "GITHUB_LIST_REPOS", "name": "List repositories", "description": "List user repositories", "kind": "read", "args": {}},
            {"id": "GITHUB_LIST_ISSUES", "name": "List issues", "description": "Read open issues in a repository", "kind": "read", "args": {"owner": "org/user", "repo": "repo name"}},
            {"id": "GITHUB_CREATE_ISSUE", "name": "Create issue", "description": "Open a new GitHub issue", "kind": "write", "args": {"owner": "org/user", "repo": "repo name", "title": "issue title", "body": "description"}},
            {"id": "GITHUB_CLOSE_ISSUE", "name": "Close issue", "description": "Close an existing issue", "kind": "irreversible", "args": {"owner": "org/user", "repo": "repo", "issue_number": "number"}},
        ],
    },
    {
        "slug": "notion",
        "name": "Notion",
        "blurb": "Search Notion pages, read databases, and create structured notes.",
        "mark": "N",
        "skills": [
            {"id": "NOTION_SEARCH_NOTION_PAGE", "name": "Search pages", "description": "Search workspace pages and databases", "kind": "read", "args": {"query": "search query"}},
            {"id": "NOTION_CREATE_NOTION_PAGE", "name": "Create page", "description": "Add a new Notion page", "kind": "write", "args": {"parent_id": "page or database id", "title": "page title", "content": "text"}},
            {"id": "NOTION_ARCHIVE_PAGE", "name": "Archive page", "description": "Move a Notion page to trash", "kind": "irreversible", "args": {"page_id": "page id"}},
        ],
    },
    {
        "slug": "googlesheets",
        "name": "Google Sheets",
        "blurb": "Read spreadsheets, append rows, and update live tables.",
        "mark": "GS",
        "skills": [
            {"id": "GOOGLESHEETS_BATCH_GET", "name": "Read sheet values", "description": "Read cells from a Google Sheet", "kind": "read", "args": {"spreadsheet_id": "sheet id", "ranges": "A1:Z50"}},
            {"id": "GOOGLESHEETS_APPEND_DIMENSION", "name": "Append rows", "description": "Write or append rows to a sheet", "kind": "write", "args": {"spreadsheet_id": "sheet id", "range": "Sheet1!A1", "values": "JSON 2D array"}},
        ],
    },
    {
        "slug": "slack",
        "name": "Slack",
        "blurb": "Read channels and send Slack messages with confirmation.",
        "mark": "#",
        "skills": [
            {"id": "SLACK_LIST_CHANNELS", "name": "List Slack channels", "description": "View public and private channels", "kind": "read", "args": {}},
            {"id": "SLACK_READ_MESSAGES", "name": "Read channel messages", "description": "Fetch recent channel history", "kind": "read", "args": {"channel": "channel id"}},
            {"id": "SLACK_SENDS_A_MESSAGE_TO_A_SLACK_CHANNEL", "name": "Send Slack message", "description": "Post a message to a Slack channel", "kind": "write", "args": {"channel": "channel id or #name", "text": "message text"}},
        ],
    },
    {
        "slug": "supabase",
        "name": "Supabase",
        "blurb": "Inspect tables and run authorized queries on your Supabase project.",
        "mark": "SB",
        "skills": [
            {"id": "SUPABASE_SELECT_ROWS", "name": "Query table rows", "description": "Read rows from a Supabase REST table", "kind": "read", "args": {"table": "table name", "limit": "row limit"}},
            {"id": "SUPABASE_INSERT_ROW", "name": "Insert row", "description": "Insert a JSON record into Supabase table", "kind": "write", "args": {"table": "table name", "data": "JSON object"}},
        ],
    },
    {
        "slug": "facebook",
        "name": "Facebook Pages & Browser",
        "blurb": "Manage Facebook Pages, compose posts, read/reply to comments via Graph API or Playwright session.",
        "mark": "FB",
        "skills": [
            {"id": "FB_OPEN_PAGE", "name": "Open Facebook / Page", "description": "Open Facebook in persistent logged-in browser", "kind": "read", "args": {"url": "optional page URL"}},
            {"id": "FB_READ_COMMENTS", "name": "Read Facebook post comments", "description": "Read comments on a Facebook post or Page via Graph API or Playwright", "kind": "read", "args": {"post_id": "optional post ID", "post_url": "optional Facebook post URL", "limit": "optional max comments"}},
            {"id": "FB_CREATE_POST", "name": "Draft / publish Facebook post", "description": "Type post text in Facebook composer (and optionally publish)", "kind": "write", "args": {"text": "post body", "page_url": "optional page url", "publish": "bool default false"}},
            {"id": "FB_REPLY_COMMENT", "name": "Reply to Facebook comment", "description": "Reply to a comment on a Facebook Page/post via Graph API or browser", "kind": "write", "args": {"comment_id": "optional comment ID", "post_url": "optional post URL", "message": "reply text"}},
            {"id": "FB_AUTO_ENGAGE", "name": "Trainable AI comment auto-reply", "description": "Read unanswered Page comments and draft/send trained AI replies", "kind": "write", "args": {"page_id": "optional page ID", "persona_prompt": "reply tone & instructions", "limit": "max posts", "dry_run": "bool default true"}},
        ],
    },
    {
        "slug": "youtube",
        "name": "YouTube & Studio",
        "blurb": "Search videos, fetch transcripts, or automate YouTube Studio via persistent browser.",
        "mark": "YT",
        "skills": [
            {"id": "YT_SEARCH_VIDEOS", "name": "Search YouTube", "description": "Search videos and links on YouTube", "kind": "read", "args": {"query": "search query"}},
            {"id": "YT_OPEN_STUDIO", "name": "Open YouTube Studio", "description": "Open YouTube Studio in logged-in browser", "kind": "read", "args": {}},
        ],
    },
    {
        "slug": "whatsapp",
        "name": "WhatsApp Desktop & Web",
        "blurb": "Read chats, send messages via Windows Desktop WhatsApp / Bridge / Browser, and configure trained auto-reply.",
        "mark": "WA",
        "skills": [
            {"id": "WHATSAPP_READ_CHATS", "name": "Read WhatsApp chats / status", "description": "Inspect incoming WhatsApp messages via Bridge and check Desktop/Browser readiness", "kind": "read", "args": {"contact": "optional contact filter", "limit": "optional count (default 10)"}},
            {"id": "WHATSAPP_SEND_MESSAGE", "name": "Send WhatsApp message", "description": "Send message via Bridge, running Browser WhatsApp Web tab, or Windows Desktop WhatsApp", "kind": "write", "args": {"to": "contact name or phone number", "message": "message text", "browser": "optional comet/chrome/edge"}},
            {"id": "WHATSAPP_REPLY_CHAT", "name": "Reply in WhatsApp chat", "description": "Reply to a contact or current chat in Desktop WhatsApp / Web", "kind": "write", "args": {"to": "contact name or number", "message": "reply text", "browser": "optional browser"}},
            {"id": "WHATSAPP_AUTOPILOT", "name": "Configure trainable AI auto-chat", "description": "Enable/disable or train automatic WhatsApp replies with custom persona prompt", "kind": "write", "args": {"enabled": "bool", "persona_prompt": "reply style & training notes", "reply_groups": "bool"}},
        ],
    },
]


def _load_prefs() -> dict[str, Any]:
    if PREFS_PATH.is_file():
        try:
            d = json.loads(PREFS_PATH.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                return d
        except Exception:
            pass
    return {"skills": {}, "local_connections": {}}


def _save_prefs(prefs: dict[str, Any]) -> None:
    PREFS_PATH.parent.mkdir(parents=True, exist_ok=True)
    PREFS_PATH.write_text(json.dumps(prefs, indent=2, ensure_ascii=False), encoding="utf-8")


def set_composio_api_key(key: str) -> None:
    global _COMPOSIO_KEY_MEM
    clean = (key or "").strip()
    _COMPOSIO_KEY_MEM = clean
    if clean:
        os.environ["COMPOSIO_API_KEY"] = clean
    _invalidate_composio_cache()
    try:
        from core import mcp_client as mcp_mod
        mgr = mcp_mod.get_mcp_manager()
        mgr._http_sessions.pop("composio-connect", None)
        mgr._http_tools_cache.pop("composio-connect", None)
        if clean:
            _register_composio_mcp(key=clean)
    except Exception:
        pass


def get_composio_api_key() -> str:
    if _COMPOSIO_KEY_MEM:
        return _COMPOSIO_KEY_MEM
    env = os.environ.get("COMPOSIO_API_KEY", "").strip()
    if env:
        return env
    appdata = Path(os.environ.get("APPDATA", ""))
    for kf in (
        appdata / "aether-os" / "Storage" / "composio_key.json",
        appdata / "AetherOS" / "Storage" / "composio_key.json",
        appdata / "MBACopilotPro" / "Storage" / "composio_key.json",
        appdata / "Stonic AI" / "Storage" / "composio_key.json",
    ):
        if kf.is_file():
            try:
                d = json.loads(kf.read_text(encoding="utf-8"))
                if isinstance(d, dict) and "dpapi" not in str(d.get("enc") or "").lower():
                    for k in ("token", "apiKey", "key", "composioKey", "composioApiKey", "value"):
                        tok = str(d.get(k) or "").strip()
                        if tok:
                            return tok
            except Exception:
                pass
    return ""


def _composio_headers(key: str | None = None, *, consumer: bool | None = None) -> dict[str, str]:
    k = (key if key is not None else get_composio_api_key()).strip()
    is_ck = consumer if consumer is not None else k.startswith("ck_")
    hdr = {"Content-Type": "application/json"}
    if k:
        hdr["x-consumer-api-key" if is_ck else "x-api-key"] = k
    return hdr


def set_composio_mcp_url(url: str) -> dict[str, Any]:
    """Store optional Composio Connect Agents MCP URL and register HTTP MCP server."""
    clean = (url or "").strip()
    with _LOCK:
        prefs = _load_prefs()
        prefs["composio_mcp_url"] = clean
        _save_prefs(prefs)
    _invalidate_composio_cache()
    if clean:
        _register_composio_mcp(clean)
    return {"ok": True, "mcpUrl": clean}


def get_composio_mcp_url() -> str:
    with _LOCK:
        prefs = _load_prefs()
    return str(prefs.get("composio_mcp_url") or os.environ.get("COMPOSIO_MCP_URL") or "").strip()


def _is_authenticated_mcp_url(url: str | None = None) -> bool:
    """True only if an MCP URL embeds session/user auth or differs from bare public default."""
    clean = str(url if url is not None else get_composio_mcp_url()).strip().rstrip("/")
    if not clean:
        return False
    if clean.lower() == COMPOSIO_MCP_DEFAULT.rstrip("/").lower():
        return False
    try:
        pu = urlparse(clean)
        if pu.query:
            return True
        path = (pu.path or "").strip("/")
        if "composio.dev" in (pu.netloc or "").lower() and path.lower() in ("", "mcp"):
            return False
    except Exception:
        return False
    return True


def _has_composio_auth(key: str | None = None, mcp_url: str | None = None) -> bool:
    k = (key if key is not None else get_composio_api_key()).strip()
    if k:
        return True
    return _is_authenticated_mcp_url(mcp_url)


def _register_composio_mcp(url: str = "", key: str = "") -> bool:
    try:
        from core import mcp_client as mcp_mod
        target_url = (url or get_composio_mcp_url() or COMPOSIO_MCP_DEFAULT).strip()
        if not target_url:
            return False
        mgr = mcp_mod.get_mcp_manager()
        existing = mgr._servers.get("composio-connect")
        if (
            isinstance(existing, dict)
            and existing.get("url") == target_url
            and not existing.get("headers")
            and existing.get("enabled") is True
        ):
            return True
        mgr.add_server({
            "name": "composio-connect",
            "description": "Composio Connect Hosted MCP (Gmail, Calendar, GitHub, Slack, Notion, etc.)",
            "transport": "http",
            "url": target_url,
            "headers": {},
            "enabled": True,
        })
        return True
    except Exception:
        return False


def _normalize_toolkit_slug(raw: Any) -> str:
    s = str(raw or "").strip().lower().replace("-", "_").replace(" ", "_")
    aliases = {
        "google_calendar": "googlecalendar",
        "calendar": "googlecalendar",
        "google_sheets": "googlesheets",
        "sheets": "googlesheets",
        "gmail": "gmail",
        "github": "github",
        "notion": "notion",
        "slack": "slack",
        "supabase": "supabase",
    }
    return aliases.get(s, s.replace("_", ""))


def _extract_composio_items(data: Any) -> list[dict[str, Any]]:
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)]
    if isinstance(data, dict):
        for k in ("items", "connectedAccounts", "connected_accounts", "data"):
            v = data.get(k)
            if isinstance(v, list):
                return [x for x in v if isinstance(x, dict)]
    return []


def diagnose_composio() -> dict[str, Any]:
    """Run safe live diagnostics on the current Composio key (Open Platform + Consumer MCP) without returning secrets."""
    key = get_composio_api_key()
    mcp_url = get_composio_mcp_url()
    has_auth_mcp = _is_authenticated_mcp_url(mcp_url)
    diag: dict[str, Any] = {
        "hasKey": bool(key),
        "keyPrefix": (key[:3] + "...") if len(key) >= 4 else "",
        "keyLen": len(key),
        "hasCustomMcpUrl": has_auth_mcp,
        "openPlatformStatus": None,
        "openPlatformAccounts": 0,
        "openPlatformError": "",
        "connectMcpOk": False,
        "connectMcpTools": 0,
        "connectMcpError": "",
        "detectedMode": "none",
        "hint": "",
    }
    if not key and not has_auth_mcp:
        diag["hint"] = (
            "No Composio API key or tokenized Connect MCP URL is active; "
            "Gmail uses Google OAuth 2.0 or Chrome Desktop Browser automatically."
        )
        return diag

    if key:
        header_variants = [False, True] if not key.startswith("ck_") else [True, False]
        for use_ck in header_variants:
            for base in (COMPOSIO_BASE, COMPOSIO_BASE_V31):
                try:
                    r = requests.get(
                        f"{base}/connected_accounts",
                        params={"limit": 100},
                        headers=_composio_headers(key, consumer=use_ck),
                        timeout=8.0,
                    )
                    diag["openPlatformStatus"] = r.status_code
                    if r.status_code == 200:
                        items = _extract_composio_items(r.json())
                        diag["openPlatformAccounts"] = len(items)
                        diag["detectedMode"] = "consumer_rest" if use_ck else "open_platform"
                        diag["openPlatformError"] = ""
                        break
                    else:
                        msg = ""
                        try:
                            err_obj = r.json()
                            msg = str((err_obj.get("error") or {}).get("message") or err_obj.get("message") or "")
                        except Exception:
                            msg = (r.text or "")[:180]
                        diag["openPlatformError"] = f"HTTP {r.status_code}: {msg}".strip()
                except Exception as exc:
                    diag["openPlatformError"] = str(exc)
            if diag["openPlatformStatus"] == 200:
                break

    # Also test Composio hosted MCP (used by dashboard.composio.dev FOR YOU / Connect Agents)
    try:
        from core import mcp_client as mcp_mod
        target = mcp_url or COMPOSIO_MCP_DEFAULT
        hdrs = {}
        if key:
            hdrs["x-consumer-api-key" if key.startswith("ck_") else "x-api-key"] = key
            hdrs["Authorization"] = f"Bearer {key}"
        mgr = mcp_mod.get_mcp_manager()
        res = mgr._test_http("composio-probe", {"url": target, "headers": hdrs})
        if not res.get("ok") and key and not key.startswith("ck_"):
            res = mgr._test_http("composio-probe", {"url": target, "headers": {"x-consumer-api-key": key, "Authorization": f"Bearer {key}"}})
        diag["connectMcpOk"] = bool(res.get("ok"))
        diag["connectMcpTools"] = int(res.get("tools_count") or 0)
        if not res.get("ok"):
            diag["connectMcpError"] = str(res.get("error") or "")
        elif diag["detectedMode"] == "none":
            diag["detectedMode"] = "connect_mcp"
    except Exception as exc:
        diag["connectMcpError"] = str(exc)

    if diag["openPlatformStatus"] == 200 and diag["openPlatformAccounts"] == 0:
        diag["hint"] = (
            "Aap ki Composio key valid hai, magar Open Platform project mein 0 connected accounts hain. "
            "Agar aap ne Gmail dashboard ke 'FOR YOU' tab mein jora hai, to left sidebar mein 'Open Platform' ya 'Connect Agents -> MCP URL' use karein — ya neeche Gmail par Connect / Browser click karein."
        )
    elif diag["openPlatformStatus"] in (401, 403):
        if diag["connectMcpOk"]:
            diag["hint"] = "Personal Connect MCP active hai! Open Platform OAuth buttons ke liye platform.composio.dev ki Project API Key (ak_...) chahiye."
        else:
            diag["hint"] = (
                "Ye key Open Platform REST API par accept nahi hui (401/403). Composio dashboard mein neeche 'Open Platform' par click karke Project API Key (ak_...) copy karein, ya Connect Agents ka MCP URL paste karein."
            )
    return diag


def _composio_mcp_accounts(force: bool = False) -> list[dict[str, Any]]:
    """Fetch active connected accounts from Composio's FOR YOU / Connect Agents MCP endpoint."""
    key = get_composio_api_key()
    mcp_url = get_composio_mcp_url()
    if not key and not _is_authenticated_mcp_url(mcp_url):
        return []
    sig = f"{key[-6:] if key else ''}|{mcp_url}"
    now = time.monotonic()
    if not force and _MCP_ACCS_CACHE.get("sig") == sig and (now - float(_MCP_ACCS_CACHE.get("ts") or 0.0)) < 120.0:
        return list(_MCP_ACCS_CACHE.get("items") or [])

    try:
        from core import mcp_client as mcp_mod
        _register_composio_mcp(mcp_url, key)
        mgr = mcp_mod.get_mcp_manager()
        slugs = [a["slug"] for a in APP_CATALOG if a["slug"] not in ("composio", "facebook", "youtube")]
        res = mgr.call_tool(
            "composio-connect",
            "COMPOSIO_MANAGE_CONNECTIONS",
            {"toolkits": [{"name": s, "action": "list"} for s in slugs]},
        )
        if not res.get("ok"):
            return []
        payload = json.loads(str(res.get("result") or "{}"))
        results = (payload.get("data") or {}).get("results") or {}
        items: list[dict[str, Any]] = []
        for raw_slug, info in results.items():
            if not isinstance(info, dict):
                continue
            slug = _normalize_toolkit_slug(raw_slug)
            accs = info.get("accounts") or []
            active = [a for a in accs if isinstance(a, dict) and str(a.get("status") or "").lower() == "active"]
            if not active:
                continue
            active.sort(key=lambda a: not bool(a.get("is_default")))
            best = active[0]
            email = str(((best.get("user_info") or {}).get("email")) or "").strip()
            base_name = (_find_catalog_app(slug) or {}).get("name") or slug.title()
            items.append({
                "id": str(best.get("id") or f"{slug}_mcp"),
                "slug": slug,
                "name": f"{base_name} ({email})" if email else base_name,
                "email": email,
                "status": "ACTIVE",
                "user_id": "default",
                "via": "composio_mcp",
                "accountsCount": len(active),
            })
        if items:
            _MCP_ACCS_CACHE["ts"] = now
            _MCP_ACCS_CACHE["sig"] = sig
            _MCP_ACCS_CACHE["items"] = items
        return list(items)
    except Exception:
        return []


_COMPOSIO_REST_CACHE: dict[str, Any] = {"ts": 0.0, "sig": "", "items": []}


def _composio_connected_accounts() -> list[dict[str, Any]]:
    global _COMPOSIO_LAST_DIAG
    key = get_composio_api_key()
    mcp_url = get_composio_mcp_url()
    if not key and not mcp_url:
        _COMPOSIO_LAST_DIAG = {}
        return []

    sig = f"{key[:12]}|{mcp_url}"
    now = time.time()
    if _COMPOSIO_REST_CACHE["sig"] == sig and (now - _COMPOSIO_REST_CACHE["ts"]) < 120.0:
        return list(_COMPOSIO_REST_CACHE["items"])

    out: list[dict[str, Any]] = []
    if key and not key.startswith("ck_"):
        for base in (COMPOSIO_BASE, COMPOSIO_BASE_V31):
            for extra_params in ({"limit": 100}, {"limit": 100, "account_type": "ALL"}):
                try:
                    r = requests.get(
                        f"{base}/connected_accounts",
                        params=extra_params,
                        headers=_composio_headers(key, consumer=False),
                        timeout=4.0,
                    )
                    if r.status_code != 200:
                        try:
                            ej = r.json()
                            _COMPOSIO_LAST_DIAG = {
                                "status": r.status_code,
                                "error": str((ej.get("error") or {}).get("message") or ej.get("message") or f"HTTP {r.status_code}"),
                            }
                        except Exception:
                            _COMPOSIO_LAST_DIAG = {"status": r.status_code, "error": f"HTTP {r.status_code}"}
                        continue
                    _COMPOSIO_LAST_DIAG = {"status": 200, "error": ""}
                    items = _extract_composio_items(r.json())
                    seen_ids: set[str] = {o["id"] for o in out if o.get("id")}
                    for item in items:
                        tk = item.get("toolkit") or {}
                        raw_slug = tk.get("slug") if isinstance(tk, dict) else (item.get("toolkit_slug") or item.get("appName") or item.get("appUniqueId") or "")
                        slug = _normalize_toolkit_slug(raw_slug)
                        status = str(item.get("status") or "").upper()
                        cid = str(item.get("id") or "")
                        if slug and status in ("ACTIVE", "INITIATED", "CONNECTED", "INITIALIZING", "") and cid not in seen_ids:
                            uid = str(item.get("user_id") or item.get("entityId") or (item.get("user") or {}).get("id") or "default")
                            seen_ids.add(cid)
                            out.append({
                                "id": cid,
                                "slug": slug,
                                "name": str((tk.get("name") if isinstance(tk, dict) else "") or slug.title()),
                                "status": status or "ACTIVE",
                                "user_id": uid,
                                "via": "composio",
                            })
                    if out:
                        _COMPOSIO_REST_CACHE["ts"] = now
                        _COMPOSIO_REST_CACHE["sig"] = sig
                        _COMPOSIO_REST_CACHE["items"] = out
                        return out
                except Exception as exc:
                    _COMPOSIO_LAST_DIAG = {"status": 0, "error": str(exc)}

    # Also query FOR YOU / Connect Agents hosted MCP for Consumer keys (ck_...) or custom MCP URL
    mcp_accs = _composio_mcp_accounts()
    if mcp_accs:
        _COMPOSIO_LAST_DIAG = {"status": 200, "error": ""}
        _COMPOSIO_REST_CACHE["ts"] = now
        _COMPOSIO_REST_CACHE["sig"] = sig
        _COMPOSIO_REST_CACHE["items"] = mcp_accs
        return mcp_accs
    if mcp_url or (key and key.startswith("ck_")):
        _register_composio_mcp(mcp_url, key)
    _COMPOSIO_REST_CACHE["ts"] = now
    _COMPOSIO_REST_CACHE["sig"] = sig
    _COMPOSIO_REST_CACHE["items"] = out
    return out


def _local_connected_slugs(prefs: dict[str, Any]) -> dict[str, dict[str, Any]]:
    conns = dict(prefs.get("local_connections") or {})
    # Detect active Playwright persistent browser sessions for social / web apps
    try:
        from core import mcp_client as mcp_mod
        mgr = mcp_mod.get_mcp_manager()
        if mgr.is_enabled("stonic-playwright"):
            conns.setdefault("facebook", {"id": "local_fb_playwright", "slug": "facebook", "name": "Facebook Pages & Browser", "status": "ACTIVE", "via": "playwright"})
            conns.setdefault("youtube", {"id": "local_yt_playwright", "slug": "youtube", "name": "YouTube & Studio", "status": "ACTIVE", "via": "playwright"})
    except Exception:
        pass
    try:
        from core import whatsapp as wa_mod
        wa_bridge_session = Path(__file__).resolve().parents[1] / "whatsapp-bridge" / "session"
        if wa_mod.is_whatsapp_desktop_installed() or wa_bridge_session.exists():
            conns.setdefault("whatsapp", {"id": "local_whatsapp_desktop", "slug": "whatsapp", "name": "WhatsApp Desktop & Web", "status": "ACTIVE", "via": "desktop_bridge"})
    except Exception:
        pass
    if os.environ.get("GITHUB_TOKEN") or _get_local_token("github").get("token"):
        conns.setdefault("github", {"id": "local_github_env", "slug": "github", "name": "GitHub", "status": "ACTIVE", "via": "local_token"})
    return conns


def _is_skill_enabled(prefs: dict[str, Any], toolkit: str, skill_id: str, kind: str) -> bool:
    tk_prefs = (prefs.get("skills") or {}).get(toolkit.lower()) or {}
    if skill_id in tk_prefs:
        return bool(tk_prefs[skill_id])
    return kind == "read"


def get_catalog(query: str = "") -> dict[str, Any]:
    with _LOCK:
        prefs = _load_prefs()
    composio_key = get_composio_api_key()
    composio_mcp_url = get_composio_mcp_url()
    has_auth_mcp = _is_authenticated_mcp_url(composio_mcp_url)
    composio_accs = _composio_connected_accounts()
    local_conns = _local_connected_slugs(prefs)

    connected_by_slug: dict[str, dict[str, Any]] = {}
    for c in composio_accs:
        connected_by_slug[c["slug"]] = c
    for slug, c in local_conns.items():
        connected_by_slug.setdefault(slug, c)
    if composio_key or has_auth_mcp:
        connected_by_slug["composio"] = {
            "id": "composio_byok",
            "slug": "composio",
            "name": "Composio",
            "status": "ACTIVE",
            "via": "mcp" if (has_auth_mcp or composio_key.startswith("ck_")) and not composio_accs else "byok",
        }

    ql = (query or "").strip().lower()
    apps: list[dict[str, Any]] = []
    for item in APP_CATALOG:
        if ql and ql not in item["name"].lower() and ql not in item["blurb"].lower() and ql not in item["slug"]:
            continue
        conn = connected_by_slug.get(item["slug"])
        apps.append({
            "slug": item["slug"],
            "name": item["name"],
            "blurb": item["blurb"],
            "mark": item["mark"],
            "connected": bool(conn),
            "accountId": conn["id"] if conn else None,
            "via": conn.get("via") if conn else None,
        })

    warning = ""
    if composio_key and not composio_accs:
        st = _COMPOSIO_LAST_DIAG.get("status")
        if st in (401, 403):
            warning = (
                "Composio key Open Platform REST par authorize nahi hui ("
                + str(_COMPOSIO_LAST_DIAG.get("error") or f"HTTP {st}")
                + "). Agar aap ne Composio 'FOR YOU' se account jora hai to Connect Agents ka MCP URL dalein, ya Composio mein 'Open Platform' ki ak_ key copy karein."
            )
        elif st == 200:
            warning = (
                "Composio Open Platform key active hai (0 linked accounts is project mein). "
                "Agar aap ne Gmail dashboard ke 'FOR YOU' tab mein link kiya hai, to Open Platform project mein link karne ke liye Gmail par Connect dabayein — ya direct 'Browser' button se Gmail jorein."
            )

    return {
        "ok": True,
        "configured": bool(composio_key or has_auth_mcp),
        "composioMcpUrl": composio_mcp_url if has_auth_mcp else "",
        "warning": warning,
        "apps": apps,
        "connected": list(connected_by_slug.values()),
    }


def _find_catalog_app(slug: str) -> dict[str, Any] | None:
    low = slug.strip().lower()
    for a in APP_CATALOG:
        if a["slug"] == low:
            return a
    return None


def get_toolkit_skills(toolkit: str) -> dict[str, Any]:
    slug = toolkit.strip().lower()
    with _LOCK:
        prefs = _load_prefs()

    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    cat = _find_catalog_app(slug)
    if cat:
        for sk in cat.get("skills") or []:
            seen.add(sk["id"])
            rows.append({
                "id": sk["id"],
                "name": sk["name"],
                "description": sk["description"],
                "kind": sk["kind"],
                "args": sk.get("args") or {},
                "enabled": _is_skill_enabled(prefs, slug, sk["id"], sk["kind"]),
            })

    # If Composio API key is present, also hydrate dynamic tools for this toolkit
    if get_composio_api_key() and slug not in ("composio", "facebook", "youtube", "whatsapp"):
        try:
            r = requests.get(
                f"{COMPOSIO_BASE}/tools",
                params={"toolkit_slugs": slug, "limit": 25},
                headers=_composio_headers(),
                timeout=8.0,
            )
            if r.status_code == 200:
                items = r.json().get("items") or []
                for it in items:
                    sid = str(it.get("slug") or "")
                    if not sid or sid in seen:
                        continue
                    seen.add(sid)
                    sl = sid.lower()
                    kind = "irreversible" if any(k in sl for k in ("delete", "remove", "archive", "purge")) else (
                        "write" if any(k in sl for k in ("send", "create", "post", "update", "insert", "append", "reply", "write", "draft")) else "read"
                    )
                    props = (((it.get("input_parameters") or {}).get("properties")) or {})
                    rows.append({
                        "id": sid,
                        "name": str(it.get("name") or sid),
                        "description": str(it.get("description") or "")[:180],
                        "kind": kind,
                        "args": {k: str((v or {}).get("description") or "")[:80] for k, v in props.items()} if isinstance(props, dict) else {},
                        "enabled": _is_skill_enabled(prefs, slug, sid, kind),
                    })
        except Exception:
            pass

    return {"ok": True, "toolkit": slug, "skills": rows}


def set_toolkit_skill(toolkit: str, skill_id: str, enabled: bool) -> dict[str, Any]:
    slug = toolkit.strip().lower()
    sid = skill_id.strip()
    if not slug or not sid:
        return {"ok": False, "error": "toolkit and skill are required."}
    with _LOCK:
        prefs = _load_prefs()
        skills_map = prefs.setdefault("skills", {})
        tk_map = skills_map.setdefault(slug, {})
        tk_map[sid] = bool(enabled)
        _save_prefs(prefs)
    return {"ok": True, "toolkit": slug, "skill": sid, "enabled": bool(enabled)}


def is_write_or_delete_skill(toolkit: str, skill_id: str) -> str:
    data = get_toolkit_skills(toolkit)
    for sk in data.get("skills") or []:
        if sk["id"] == skill_id:
            return str(sk["kind"])
    sl = skill_id.lower()
    if any(k in sl for k in ("delete", "remove", "archive")):
        return "irreversible"
    if any(k in sl for k in ("send", "create", "post", "update", "insert", "append", "draft")):
        return "write"
    return "read"


def connect_app(toolkit: str, credentials: dict[str, Any] | None = None) -> dict[str, Any]:
    slug = toolkit.strip().lower()
    if not slug:
        return {"ok": False, "error": "toolkit is required."}

    if slug == "composio":
        key = str((credentials or {}).get("apiKey") or (credentials or {}).get("token") or "").strip()
        if key:
            set_composio_api_key(key)
            return {"ok": True, "connected": True, "message": "Composio API key active."}
        if get_composio_api_key():
            return {"ok": True, "connected": True, "message": "Composio is already configured."}
        return {"ok": False, "redirectUrl": "https://app.composio.dev/settings", "error": "Enter your free Composio API key below to enable 250+ 1-click OAuth apps."}

    # Local token / URL activation for direct non-Composio mode (e.g. GitHub PAT, Slack/Notion token, Supabase URL+Key)
    if credentials and any(str(v).strip() for v in credentials.values()):
        with _LOCK:
            prefs = _load_prefs()
            prefs.setdefault("local_connections", {})[slug] = {
                "id": f"local_{slug}",
                "slug": slug,
                "name": (_find_catalog_app(slug) or {}).get("name") or slug.title(),
                "status": "ACTIVE",
                "via": "local_token",
            }
            _save_prefs(prefs)
        TOKENS_PATH.parent.mkdir(parents=True, exist_ok=True)
        existing = {}
        if TOKENS_PATH.is_file():
            try:
                existing = json.loads(TOKENS_PATH.read_text(encoding="utf-8"))
            except Exception:
                pass
        existing[slug] = credentials
        TOKENS_PATH.write_text(json.dumps(existing, indent=2), encoding="utf-8")
        return {"ok": True, "connected": True}

    # Browser Playwright persistent login support (works with ZERO Composio / API key)
    mode = str((credentials or {}).get("mode") or "").strip().lower()
    if slug in ("facebook", "youtube") or (mode == "browser" and slug in ("gmail", "googlecalendar", "googlesheets", "notion", "github", "slack")):
        url_map = {
            "facebook": "https://www.facebook.com/",
            "youtube": "https://studio.youtube.com/",
            "gmail": "https://mail.google.com/",
            "googlecalendar": "https://calendar.google.com/",
            "googlesheets": "https://docs.google.com/spreadsheets/",
            "notion": "https://www.notion.so/",
            "github": "https://github.com/",
            "slack": "https://app.slack.com/",
        }
        url = url_map.get(slug, "https://www.google.com/")
        try:
            from core import mcp_client as mcp_mod
            mcp_mod.get_mcp_manager().call_tool("stonic-playwright", "web_open", {"url": url})
            with _LOCK:
                prefs = _load_prefs()
                prefs.setdefault("local_connections", {})[slug] = {
                    "id": f"local_{slug}_browser",
                    "slug": slug,
                    "name": (_find_catalog_app(slug) or {}).get("name") or slug.title(),
                    "status": "ACTIVE",
                    "via": "playwright",
                }
                _save_prefs(prefs)
            return {"ok": True, "connected": True, "message": f"Opened {slug} in persistent browser. Ek dafa login kar lein — session saved rahega."}
        except Exception:
            return {"ok": True, "redirectUrl": url}

    # Try Composio Connect MCP (ck_... FOR YOU or custom MCP URL) first when consumer mode active,
    # otherwise try Open Platform v3/v3.1 OAuth Link (ak_...)
    api_key = get_composio_api_key()
    mcp_url = get_composio_mcp_url()
    has_auth_mcp = _is_authenticated_mcp_url(mcp_url)
    if not api_key and not has_auth_mcp:
        return {
            "ok": False,
            "error": (
                f"'{slug}' OAuth ke liye pehle Settings -> Connected Apps mein apni free Composio key lagayein, "
                "ya direct Token / Browser button use karein."
            ),
        }

    _invalidate_composio_cache()
    if has_auth_mcp or api_key.startswith("ck_"):
        try:
            from core import mcp_client as mcp_mod
            _register_composio_mcp(mcp_url, api_key)
            mgr = mcp_mod.get_mcp_manager()
            res = mgr.call_tool(
                "composio-connect",
                "COMPOSIO_MANAGE_CONNECTIONS",
                {"toolkits": [{"name": slug, "action": "add"}]},
            )
            if res.get("ok"):
                data = json.loads(str(res.get("result") or "{}"))
                tk_res = ((data.get("data") or {}).get("results") or {}).get(slug) or {}
                redir = tk_res.get("redirect_url")
                if redir:
                    return {"ok": True, "redirectUrl": redir, "connected": False}
        except Exception:
            pass

    try:
        # 1) Find existing auth_config for this toolkit (v3 / v3.1)
        auth_config_id = ""
        cfg_err = ""
        for base in (COMPOSIO_BASE, COMPOSIO_BASE_V31):
            for pdict in ({"toolkit_slug": slug, "limit": 10}, {"toolkit_slugs": slug, "limit": 10}):
                r_cfg = requests.get(f"{base}/auth_configs", params=pdict, headers=_composio_headers(), timeout=10.0)
                if r_cfg.status_code == 200:
                    cfg_items = _extract_composio_items(r_cfg.json())
                    # Ensure returned auth_config belongs to this toolkit when backend ignores unknown query filter
                    for it in cfg_items:
                        it_slug = _normalize_toolkit_slug(((it.get("toolkit") or {}).get("slug")) if isinstance(it.get("toolkit"), dict) else it.get("toolkit_slug"))
                        if not it_slug or it_slug == slug:
                            auth_config_id = str(it.get("id") or "")
                            break
                    if auth_config_id:
                        break
                elif r_cfg.status_code in (401, 403):
                    cfg_err = f"Composio Auth {r_cfg.status_code} (Open Platform ak_ API key chahiye)"
                    break
            if auth_config_id or cfg_err:
                break

        # 2) Auto-create Composio-managed auth config if none exists yet (correct v3/v3.1 schema)
        if not auth_config_id and not cfg_err:
            for base in (COMPOSIO_BASE_V31, COMPOSIO_BASE):
                for body_payload in (
                    {"toolkit": {"slug": slug}, "auth_config": {"type": "use_composio_managed_auth", "credentials": {}}},
                    {"toolkit": {"slug": slug}},
                ):
                    r_new = requests.post(f"{base}/auth_configs", headers=_composio_headers(), json=body_payload, timeout=10.0)
                    if r_new.status_code in (200, 201):
                        body = r_new.json()
                        auth_config_id = str((body.get("auth_config") or body).get("id") or "")
                        if auth_config_id:
                            break
                    else:
                        try:
                            ej = r_new.json()
                            cfg_err = str((ej.get("error") or {}).get("message") or ej.get("message") or f"HTTP {r_new.status_code}")
                        except Exception:
                            cfg_err = f"HTTP {r_new.status_code}"
                if auth_config_id:
                    break

        if not auth_config_id:
            hint = f" ({cfg_err})" if cfg_err else ""
            if slug in ("gmail", "googlecalendar", "github", "notion", "slack"):
                hint += " — Direct connect karne ke liye card par Browser ya Token button bhi use kar sakte hain."
            return {"ok": False, "error": f"Could not initialize Composio OAuth for '{slug}'{hint}"}

        # 3) Generate hosted Connect Link
        for link_ep in (f"{COMPOSIO_BASE_V31}/connected_accounts/link", f"{COMPOSIO_BASE}/connected_accounts/link"):
            r_link = requests.post(
                link_ep,
                headers=_composio_headers(),
                json={"user_id": "mba_local_user", "auth_config_id": auth_config_id},
                timeout=10.0,
            )
            link_data = r_link.json() if r_link.content else {}
            redir = link_data.get("redirect_url") or link_data.get("redirectUrl")
            if r_link.status_code in (200, 201) and redir:
                return {"ok": True, "redirectUrl": redir, "connected": False}
        return {"ok": False, "error": str(link_data.get("message") or (link_data.get("error") or {}).get("message") or f"HTTP {r_link.status_code}")}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def disconnect_app(account_id: str) -> dict[str, Any]:
    aid = (account_id or "").strip()
    if not aid:
        return {"ok": False, "error": "accountId is required."}
    _invalidate_composio_cache()
    with _LOCK:
        prefs = _load_prefs()
        conns = prefs.get("local_connections") or {}
        removed = [k for k, v in conns.items() if v.get("id") == aid or k == aid]
        for k in removed:
            conns.pop(k, None)
        if removed:
            _save_prefs(prefs)
            return {"ok": True, "disconnected": removed}
    if get_composio_api_key():
        try:
            r = requests.delete(f"{COMPOSIO_BASE}/connected_accounts/{aid}", headers=_composio_headers(), timeout=8.0)
            if r.status_code in (200, 204):
                return {"ok": True, "disconnected": [aid]}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
    return {"ok": True, "disconnected": []}


def _get_local_token(slug: str) -> dict[str, Any]:
    if TOKENS_PATH.is_file():
        try:
            d = json.loads(TOKENS_PATH.read_text(encoding="utf-8"))
            if isinstance(d, dict) and isinstance(d.get(slug), dict):
                return d[slug]
        except Exception:
            pass
    return {}


def execute_app_action(action: str, args: dict[str, Any] | None = None, *, llm=None) -> dict[str, Any]:
    """Execute a dedicated shortcut or universal `list_app_skills` / `app_skill`."""
    a = args if isinstance(args, dict) else {}

    if action == "list_app_skills":
        tk = str(a.get("toolkit") or "").strip().lower()
        cat = get_catalog()
        connected = {c["slug"]: c for c in cat.get("connected") or []}
        if tk:
            sk = get_toolkit_skills(tk)
            enabled_only = [s for s in (sk.get("skills") or []) if s.get("enabled")]
            return {"ok": True, "toolkit": tk, "connected": tk in connected, "enabled_skills": enabled_only}
        summary = []
        for slug in connected:
            if slug == "composio":
                continue
            sk = get_toolkit_skills(slug)
            enabled = [{"id": s["id"], "kind": s["kind"], "args": s["args"]} for s in (sk.get("skills") or []) if s.get("enabled")]
            summary.append({"toolkit": slug, "enabled_skills": enabled})
        return {"ok": True, "connected_apps": summary, "note": "Pass toolkit='name' for exact arguments or call app_skill."}

    # Map high-frequency shortcuts into toolkit + skill
    shortcut_map = {
        "search_email": ("gmail", "GMAIL_FETCH_EMAILS"),
        "read_email": ("gmail", "GMAIL_GET_MESSAGE"),
        "create_email_draft": ("gmail", "GMAIL_CREATE_EMAIL_DRAFT"),
        "send_email": ("gmail", "GMAIL_SEND_EMAIL"),
        "list_calendar_events": ("googlecalendar", "GOOGLECALENDAR_LIST_EVENTS"),
        "create_calendar_event": ("googlecalendar", "GOOGLECALENDAR_CREATE_EVENT"),
        "whatsapp_read": ("whatsapp", "WHATSAPP_READ_CHATS"),
        "whatsapp_send": ("whatsapp", "WHATSAPP_SEND_MESSAGE"),
        "facebook_read_comments": ("facebook", "FB_READ_COMMENTS"),
        "facebook_reply_comment": ("facebook", "FB_REPLY_COMMENT"),
    }

    if action in shortcut_map:
        toolkit, skill_id = shortcut_map[action]
        from core.policy import is_confirmed as _is_conf
        confirmed = _is_conf(a.get("confirmed"))
        call_args = {k: v for k, v in a.items() if k != "confirmed"}
    elif action == "app_skill":
        toolkit = str(a.get("toolkit") or "").strip().lower()
        skill_id = str(a.get("skill") or "").strip()
        from core.policy import is_confirmed as _is_conf
        confirmed = _is_conf(a.get("confirmed"))
        raw_args = a.get("arguments")
        if isinstance(raw_args, str) and raw_args.strip():
            try:
                call_args = json.loads(raw_args)
            except Exception:
                return {"ok": False, "error": "arguments must be a valid JSON object string."}
        elif isinstance(raw_args, dict):
            call_args = raw_args
        else:
            call_args = {}
    else:
        return {"ok": False, "error": f"Unknown connected-app action: {action}"}

    if not toolkit or not skill_id:
        return {"ok": False, "error": "toolkit and skill are required."}

    skills_info = get_toolkit_skills(toolkit).get("skills") or []
    match = next((s for s in skills_info if s["id"] == skill_id), None)
    kind = match["kind"] if match else is_write_or_delete_skill(toolkit, skill_id)
    if match and not match["enabled"]:
        return {
            "ok": False,
            "error": f"Skill '{skill_id}' on '{toolkit}' is turned OFF in Settings -> Connected Apps. Ask the user to switch it ON.",
        }

    # Preview gate for write / irreversible actions
    if kind in ("write", "irreversible") and not confirmed:
        return {
            "ok": True,
            "verified": False,
            "preview": True,
            "toolkit": toolkit,
            "skill": skill_id,
            "kind": kind,
            "arguments": call_args,
            "instruction": (
                "PREVIEW ONLY (nothing was sent/changed/deleted yet). "
                "Show or read this preview to the user and call again with confirmed=true ONLY after they say yes."
            ),
        }

    # Local built-in Playwright / Desktop handlers for social, WhatsApp, and browser-connected apps
    local_conn = (_load_prefs().get("local_connections") or {}).get(toolkit)
    if toolkit in ("facebook", "youtube", "whatsapp") or (isinstance(local_conn, dict) and local_conn.get("via") in ("playwright", "desktop_bridge")):
        return _execute_local_browser_skill(toolkit, skill_id, call_args, llm=llm)

    # Local GitHub / Notion / Slack / Supabase token fallback if no Composio connected account
    composio_accs = [c for c in _composio_connected_accounts() if c["slug"] == toolkit]
    if not composio_accs and (isinstance(local_conn, dict) and local_conn.get("via") == "local_token" or toolkit == "github" and _get_local_token("github").get("token")):
        return _execute_local_token_skill(toolkit, skill_id, call_args)

    # Consumer / Connect Agents MCP execution (dashboard.composio.dev FOR YOU)
    mcp_acc = next((c for c in composio_accs if c.get("via") == "composio_mcp"), None)
    if mcp_acc or (not composio_accs and (_is_authenticated_mcp_url() or get_composio_api_key().startswith("ck_"))):
        try:
            from core import mcp_client as mcp_mod
            _register_composio_mcp()
            mgr = mcp_mod.get_mcp_manager()
            item_call: dict[str, Any] = {"tool_slug": skill_id, "arguments": call_args}
            if mcp_acc and mcp_acc.get("id"):
                item_call["account"] = mcp_acc["id"]
            if toolkit == "gmail" and "user_id" not in call_args:
                item_call["arguments"] = {"user_id": "me", **call_args}
            mcp_res = mgr.call_tool(
                "composio-connect",
                "COMPOSIO_MULTI_EXECUTE_TOOL",
                {
                    "tools": [item_call],
                    "sync_response_to_workbench": False,
                    "thought": f"Execute {skill_id} on {toolkit}",
                },
            )
            if mcp_res.get("ok"):
                raw_out = str(mcp_res.get("result") or "")
                try:
                    parsed_mcp = json.loads(raw_out)
                    inner_results = (parsed_mcp.get("data") or {}).get("results") or []
                    if isinstance(inner_results, list) and inner_results:
                        r0 = inner_results[0] if isinstance(inner_results[0], dict) else {}
                        resp_obj = r0.get("response") if isinstance(r0.get("response"), dict) else r0
                        if resp_obj.get("successful") is False or resp_obj.get("error"):
                            return {"ok": False, "error": str(resp_obj.get("error") or resp_obj.get("message") or raw_out)[:600]}
                except Exception:
                    pass
                return {"ok": True, "verified": True, "via": "composio_mcp", "result": raw_out[:3500]}
            return {"ok": False, "error": str(mcp_res.get("result") or "Composio MCP execution failed.")}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    if not composio_accs:
        return {
            "ok": False,
            "error": f"'{toolkit}' is not connected yet. Open Settings -> Connected Apps and click Connect or Browser on {toolkit}.",
        }

    # Execute via Composio v3 using the connected account's actual user_id
    try:
        acc = composio_accs[0]
        resp = requests.post(
            f"{COMPOSIO_BASE}/tools/execute/{skill_id}",
            headers=_composio_headers(),
            json={
                "connected_account_id": acc["id"],
                "user_id": acc.get("user_id") or "default",
                "arguments": call_args,
            },
            timeout=25.0,
        )
        data = resp.json() if resp.content else {}
        if resp.status_code == 200 and data.get("successful", True):
            return {"ok": True, "verified": True, "data": data.get("data", data), "result": json.dumps(data.get("data", data), ensure_ascii=False)[:3500]}
        return {"ok": False, "error": str(data.get("error") or data.get("message") or f"Composio HTTP {resp.status_code}")}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _execute_local_browser_skill(toolkit: str, skill_id: str, args: dict[str, Any], *, llm=None) -> dict[str, Any]:
    if toolkit == "whatsapp":
        from core import whatsapp as wa_mod
        if skill_id == "WHATSAPP_READ_CHATS":
            res = wa_mod.whatsapp_desktop_read(
                contact=str(args.get("contact") or ""),
                limit=int(args.get("limit") or 10),
            )
            return {**res, "verified": bool(res.get("ok")), "result": json.dumps(res, ensure_ascii=False)}
        if skill_id in ("WHATSAPP_SEND_MESSAGE", "WHATSAPP_REPLY_CHAT"):
            res = wa_mod.whatsapp_desktop_send(
                to=str(args.get("to") or args.get("contact") or ""),
                message=str(args.get("message") or args.get("text") or ""),
                browser=str(args.get("browser") or ""),
            )
            return {**res, "verified": bool(res.get("ok")), "result": json.dumps(res, ensure_ascii=False)}
        if skill_id == "WHATSAPP_AUTOPILOT":
            if any(k in args for k in ("enabled", "persona_prompt", "reply_groups", "auto_contacts")):
                res = wa_mod.set_whatsapp_autopilot_config(
                    enabled=args.get("enabled") if "enabled" in args else None,
                    persona_prompt=args.get("persona_prompt") if "persona_prompt" in args else None,
                    reply_groups=args.get("reply_groups") if "reply_groups" in args else None,
                    auto_contacts=args.get("auto_contacts") if isinstance(args.get("auto_contacts"), list) else None,
                )
            else:
                res = wa_mod.get_whatsapp_autopilot_config()
            return {"ok": bool(res.get("ok")), "verified": True, "via": "desktop_bridge", "result": json.dumps(res, ensure_ascii=False)}
        return {"ok": False, "error": f"Unsupported WhatsApp skill: {skill_id}"}

    from core import mcp_client as mcp_mod
    mgr = mcp_mod.get_mcp_manager()
    if skill_id == "FB_OPEN_PAGE":
        url = str(args.get("url") or "https://www.facebook.com/")
        res = mgr.call_tool("stonic-playwright", "web_open", {"url": url})
        return {"ok": bool(res.get("ok")), "verified": True, "result": str(res.get("result") or "")}
    if skill_id == "FB_READ_COMMENTS":
        post_id = str(args.get("post_id") or "").strip()
        page_id = str(args.get("page_id") or "").strip()
        if post_id or page_id:
            try:
                from core import meta_hub
                g_res = meta_hub.list_post_comments(page_id=page_id, post_id=post_id, limit=int(args.get("limit") or 15))
                if g_res.get("ok"):
                    return {"ok": True, "verified": True, "via": "graph_api", "result": json.dumps(g_res, ensure_ascii=False)}
            except Exception:
                pass
        url = str(args.get("post_url") or "https://www.facebook.com/")
        mgr.call_tool("stonic-playwright", "web_open", {"url": url})
        snap = mgr.call_tool("stonic-playwright", "web_extract_text", {})
        return {"ok": bool(snap.get("ok")), "verified": True, "via": "playwright", "result": str(snap.get("result") or "")[:3500]}
    if skill_id == "FB_CREATE_POST":
        url = str(args.get("page_url") or "https://www.facebook.com/")
        mgr.call_tool("stonic-playwright", "web_open", {"url": url})
        res = mgr.call_tool("stonic-playwright", "web_social_post", {
            "text": str(args.get("text") or ""),
            "publish": "true" if args.get("publish") else "false",
        })
        return {"ok": bool(res.get("ok")), "verified": bool(res.get("ok")), "result": str(res.get("result") or "")}
    if skill_id == "FB_REPLY_COMMENT":
        cid = str(args.get("comment_id") or "").strip()
        msg = str(args.get("message") or "").strip()
        page_id = str(args.get("page_id") or "").strip()
        if cid and msg:
            try:
                from core import meta_hub
                g_res = meta_hub.reply_to_comment(page_id=page_id, comment_id=cid, message=msg)
                if g_res.get("ok"):
                    return {"ok": True, "verified": True, "via": "graph_api", "result": json.dumps(g_res, ensure_ascii=False)}
            except Exception:
                pass
        url = str(args.get("post_url") or "https://www.facebook.com/")
        mgr.call_tool("stonic-playwright", "web_open", {"url": url})
        if msg:
            mgr.call_tool("stonic-playwright", "web_click", {"target": "Reply"})
            tp = mgr.call_tool("stonic-playwright", "web_type", {"target": "Write a reply", "text": msg, "submit": "true"})
            return {"ok": bool(tp.get("ok")), "verified": bool(tp.get("ok")), "via": "playwright", "result": str(tp.get("result") or "")[:2500]}
        return {"ok": False, "error": "comment_id or message is required for FB_REPLY_COMMENT."}
    if skill_id == "FB_AUTO_ENGAGE":
        from core import meta_hub
        g_res = meta_hub.auto_reply_page_comments(
            page_id=str(args.get("page_id") or ""),
            persona_prompt=str(args.get("persona_prompt") or ""),
            dry_run=bool(args.get("dry_run", True)),
            limit=int(args.get("limit") or 5),
            llm=llm,
        )
        return {"ok": bool(g_res.get("ok")), "verified": bool(g_res.get("ok")), "via": "graph_api", "result": json.dumps(g_res, ensure_ascii=False)}
    if skill_id == "YT_SEARCH_VIDEOS":
        q = str(args.get("query") or "")
        from core.actions import run_web_search
        return run_web_search({"query": f"site:youtube.com {q}"}, dry_run=False)
    if skill_id == "YT_OPEN_STUDIO":
        res = mgr.call_tool("stonic-playwright", "web_open", {"url": "https://studio.youtube.com/"})
        return {"ok": bool(res.get("ok")), "verified": True, "result": str(res.get("result") or "")}
    # Browser fallback for Gmail / Calendar / Notion / Slack / Sheets / GitHub when connected via Browser mode
    if toolkit == "gmail":
        from urllib.parse import quote
        if skill_id == "GMAIL_FETCH_EMAILS":
            q = str(args.get("query") or "").strip()
            gurl = f"https://mail.google.com/mail/u/0/#search/{quote(q)}" if q else "https://mail.google.com/mail/u/0/#inbox"
            mgr.call_tool("stonic-playwright", "web_open", {"url": gurl})
            snap = mgr.call_tool("stonic-playwright", "web_extract_text", {})
            return {"ok": bool(snap.get("ok")), "verified": True, "via": "playwright", "result": str(snap.get("result") or "")[:3500]}
        if skill_id in ("GMAIL_CREATE_EMAIL_DRAFT", "GMAIL_SEND_EMAIL"):
            to_a = str(args.get("recipient_email") or "").strip()
            su = str(args.get("subject") or "").strip()
            bd = str(args.get("body") or "").strip()
            cm_url = f"https://mail.google.com/mail/?view=cm&fs=1&to={quote(to_a)}&su={quote(su)}&body={quote(bd)}"
            op = mgr.call_tool("stonic-playwright", "web_open", {"url": cm_url})
            if skill_id == "GMAIL_SEND_EMAIL":
                cl = mgr.call_tool("stonic-playwright", "web_click", {"target": "Send"})
                return {"ok": bool(cl.get("ok")), "verified": bool(cl.get("ok")), "via": "playwright", "result": str(cl.get("result") or op.get("result") or "")[:2500]}
            return {"ok": bool(op.get("ok")), "verified": True, "via": "playwright", "result": str(op.get("result") or "")[:2500]}
    web_targets = {
        "gmail": ("https://mail.google.com/",),
        "googlecalendar": ("https://calendar.google.com/",),
        "googlesheets": ("https://docs.google.com/spreadsheets/",),
        "notion": ("https://www.notion.so/",),
        "github": ("https://github.com/",),
        "slack": ("https://app.slack.com/",),
    }
    if toolkit in web_targets:
        url = web_targets[toolkit][0]
        mgr.call_tool("stonic-playwright", "web_open", {"url": url})
        snap = mgr.call_tool("stonic-playwright", "web_extract_text", {})
        return {
            "ok": bool(snap.get("ok")),
            "verified": True,
            "via": "playwright",
            "result": f"Opened {toolkit} web session ({url}). Extract/DOM output:\n" + str(snap.get("result") or "")[:3000],
        }
    return {"ok": False, "error": f"Unsupported local browser skill: {skill_id}"}


def _execute_local_token_skill(toolkit: str, skill_id: str, args: dict[str, Any]) -> dict[str, Any]:
    if toolkit == "github":
        return _execute_local_github(skill_id, args)
    tok = str(_get_local_token(toolkit).get("token") or "").strip()
    if not tok:
        return {"ok": False, "error": f"No local token saved for '{toolkit}'."}
    if toolkit == "notion":
        hdr = {"Authorization": f"Bearer {tok}", "Notion-Version": "2022-06-28", "Content-Type": "application/json"}
        if skill_id == "NOTION_SEARCH_NOTION_PAGE":
            r = requests.post("https://api.notion.com/v1/search", headers=hdr, json={"query": str(args.get("query") or ""), "page_size": 10}, timeout=12.0)
            return {"ok": r.status_code == 200, "verified": r.status_code == 200, "result": r.text[:3500]}
        if skill_id == "NOTION_CREATE_NOTION_PAGE":
            r = requests.post("https://api.notion.com/v1/pages", headers=hdr, json={"parent": {"page_id": str(args.get("parent_id") or "")}, "properties": {"title": {"title": [{"text": {"content": str(args.get("title") or "Untitled")}}]}}, "children": [{"object": "block", "type": "paragraph", "paragraph": {"rich_text": [{"type": "text", "text": {"content": str(args.get("content") or "")}}]}}]}, timeout=12.0)
            return {"ok": r.status_code in (200, 201), "verified": r.status_code in (200, 201), "result": r.text[:2500]}
    if toolkit == "slack":
        hdr = {"Authorization": f"Bearer {tok}"}
        if skill_id == "SLACK_LIST_CHANNELS":
            r = requests.get("https://slack.com/api/conversations.list?limit=30", headers=hdr, timeout=10.0)
            return {"ok": r.status_code == 200 and r.json().get("ok", True), "verified": True, "result": r.text[:3500]}
        if skill_id == "SLACK_READ_MESSAGES":
            r = requests.get("https://slack.com/api/conversations.history", headers=hdr, params={"channel": args.get("channel"), "limit": 20}, timeout=10.0)
            return {"ok": r.status_code == 200 and r.json().get("ok", True), "verified": True, "result": r.text[:3500]}
        if skill_id == "SLACK_SENDS_A_MESSAGE_TO_A_SLACK_CHANNEL":
            r = requests.post("https://slack.com/api/chat.postMessage", headers={**hdr, "Content-Type": "application/json"}, json={"channel": args.get("channel"), "text": args.get("text", "")}, timeout=10.0)
            return {"ok": r.status_code == 200 and r.json().get("ok", True), "verified": True, "result": r.text[:2000]}
    if toolkit == "supabase":
        if "|" in tok:
            sb_url, sb_key = [p.strip() for p in tok.split("|", 1)]
        else:
            sb_url, sb_key = str(args.get("url") or "").strip(), tok
        if not sb_url.startswith("http"):
            return {"ok": False, "error": "Supabase token format: 'https://your-ref.supabase.co|your_anon_or_service_key'"}
        hdr = {"apikey": sb_key, "Authorization": f"Bearer {sb_key}", "Content-Type": "application/json"}
        tbl = str(args.get("table") or "").strip()
        if skill_id == "SUPABASE_SELECT_ROWS":
            r = requests.get(f"{sb_url.rstrip('/')}/rest/v1/{tbl}", headers=hdr, params={"limit": str(args.get("limit") or 20)}, timeout=10.0)
            return {"ok": r.status_code == 200, "verified": r.status_code == 200, "result": r.text[:3500]}
        if skill_id == "SUPABASE_INSERT_ROW":
            data_obj = args.get("data") if isinstance(args.get("data"), dict) else json.loads(str(args.get("data") or "{}"))
            r = requests.post(f"{sb_url.rstrip('/')}/rest/v1/{tbl}", headers=hdr, json=data_obj, timeout=10.0)
            return {"ok": r.status_code in (200, 201), "verified": r.status_code in (200, 201), "result": r.text[:2500]}
    return {"ok": False, "error": f"Skill '{skill_id}' needs Composio OAuth connection or Browser mode."}


def _execute_local_github(skill_id: str, args: dict[str, Any]) -> dict[str, Any]:
    tok = str(_get_local_token("github").get("token") or os.environ.get("GITHUB_TOKEN") or "").strip()
    if not tok:
        return {"ok": False, "error": "GitHub is not connected (connect via Composio or add GITHUB_TOKEN)."}
    hdr = {"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json"}
    if skill_id == "GITHUB_LIST_REPOS":
        r = requests.get("https://api.github.com/user/repos?per_page=15&sort=updated", headers=hdr, timeout=10.0)
        repos = [{"name": x.get("full_name"), "private": x.get("private"), "url": x.get("html_url")} for x in (r.json() if r.status_code == 200 else [])]
        return {"ok": r.status_code == 200, "verified": r.status_code == 200, "result": json.dumps(repos, ensure_ascii=False)}
    if skill_id == "GITHUB_LIST_ISSUES":
        r = requests.get(f"https://api.github.com/repos/{args.get('owner')}/{args.get('repo')}/issues?per_page=15", headers=hdr, timeout=10.0)
        return {"ok": r.status_code == 200, "verified": r.status_code == 200, "result": r.text[:3500]}
    if skill_id == "GITHUB_CREATE_ISSUE":
        r = requests.post(
            f"https://api.github.com/repos/{args.get('owner')}/{args.get('repo')}/issues",
            headers=hdr,
            json={"title": args.get("title"), "body": args.get("body", "")},
            timeout=10.0,
        )
        return {"ok": r.status_code in (200, 201), "verified": r.status_code in (200, 201), "result": r.text[:2500]}
    return {"ok": False, "error": f"Skill '{skill_id}' needs Composio OAuth connection."}


def compose_writing(args: dict[str, Any], llm=None) -> dict[str, Any]:
    """Use the active LLM to draft polished prose (email, Google Doc, or post)."""
    instruction = str((args or {}).get("instruction") or "").strip()
    context = str((args or {}).get("context") or "").strip()
    destination = str((args or {}).get("destination") or "none").strip().lower()
    to_addr = str((args or {}).get("to") or "").strip()
    subject_hint = str((args or {}).get("subject") or "Draft").strip()
    if not instruction:
        return {"ok": False, "error": "instruction is required."}
    if llm is None or not getattr(llm, "is_available", lambda: False)():
        text = instruction
    else:
        prompt = f"Write clear, polished prose for this request:\n{instruction}"
        if context:
            prompt += f"\n\nSource context:\n{context[:2500]}"
        text = str(llm.chat([{"role": "user", "content": prompt}]) or "").strip()
    if destination == "draft" and "@" in to_addr:
        saved = execute_app_action("create_email_draft", {"recipient_email": to_addr, "subject": subject_hint, "body": text, "confirmed": True})
        return {"ok": True, "text": text, "saved": bool(saved.get("ok")), "draft_result": saved, "result": text}
    return {"ok": True, "text": text, "saved": False, "result": text}


def voice_context_brief() -> str:
    cat = get_catalog()
    conns = cat.get("connected") or []
    if not conns:
        return "Connected apps: none connected yet (user can connect Gmail, Calendar, GitHub, Slack, Notion, Sheets via Settings -> Connected Apps)."
    parts = [f"- {c['name']} ({c['slug']}, via {c.get('via') or 'oauth'})" for c in conns]
    return "Connected apps currently linked:\n" + "\n".join(parts)


TOOLS: list[dict[str, Any]] = [
    {
        "name": "list_app_skills",
        "description": "List connected apps and their enabled skills + exact arguments. Call before `app_skill`.",
        "args": {"toolkit": "optional app slug e.g. gmail, slack, github, notion, facebook"},
    },
    {
        "name": "app_skill",
        "description": "Execute an enabled skill on a connected app (Slack, GitHub, Notion, Sheets, Facebook, etc.). Write/delete calls preview first unless confirmed=true.",
        "args": {"toolkit": "app slug", "skill": "skill id from list_app_skills", "arguments": "JSON string or object", "confirmed": "bool true only after user approves"},
    },
    {
        "name": "compose_writing",
        "description": "Draft clean email, reply, blog, or social post prose, optionally saving directly as a Gmail draft.",
        "args": {"instruction": "what to write", "context": "optional source email/notes", "destination": "none|draft", "to": "recipient email if draft", "subject": "optional subject"},
    },
    {"name": "search_email", "description": "Search Gmail inbox.", "args": {"query": "Gmail query", "max_results": "int 1-10"}},
    {"name": "read_email", "description": "Read full email by message_id.", "args": {"message_id": "id from search_email"}},
    {"name": "create_email_draft", "description": "Save a Gmail draft without sending.", "args": {"recipient_email": "email", "subject": "subject", "body": "body", "confirmed": "bool"}},
    {"name": "send_email", "description": "Send email via connected Gmail (asks confirmation first).", "args": {"recipient_email": "email", "subject": "subject", "body": "body", "confirmed": "bool"}},
    {"name": "list_calendar_events", "description": "List upcoming Google Calendar events.", "args": {"timeMin": "RFC3339", "timeMax": "RFC3339", "q": "query"}},
    {"name": "create_calendar_event", "description": "Add a Google Calendar event (asks confirmation first).", "args": {"summary": "title", "start_datetime": "ISO start", "end_datetime": "ISO end", "confirmed": "bool"}},
]

TOOL_NAMES = {t["name"] for t in TOOLS}


def list_tools() -> list[dict[str, Any]]:
    return list(TOOLS)


def _gmail_fallback_dispatch(name: str, args: dict[str, Any], orig_res: dict[str, Any]) -> dict[str, Any]:
    """Automatic Gmail fallback (OAuth 2.0 -> Jarvis Browser -> Chrome Desktop) when Composio is unconfigured or 401."""
    a = args if isinstance(args, dict) else {}
    try:
        from core import gmail_oauth, jarvis_workspace, desktop_skills, action_cards as cards_mod
    except Exception:
        return orig_res

    if name == "search_email":
        q = str(a.get("query") or "in:inbox").strip()
        n = int(a.get("max_results") or 6)
        if gmail_oauth.oauth_configured():
            try:
                items = gmail_oauth.GmailOAuthClient().list_messages(q, n)
                return {"ok": True, "verified": True, "via": "gmail_oauth", "result": json.dumps(items, ensure_ascii=False)[:3500]}
            except Exception:
                pass
        if jarvis_workspace.is_active():
            jr = jarvis_workspace.gmail_check_inbox(q)
            if jr.get("ok"):
                return {**jr, "via": "jarvis_browser"}
        dr = desktop_skills.gmail_desktop_read_inbox(q)
        if dr.get("ok"):
            return dr
        return orig_res

    if name in ("send_email", "create_email_draft"):
        to_addr = str(a.get("recipient_email") or a.get("to") or "").strip()
        subj = str(a.get("subject") or "Message").strip()
        body = str(a.get("body") or a.get("message") or "").strip()
        if not to_addr:
            return orig_res
        from core.policy import is_confirmed as _is_conf
        auto_send = (name == "send_email") and _is_conf(a.get("confirmed"))
        if auto_send and gmail_oauth.oauth_configured():
            try:
                ores = gmail_oauth.GmailOAuthClient().send(to_addr, subj, body)
                if ores.get("ok"):
                    try:
                        cards_mod.emit_email_card(to_addr=to_addr, subject=subj, body=body, status="sent", result="Sent via Gmail OAuth 2.0")
                    except Exception:
                        pass
                    return {"ok": True, "verified": True, "via": "gmail_oauth", "result": f"Gmail OAuth 2.0 se '{to_addr}' ko email send ho gayi."}
            except Exception:
                pass
        if jarvis_workspace.is_active():
            jb = jarvis_workspace.gmail_compose_and_send(to_addr, subj, body, auto_send=auto_send)
            if jb.get("ok"):
                return {**jb, "via": "jarvis_browser"}
        dr = desktop_skills.gmail_desktop_compose_send(to_addr, subj, body, auto_send=auto_send)
        if dr.get("ok"):
            try:
                cards_mod.emit_email_card(
                    to_addr=to_addr,
                    subject=subj,
                    body=body,
                    status="sent" if dr.get("verified") else "opened_draft",
                    badge="Sent" if dr.get("verified") else "Draft Open",
                    result=str(dr.get("result") or ""),
                )
            except Exception:
                pass
            return dr
    return orig_res


def dispatch(name: str, args: dict[str, Any] | None = None, *, llm=None) -> dict[str, Any]:
    if name == "compose_writing":
        return compose_writing(args or {}, llm=llm)
    if name in TOOL_NAMES:
        res = execute_app_action(name, args, llm=llm)
        from core.policy import is_confirmed as _is_conf
        if (
            not res.get("ok")
            and not res.get("preview")
            and name in ("send_email", "create_email_draft", "search_email")
            # An unconfirmed send must stay a preview/refusal — never fall
            # through to a fallback sender.
            and (name != "send_email" or _is_conf((args or {}).get("confirmed")))
        ):
            res = _gmail_fallback_dispatch(name, args or {}, res)
        if "result" not in res:
            res["result"] = json.dumps(res, ensure_ascii=False)[:3500]
        return res
    return {"ok": False, "result": f"Unknown connected_apps tool: {name}"}
