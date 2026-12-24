"""ixBrowser Local API V2, Bulk Account/Proxy Importer (CSV & BA Studio), Android ADB Bridge & Bulk Campaign Runner."""
from __future__ import annotations

import base64
import csv
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading
import time
from typing import Any

import requests

from core import media_fetcher
from core import site_vault

DEFAULT_BA_STUDIO_DIR = Path(r"D:\software rar\BAfacbook-Studio-complete (1)")
DEFAULT_ADB_CANDIDATES = (
    os.path.join(os.environ.get("ANDROID_HOME", ""), "platform-tools", "adb.exe"),
    os.path.join(os.environ.get("LOCALAPPDATA", ""), "Android", "Sdk", "platform-tools", "adb.exe"),
)

_PLATFORM_DEFAULTS = {
    "facebook": ("facebook.com", "https://www.facebook.com/", "Facebook Page Automation Agent"),
    "youtube": ("studio.youtube.com", "https://studio.youtube.com/", "YouTube SEO & Upload Agent"),
    "tiktok": ("tiktok.com", "https://www.tiktok.com/creator-center/upload", "TikTok Upload & SEO Agent"),
    "gmail": ("accounts.google.com", "https://mail.google.com/", "Gmail Outreach & Automation Agent"),
    "blog": ("wordpress.com", "https://wordpress.com/posts", "Blog Research & SEO Publisher"),
}


# ---------------------------------------------------------------------------
# 1. ixBrowser Local API V2 Client (http://127.0.0.1:53200/api/v2)
# ---------------------------------------------------------------------------

def ix_list_profiles(api_url: str = "http://127.0.0.1:53200", *, limit: int = 100) -> dict[str, Any]:
    base = str(api_url or "http://127.0.0.1:53200").rstrip("/")
    try:
        resp = requests.post(
            f"{base}/api/v2/profile-list",
            json={"page": 1, "limit": max(1, min(int(limit), 500))},
            timeout=6,
        )
        data = resp.json() if resp.text else {}
        if not resp.ok or data.get("code") != 0:
            return {"ok": False, "profiles": [], "error": data.get("message") or f"HTTP {resp.status_code}"}
        items = ((data.get("data") or {}).get("list")) or []
        profiles: list[dict[str, Any]] = []
        for item in items:
            pinfo = item.get("proxy_info") or {}
            px = ""
            if pinfo.get("proxy_ip") and pinfo.get("proxy_port"):
                ptype = str(pinfo.get("proxy_type") or "http").lower()
                puser = str(pinfo.get("proxy_user") or "")
                ppass = str(pinfo.get("proxy_password") or "")
                auth = f"{puser}:{ppass}@" if puser and ppass else ""
                px = f"{ptype}://{auth}{pinfo['proxy_ip']}:{pinfo['proxy_port']}"
            profiles.append({
                "profileId": item.get("profile_id"),
                "name": item.get("name") or f"Profile #{item.get('profile_id')}",
                "proxy": px,
                "groupName": item.get("group_name") or "Default Group",
                "note": item.get("note") or "",
                "siteUrl": item.get("site_url") or "",
            })
        return {"ok": True, "profiles": profiles}
    except Exception as exc:
        return {"ok": False, "profiles": [], "error": f"ixBrowser API unreachable at {base} (open ixBrowser with Local API ON): {exc}"}


