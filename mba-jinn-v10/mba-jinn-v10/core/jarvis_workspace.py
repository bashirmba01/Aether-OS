"""Unified Jarvis Workspace Controller for Visual Hub's embedded persistent browser (`jarvis_browser`).

Gives main Jarvis direct Computer-Use control over Visual Hub's `Jarvis Browser`:
  - Opens WhatsApp Web QR, Gmail, Facebook, YouTube, or any URL inside Visual Hub
  - Moves the virtual AI mouse cursor (`aiCursor`) + captures interactive DOM boxes (`elements`)
  - Reads Gmail inbox/replies & composes/sends inside logged-in Jarvis Browser OR Composio MCP
  - Executes natural click / type / scroll / snapshot / extract actions synchronously
"""
from __future__ import annotations

import json
import re
from typing import Any

from core import browser_pool

AGENT_ID = "jarvis_browser"
_POPOUT_STATE = {"val": False}

PRESETS = {
    "whatsapp": "https://web.whatsapp.com/",
    "gmail": "https://mail.google.com/mail/u/0/#inbox",
    "inbox": "https://mail.google.com/mail/u/0/#inbox",
    "facebook": "https://www.facebook.com/",
    "youtube": "https://www.youtube.com/",
    "google": "https://www.google.com/",
}


def set_popout(val: bool) -> None:
    _POPOUT_STATE["val"] = bool(val)


def get_popout() -> bool:
    return bool(_POPOUT_STATE["val"])


def agent_spec(headless: bool | None = None) -> dict[str, Any]:
    hl = (not _POPOUT_STATE["val"]) if headless is None else bool(headless)
    return {
        "id": AGENT_ID,
        "name": "Jarvis Workspace Browser",
        "browser": {
            "headless": hl,
            "viewport": "1280x800",
            "user_agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            ),
        },
    }


def is_active() -> bool:
    return browser_pool.is_browser_running(AGENT_ID)


def get_state(*, refresh: bool = False) -> dict[str, Any]:
    ag = agent_spec()
    fr = browser_pool.get_live_frame(ag, force_refresh=refresh)
    u_low = str(fr.get("url") or "").lower()
    fr["popOut"] = get_popout()
    fr["onWhatsApp"] = "web.whatsapp.com" in u_low
    fr["onGmail"] = "mail.google.com" in u_low
    fr["waLoggedIn"] = bool(fr.get("waLoggedIn"))
    fr["waHasQr"] = bool(fr.get("waHasQr"))
    if refresh and fr["onWhatsApp"] and fr.get("browserRunning"):
        try:
            ws = browser_pool.call_tool(ag, "web_wa_status", {}, timeout=6.0)
            if ws.get("ok") and str(ws.get("result") or "").strip().startswith("{"):
                wd = json.loads(str(ws["result"]).strip())
                fr["waLoggedIn"] = bool(wd.get("loggedIn"))
                fr["waHasQr"] = bool(wd.get("hasQr"))
        except Exception:
            pass
    return fr


def open_url(url_or_preset: str, *, pop_out: bool | None = None) -> dict[str, Any]:
    if pop_out is not None:
        set_popout(pop_out)
    raw = str(url_or_preset or "google").strip()
    target = PRESETS.get(raw.lower(), raw)
    if target and not re.match(r"^https?://", target, re.I):
        target = "https://" + target
    ag = agent_spec()
    res = browser_pool.call_tool(ag, "web_open", {"url": target}, timeout=55.0)
    fr = get_state(refresh=True)
    return {"ok": bool(res.get("ok")), "result": str(res.get("result") or ""), "frame": fr, "url": fr.get("url") or target}


def click(target: str = "", *, x_norm: float | None = None, y_norm: float | None = None) -> dict[str, Any]:
    ag = agent_spec()
    if x_norm is not None and y_norm is not None:
        res = browser_pool.call_tool(ag, "web_click_xy", {"xNorm": float(x_norm), "yNorm": float(y_norm)}, timeout=20.0)
    else:
        tgt = str(target or "").strip()
        res = browser_pool.call_tool(ag, "web_click", {"target": tgt}, timeout=20.0)
        if not res.get("ok") or "Error" in str(res.get("result") or ""):
            v_res = browser_pool.call_tool(ag, "web_vision_click", {"target": tgt}, timeout=25.0)
            if v_res.get("ok") and "error" not in str(v_res.get("result") or "").lower():
                res = v_res
    fr = get_state(refresh=False)
    return {"ok": bool(res.get("ok")), "result": str(res.get("result") or ""), "frame": fr}


def type_text(text: str, *, target: str = "", press_enter: bool = False, clear_first: bool = False) -> dict[str, Any]:
    ag = agent_spec()
    res = browser_pool.call_tool(
        ag,
        "web_type_active",
        {
            "target": str(target or ""),
            "text": str(text or ""),
            "press_enter": bool(press_enter),
            "clear_first": bool(clear_first),
        },
        timeout=25.0,
    )
    fr = get_state(refresh=False)
    return {"ok": bool(res.get("ok")), "result": str(res.get("result") or ""), "frame": fr}


def scroll(direction: str = "down", amount: int = 520) -> dict[str, Any]:
    ag = agent_spec()
    res = browser_pool.call_tool(ag, "web_scroll", {"direction": direction, "amount": int(amount)}, timeout=18.0)
    return {"ok": bool(res.get("ok")), "result": str(res.get("result") or ""), "frame": get_state(refresh=False)}


