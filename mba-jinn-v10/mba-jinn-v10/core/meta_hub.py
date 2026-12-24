"""Meta Graph API v21.0 Multi-Page Hub: OAuth2, Device Login, Bulk Page Discovery, Reels/Photo/Text Publishing & Insights.

All App Secrets, User Tokens, and Page Access Tokens stay DPAPI-encrypted inside core/site_vault.
Success is strictly verified from real Meta Graph API HTTP responses (never fabricated).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import threading
import time
from typing import Any
import urllib.parse

import requests

from core import media_fetcher
from core import seo_engine
from core import site_vault

GRAPH_VERSION = "v21.0"
GRAPH_BASE = f"https://graph.facebook.com/{GRAPH_VERSION}"
RUPLOAD_BASE = f"https://rupload.facebook.com/video-upload/{GRAPH_VERSION}"
GVIDEO_BASE = f"https://graph-video.facebook.com/{GRAPH_VERSION}"

BASE_DIR = Path(__file__).resolve().parent.parent
PAGES_PATH = BASE_DIR / "data" / "meta_pages.json"
DEFAULT_REDIRECT = "http://127.0.0.1:8765/meta/oauth/callback"

_LOCK = threading.RLock()


class MetaApiError(RuntimeError):
    def __init__(self, message: str, *, status: int = 0, code: int | None = None, subcode: int | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.subcode = subcode


def _load_pages_raw() -> list[dict[str, Any]]:
    if not PAGES_PATH.is_file():
        return []
    try:
        data = json.loads(PAGES_PATH.read_text(encoding="utf-8"))
        return list(data.get("pages") or []) if isinstance(data, dict) else []
    except Exception:
        return []


def _save_pages_raw(pages: list[dict[str, Any]]) -> None:
    PAGES_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = PAGES_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps({"pages": pages}, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(PAGES_PATH)


def _graph_request(method: str, url: str, *, params=None, data=None, files=None, headers=None, timeout: int = 60) -> dict[str, Any]:
    resp = requests.request(method, url, params=params, data=data, files=files, headers=headers, timeout=timeout)
    try:
        body = resp.json() if resp.text else {}
    except Exception:
        body = {}
    if not resp.ok or (isinstance(body, dict) and "error" in body and body["error"]):
        err = (body.get("error") or {}) if isinstance(body, dict) else {}
        msg = err.get("message") or f"Meta API HTTP {resp.status_code}: {resp.text[:200]}"
        raise MetaApiError(str(msg), status=resp.status_code, code=err.get("code"), subcode=err.get("error_subcode"))
    return body if isinstance(body, dict) else {"raw": body}


def set_meta_app_config(
    app_id: str,
    app_secret: str = "",
    client_token: str = "",
    redirect_uri: str = DEFAULT_REDIRECT,
) -> dict[str, Any]:
    """Save Meta App ID + optional App Secret / Client Token encrypted via DPAPI."""
    aid = str(app_id or "").strip()
    if not aid:
        return {"ok": False, "error": "Meta App ID is required."}
    existing = site_vault.get_secret_blob("meta_app") or {}
    payload = {
        "app_id": aid,
        "app_secret": str(app_secret or existing.get("app_secret") or "").strip(),
        "client_token": str(client_token or existing.get("client_token") or "").strip(),
        "redirect_uri": str(redirect_uri or existing.get("redirect_uri") or DEFAULT_REDIRECT).strip(),
    }
    site_vault.save_secret_blob("meta_app", payload)
    return {"ok": True, **get_meta_app_status()}


def get_meta_app_status() -> dict[str, Any]:
    cfg = site_vault.get_secret_blob("meta_app") or {}
    user_blob = site_vault.get_secret_blob("meta_user") or {}
    return {
        "configured": bool(cfg.get("app_id")),
        "appId": cfg.get("app_id", ""),
        "hasSecret": bool(cfg.get("app_secret")),
        "hasClientToken": bool(cfg.get("client_token")),
        "redirectUri": cfg.get("redirect_uri") or DEFAULT_REDIRECT,
        "hasUserToken": bool(user_blob.get("access_token")),
        "userTokenExpiresAt": user_blob.get("expires_at"),
    }


def build_oauth_url(scopes: list[str] | None = None, state: str = "mba_meta_oauth") -> dict[str, Any]:
    cfg = site_vault.get_secret_blob("meta_app") or {}
    app_id = str(cfg.get("app_id") or "").strip()
    if not app_id:
        return {"ok": False, "error": "Save Meta App ID first in Meta Pages Hub."}
    redirect_uri = str(cfg.get("redirect_uri") or DEFAULT_REDIRECT).strip()
    sc = scopes or [
        "pages_manage_posts",
        "pages_read_engagement",
        "pages_show_list",
        "pages_read_user_content",
        "read_insights",
    ]
    qs = urllib.parse.urlencode({
        "client_id": app_id,
        "redirect_uri": redirect_uri,
        "scope": ",".join(sc),
        "response_type": "code",
        "state": state,
    })
    return {"ok": True, "url": f"https://www.facebook.com/{GRAPH_VERSION}/dialog/oauth?{qs}", "redirectUri": redirect_uri}


def handle_oauth_callback(code: str, redirect_uri: str = "") -> dict[str, Any]:
    """Exchange Facebook OAuth `code` -> long-lived user token -> import all Pages into DPAPI vault."""
    cfg = site_vault.get_secret_blob("meta_app") or {}
    app_id = str(cfg.get("app_id") or "").strip()
    app_secret = str(cfg.get("app_secret") or "").strip()
    redir = str(redirect_uri or cfg.get("redirect_uri") or DEFAULT_REDIRECT).strip()
    if not app_id or not app_secret:
        return {"ok": False, "error": "Meta App ID and App Secret are required to exchange OAuth code."}
    try:
        short = _graph_request("GET", f"{GRAPH_BASE}/oauth/access_token", params={
            "client_id": app_id,
            "client_secret": app_secret,
            "redirect_uri": redir,
            "code": code,
        })
        tok = str(short.get("access_token") or "")
        if not tok:
            return {"ok": False, "error": "Meta OAuth response did not include access_token."}
        return import_user_token(tok, exchange_long_lived=True)
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def device_login_start() -> dict[str, Any]:
    """Start Meta Device Login flow (`facebook.com/device` — works without localhost redirect URI)."""
    cfg = site_vault.get_secret_blob("meta_app") or {}
    app_id = str(cfg.get("app_id") or "").strip()
    client_token = str(cfg.get("client_token") or "").strip()
    if not app_id or not client_token:
        return {"ok": False, "error": "Meta App ID and Client Token are required for Device Login."}
    try:
        res = _graph_request("POST", f"{GRAPH_BASE}/device/login", data={
            "access_token": f"{app_id}|{client_token}",
            "scope": "pages_manage_posts,pages_read_engagement,pages_show_list",
        })
        return {
            "ok": True,
            "code": res.get("code"),
            "user_code": res.get("user_code"),
            "verification_uri": res.get("verification_uri") or "https://www.facebook.com/device",
            "expires_in": res.get("expires_in", 420),
            "interval": res.get("interval", 5),
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def device_login_poll(code: str) -> dict[str, Any]:
    cfg = site_vault.get_secret_blob("meta_app") or {}
    app_id = str(cfg.get("app_id") or "").strip()
    client_token = str(cfg.get("client_token") or "").strip()
    if not app_id or not client_token or not code:
        return {"ok": False, "error": "App ID, Client Token, and device code are required."}
    try:
        res = _graph_request("POST", f"{GRAPH_BASE}/device/login_status", data={
            "access_token": f"{app_id}|{client_token}",
            "code": code,
        })
        tok = str(res.get("access_token") or "")
        if tok:
            return import_user_token(tok, exchange_long_lived=bool(cfg.get("app_secret")))
        return {"ok": True, "pending": True}
    except MetaApiError as exc:
        if exc.subcode == 1349174:
            return {"ok": True, "pending": True, "message": "Waiting for user authorization on facebook.com/device"}
        return {"ok": False, "error": str(exc)}


def import_user_token(user_token: str, *, exchange_long_lived: bool = True) -> dict[str, Any]:
    """Import ALL Facebook Pages managed by a User Token (`/me/accounts`, paginated) into DPAPI."""
    tok = str(user_token or "").strip()
    if not tok:
        return {"ok": False, "error": "User access token is required."}

    cfg = site_vault.get_secret_blob("meta_app") or {}
    expires_at = None
    if exchange_long_lived and cfg.get("app_id") and cfg.get("app_secret"):
        try:
            ex = _graph_request("GET", f"{GRAPH_BASE}/oauth/access_token", params={
                "grant_type": "fb_exchange_token",
                "client_id": cfg["app_id"],
                "client_secret": cfg["app_secret"],
                "fb_exchange_token": tok,
            })
            if ex.get("access_token"):
                tok = str(ex["access_token"])
                exp_sec = int(ex.get("expires_in") or 0)
                if exp_sec > 0:
                    expires_at = int(time.time()) + exp_sec
        except Exception:
            pass

    site_vault.save_secret_blob("meta_user", {"access_token": tok, "expires_at": expires_at})

    imported: list[dict[str, Any]] = []
    next_url: str | None = f"{GRAPH_BASE}/me/accounts"
    params: dict[str, Any] | None = {
        "fields": "id,name,access_token,fan_count,followers_count,category,link",
        "limit": 100,
        "access_token": tok,
    }
    try:
        while next_url:
            body = _graph_request("GET", next_url, params=params)
            params = None  # paging.next already embeds query params
            for row in body.get("data") or []:
                pid = str(row.get("id") or "").strip()
                ptok = str(row.get("access_token") or "").strip()
                if not pid or not ptok:
                    continue
                site_vault.save_secret_blob(f"meta_page::{pid}", {"access_token": ptok})
                imported.append({
                    "pageId": pid,
                    "name": str(row.get("name") or pid),
                    "category": str(row.get("category") or ""),
                    "link": str(row.get("link") or f"https://www.facebook.com/{pid}"),
                    "fanCount": int(row.get("fan_count") or 0),
                    "followersCount": int(row.get("followers_count") or 0),
                })
            next_url = ((body.get("paging") or {}).get("next")) if isinstance(body.get("paging"), dict) else None
    except Exception as exc:
        return {"ok": False, "error": f"Failed reading /me/accounts: {exc}"}

    with _LOCK:
        existing = {p["pageId"]: p for p in _load_pages_raw() if p.get("pageId")}
        for item in imported:
            cur = existing.get(item["pageId"], {})
            existing[item["pageId"]] = {
                **cur,
                **item,
                "enabled": cur.get("enabled", True),
                "sourceFolder": cur.get("sourceFolder", ""),
                "seoNiche": cur.get("seoNiche", item.get("category", "")),
                "agentId": cur.get("agentId", ""),
                "updatedAt": int(time.time()),
            }
        pages = list(existing.values())
        _save_pages_raw(pages)

    return {"ok": True, "imported": len(imported), "pages": pages}


def add_page_manual(
    page_id: str,
    page_token: str,
    *,
    name: str = "",
    source_folder: str = "",
    seo_niche: str = "",
    agent_id: str = "",
    verify: bool = True,
) -> dict[str, Any]:
    pid = str(page_id or "").strip()
    ptok = str(page_token or "").strip()
    if not pid or not ptok:
        return {"ok": False, "error": "pageId and pageToken are required."}
    prof: dict[str, Any] = {}
    if verify:
        try:
            prof = _graph_request("GET", f"{GRAPH_BASE}/{urllib.parse.quote(pid, safe='')}", params={
                "fields": "id,name,fan_count,followers_count,link",
                "access_token": ptok,
            })
        except Exception as exc:
            return {"ok": False, "error": f"Token verification failed for Page {pid}: {exc}"}

    site_vault.save_secret_blob(f"meta_page::{pid}", {"access_token": ptok})
    with _LOCK:
        pages = _load_pages_raw()
        by_id = {p["pageId"]: p for p in pages if p.get("pageId")}
        cur = by_id.get(pid, {})
        rec = {
            **cur,
            "pageId": str(prof.get("id") or pid),
            "name": str(prof.get("name") or name or cur.get("name") or pid),
            "link": str(prof.get("link") or cur.get("link") or f"https://www.facebook.com/{pid}"),
            "fanCount": int(prof.get("fan_count") or cur.get("fanCount") or 0),
            "followersCount": int(prof.get("followers_count") or cur.get("followersCount") or 0),
            "enabled": cur.get("enabled", True),
            "sourceFolder": str(source_folder if source_folder else cur.get("sourceFolder", "")),
            "seoNiche": str(seo_niche if seo_niche else cur.get("seoNiche", "")),
            "agentId": str(agent_id if agent_id else cur.get("agentId", "")),
            "updatedAt": int(time.time()),
        }
        by_id[rec["pageId"]] = rec
        _save_pages_raw(list(by_id.values()))
    return {"ok": True, "page": rec}


def update_page_meta(page_id: str, updates: dict[str, Any]) -> dict[str, Any]:
    pid = str(page_id or "").strip()
    with _LOCK:
        pages = _load_pages_raw()
        for p in pages:
            if p.get("pageId") == pid:
                for k in ("enabled", "sourceFolder", "seoNiche", "agentId", "name"):
                    if k in updates:
                        p[k] = updates[k]
                p["updatedAt"] = int(time.time())
                _save_pages_raw(pages)
                return {"ok": True, "page": p}
    return {"ok": False, "error": f"Page '{pid}' not found."}


def delete_page(page_id: str) -> dict[str, Any]:
    pid = str(page_id or "").strip()
    with _LOCK:
        pages = _load_pages_raw()
        kept = [p for p in pages if p.get("pageId") != pid]
        if len(kept) == len(pages):
            return {"ok": False, "error": f"Page '{pid}' not found."}
        _save_pages_raw(kept)
    site_vault.delete_secret_blob(f"meta_page::{pid}")
    return {"ok": True, "deleted": pid, "pages": kept}


def list_pages() -> dict[str, Any]:
    with _LOCK:
        pages = _load_pages_raw()
    out = []
    for p in pages:
        pid = str(p.get("pageId") or "")
        has_tok = bool((site_vault.get_secret_blob(f"meta_page::{pid}") or {}).get("access_token"))
        out.append({**p, "hasToken": has_tok})
    return {"ok": True, "app": get_meta_app_status(), "pages": out}


def check_page_health(page_id: str = "") -> dict[str, Any]:
    cfg = site_vault.get_secret_blob("meta_app") or {}
    app_id = str(cfg.get("app_id") or "").strip()
    app_secret = str(cfg.get("app_secret") or "").strip()
    with _LOCK:
        pages = _load_pages_raw()
    targets = [p for p in pages if not page_id or p.get("pageId") == page_id]
    results = []
    for p in targets:
        pid = p["pageId"]
        tok = (site_vault.get_secret_blob(f"meta_page::{pid}") or {}).get("access_token", "")
        if not tok:
            results.append({"pageId": pid, "name": p.get("name"), "ok": False, "error": "No token saved"})
            continue
        try:
            prof = _graph_request("GET", f"{GRAPH_BASE}/{urllib.parse.quote(pid, safe='')}", params={
                "fields": "id,name,fan_count,followers_count",
                "access_token": tok,
            })
            health_extra: dict[str, Any] = {}
            if app_id and app_secret:
                dbg = _graph_request("GET", f"{GRAPH_BASE}/debug_token", params={
                    "input_token": tok,
                    "access_token": f"{app_id}|{app_secret}",
                }).get("data") or {}
                health_extra = {
                    "isValid": bool(dbg.get("is_valid")),
                    "scopes": dbg.get("scopes") or [],
                    "expiresAt": dbg.get("expires_at"),
                }
            results.append({"pageId": pid, "name": prof.get("name", p.get("name")), "ok": True, "followers": prof.get("followers_count"), **health_extra})
        except Exception as exc:
            results.append({"pageId": pid, "name": p.get("name"), "ok": False, "error": str(exc)})
    return {"ok": True, "results": results}


def fetch_page_insights(page_id: str, period: str = "day") -> dict[str, Any]:
    tok = (site_vault.get_secret_blob(f"meta_page::{page_id}") or {}).get("access_token", "")
    if not tok:
        return {"ok": False, "error": f"No Page token in DPAPI vault for '{page_id}'."}
    try:
        res = _graph_request("GET", f"{GRAPH_BASE}/{urllib.parse.quote(page_id, safe='')}/insights", params={
            "metric": "page_impressions,page_fans,page_post_engagements",
            "period": period,
            "access_token": tok,
        })
        return {"ok": True, "pageId": page_id, "insights": res.get("data") or []}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _page_token(page_id: str) -> str:
    tok = (site_vault.get_secret_blob(f"meta_page::{page_id}") or {}).get("access_token", "")
    if not tok:
        raise MetaApiError(f"Page '{page_id}' has no access token in DPAPI vault.")
    return tok


def publish_text(page_id: str, message: str, *, scheduled_time: int | None = None) -> dict[str, Any]:
    tok = _page_token(page_id)
    payload: dict[str, Any] = {"message": message, "access_token": tok}
    if scheduled_time:
        payload["published"] = "false"
        payload["scheduled_publish_time"] = int(scheduled_time)
    body = _graph_request("POST", f"{GRAPH_BASE}/{urllib.parse.quote(page_id, safe='')}/feed", data=payload)
    pid = str(body.get("id") or "")
    if not pid:
        raise MetaApiError(f"Unexpected response from /{page_id}/feed: {body}")
    return {"ok": True, "platformPostId": pid, "kind": "text", "pageId": page_id}


def publish_photo(page_id: str, image_source: str, *, caption: str = "", scheduled_time: int | None = None) -> dict[str, Any]:
    tok = _page_token(page_id)
    src = str(image_source or "").strip()
    data: dict[str, Any] = {"caption": caption, "access_token": tok}
    if scheduled_time:
        data["published"] = "false"
        data["scheduled_publish_time"] = int(scheduled_time)
    endpoint = f"{GRAPH_BASE}/{urllib.parse.quote(page_id, safe='')}/photos"
    if os.path.isfile(src):
        with open(src, "rb") as fh:
            body = _graph_request("POST", endpoint, data=data, files={"source": (os.path.basename(src), fh)}, timeout=120)
    else:
        data["url"] = src
        body = _graph_request("POST", endpoint, data=data, timeout=60)
    pid = str(body.get("post_id") or body.get("id") or "")
    if not pid:
        raise MetaApiError(f"Unexpected response from /{page_id}/photos: {body}")
    return {"ok": True, "platformPostId": pid, "kind": "photo", "pageId": page_id}


def publish_video_or_reel(
    page_id: str,
    video_source: str,
    *,
    caption: str = "",
    title: str = "",
    is_reel: bool = True,
    scheduled_time: int | None = None,
) -> dict[str, Any]:
    """Upload & publish a Reel (3-phase rupload) or Page Video (graph-video multipart / URL) from local file or HTTPS URL."""
    tok = _page_token(page_id)
    src = str(video_source or "").strip()
    is_local = os.path.isfile(src)

    # Standard Page Video when scheduling or explicitly non-reel (Reels endpoint uses immediate publish flow)
    if not is_reel or scheduled_time:
        data: dict[str, Any] = {"description": caption, "title": title[:80], "access_token": tok}
        if scheduled_time:
            data["published"] = "false"
            data["scheduled_publish_time"] = int(scheduled_time)
        endpoint = f"{GVIDEO_BASE}/{urllib.parse.quote(page_id, safe='')}/videos"
        if is_local:
            with open(src, "rb") as fh:
                body = _graph_request("POST", endpoint, data=data, files={"source": (os.path.basename(src), fh)}, timeout=300)
        else:
            data["file_url"] = src
            body = _graph_request("POST", endpoint, data=data, timeout=120)
        vid = str(body.get("id") or "")
        if not vid:
            raise MetaApiError(f"Unexpected video upload response: {body}")
        return {"ok": True, "platformPostId": vid, "kind": "video", "pageId": page_id}

    # 3-phase Resumable Reel upload
    reels_ep = f"{GRAPH_BASE}/{urllib.parse.quote(page_id, safe='')}/video_reels"
    start_body = _graph_request("POST", reels_ep, data={"upload_phase": "start", "access_token": tok})
    video_id = str(start_body.get("video_id") or "")
    if not video_id:
        raise MetaApiError(f"publish_reel start missing video_id: {start_body}")

    rupload_url = f"{RUPLOAD_BASE}/{urllib.parse.quote(video_id, safe='')}"
    if is_local:
        file_size = os.path.getsize(src)
        with open(src, "rb") as fh:
            up_body = _graph_request(
                "POST",
                rupload_url,
                headers={"Authorization": f"OAuth {tok}", "offset": "0", "file_size": str(file_size)},
                data=fh,
                timeout=300,
            )
    else:
        up_body = _graph_request(
            "POST",
            rupload_url,
            headers={"Authorization": f"OAuth {tok}", "file_url": src},
            timeout=180,
        )
    if up_body.get("success") is not True:
        raise MetaApiError(f"publish_reel upload phase failed: {up_body}")

    fin_body = _graph_request("POST", reels_ep, data={
        "upload_phase": "finish",
        "video_id": video_id,
        "video_state": "PUBLISHED",
        "description": caption,
        "access_token": tok,
    })
    if fin_body.get("success") is not True:
        raise MetaApiError(f"publish_reel finish phase failed: {fin_body}")
    return {"ok": True, "platformPostId": video_id, "kind": "reel", "pageId": page_id}


def bulk_publish(
    page_ids: list[str] | None = None,
    *,
    media_source: str = "",
    kind: str = "auto",
    topic: str = "",
    base_caption: str = "",
    seo_mode: bool = True,
    is_reel: bool = True,
    stagger_minutes: int = 0,
    pacing_sec: float = 2.0,
    publish: bool = True,
    llm=None,
) -> dict[str, Any]:
    """Publish or schedule across multiple Facebook Pages with unique per-Page SEO + spintax + audit recording."""
    from core import campaign_db

    with _LOCK:
        all_pages = _load_pages_raw()
    if not page_ids or page_ids == ["all"] or page_ids == ["*"]:
        targets = [p for p in all_pages if p.get("enabled", True)]
    else:
        wanted = {str(x).strip() for x in page_ids if str(x).strip()}
        targets = [p for p in all_pages if p.get("pageId") in wanted]

    if not targets:
        return {"ok": False, "error": "No matching connected Meta Pages found. Import Pages first."}

    results: list[dict[str, Any]] = []
    now_ts = int(time.time())
    for idx, page in enumerate(targets):
        pid = page["pageId"]
        pname = page.get("name") or pid
        src_for_page = str(media_source or page.get("sourceFolder") or "").strip()
        resolved_media = ""
        resolved_name = ""
        source_key = ""

        if src_for_page and not (kind == "text" and not src_for_page):
            if os.path.isfile(src_for_page) or re.match(r"^https?://", src_for_page, re.I):
                if "drive.google.com" in src_for_page.lower():
                    dl = media_fetcher.download_media(src_for_page, agent_id=f"meta_{pid}", mark_posted=False)
                    if not dl.get("ok"):
                        err = str(dl.get("error") or "Media download failed")
                        campaign_db.record_run("meta_api", pid, "meta_publish", resolved_name, topic, "failed", error=err)
                        results.append({"pageId": pid, "name": pname, "ok": False, "error": err})
                        continue
                    resolved_media = str(dl["path"])
                    resolved_name = str(dl.get("filename") or os.path.basename(resolved_media))
                    source_key = str(dl.get("source_key") or "")
                else:
                    resolved_media = src_for_page
                    resolved_name = os.path.basename(src_for_page.split("?")[0])
            elif os.path.isdir(os.path.expanduser(src_for_page)):
                dl = media_fetcher.download_media(src_for_page, agent_id=f"meta_{pid}", mark_posted=False)
                if not dl.get("ok"):
                    err = str(dl.get("error") or "No unposted media left in folder")
                    campaign_db.record_run("meta_api", pid, "meta_publish", "", topic, "failed", error=err)
                    results.append({"pageId": pid, "name": pname, "ok": False, "error": err})
                    continue
                resolved_media = str(dl["path"])
                resolved_name = str(dl.get("filename") or os.path.basename(resolved_media))
                source_key = str(dl.get("source_key") or "")

        # Determine effective post kind
        eff_kind = kind
        if eff_kind == "auto":
            ext = os.path.splitext(resolved_name.lower())[1]
            if ext in (".jpg", ".jpeg", ".png", ".webp", ".gif"):
                eff_kind = "photo"
            elif resolved_media:
                eff_kind = "reel" if is_reel else "video"
            else:
                eff_kind = "text"

        # Per-page unique SEO + spintax caption so bulk posts are never identical spam
        if seo_mode:
            seo = seo_engine.generate_seo_pack(
                topic=topic or base_caption,
                platform="facebook",
                media_name=resolved_name,
                niche=page.get("seoNiche") or page.get("category") or "",
                page_name=pname,
                seed=f"{pid}_{idx}_{now_ts // 60}",
                llm=llm,
            )
            caption = (
                seo_engine.render_spintax(base_caption, seed=f"{pid}_{idx}") + "\n\n" + " ".join(seo["hashtags"])
                if base_caption.strip()
                else seo["caption"]
            )
            title = seo["title"]
        else:
            caption = seo_engine.render_spintax(base_caption or topic, seed=f"{pid}_{idx}")
            title = topic[:80]

        sched_ts = (now_ts + max(15, idx * int(stagger_minutes)) * 60) if stagger_minutes > 0 else None

        if not publish:
            results.append({
                "pageId": pid,
                "name": pname,
                "ok": True,
                "previewOnly": True,
                "kind": eff_kind,
                "title": title,
                "caption": caption,
                "media": resolved_name or resolved_media,
                "scheduledTime": sched_ts,
            })
            continue

        try:
            if eff_kind == "text":
                out = publish_text(pid, caption, scheduled_time=sched_ts)
            elif eff_kind == "photo":
                out = publish_photo(pid, resolved_media, caption=caption, scheduled_time=sched_ts)
            else:
                out = publish_video_or_reel(pid, resolved_media, caption=caption, title=title, is_reel=(eff_kind == "reel"), scheduled_time=sched_ts)
            if source_key:
                media_fetcher.mark_media_posted(f"meta_{pid}", source_key)
            campaign_db.record_run("meta_api", pid, "meta_publish", resolved_name, title, "completed", post_id=out.get("platformPostId", ""))
            results.append({**out, "name": pname, "title": title, "scheduledTime": sched_ts})
        except Exception as exc:
            err = str(exc)
            campaign_db.record_run("meta_api", pid, "meta_publish", resolved_name, title, "failed", error=err)
            results.append({"pageId": pid, "name": pname, "ok": False, "error": err})

        if idx < len(targets) - 1 and pacing_sec > 0:
            time.sleep(min(float(pacing_sec), 15.0))

    succeeded = sum(1 for r in results if r.get("ok"))
    return {
        "ok": succeeded > 0 or not publish,
        "total": len(targets),
        "succeeded": succeeded,
        "failed": len(targets) - succeeded,
        "previewOnly": not publish,
        "results": results,
    }


def _resolve_page_and_token(page_id: str = "") -> tuple[str, str]:
    pid = str(page_id or "").strip()
    if not pid:
        pages = [p for p in _load_pages_raw() if p.get("enabled", True)]
        if pages:
            pid = str(pages[0].get("pageId") or "").strip()
    if not pid:
        raise MetaApiError("No connected Facebook Page found in Meta Pages Hub.")
    return pid, _page_token(pid)


def list_post_comments(page_id: str = "", post_id: str = "", limit: int = 20) -> dict[str, Any]:
    """Read real comments on a connected Facebook Page post via Meta Graph API v21.0."""
    try:
        pid, tok = _resolve_page_and_token(page_id)
        target_post = str(post_id or "").strip()
        if not target_post:
            posts = _graph_request(
                "GET",
                f"{GRAPH_BASE}/{pid}/posts",
                params={"fields": "id,message,created_time", "limit": 3, "access_token": tok},
            )
            p_rows = posts.get("data") or []
            if not p_rows:
                return {"ok": True, "pageId": pid, "comments": [], "message": "Page par abhi koi post nahi mili."}
            target_post = str(p_rows[0]["id"])
        res = _graph_request(
            "GET",
            f"{GRAPH_BASE}/{target_post}/comments",
            params={"fields": "id,from,message,created_time,comment_count", "limit": int(limit), "access_token": tok},
        )
        rows = [
            {
                "id": str(c.get("id") or ""),
                "from": (c.get("from") or {}).get("name") or "User",
                "fromId": (c.get("from") or {}).get("id") or "",
                "message": str(c.get("message") or ""),
                "created_time": str(c.get("created_time") or ""),
                "replyCount": int(c.get("comment_count") or 0),
            }
            for c in (res.get("data") or [])
        ]
        return {"ok": True, "verified": True, "pageId": pid, "postId": target_post, "comments": rows}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def reply_to_comment(page_id: str = "", comment_id: str = "", message: str = "") -> dict[str, Any]:
    """Post a real comment reply on Facebook Page via Meta Graph API."""
    msg = str(message or "").strip()
    if not comment_id or not msg:
        return {"ok": False, "error": "comment_id and non-empty message are required."}
    try:
        pid, tok = _resolve_page_and_token(page_id)
        res = _graph_request(
            "POST",
            f"{GRAPH_BASE}/{comment_id}/comments",
            data={"message": msg, "access_token": tok},
        )
        return {"ok": True, "verified": bool(res.get("id")), "replyId": res.get("id", ""), "pageId": pid, "commentId": comment_id}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def auto_reply_page_comments(
    page_id: str = "",
    *,
    post_id: str = "",
    instructions: str = "Reply politely, helpfully, and concisely in Roman Urdu / English.",
    persona_prompt: str = "",
    dry_run: bool = True,
    max_replies: int = 5,
    limit: int = 0,
    llm=None,
) -> dict[str, Any]:
    """Read incoming Page comments, draft trained LLM replies, and reply safely (dry_run=True previews only)."""
    guide = str(persona_prompt or instructions or "").strip() or "Reply politely, helpfully, and concisely in Roman Urdu / English."
    cap = int(limit) if int(limit or 0) > 0 else int(max_replies)
    data = list_post_comments(page_id, post_id=post_id, limit=max(10, cap * 2))
    if not data.get("ok"):
        return data
    eff_page_id = str(data.get("pageId") or page_id or "")
    comments = data.get("comments") or []
    actions = []
    for c in comments:
        if len(actions) >= cap:
            break
        if (eff_page_id and c.get("fromId") == eff_page_id) or int(c.get("replyCount") or 0) > 0:
            continue
        text = str(c.get("message") or "").strip()
        if not text:
            continue
        reply_txt = ""
        if llm and hasattr(llm, "is_available") and llm.is_available():
            try:
                reply_txt = str(llm.chat([
                    {"role": "system", "content": f"You are a Facebook Page assistant. {guide} Keep reply under 2 sentences."},
                    {"role": "user", "content": f"User '{c.get('from')}' commented: {text}"},
                ]) or "").strip()
            except Exception:
                reply_txt = ""
        if not reply_txt:
            reply_txt = f"Shukriya {c.get('from') or 'dost'} aap ke comment ke liye! Koi sawal ho to zaroor poochein."
        if dry_run:
            actions.append({"commentId": c["id"], "user": c["from"], "comment": text, "reply": reply_txt, "posted": False, "previewOnly": True})
        else:
            r_out = reply_to_comment(eff_page_id, c["id"], reply_txt)
            actions.append({"commentId": c["id"], "user": c["from"], "comment": text, "reply": reply_txt, "posted": bool(r_out.get("ok")), **r_out})
    return {"ok": True, "pageId": eff_page_id, "postId": data.get("postId", ""), "dryRun": dry_run, "dry_run": dry_run, "actions": actions, "count": len(actions)}
