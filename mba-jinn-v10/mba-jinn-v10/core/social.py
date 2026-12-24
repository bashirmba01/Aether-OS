# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source.
"""Facebook — page/feed parho, post karo.

MBA JINN v6 (Marketing Autopilot): "Facebook par kya naya hai" → page ki
recent posts ka Roman Urdu digest; "Facebook par ye post karo" → post.

Backend: Facebook Graph API via ``requests`` (``graph.facebook.com``).
User ko EK dafa Meta app banana paregi aur access token lena parega —
steps README me.

HONEST LIMITS:
  * User access token ~60 din me expire hota hai (long-lived token guide
    README me); Page token page ke liye behtar rehta hai.
  * Post karna sirf un pages/profiles par jinki permission token me ho.
  * Facebook automation policy: spam posting se account flag ho sakta hai —
    sirf apna page, munasib frequency.
"""

from __future__ import annotations

import datetime as _dt

from .config import get

GRAPH = "https://graph.facebook.com/v21.0"


def _token(config: dict | None) -> str:
    t = str(get(config or {}, "facebook.access_token", "") or "").strip()
    if not t or t.startswith("REPLACE"):
        raise RuntimeError(
            "Facebook access token config me nahi hai "
            "(facebook.access_token). README ka 'Facebook setup' follow karein."
        )
    return t


def _get(path: str, token: str, params: dict | None = None) -> dict:
    import requests  # lazy
    params = dict(params or {})
    params["access_token"] = token
    resp = requests.get(f"{GRAPH}/{path}", params=params, timeout=30)
    data = resp.json() if resp.headers.get("Content-Type", "").startswith("application/json") else {}
    if resp.status_code != 200 or "error" in data:
        err = (data.get("error") or {}).get("message", f"HTTP {resp.status_code}")
        raise RuntimeError(f"Facebook API error: {err}")
    return data


def _post(path: str, token: str, payload: dict) -> dict:
    import requests  # lazy
    params = {"access_token": token}
    resp = requests.post(f"{GRAPH}/{path}", params=params, data=payload, timeout=30)
    data = resp.json() if resp.headers.get("Content-Type", "").startswith("application/json") else {}
    if resp.status_code != 200 or "error" in data:
        err = (data.get("error") or {}).get("message", f"HTTP {resp.status_code}")
        raise RuntimeError(f"Facebook API error: {err}")
    return data


def fb_recent(page_id: str = "me", n: int = 5, config: dict | None = None,
              _http_get=None) -> str:
    """Page/feed ki recent posts — Roman Urdu digest."""
    token = _token(config)
    http = _http_get or _get
    try:
        data = http(f"{page_id}/posts",
                    token, {"fields": "message,created_time,likes.summary(true)",
                            "limit": max(1, min(n, 20))})
    except RuntimeError as exc:
        return str(exc)
    items = data.get("data", [])
    if not items:
        return "Koi recent post nahi mili."
    lines = []
    for p in items:
        msg = (p.get("message") or "")[:200].replace("\n", " ")
        likes = ((p.get("likes") or {}).get("summary") or {}).get("total_count", "?")
        ts = p.get("created_time", "")[:10]
        lines.append(f"• [{ts}] 👍{likes} — {msg or '(tasveer/video post)'}")
    return f"Facebook — {len(lines)} recent posts:\n" + "\n".join(lines)


def fb_post(message: str, page_id: str = "me", config: dict | None = None,
            _http_post=None) -> str:
    """Facebook par post karo (page/profile jiska token ho)."""
    message = (message or "").strip()
    if not message:
        return "Post khaali hai — kuch likho to post karun."
    if len(message) > 5000:
        return "Post bohat lambi hai (5000 chars max)."
    token = _token(config)
    http = _http_post or _post
    try:
        data = http(f"{page_id}/feed", token, {"message": message})
    except RuntimeError as exc:
        return str(exc)
    pid = data.get("id", "?")
    return f"✅ Facebook par post ho gaya! (post id: {pid})"


def fb_page_info(page_id: str = "me", config: dict | None = None,
                 _http_get=None) -> str:
    """Page ka basic info: naam, followers."""
    token = _token(config)
    http = _http_get or _get
    try:
        data = http(page_id, token, {"fields": "name,followers_count,fan_count"})
    except RuntimeError as exc:
        return str(exc)
    return (f"📘 {data.get('name', '?')}\n"
            f"Followers: {data.get('followers_count', data.get('fan_count', '?'))}")