def press(key: str) -> dict[str, Any]:
    ag = agent_spec()
    res = browser_pool.call_tool(ag, "web_press", {"key": str(key or "Enter")}, timeout=15.0)
    return {"ok": bool(res.get("ok")), "result": str(res.get("result") or ""), "frame": get_state(refresh=False)}


def read_page() -> dict[str, Any]:
    ag = agent_spec()
    res = browser_pool.call_tool(ag, "web_extract_text", {}, timeout=20.0)
    snap = browser_pool.call_tool(ag, "web_snapshot", {"max_elements": 40}, timeout=15.0)
    return {
        "ok": bool(res.get("ok")),
        "text": str(res.get("result") or ""),
        "snapshot": str(snap.get("result") or ""),
        "frame": get_state(refresh=False),
    }


def gmail_check_inbox(sender_or_query: str = "") -> dict[str, Any]:
    """Read real Gmail inbox / search replies inside Visual Hub's persistent Jarvis Browser."""
    ag = agent_spec()
    fr = get_state(refresh=False)
    cur_u = str(fr.get("url") or "").lower()
    if "mail.google.com" not in cur_u or not fr.get("browserRunning"):
        open_url("https://mail.google.com/mail/u/0/#inbox")
    q = str(sender_or_query or "").strip()
    if q:
        search_q = f"from:{q}" if "@" in q and not q.lower().startswith("from:") else q
        browser_pool.call_tool(
            ag,
            "web_type",
            {"target": "Search mail", "text": search_q, "press_enter": True, "clear_first": True},
            timeout=25.0,
        )
    ext = browser_pool.call_tool(ag, "web_extract_text", {}, timeout=20.0)
    snap = browser_pool.call_tool(ag, "web_snapshot", {"max_elements": 35}, timeout=15.0)
    raw_txt = str(ext.get("result") or "")
    lines = [ln.strip() for ln in raw_txt.splitlines() if len(ln.strip()) > 3]
    fr_after = get_state(refresh=True)
    is_login = "accounts.google.com" in str(fr_after.get("url") or "").lower()
    if is_login:
        return {
            "ok": False,
            "needsLogin": True,
            "url": fr_after.get("url"),
            "result": "Jarvis Browser mein Gmail sign-in screen khuli hai; Visual Hub -> Jarvis Browser mein ek dafa Gmail sign in kar lein.",
        }
    return {
        "ok": True,
        "verified": True,
        "url": fr_after.get("url"),
        "title": fr_after.get("title"),
        "excerpt": "\n".join(lines[:35])[:2800],
        "snapshot": str(snap.get("result") or "")[:1200],
        "result": (
            f"Jarvis Browser Gmail ({fr_after.get('title') or 'Inbox'}):\n"
            + "\n".join(lines[:28])[:2500]
        ),
    }


def gmail_compose_and_send(to_addr: str, subject: str = "", body: str = "", *, auto_send: bool = False) -> dict[str, Any]:
    """Open Gmail compose in Visual Hub's Jarvis Browser, fill fields, and optionally click Send."""
    from urllib.parse import quote
    ag = agent_spec()
    url = (
        f"https://mail.google.com/mail/u/0/?view=cm&fs=1"
        f"&to={quote(str(to_addr or ''))}"
        f"&su={quote(str(subject or ''))}"
        f"&body={quote(str(body or ''))}"
    )
    opened = open_url(url)
    fr = opened.get("frame") or {}
    if "accounts.google.com" in str(fr.get("url") or "").lower():
        return {
            "ok": False,
            "needsLogin": True,
            "result": "Jarvis Browser mein Gmail login required hai. Visual Hub -> Jarvis Browser tab mein sign in kar lein.",
        }
    if auto_send and to_addr and body:
        browser_pool.call_tool(ag, "web_wait", {"text": "Send", "timeout_ms": 8000}, timeout=12.0)
        s_res = browser_pool.call_tool(ag, "web_click", {"target": "Send"}, timeout=20.0)
        sent_ok = bool(s_res.get("ok"))
        if not sent_ok:
            k_res = browser_pool.call_tool(ag, "web_press", {"key": "Control+Enter"}, timeout=15.0)
            sent_ok = bool(k_res.get("ok"))
        fr = get_state(refresh=True)
        still_compose = "view=cm" in str(fr.get("url") or "").lower()
        verified = bool(sent_ok and not still_compose)
        return {
            "ok": bool(sent_ok),
            "verified": verified,
            "url": fr.get("url"),
            "result": (
                f"Jarvis Browser Gmail se '{to_addr}' ko message send kar diya gaya hai (Subject: {subject or 'Message'})."
                if verified
                else f"Send triggered for '{to_addr}', magar Gmail abhi compose par nazar aa raha hai — Visual Hub mein verify karein."
            ),
        }
    return {
        "ok": True,
        "verified": bool("mail.google.com" in str(fr.get("url") or "").lower()),
        "url": fr.get("url"),
        "result": f"Jarvis Browser mein '{to_addr}' ke liye Gmail compose tayyar hai (Visual Hub -> Jarvis Browser mein live dekhein).",
    }