def ix_open_profile(profile_id: int, api_url: str = "http://127.0.0.1:53200") -> dict[str, Any]:
    base = str(api_url or "http://127.0.0.1:53200").rstrip("/")
    try:
        resp = requests.post(f"{base}/api/v2/profile-open", json={"profile_id": int(profile_id), "args": []}, timeout=20)
        data = resp.json() if resp.text else {}
        if data.get("code") == 0:
            return {"ok": True, "data": data.get("data")}
        return {"ok": False, "error": data.get("message") or f"HTTP {resp.status_code}"}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def ix_close_profile(profile_id: int, api_url: str = "http://127.0.0.1:53200") -> dict[str, Any]:
    base = str(api_url or "http://127.0.0.1:53200").rstrip("/")
    try:
        resp = requests.post(f"{base}/api/v2/profile-close", json={"profile_id": int(profile_id)}, timeout=10)
        data = resp.json() if resp.text else {}
        return {"ok": data.get("code") == 0, "error": data.get("message") if data.get("code") != 0 else None}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def import_ixbrowser_profiles(
    api_url: str = "http://127.0.0.1:53200",
    *,
    platform: str = "facebook",
    user_agent_preset: str = "win_chrome",
    workspace_folder: str = "",
) -> dict[str, Any]:
    from core import agents_studio

    res = ix_list_profiles(api_url=api_url)
    if not res.get("ok"):
        return res
    _site, url, role = _PLATFORM_DEFAULTS.get(platform.lower(), _PLATFORM_DEFAULTS["facebook"])
    created = []
    for idx, prof in enumerate(res["profiles"]):
        target_url = prof.get("siteUrl") or url
        out = agents_studio.create_or_update_agent({
            "id": f"ix_{prof['profileId']}",
            "name": prof["name"],
            "role": f"{role} (ixBrowser #{prof['profileId']})",
            "proxy": prof.get("proxy") or "",
            "userAgentPreset": user_agent_preset,
            "workspace_folders": [workspace_folder] if workspace_folder else [],
            "target_urls": [target_url],
            "instructions": f"Imported from ixBrowser profile #{prof['profileId']} ({prof.get('groupName')}). {prof.get('note') or ''}".strip(),
        })
        if out.get("ok"):
            created.append(out["agent"]["id"])
    return {"ok": True, "imported": len(created), "agentIds": created}


# ---------------------------------------------------------------------------
# 2. BA Studio AES-256-GCM Decryptor + Direct Accounts/Proxies Importer
# ---------------------------------------------------------------------------

def _b64url_decode(raw: str) -> bytes:
    s = raw.strip()
    pad = (-len(s)) % 4
    return base64.urlsafe_b64decode(s + ("=" * pad))


def _decrypt_bastudio_token(payload: str, key_bytes: bytes | None) -> str:
    txt = str(payload or "").strip()
    if not txt or not key_bytes or not txt.startswith("v1."):
        return ""
    parts = txt.split(".")
    if len(parts) != 4:
        return ""
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        iv = _b64url_decode(parts[1])
        tag = _b64url_decode(parts[2])
        ct = _b64url_decode(parts[3])
        plain = AESGCM(key_bytes).decrypt(iv, ct + tag, None)
        return plain.decode("utf-8")
    except Exception:
        return ""


def _read_dotenv_var(env_path: Path, var_name: str) -> str:
    if not env_path.is_file():
        return ""
    for line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        if k.strip() == var_name:
            return v.strip().strip('"').strip("'")
    return ""


