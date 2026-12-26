"""Windows DPAPI encrypted site credential vault (CryptProtectData).

Credentials stay encrypted under the current Windows user account on disk and are
resolved directly inside Playwright autofill without ever exposing plaintext
passwords in chat history, memory files, or LLM prompts.
"""
from __future__ import annotations

import base64
import ctypes
from ctypes import wintypes
import hashlib
import hmac
import json
import os
from pathlib import Path
import struct
import time
import urllib.parse

_APPDATA_ROOT = (Path(os.environ["APPDATA"]) if os.environ.get("APPDATA")
                 else Path.home() / ".mba-jinn")
VAULT_PATH = _APPDATA_ROOT / "MBACopilotPro" / "Storage" / "site_vault.dpapi"


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_byte))]


def _dpapi_protect(raw_bytes: bytes) -> bytes:
    if os.name != "nt":
        # Previously this returned the plaintext, so credentials were stored
        # base64-only on Linux while claiming "dpapi-v1" encryption.
        raise RuntimeError(
            "Site vault requires Windows DPAPI; refusing to store credentials "
            "unencrypted on this platform.")
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_buf = ctypes.create_string_buffer(raw_bytes, len(raw_bytes))
    in_blob = _DATA_BLOB(len(raw_bytes), ctypes.cast(in_buf, ctypes.POINTER(ctypes.c_byte)))
    out_blob = _DATA_BLOB()
    if not crypt32.CryptProtectData(ctypes.byref(in_blob), "MBA_SiteVault", None, None, None, 0, ctypes.byref(out_blob)):
        raise OSError("CryptProtectData failed")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _dpapi_unprotect(enc_bytes: bytes) -> bytes:
    if os.name != "nt":
        raise RuntimeError(
            "Site vault requires Windows DPAPI; cannot decrypt on this platform.")
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_buf = ctypes.create_string_buffer(enc_bytes, len(enc_bytes))
    in_blob = _DATA_BLOB(len(enc_bytes), ctypes.cast(in_buf, ctypes.POINTER(ctypes.c_byte)))
    out_blob = _DATA_BLOB()
    if not crypt32.CryptUnprotectData(ctypes.byref(in_blob), None, None, None, None, 0, ctypes.byref(out_blob)):
        raise OSError("CryptUnprotectData failed")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _normalize_site(site_or_url: str) -> str:
    s = (site_or_url or "").strip().lower()
    if "://" in s:
        s = urllib.parse.urlparse(s).hostname or s
    s = s.removeprefix("www.")
    return s.split("/")[0].strip()


def _load_vault() -> dict[str, dict]:
    if not VAULT_PATH.is_file():
        return {}
    try:
        envelope = json.loads(VAULT_PATH.read_text(encoding="utf-8"))
        blob = base64.b64decode(envelope.get("data", ""))
        plain = _dpapi_unprotect(blob).decode("utf-8")
        data = json.loads(plain)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_vault(vault: dict[str, dict]) -> None:
    VAULT_PATH.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(vault, ensure_ascii=False).encode("utf-8")
    enc = _dpapi_protect(raw)
    envelope = {"enc": "dpapi-v1", "updated_at": int(time.time()), "data": base64.b64encode(enc).decode("ascii")}
    tmp = VAULT_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(envelope, indent=2), encoding="utf-8")
    tmp.replace(VAULT_PATH)


def _vault_key(site_or_url: str, agent_id: str = "") -> str:
    base = _normalize_site(site_or_url)
    aid = (agent_id or "").strip().lower()
    return f"agent::{aid}::{base}" if aid and base else base


def save_credential(
    site: str,
    username: str,
    password: str,
    url: str = "",
    *,
    agent_id: str = "",
    totp_seed: str = "",
) -> dict:
    norm = _normalize_site(site or url)
    key = _vault_key(site or url, agent_id=agent_id)
    user = str(username or "").strip()
    pw = str(password or "")
    if not key or not user or not pw:
        return {"ok": False, "error": "site, username, and password are required."}
    vault = _load_vault()
    vault[key] = {
        "site": norm,
        "agent_id": (agent_id or "").strip().lower(),
        "url": str(url or "").strip(),
        "username": user,
        "password": pw,
        "totp_seed": str(totp_seed or "").strip().replace(" ", ""),
        "updated_at": int(time.time()),
    }
    try:
        _save_vault(vault)
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
    return {
        "ok": True,
        "site": norm,
        "agent_id": (agent_id or "").strip().lower(),
        "username": user,
        "has_totp": bool(totp_seed and str(totp_seed).strip()),
    }


