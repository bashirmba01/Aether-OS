"""Local Folder & Google Drive / Direct URL Media Fetcher for Agent Workflows."""
from __future__ import annotations

import html as _html
import json
import os
from pathlib import Path
import re
import threading
import time
import urllib.parse
from typing import Any

import requests

BASE_DIR = Path(__file__).resolve().parent.parent
POSTED_HISTORY_PATH = BASE_DIR / "data" / "posted_history.json"
_APPDATA_ROOT = (Path(os.environ["APPDATA"]) if os.environ.get("APPDATA")
                 else Path.home() / ".mba-jinn")
DEFAULT_DOWNLOADS_DIR = _APPDATA_ROOT / "MBACopilotPro" / "agent_media"
MEDIA_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".jpg", ".jpeg", ".png", ".webp", ".gif"}
MAX_DOWNLOAD_BYTES = 600 * 1024 * 1024  # 600 MB safety cap
_LOCK = threading.Lock()


def _load_history() -> dict[str, list[str]]:
    if not POSTED_HISTORY_PATH.is_file():
        return {}
    try:
        d = json.loads(POSTED_HISTORY_PATH.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _save_history(hist: dict[str, list[str]]) -> None:
    POSTED_HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = POSTED_HISTORY_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(hist, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(POSTED_HISTORY_PATH)


def is_posted(agent_id: str, item_key: str) -> bool:
    aid = (agent_id or "default").strip().lower()
    with _LOCK:
        hist = _load_history()
    return item_key in (hist.get(aid) or [])


def mark_media_posted(agent_id: str, item_key: str) -> None:
    aid = (agent_id or "default").strip().lower()
    key = str(item_key or "").strip()
    if not key:
        return
    with _LOCK:
        hist = _load_history()
        lst = list(hist.get(aid) or [])
        if key not in lst:
            lst.append(key)
        hist[aid] = lst[-500:]
        _save_history(hist)


def parse_gdrive_file_id(url: str) -> str | None:
    s = (url or "").strip()
    for pat in (
        r"drive\.google\.com/file/d/([a-zA-Z0-9_-]{10,})",
        r"drive\.google\.com/(?:open|uc)\?(?:[^#]*&)?id=([a-zA-Z0-9_-]{10,})",
        r"drive\.usercontent\.google\.com/download\?(?:[^#]*&)?id=([a-zA-Z0-9_-]{10,})",
    ):
        m = re.search(pat, s)
        if m:
            return m.group(1)
    return None


def parse_gdrive_folder_id(url: str) -> str | None:
    m = re.search(r"drive\.google\.com/drive/(?:u/\d+/)?folders/([a-zA-Z0-9_-]{10,})", (url or "").strip())
    return m.group(1) if m else None


def list_gdrive_folder_file_ids(folder_url: str) -> list[dict[str, str]]:
    """List public Google Drive folder file IDs & names without external libraries."""
    fid = parse_gdrive_folder_id(folder_url)
    if not fid:
        return []
    r = requests.get(
        f"https://drive.google.com/drive/folders/{fid}?usp=sharing",
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36"},
        timeout=20.0,
    )
    if r.status_code != 200:
        return []
    body = _html.unescape(r.text or "")
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    # Google Drive embeds public folder items as ["<ID>",["<FOLDER_ID>"],"<FILENAME>",...] or data-id="<ID>"
    for m in re.finditer(r'\["([a-zA-Z0-9_-]{20,60})",\s*\["' + re.escape(fid) + r'"\],\s*"([^"\n]{1,140})"', body):
        item_id, item_name = m.group(1), m.group(2)
        if item_id != fid and item_id not in seen:
            seen.add(item_id)
            out.append({"id": item_id, "name": item_name})
    if not out:
        for m in re.finditer(r'data-id="([a-zA-Z0-9_-]{20,60})"', body):
            item_id = m.group(1)
            if item_id != fid and item_id not in seen:
                seen.add(item_id)
                out.append({"id": item_id, "name": f"gdrive_{item_id}"})
    return out


def _safe_filename(raw: str, fallback: str = "media_file.mp4") -> str:
    clean = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", (raw or "").strip())
    return (clean or fallback)[:140]


def _extract_filename_from_headers(headers: Any, default_name: str) -> str:
    cd = str(headers.get("content-disposition") or headers.get("Content-Disposition") or "")
    m = re.search(r"filename\*=(?:UTF-8''|utf-8'')?([^;\r\n]+)", cd)
    if not m:
        m = re.search(r'filename="?([^";\r\n]+)"?', cd)
    if m:
        return _safe_filename(urllib.parse.unquote(m.group(1).strip().strip('"')))
    ctype = str(headers.get("content-type") or "").lower()
    ext = ".mp4" if "mp4" in ctype else (".webm" if "webm" in ctype else (".png" if "png" in ctype else (".jpg" if "jpeg" in ctype else "")))
    if ext and not os.path.splitext(default_name)[1]:
        return _safe_filename(default_name + ext)
    return _safe_filename(default_name)


def _download_gdrive_file(file_id: str, out_dir: Path, name_hint: str = "") -> dict[str, Any]:
    sess = requests.Session()
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36"}
    url = f"https://drive.google.com/uc?export=download&id={file_id}"
    resp = sess.get(url, headers=headers, stream=True, timeout=30.0)
    ctype = str(resp.headers.get("content-type") or "").lower()

    # Large files return Google Drive virus-scan HTML confirm page
    if "text/html" in ctype:
        html_txt = resp.text[:80000]
        resp.close()
        confirm = ""
        uuid_val = ""
        m_act = re.search(r'action="(https://[^"]+)"', html_txt)
        m_conf = re.search(r'name="confirm"\s+value="([^"]+)"', html_txt) or re.search(r"confirm=([0-9A-Za-z_-]+)", html_txt)
        m_uuid = re.search(r'name="uuid"\s+value="([^"]+)"', html_txt)
        if m_conf:
            confirm = m_conf.group(1)
        if m_uuid:
            uuid_val = m_uuid.group(1)
        if m_act:
            dl_url = m_act.group(1)
            params = {"id": file_id, "export": "download"}
            if confirm:
                params["confirm"] = confirm
            if uuid_val:
                params["uuid"] = uuid_val
            resp = sess.get(dl_url, params=params, headers=headers, stream=True, timeout=60.0)
        else:
            token = next((v for k, v in resp.cookies.items() if k.startswith("download_warning")), confirm or "t")
            resp = sess.get(
                "https://drive.usercontent.google.com/download",
                params={"id": file_id, "export": "download", "confirm": token},
                headers=headers,
                stream=True,
                timeout=60.0,
            )

    if resp.status_code >= 400:
        return {"ok": False, "error": f"Google Drive HTTP {resp.status_code} (make sure sharing is 'Anyone with the link')."}
    if "text/html" in str(resp.headers.get("content-type") or "").lower():
        return {"ok": False, "error": "Google Drive file requires sign-in or is not publicly shared ('Anyone with link')."}

    fname = _extract_filename_from_headers(resp.headers, name_hint or f"gdrive_{file_id}.mp4")
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / fname
    total = 0
    too_large = False
    with open(target, "wb") as f:
        for chunk in resp.iter_content(chunk_size=1024 * 256):
            if not chunk:
                continue
            total += len(chunk)
            if total > MAX_DOWNLOAD_BYTES:
                resp.close()
                too_large = True
                break
            f.write(chunk)
    if too_large:
        target.unlink(missing_ok=True)
        return {"ok": False, "error": "File exceeds 600MB safety download limit."}
    return {
        "ok": True,
        "path": str(target),
        "filename": fname,
        "size_mb": round(total / (1024 * 1024), 2),
        "source_key": f"gdrive:{file_id}",
    }


def download_media(source_url: str, *, dest_dir: str = "", agent_id: str = "", mark_posted: bool = False) -> dict[str, Any]:
    """Download media from Google Drive file/folder link or direct HTTP URL into local workspace."""
    src = (source_url or "").strip()
    if not src:
        return {"ok": False, "error": "source_url is required."}
    aid = re.sub(r"[^A-Za-z0-9_-]", "_", (agent_id or "shared").strip().lower())
    out_dir = Path(os.path.expanduser(dest_dir)) if dest_dir else (DEFAULT_DOWNLOADS_DIR / aid)

    # Support local paths directly too
    local_candidate = os.path.expanduser(src.strip('"'))
    if os.path.isfile(local_candidate):
        return {
            "ok": True,
            "path": os.path.abspath(local_candidate),
            "filename": os.path.basename(local_candidate),
            "size_mb": round(os.path.getsize(local_candidate) / (1024 * 1024), 2),
            "source_key": os.path.abspath(local_candidate).lower(),
        }
    if os.path.isdir(local_candidate):
        return pick_next_media(local_candidate, agent_id=aid, mark_posted=mark_posted)

    # Google Drive folder link -> pick first unposted item
    if parse_gdrive_folder_id(src):
        entries = list_gdrive_folder_file_ids(src)
        if not entries:
            return {"ok": False, "error": "Google Drive folder empty or private ('Anyone with the link' needed)."}
        chosen = next((e for e in entries if not is_posted(aid, f"gdrive:{e['id']}")), entries[0])
        res = _download_gdrive_file(chosen["id"], out_dir, name_hint=chosen.get("name", ""))
        if res.get("ok") and mark_posted:
            mark_media_posted(aid, res["source_key"])
        return res

    # Google Drive single file link
    fid = parse_gdrive_file_id(src)
    if fid:
        res = _download_gdrive_file(fid, out_dir)
        if res.get("ok") and mark_posted:
            mark_media_posted(aid, res["source_key"])
        return res

    # Direct HTTP(S) URL
    if not re.match(r"^https?://", src, re.I):
        return {"ok": False, "error": f"Unsupported media source (not file, folder, GDrive, or HTTP URL): {src}"}
    try:
        r = requests.get(src, headers={"User-Agent": "Mozilla/5.0"}, stream=True, timeout=45.0)
        if r.status_code >= 400:
            return {"ok": False, "error": f"Download HTTP {r.status_code} for {src}"}
        url_base = os.path.basename(urllib.parse.urlparse(src).path) or f"media_{int(time.time())}.mp4"
        fname = _extract_filename_from_headers(r.headers, url_base)
        out_dir.mkdir(parents=True, exist_ok=True)
        target = out_dir / fname
        total = 0
        too_large = False
        with open(target, "wb") as f:
            for chunk in r.iter_content(chunk_size=1024 * 256):
                if not chunk:
                    continue
                total += len(chunk)
                if total > MAX_DOWNLOAD_BYTES:
                    r.close()
                    too_large = True
                    break
                f.write(chunk)
        if too_large:
            target.unlink(missing_ok=True)
            return {"ok": False, "error": "Download exceeds 600MB safety cap."}
        key = src
        if mark_posted:
            mark_media_posted(aid, key)
        return {"ok": True, "path": str(target), "filename": fname, "size_mb": round(total / (1024 * 1024), 2), "source_key": key}
    except Exception as exc:
        return {"ok": False, "error": f"Media download failed: {exc}"}


def pick_next_media(folder_path: str, *, agent_id: str = "", mark_posted: bool = False) -> dict[str, Any]:
    """Pick the next unposted media file (video or image) from an allowed local folder."""
    raw = (folder_path or "").strip().strip('"')
    p = Path(os.path.expanduser(raw))
    if not p.is_dir():
        return {"ok": False, "error": f"Folder not found: {raw}"}
    files = sorted(
        (f for f in p.iterdir() if f.is_file() and f.suffix.lower() in MEDIA_EXTS),
        key=lambda f: f.stat().st_mtime,
    )
    if not files:
        return {"ok": False, "error": f"No media files ({', '.join(sorted(MEDIA_EXTS))}) found in {p}"}
    chosen = next((f for f in files if not is_posted(agent_id, str(f.resolve()).lower())), files[0])
    key = str(chosen.resolve()).lower()
    if mark_posted:
        mark_media_posted(agent_id, key)
    return {
        "ok": True,
        "path": str(chosen.resolve()),
        "filename": chosen.name,
        "size_mb": round(chosen.stat().st_size / (1024 * 1024), 2),
        "total_in_folder": len(files),
        "source_key": key,
    }