def bulk_import_ba_studio(
    studio_dir: str = str(DEFAULT_BA_STUDIO_DIR),
    *,
    platform: str = "facebook",
    user_agent_preset: str = "rotate",
    workspace_folder: str = "",
) -> dict[str, Any]:
    """Import accounts & proxies directly from BAfacbook-Studio-complete into DPAPI + Agent Studio."""
    from core import agents_studio

    root = Path(os.path.expanduser(studio_dir or str(DEFAULT_BA_STUDIO_DIR)))
    acc_file = root / "data" / "accounts.json"
    prx_file = root / "data" / "proxies.json"
    if not acc_file.is_file():
        return {"ok": False, "error": f"accounts.json not found at {acc_file}"}

    vault_b64 = _read_dotenv_var(root / ".env", "VAULT_KEY")
    key_bytes: bytes | None = None
    if vault_b64:
        try:
            raw_k = base64.b64decode(vault_b64)
            if len(raw_k) == 32:
                key_bytes = raw_k
        except Exception:
            key_bytes = None

    proxies_by_id: dict[str, str] = {}
    if prx_file.is_file():
        try:
            for prx in json.loads(prx_file.read_text(encoding="utf-8")):
                if not isinstance(prx, dict) or not prx.get("id"):
                    continue
                host = str(prx.get("host") or "").strip()
                port = str(prx.get("port") or "").strip()
                user = str(prx.get("user") or "").strip()
                pw = _decrypt_bastudio_token(prx.get("passEncrypted", ""), key_bytes)
                if host and port:
                    auth = f"{user}:{pw}@" if user and pw else (f"{user}@" if user else "")
                    proxies_by_id[str(prx["id"])] = f"http://{auth}{host}:{port}"
        except Exception:
            pass

    try:
        accounts = json.loads(acc_file.read_text(encoding="utf-8"))
    except Exception as exc:
        return {"ok": False, "error": f"Invalid accounts.json: {exc}"}

    site, default_url, role = _PLATFORM_DEFAULTS.get(platform.lower(), _PLATFORM_DEFAULTS["facebook"])
    ua_cycle = list(agents_studio.USER_AGENT_PRESETS.keys())
    imported_ids: list[str] = []
    creds_saved = 0

    for idx, acc in enumerate(accounts):
        if not isinstance(acc, dict):
            continue
        email = str(acc.get("email") or "").strip()
        label = str(acc.get("idName") or email or acc.get("id") or f"BA_Account_{idx+1}").strip()
        proxy_url = proxies_by_id.get(str(acc.get("proxyId") or ""), "")
        ua_pick = ua_cycle[idx % len(ua_cycle)] if user_agent_preset == "rotate" else user_agent_preset
        pw = _decrypt_bastudio_token(acc.get("passwordEncrypted", ""), key_bytes)
        totp = _decrypt_bastudio_token(acc.get("totpSeedEncrypted", ""), key_bytes)
        pages = acc.get("pages") or []
        page_note = f"Pages linked: {len(pages)}" if pages else ""
        aid = re.sub(r"[^a-z0-9_]+", "_", f"ba_{label}".lower()).strip("_")[:28]

        payload: dict[str, Any] = {
            "id": aid,
            "name": label,
            "role": role,
            "proxy": proxy_url,
            "userAgentPreset": ua_pick,
            "gmail_account": email if "@" in email else "",
            "workspace_folders": [workspace_folder] if workspace_folder else [],
            "target_urls": [default_url],
            "instructions": f"Imported from BA Facebook Studio (route={acc.get('route', 'chrome')}). {page_note}".strip(),
        }
        if email and pw:
            payload["loginSite"] = site
            payload["loginUsername"] = email
            payload["loginPassword"] = pw
            creds_saved += 1

        out = agents_studio.create_or_update_agent(payload)
        if out.get("ok"):
            real_aid = out["agent"]["id"]
            if email and pw and totp:
                site_vault.save_credential(site, email, pw, url=default_url, agent_id=real_aid, totp_seed=totp)
            imported_ids.append(real_aid)

    return {
        "ok": True,
        "imported": len(imported_ids),
        "credentialsDecrypted": creds_saved,
        "proxiesMatched": len(proxies_by_id),
        "agentIds": imported_ids,
    }


# ---------------------------------------------------------------------------
# 3. Bulk CSV / Lines Importer (Bulk Gmail, TikTok, YouTube, Facebook, Blog)
# ---------------------------------------------------------------------------

