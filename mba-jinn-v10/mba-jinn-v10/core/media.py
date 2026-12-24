# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Licensed free stock media collection (MBA JINN v4).

Downloads stock videos and images from FREE sources only (Pexels, Pixabay).
Pexels is tried first, Pixabay is the fallback. Every download is recorded
in ``run_dir/media/credits.json`` with source, author and license so the
attribution is never lost.

Exposed as an LLM tool in the same registry style as ``core.actions``::

    TOOL_NAMES = {"collect_media"}
    list_tools() -> [{"name","description","args"}]
    dispatch(name, args=None, config=None) -> {"ok","result","files"}

dispatch() never raises: every failure is returned as
{"ok": False, "result": "<bilingual message>", "files": []}.

Config (all optional; free API keys from the URLs below):

    media:
      pexels_key: ""    # or env PEXELS_API_KEY - https://www.pexels.com/api/
      pixabay_key: ""   # or env PIXABAY_API_KEY - https://pixabay.com/api/docs/
      max_files: 15     # max media files kept under run_dir/media
      max_mb: 500       # max total size (MB) of run_dir/media
"""

from __future__ import annotations

import json
import os
import time
from urllib.parse import urlsplit

import requests

# ---------------------------------------------------------------------------
# key resolution
# ---------------------------------------------------------------------------

_PEXELS_KEY_URL = "https://www.pexels.com/api/"
_PIXABAY_KEY_URL = "https://pixabay.com/api/docs/"


def _api_key(config: dict | None, name: str, env_var: str, key_url: str) -> str:
    """Resolve an API key: config ``media.<name>`` first, then env var.

    Raises RuntimeError with the free-key URL when no key is found.
    """
    media_cfg = (config or {}).get("media") or {}
    key = (media_cfg.get(name) or "").strip()
    if not key:
        key = (os.environ.get(env_var) or "").strip()
    if not key:
        raise RuntimeError(
            f"{name} API key nahi mili. Free key yahan se lo: {key_url} "
            f"(config me `media.{name}` likho ya environment variable "
            f"`{env_var}` set karo)."
        )
    return key


def pexels_key(config: dict | None) -> str:
    """Return the Pexels API key (config first, then env)."""
    return _api_key(config, "pexels_key", "PEXELS_API_KEY", _PEXELS_KEY_URL)


def pixabay_key(config: dict | None) -> str:
    """Return the Pixabay API key (config first, then env)."""
    return _api_key(config, "pixabay_key", "PIXABAY_API_KEY", _PIXABAY_KEY_URL)


# ---------------------------------------------------------------------------
# HTTP helpers
# ---------------------------------------------------------------------------

_API_TIMEOUT = 30
_DL_TIMEOUT = 60


def _raise_for_status(resp: "requests.Response", what: str) -> None:
    """Raise a readable error on any non-200 HTTP response."""
    if resp.status_code != 200:
        hint = "API key check karo (free key galat/expired ho sakti hai)" \
            if resp.status_code in (401, 403) else "network ya service check karo"
        raise requests.HTTPError(
            f"{what} failed: HTTP {resp.status_code} ({hint})."
        )


# ---------------------------------------------------------------------------
# Pexels search
# ---------------------------------------------------------------------------

def _pexels_best_file(video_files: list[dict]) -> dict | None:
    """Pick the largest-width mp4 entry from Pexels ``video_files``."""
    best = None
    for f in video_files or []:
        link = (f.get("link") or "")
        is_mp4 = "mp4" in link.lower() or (f.get("file_type") or "") == "video/mp4"
        if not is_mp4 or not link:
            continue
        if best is None or (f.get("width") or 0) > (best.get("width") or 0):
            best = f
    return best


def pexels_search(query: str, kind: str, per_page: int, api_key: str) -> list[dict]:
    """Search Pexels for free videos or images.

    kind "video" -> api.pexels.com/videos/search, kind "image" -> /v1/search.
    Returns items: {"page_url","file_url","author","license","source"}.
    """
    kind = (kind or "video").lower()
    headers = {"Authorization": api_key}
    items: list[dict] = []
    if kind == "video":
        resp = requests.get(
            "https://api.pexels.com/videos/search",
            params={"query": query, "per_page": per_page},
            headers=headers, timeout=_API_TIMEOUT,
        )
        _raise_for_status(resp, "Pexels video search")
        for v in resp.json().get("videos", []):
            best = _pexels_best_file(v.get("video_files"))
            if not best:
                continue
            items.append({
                "page_url": v.get("url", ""),
                "file_url": best["link"],
                "author": (v.get("user") or {}).get("name", "Unknown"),
                "license": "Pexels License",
                "source": "pexels",
            })
    elif kind == "image":
        resp = requests.get(
            "https://api.pexels.com/v1/search",
            params={"query": query, "per_page": per_page},
            headers=headers, timeout=_API_TIMEOUT,
        )
        _raise_for_status(resp, "Pexels image search")
        for p in resp.json().get("photos", []):
            src = p.get("src") or {}
            items.append({
                "page_url": p.get("url", ""),
                "file_url": src.get("large", ""),
                "author": p.get("photographer", "Unknown"),
                "license": "Pexels License",
                "source": "pexels",
            })
    else:
        raise ValueError(f"kind 'video' ya 'image' hona chahiye (mila: {kind}).")
    return items


# ---------------------------------------------------------------------------
# Pixabay search
# ---------------------------------------------------------------------------

def pixabay_search(query: str, kind: str, per_page: int, api_key: str) -> list[dict]:
    """Search Pixabay for free videos or images (fallback after Pexels).

    Returns items: {"page_url","file_url","author","license","source"}.
    """
    kind = (kind or "video").lower()
    items: list[dict] = []
    if kind == "video":
        resp = requests.get(
            "https://pixabay.com/api/videos/",
            params={"key": api_key, "q": query, "per_page": per_page},
            timeout=_API_TIMEOUT,
        )
        _raise_for_status(resp, "Pixabay video search")
        for hit in resp.json().get("hits", []):
            videos = hit.get("videos") or {}
            file_url = ""
            for size in ("medium", "large", "tiny"):
                url = (videos.get(size) or {}).get("url") or ""
                if url:
                    file_url = url
                    break
            if not file_url:
                continue
            items.append({
                "page_url": hit.get("pageURL", ""),
                "file_url": file_url,
                "author": hit.get("user", "Unknown"),
                "license": "Pixabay Content License",
                "source": "pixabay",
            })
    elif kind == "image":
        resp = requests.get(
            "https://pixabay.com/api/",
            params={"key": api_key, "q": query, "per_page": per_page,
                    "image_type": "photo"},
            timeout=_API_TIMEOUT,
        )
        _raise_for_status(resp, "Pixabay image search")
        for hit in resp.json().get("hits", []):
            items.append({
                "page_url": hit.get("pageURL", ""),
                "file_url": hit.get("largeImageURL", ""),
                "author": hit.get("user", "Unknown"),
                "license": "Pixabay Content License",
                "source": "pixabay",
            })
    else:
        raise ValueError(f"kind 'video' ya 'image' hona chahiye (mila: {kind}).")
    return items


# ---------------------------------------------------------------------------
# caps / manifest
# ---------------------------------------------------------------------------

_META_NAMES = ("credits.json", "_manifest.json")


def _cfg_int(cfg: dict, key: str, default: int) -> int:
    """Read an int from config, keeping an explicit 0 as 0 (not default)."""
    v = cfg.get(key)
    if v is None:
        return default
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _media_usage(media_dir: str) -> tuple[int, int]:
    """Return (file_count, total_bytes) of real media files in media_dir.

    credits.json / _manifest.json are bookkeeping, not media.
    """
    count, total = 0, 0
    if not os.path.isdir(media_dir):
        return count, total
    for name in os.listdir(media_dir):
        if name in _META_NAMES:
            continue
        path = os.path.join(media_dir, name)
        if os.path.isfile(path) and not os.path.islink(path):
            count += 1
            try:
                total += os.path.getsize(path)
            except OSError:
                pass
    return count, total


def _file_ext(file_url: str, kind: str) -> str:
    """Extension from the URL, else a sane default per kind."""
    ext = os.path.splitext(urlsplit(file_url).path)[1].lower()
    if kind == "video" and ext in (".mp4", ".mov", ".mkv", ".webm", ".m4v"):
        return ext
    if kind == "image" and ext in (".jpg", ".jpeg", ".png", ".webp", ".gif"):
        return ext
    return ".mp4" if kind == "video" else ".jpg"


def _read_credits(media_dir: str) -> list[dict]:
    path = os.path.join(media_dir, "credits.json")
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def _append_credit(media_dir: str, entry: dict) -> None:
    credits = _read_credits(media_dir)
    credits.append(entry)
    path = os.path.join(media_dir, "credits.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(credits, fh, indent=2, ensure_ascii=False)


def _download_file(file_url: str, dest_path: str) -> int:
    """Stream-download *file_url* to *dest_path*. Returns bytes written."""
    resp = requests.get(file_url, stream=True, timeout=_DL_TIMEOUT)
    if resp.status_code != 200:
        raise requests.HTTPError(f"Download failed: HTTP {resp.status_code}.")
    written = 0
    with open(dest_path, "wb") as fh:
        for chunk in resp.iter_content(chunk_size=1024 * 64):
            if not chunk:
                continue
            fh.write(chunk)
            written += len(chunk)
    return written


# ---------------------------------------------------------------------------
# main tool
# ---------------------------------------------------------------------------

def collect_media(query: str, kind: str = "video", count: int = 3, *,
                  config: dict | None, run_dir: str) -> dict:
    """Download up to *count* free stock files for *query* into run_dir/media.

    Tries Pexels first, then Pixabay. Returns {"ok","result","files"}.
    Never raises on tool-level failures; programming errors (bad kind)
    raise ValueError.
    """
    config = config or {}
    query = (query or "").strip()
    kind = (kind or "video").lower()
    if kind not in ("video", "image"):
        return {"ok": False,
                "result": f"kind 'video' ya 'image' hona chahiye (mila: {kind}).",
                "files": []}
    try:
        count = max(1, int(count or 3))
    except (TypeError, ValueError):
        count = 3
    if not query:
        return {"ok": False,
                "result": "Query khali hai — batao kis cheez ke clips/tasweerain chahiye (e.g. query='cats').",
                "files": []}

    media_dir = os.path.join(run_dir, "media")
    os.makedirs(media_dir, exist_ok=True)

    media_cfg = config.get("media") or {}
    max_files = _cfg_int(media_cfg, "max_files", 15)
    max_mb = _cfg_int(media_cfg, "max_mb", 500)
    max_bytes = max(0, max_mb) * 1024 * 1024

    have_files, have_bytes = _media_usage(media_dir)
    if have_files >= max_files:
        return {"ok": False,
                "result": (f"Media limit poori ho gayi: {have_files} files "
                           f"(max_files={max_files}). Purani files delete karo "
                           f"ya config me `media.max_files` barhao."),
                "files": []}
    if have_bytes >= max_bytes:
        return {"ok": False,
                "result": (f"Size limit poori ho gayi: {have_bytes // (1024*1024)}MB "
                           f"(max_mb={max_mb}). Purani files delete karo ya "
                           f"config me `media.max_mb` barhao."),
                "files": []}

    # --- gather candidates: Pexels first, then Pixabay -------------------
    candidates: list[dict] = []
    errors: list[str] = []
    try:
        candidates.extend(pexels_search(query, kind, count, pexels_key(config)))
    except RuntimeError as exc:   # no Pexels key -> try Pixabay anyway
        errors.append(str(exc))
    except Exception as exc:      # Pexels failed -> fall back to Pixabay
        errors.append(f"Pexels: {exc}")
    if not candidates:
        try:
            candidates.extend(
                pixabay_search(query, kind, count, pixabay_key(config)))
        except Exception as exc:
            errors.append(f"Pixabay: {exc}")

    if not candidates:
        detail = " ".join(errors) if errors else "koi result nahi mila"
        return {"ok": False,
                "result": f"Koi media nahi mil saka ('{query}'). {detail}",
                "files": []}

    # --- download, skipping failures, respecting caps ---------------------
    files: list[str] = []
    for idx, item in enumerate(candidates):
        if len(files) >= count:
            break
        if have_files + len(files) >= max_files:
            errors.append(f"max_files={max_files} reached, baqi skip.")
            break
        file_url = item.get("file_url") or ""
        if not file_url:
            continue
        # size pre-check when the server tells us the size upfront
        try:
            fname = f"{item['source']}_{have_files + len(files) + 1}{_file_ext(file_url, kind)}"
            dest = os.path.join(media_dir, fname)
            _download_file(file_url, dest)
            new_size = os.path.getsize(dest)
            have_bytes += new_size
            if have_bytes > max_bytes:
                # keep what we downloaded, but stop before crossing the cap
                errors.append(f"max_mb={max_mb} reached, baqi skip.")
                files.append(os.path.abspath(dest))
                _append_credit(media_dir, {
                    "file": fname, "source": item["source"],
                    "page_url": item.get("page_url", ""),
                    "author": item.get("author", "Unknown"),
                    "license": item.get("license", ""),
                })
                break
            files.append(os.path.abspath(dest))
            _append_credit(media_dir, {
                "file": fname, "source": item["source"],
                "page_url": item.get("page_url", ""),
                "author": item.get("author", "Unknown"),
                "license": item.get("license", ""),
            })
        except Exception as exc:
            errors.append(f"Download skip ({item.get('source')}): {exc}")
            try:
                if os.path.exists(dest):
                    os.remove(dest)
            except OSError:
                pass

    if not files:
        detail = " ".join(errors) if errors else "downloads fail ho gaye"
        return {"ok": False,
                "result": f"Koi file download nahi ho saki ('{query}'). {detail}",
                "files": []}

    word = "clips" if kind == "video" else "tasweerain"
    note = f" ({' '.join(errors)})" if errors and len(files) < count else ""
    return {"ok": True,
            "result": (f"{len(files)} {word} download ho gaye → {media_dir} "
                       f"(sources credits.json me: free license, author credited).{note}"),
            "files": files}


# ---------------------------------------------------------------------------
# tool registry
# ---------------------------------------------------------------------------

TOOL_NAMES = {"collect_media"}

_TOOLS = {
    "collect_media": {
        "description": (
            "Free stock video/image dhoondo aur download karo — "
            "'clips dhoondo', 'stock video lao', 'tasweer dhoondo' "
            "(Pexels pehle, phir Pixabay; sirf free licensed media)."
        ),
        "args": {
            "query": {"type": "string", "required": True,
                      "help": "Kya dhoondna hai (e.g. 'cats', 'office team')."},
            "kind": {"type": "string", "default": "video",
                     "help": "'video' ya 'image'."},
            "count": {"type": "integer", "default": 3,
                      "help": "Kitni files download karni hain."},
            "run_dir": {"type": "string", "required": False,
                        "help": "Optional run folder; default <data_dir>/runs/<timestamp>/."},
        },
    },
}


def list_tools() -> list[dict]:
    """Return [{"name","description","args"}] for the media tools."""
    return [{"name": name,
             "description": spec["description"],
             "args": spec["args"]}
            for name, spec in _TOOLS.items()]


def _default_run_dir(config: dict | None) -> str:
    paths = (config or {}).get("paths") or {}
    data_dir = os.path.expanduser(paths.get("data_dir") or "~/.stonic")
    stamp = time.strftime("%Y%m%d-%H%M%S")
    return os.path.join(data_dir, "runs", stamp)


def dispatch(name: str, args: dict | None = None,
             config: dict | None = None) -> dict:
    """Dispatch a media tool. Never raises; always returns a result dict."""
    args = dict(args or {})
    if name not in TOOL_NAMES:
        return {"ok": False,
                "result": f"Unknown media tool '{name}'.",
                "files": []}
    query = args.get("query") or ""
    kind = args.get("kind") or "video"
    count = args.get("count") or 3
    run_dir = args.get("run_dir") or _default_run_dir(config)
    try:
        return collect_media(query, kind=kind, count=count,
                             config=config, run_dir=run_dir)
    except Exception as exc:
        return {"ok": False,
                "result": f"collect_media failed: {exc}",
                "files": []}
