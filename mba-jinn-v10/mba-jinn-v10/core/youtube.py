# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source.
"""YouTube autopilot — channel ka SEO khud sambhalo.

MBA JINN v6 (Marketing Autopilot): "meri last video ka SEO karo" →
latest video uthao, LLM se SEO title/description/tags banao, before/after
diff dikhao, "haan update karo" par ``videos.update`` karo.

YouTube Data API v3 use hoti hai (``google-api-python-client`` +
``google-auth-oauthlib`` — requirements me optional, lazy import).
Setup user ko EK dafa karna parega: Google Cloud project → YouTube Data API
enable → OAuth consent → client_secrets.json download. Steps README me.

HONEST LIMITS:
  * API quota rozana limited hai (videos.update ~50 units; default quota
    10,000/day — aam use ke liye kaafi).
  * Pehli dafa OAuth browser me sign-in mangta hai (token phir
    ``youtube.token_file`` me save rehta hai).
  * Upload ke liye file local honi chahiye; "post karo" ka matlab metadata
    update ya nayi upload — dono yahan hain.

google libs na hon to har function seedha guide wala error deta hai —
import error se crash nahi hota.
"""

from __future__ import annotations

import os

from .config import get


def _need_libs():
    try:
        from googleapiclient.discovery import build  # noqa: F401
        from google_auth_oauthlib.flow import InstalledAppFlow  # noqa: F401
        from google.auth.transport.requests import Request  # noqa: F401
        from google.oauth2.credentials import Credentials  # noqa: F401
        return None
    except ImportError:
        return (
            "YouTube libs installed nahi hain. Chalayein:\n"
            "  pip install google-api-python-client google-auth-oauthlib\n"
            "Phir README ka 'YouTube setup' section follow karein."
        )


SCOPES = ["https://www.googleapis.com/auth/youtube.force-ssl"]


def _paths(config: dict) -> tuple[str, str]:
    secrets = os.path.expanduser(str(get(config, "youtube.client_secrets_file",
                                          "~/.mba-jinn/youtube/client_secrets.json")))
    token = os.path.expanduser(str(get(config, "youtube.token_file",
                                       "~/.mba-jinn/youtube/token.json")))
    return secrets, token