def bulk_import_text(
    raw_lines: str,
    *,
    platform: str = "gmail",
    user_agent_preset: str = "rotate",
    workspace_folder: str = "",
    default_proxy: str = "",
    role: str = "",
) -> dict[str, Any]:
    """Import bulk lines: `email,password,proxy,totp,name,folder` (or `|`, `:`, tab delimited)."""
    from core import agents_studio

    site, default_url, def_role = _PLATFORM_DEFAULTS.get(platform.lower(), _PLATFORM_DEFAULTS["gmail"])
    eff_role = (role or "").strip() or def_role
    ua_cycle = list(agents_studio.USER_AGENT_PRESETS.keys())
    text = str(raw_lines or "").strip()
    if not text:
        return {"ok": False, "error": "Provide at least one account line (email,password,proxy,totp,name)."}

    created: list[str] = []
    skipped = 0
    lines = [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("#")]
    for idx, line in enumerate(lines):
        # Skip header row if CSV starts with "email,"
        if idx == 0 and line.lower().startswith(("email,", "username,", "user,")):
            continue
        if "|" in line and "," not in line:
            parts = [x.strip() for x in line.split("|")]
        elif "\t" in line:
            parts = [x.strip() for x in line.split("\t")]
        elif "," in line:
            parts = [x.strip() for x in next(csv.reader(io.StringIO(line)))]
        elif ":" in line:
            # email:password (only 2 parts unless proxy not colon-split)
            parts = [x.strip() for x in line.split(":", 2)]
        else:
            parts = [line]

        email = parts[0] if len(parts) > 0 else ""
        pw = parts[1] if len(parts) > 1 else ""
        px = (parts[2] if len(parts) > 2 else "") or default_proxy
        totp = parts[3] if len(parts) > 3 else ""
        name = (parts[4] if len(parts) > 4 else "") or (email.split("@")[0] if "@" in email else email) or f"{platform}_{idx+1}"
        folder = (parts[5] if len(parts) > 5 else "") or workspace_folder
        if not email and not name:
            skipped += 1
            continue

        ua_pick = ua_cycle[idx % len(ua_cycle)] if user_agent_preset == "rotate" else user_agent_preset
        payload: dict[str, Any] = {
            "name": name,
            "role": eff_role,
            "proxy": px,
            "userAgentPreset": ua_pick,
            "gmail_account": email if "@" in email else "",
            "workspace_folders": [folder] if folder else [],
            "target_urls": [default_url],
        }
        if email and pw:
            payload["loginSite"] = site
            payload["loginUsername"] = email
            payload["loginPassword"] = pw
        out = agents_studio.create_or_update_agent(payload)
        if out.get("ok"):
            real_aid = out["agent"]["id"]
            if email and pw and totp:
                site_vault.save_credential(site, email, pw, url=default_url, agent_id=real_aid, totp_seed=totp)
            created.append(real_aid)
        else:
            skipped += 1

    return {"ok": True, "imported": len(created), "skipped": skipped, "agentIds": created}


# ---------------------------------------------------------------------------
# 4. Bulk Multi-Agent Campaign Runner (Staggered Pacing + Folder Queue + SEO)
# ---------------------------------------------------------------------------

def bulk_run_campaign(
    agent_ids: list[str] | None = None,
    *,
    platform: str = "youtube",
    source: str = "",
    topic: str = "",
    target_url: str = "",
    publish: bool = False,
    pacing_sec: float = 12.0,
    config: dict | None = None,
    mem=None,
) -> dict[str, Any]:
    """Run an upload/SEO/automation workflow sequentially across multiple isolated agents with safe pacing."""
    from core import agents_studio

    all_agents = agents_studio.list_agents(config or {}).get("agents") or []
    if not agent_ids or agent_ids == ["all"] or agent_ids == ["*"]:
        selected = list(all_agents)
    else:
        wanted = {str(x).strip().lower() for x in agent_ids if str(x).strip()}
        selected = [a for a in all_agents if a["id"].lower() in wanted or a["name"].lower() in wanted]

    if not selected:
        return {"ok": False, "error": "No matching agents selected for bulk campaign."}

    total = len(selected)

    def _campaign_driver() -> None:
        for idx, ag in enumerate(selected):
            aid = ag["id"]
            per_src = str(source or ((ag.get("workspace_folders") or [""])[0])).strip()
            wf = {
                "target": platform,
                "source": per_src,
                "topic": topic or ag.get("instructions") or "",
                "target_url": target_url,
                "publish": bool(publish),
            }
            agents_studio.run_agent_workflow(aid, wf, config=config or {}, mem=mem, async_mode=False)
            if idx < total - 1 and pacing_sec > 0:
                time.sleep(min(float(pacing_sec), 120.0))

    threading.Thread(target=_campaign_driver, daemon=True, name=f"bulk-campaign-{platform}").start()
    return {
        "ok": True,
        "started": True,
        "platform": platform,
        "agentCount": total,
        "agentIds": [a["id"] for a in selected],
        "pacingSec": pacing_sec,
        "publish": bool(publish),
    }


# ---------------------------------------------------------------------------
# 5. Android ADB Device & Emulator Bridge (Real Phones, LDPlayer, BlueStacks, AVD)
# ---------------------------------------------------------------------------

def find_adb_exe() -> str | None:
    which_adb = shutil.which("adb")
    if which_adb:
        return which_adb
    for cand in DEFAULT_ADB_CANDIDATES:
        if cand and os.path.isfile(cand):
            return cand
    return None