def list_credentials(agent_id: str | None = None) -> list[dict]:
    vault = _load_vault()
    aid_filter = (agent_id or "").strip().lower() if agent_id is not None else None
    out: list[dict] = []
    for k, v in sorted(vault.items()):
        if k.startswith("secret::") or not isinstance(v, dict) or v.get("_secret"):
            continue
        entry_aid = str(v.get("agent_id") or "").strip().lower()
        if aid_filter is not None and entry_aid != aid_filter:
            continue
        out.append({
            "key": k,
            "site": v.get("site", k),
            "agent_id": entry_aid,
            "url": v.get("url", ""),
            "username": v.get("username", ""),
            "has_totp": bool(v.get("totp_seed")),
            "updated_at": v.get("updated_at", 0),
        })
    return out


def save_secret_blob(secret_id: str, data: dict) -> dict:
    """Store arbitrary secret metadata (e.g. Meta Page/App tokens) encrypted under Windows DPAPI."""
    sid = str(secret_id or "").strip()
    if not sid or not isinstance(data, dict):
        return {"ok": False, "error": "secret_id and dict payload required."}
    vault = _load_vault()
    vault[f"secret::{sid}"] = {"_secret": True, "data": data, "updated_at": int(time.time())}
    try:
        _save_vault(vault)
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": True, "secret_id": sid}


def get_secret_blob(secret_id: str) -> dict | None:
    """Retrieve decrypted secret payload for internal backend execution only."""
    sid = str(secret_id or "").strip()
    if not sid:
        return None
    vault = _load_vault()
    entry = vault.get(f"secret::{sid}")
    if isinstance(entry, dict) and isinstance(entry.get("data"), dict):
        return dict(entry["data"])
    return None


def delete_secret_blob(secret_id: str) -> bool:
    sid = str(secret_id or "").strip()
    if not sid:
        return False
    vault = _load_vault()
    key = f"secret::{sid}"
    if key not in vault:
        return False
    del vault[key]
    try:
        _save_vault(vault)
    except Exception:
        return False
    return True


def generate_totp_code(seed: str, *, for_time: int | None = None, step: int = 30) -> str:
    """Compute a standard 6-digit RFC 6238 TOTP code from a base32 secret without external deps."""
    clean = "".join(str(seed or "").strip().upper().split())
    if not clean:
        return ""
    pad = (-len(clean)) % 8
    raw_key = base64.b32decode(clean + ("=" * pad), casefold=True)
    counter = int((for_time if for_time is not None else time.time()) // step)
    msg = struct.pack(">Q", counter)
    digest = hmac.new(raw_key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(code_int % 1_000_000).zfill(6)


def delete_credential(site: str, *, agent_id: str = "") -> dict:
    key = _vault_key(site, agent_id=agent_id)
    vault = _load_vault()
    if key not in vault:
        return {"ok": False, "error": f"No saved credential for '{key}'."}
    del vault[key]
    try:
        _save_vault(vault)
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": True, "deleted": key}


def resolve_for_browser(site_or_url: str, *, agent_id: str = "") -> dict | None:
    """Internal autofill lookup only — never return plaintext password to LLM prompts."""
    norm = _normalize_site(site_or_url)
    vault = _load_vault()
    aid = (agent_id or "").strip().lower()
    if aid:
        scoped_exact = f"agent::{aid}::{norm}"
        if scoped_exact in vault:
            return vault[scoped_exact]
        prefix = f"agent::{aid}::"
        for k, entry in vault.items():
            if k.startswith(prefix):
                site_part = k[len(prefix):]
                if site_part and (site_part in norm or norm in site_part):
                    return entry
    if norm in vault:
        return vault[norm]
    for k, entry in vault.items():
        if not k.startswith("agent::") and (k in norm or norm in k):
            return entry
    return None