def get_service(config: dict | None = None, _fake=None):
    """Authenticated YouTube service. Test me _fake service de sakte hain."""
    if _fake is not None:
        return _fake
    missing = _need_libs()
    if missing:
        raise RuntimeError(missing)
    from googleapiclient.discovery import build
    from google_auth_oauthlib.flow import InstalledAppFlow
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    cfg = config or {}
    secrets, token_path = _paths(cfg)
    creds = None
    if os.path.exists(token_path):
        creds = Credentials.from_authorized_user_file(token_path, SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not os.path.exists(secrets):
                raise RuntimeError(
                    "client_secrets.json nahi mili: " + secrets +
                    "\nREADME ka 'YouTube setup' section follow karein "
                    "(Google Cloud → YouTube Data API → OAuth client download)."
                )
            flow = InstalledAppFlow.from_client_secrets_file(secrets, SCOPES)
            creds = flow.run_local_server(port=0)
        os.makedirs(os.path.dirname(token_path), exist_ok=True)
        with open(token_path, "w", encoding="utf-8") as fh:
            fh.write(creds.to_json())
    return build("youtube", "v3", credentials=creds)


# ---------------------------------------------------------------------------
# Read ops
# ---------------------------------------------------------------------------

def latest_video(config: dict | None = None, service=None) -> dict:
    """Channel ki sab se nayi video: id/title/description/publishedAt."""
    svc = get_service(config, _fake=service)
    resp = svc.search().list(
        part="id,snippet", forMine=True, type="video",
        order="date", maxResults=1).execute()
    items = resp.get("items", [])
    if not items:
        return {"ok": False, "error": "Channel par koi video nahi mili."}
    sn = items[0]["snippet"]
    vid = items[0]["id"]["videoId"]
    # poori description ke liye videos.list
    det = svc.videos().list(part="snippet", id=vid).execute()
    full_sn = det["items"][0]["snippet"] if det.get("items") else sn
    return {
        "ok": True,
        "video_id": vid,
        "title": full_sn.get("title", ""),
        "description": full_sn.get("description", ""),
        "tags": full_sn.get("tags", []),
        "published_at": full_sn.get("publishedAt", ""),
        "url": f"https://www.youtube.com/watch?v={vid}",
    }


def channel_stats(config: dict | None = None, service=None) -> str:
    """Channel ka khulasa: subs, views, videos — Roman Urdu."""
    svc = get_service(config, _fake=service)
    resp = svc.channels().list(part="snippet,statistics", mine=True).execute()
    items = resp.get("items", [])
    if not items:
        return "Channel info nahi mili."
    sn, st = items[0]["snippet"], items[0]["statistics"]
    return (
        f"📺 {sn.get('title', '')}\n"
        f"Subscribers: {st.get('subscriberCount', '?')} | "
        f"Total views: {st.get('viewCount', '?')} | "
        f"Videos: {st.get('videoCount', '?')}"
    )


def _get_transcript(video_id: str) -> str:
    """v4 research ka youtube_transcript — defensive import, fail-soft."""
    try:
        from . import research
        fn = getattr(research, "youtube_transcript", None)
        if fn is None:
            return ""
        url = video_id if "://" in str(video_id) else f"https://www.youtube.com/watch?v={video_id}"
        out = fn(url)
        if isinstance(out, dict):
            return str(out.get("result") or "") if out.get("ok") else ""
        return out if isinstance(out, str) else str(out)
    except Exception:
        return ""


# ---------------------------------------------------------------------------
# SEO
# ---------------------------------------------------------------------------

_SEO_PROMPT = (
    "Tum YouTube SEO expert ho. Neeche ek video ka maujooda title, description "
    "aur transcript hai. Behtar SEO metadata banao aur EXACT is format me jawab do:\n"
    "TITLE: <60-100 characters, searchable keywords, no clickbait jhoot>\n"
    "DESCRIPTION:\n<2-3 lines hook + video summary + chapters (agar transcript me waqt ka andaza ho) + 3-5 hashtags>\n"
    "TAGS: <comma-separated, 8-12 tags>\n"
    "Zubaan: {lang_hint}. Roman Urdu audience ke liye likho jahan munasib ho.\n\n"
    "Maujooda title: {title}\nMaujooda description: {description}\n"
    "Transcript (khulasa): {transcript}\n"
)


def _parse_seo(reply: str) -> dict:
    title, desc, tags = "", "", []
    mode = None
    buf = []
    for line in (reply or "").splitlines():
        s = line.strip()
        up = s.upper()
        if up.startswith("TITLE:"):
            if mode == "DESCRIPTION":
                desc = "\n".join(buf).strip()
            title = s[len("TITLE:"):].strip()
            mode, buf = "TITLE", []
        elif up.startswith("DESCRIPTION:"):
            mode, buf = "DESCRIPTION", []
        elif up.startswith("TAGS:"):
            if mode == "DESCRIPTION":
                desc = "\n".join(buf).strip()
            tags = [t.strip().strip("#") for t in s[len("TAGS:"):].split(",") if t.strip()]
            mode, buf = "TAGS", []
        elif mode == "DESCRIPTION":
            buf.append(line)
    if mode == "DESCRIPTION" and not desc:
        desc = "\n".join(buf).strip()
    return {"title": title[:100], "description": desc[:5000], "tags": tags[:15]}


def generate_seo(video: dict, llm=None, lang_hint: str = "Roman Urdu") -> dict:
    """LLM se SEO metadata banao. LLM na ho to keyword-based fallback."""
    transcript = _get_transcript(video.get("video_id", ""))[:4000]
    if llm is not None:
        try:
            if llm.is_available():
                prompt = _SEO_PROMPT.format(
                    lang_hint=lang_hint, title=video.get("title", ""),
                    description=(video.get("description", "") or "")[:1000],
                    transcript=transcript or "(transcript nahi mila)")
                reply = llm.chat([{"role": "user", "content": prompt}])
                seo = _parse_seo(reply)
                if seo["title"]:
                    return seo
        except Exception:
            pass
    # fallback: maujooda ko saaf-suthra karo
    title = (video.get("title", "") or "Untitled video")[:100]
    return {
        "title": title,
        "description": (video.get("description", "") or "")[:5000],
        "tags": (video.get("tags", []) or [])[:15],
    }


def _diff(old: dict, new: dict) -> str:
    lines = ["📊 BEFORE → AFTER diff:\n"]
    lines.append(f"TITLE:\n  - {old.get('title', '')}\n  + {new.get('title', '')}")
    old_d = (old.get("description", "") or "")[:200]
    new_d = (new.get("description", "") or "")[:200]
    lines.append(f"DESCRIPTION (pehle 200 chars):\n  - {old_d}\n  + {new_d}")
    lines.append(f"TAGS:\n  - {', '.join(old.get('tags', []) or [])}\n"
                 f"  + {', '.join(new.get('tags', []) or [])}")
    return "\n".join(lines)


def seo_optimize(video_id: str = "", config: dict | None = None, *,
                 llm=None, confirmed: bool = False, service=None) -> str:
    """Video ka SEO: diff dikhao, 'haan update karo' par videos.update.

    video_id khaali ho to latest video uthai jati hai. FAIL-CLOSED:
    confirmed=True ke baghair update nahi hota.
    """
    cfg = config or {}
    lang = str(get(cfg, "language.reply", "roman_urdu"))
    if video_id:
        svc = get_service(cfg, _fake=service)
        det = svc.videos().list(part="snippet", id=video_id).execute()
        items = det.get("items", [])
        if not items:
            return f"Video nahi mili: {video_id}"
        sn = items[0]["snippet"]
        video = {"video_id": video_id, "title": sn.get("title", ""),
                 "description": sn.get("description", ""),
                 "tags": sn.get("tags", [])}
    else:
        video = latest_video(cfg, service=service)
        if not video.get("ok"):
            return f"Video nahi mili: {video.get('error')}"
        video_id = video["video_id"]

    seo = generate_seo(video, llm=llm, lang_hint=lang)
    diff = _diff(video, seo)

    if not confirmed:
        return (
            f"{diff}\n\n"
            f"⚠️ CONFIRMATION chahiye: ye SEO YouTube par live update hoga.\n"
            f"User se 'haan update karo' sun kar dobara call karo confirmed=true ke saath."
        )

    svc = get_service(cfg, _fake=service)
    body = {"id": video_id,
            "snippet": {"title": seo["title"], "description": seo["description"],
                        "tags": seo["tags"], "categoryId": "22"}}
    svc.videos().update(part="snippet", body=body).execute()
    return (f"✅ SEO update live ho gaya!\n"
            f"https://www.youtube.com/watch?v={video_id}\n"
            f"Naya title: {seo['title']}")


def upload_video(file_path: str, config: dict | None = None, *,
                 llm=None, title: str = "", description: str = "",
                 tags: str = "", privacy: str = "unlisted",
                 service=None) -> str:
    """Video upload karo (SEO auto-generate agar title na diya ho)."""
    if not os.path.isfile(file_path):
        return f"File nahi mili: {file_path}"
    missing = _need_libs()
    if missing and service is None:
        return missing
    if not title:
        seo = generate_seo({"video_id": "", "title": os.path.basename(file_path),
                            "description": "", "tags": []}, llm=llm)
        title, description, tags = seo["title"], seo["description"], ",".join(seo["tags"])
    tag_list = [t.strip() for t in (tags or "").split(",") if t.strip()]

    svc = get_service(config, _fake=service)
    body = {"snippet": {"title": title[:100], "description": description[:5000],
                        "tags": tag_list[:15], "categoryId": "22"},
            "status": {"privacyStatus": privacy,
                       "selfDeclaredMadeForKids": False}}
    if service is not None:
        # test fake — MediaFileUpload nahi chahiye
        resp = svc.videos().insert(part="snippet,status", body=body).execute()
    else:
        from googleapiclient.http import MediaFileUpload
        media = MediaFileUpload(file_path, resumable=True)
        resp = svc.videos().insert(part="snippet,status", body=body,
                                   media_body=media).execute()
    vid = resp.get("id", "?")
    return (f"✅ Upload complete!\nhttps://www.youtube.com/watch?v={vid}\n"
            f"Title: {title[:100]} (privacy: {privacy})")