def adb_list_devices() -> dict[str, Any]:
    adb = find_adb_exe()
    if not adb:
        return {"ok": False, "devices": [], "error": "adb.exe not found (install Android platform-tools or set ANDROID_HOME)."}
    try:
        out = subprocess.check_output([adb, "devices", "-l"], stderr=subprocess.STDOUT, timeout=8).decode("utf-8", "ignore")
        devices = []
        for line in out.splitlines()[1:]:
            ln = line.strip()
            if not ln or ln.startswith("*"):
                continue
            parts = ln.split()
            serial = parts[0]
            state = parts[1] if len(parts) > 1 else "unknown"
            model_m = re.search(r"model:(\S+)", ln)
            devices.append({
                "serial": serial,
                "state": state,
                "model": model_m.group(1) if model_m else serial,
                "raw": ln,
            })
        return {"ok": True, "adb": adb, "devices": devices}
    except Exception as exc:
        return {"ok": False, "devices": [], "error": str(exc)}


def adb_screenshot(serial: str = "") -> dict[str, Any]:
    adb = find_adb_exe()
    if not adb:
        return {"ok": False, "error": "adb.exe not found."}
    if not serial:
        dl = adb_list_devices()
        online = [d for d in dl.get("devices", []) if d.get("state") == "device"]
        if not online:
            return {"ok": False, "error": "No online Android device or emulator attached."}
        serial = online[0]["serial"]
    try:
        raw_png = subprocess.check_output([adb, "-s", serial, "exec-out", "screencap", "-p"], timeout=10)
        b64 = base64.b64encode(raw_png).decode("ascii")
        return {"ok": True, "serial": serial, "imageDataUrl": f"data:image/png;base64,{b64}", "bytes": len(raw_png)}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def adb_action(
    action: str,
    *,
    serial: str = "",
    x: int = 0,
    y: int = 0,
    x2: int = 0,
    y2: int = 0,
    text: str = "",
    package: str = "",
) -> dict[str, Any]:
    adb = find_adb_exe()
    if not adb:
        return {"ok": False, "error": "adb.exe not found."}
    if not serial:
        dl = adb_list_devices()
        online = [d for d in dl.get("devices", []) if d.get("state") == "device"]
        if not online:
            return {"ok": False, "error": "No online Android device/emulator connected."}
        serial = online[0]["serial"]

    act = (action or "").strip().lower()
    if act in ("list", "devices"):
        return adb_list_devices()
    if act in ("screen", "screenshot"):
        return adb_screenshot(serial)

    cmd = [adb, "-s", serial]
    if act == "tap":
        cmd += ["shell", "input", "tap", str(int(x)), str(int(y))]
    elif act == "swipe":
        cmd += ["shell", "input", "swipe", str(int(x)), str(int(y)), str(int(x2)), str(int(y2)), "350"]
    elif act == "text":
        safe_txt = str(text or "").replace(" ", "%s")
        cmd += ["shell", "input", "text", safe_txt]
    elif act == "home":
        cmd += ["shell", "input", "keyevent", "KEYCODE_HOME"]
    elif act == "back":
        cmd += ["shell", "input", "keyevent", "KEYCODE_BACK"]
    elif act in ("launch_facebook", "launch_tiktok", "launch_youtube", "launch_app"):
        pkg = package or {
            "launch_facebook": "com.facebook.katana",
            "launch_tiktok": "com.zhiliaoapp.musically",
            "launch_youtube": "com.google.android.youtube",
        }.get(act, "")
        if not pkg:
            return {"ok": False, "error": "package name is required for launch_app."}
        cmd += ["shell", "monkey", "-p", pkg, "-c", "android.intent.category.LAUNCHER", "1"]
    else:
        return {"ok": False, "error": f"Unknown adb action '{act}'. Valid: list|screen|tap|swipe|text|home|back|launch_facebook|launch_tiktok|launch_youtube|launch_app"}

    try:
        res = subprocess.check_output(cmd, stderr=subprocess.STDOUT, timeout=15).decode("utf-8", "ignore")
        return {"ok": True, "serial": serial, "action": act, "output": res.strip()}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
