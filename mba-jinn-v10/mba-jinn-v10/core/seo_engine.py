"""SEO Keyword Research, Spintax Variation & Platform Metadata Generator (YouTube, TikTok, Facebook, Blog)."""
from __future__ import annotations

import hashlib
import json
import os
import random
import re
from typing import Any

import requests

_STOP_WORDS = frozenset({
    "the", "and", "for", "with", "that", "this", "from", "into", "your", "have",
    "are", "was", "were", "how", "what", "when", "why", "mp4", "mov", "mkv", "avi",
    "webm", "video", "clip", "final", "export", "output", "copy", "new", "edit",
})


def render_spintax(template: str, *, seed: str | int | None = None) -> str:
    """Resolve nested `{opt1|opt2}` spintax variations deterministically when seed is given."""
    text = str(template or "")
    if "{" not in text:
        return text

    rng = random.Random(str(seed)) if seed is not None else random.Random()
    # Temporarily mask escaped braces/pipes
    text = text.replace(r"\{", "\x00LB\x00").replace(r"\}", "\x00RB\x00").replace(r"\|", "\x00PP\x00")
    pattern = re.compile(r"\{([^{}]+)\}")
    for _ in range(25):
        match = pattern.search(text)
        if not match:
            break
        choices = [c.strip() for c in match.group(1).split("|")]
        pick = rng.choice(choices) if choices else ""
        text = text[: match.start()] + pick + text[match.end() :]
    return text.replace("\x00LB\x00", "{").replace("\x00RB\x00", "}").replace("\x00PP\x00", "|")


def fetch_suggest_keywords(topic: str, platform: str = "youtube", *, limit: int = 12) -> list[str]:
    """Fetch real autocomplete search suggestions (YouTube or Google Search) without any API key."""
    query = re.sub(r"[^a-zA-Z0-9\s\-_]+", " ", str(topic or "")).strip()[:80]
    if not query:
        return []
    ds = "yt" if str(platform).lower() in ("youtube", "yt", "shorts") else ""
    params = {"client": "firefox", "q": query}
    if ds:
        params["ds"] = ds
    try:
        resp = requests.get(
            "https://suggestqueries.google.com/complete/search",
            params=params,
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=5,
        )
        if resp.status_code == 200:
            data = resp.json()
            if isinstance(data, list) and len(data) > 1 and isinstance(data[1], list):
                cleaned = [str(s).strip() for s in data[1] if isinstance(s, str) and s.strip()]
                return cleaned[: max(1, min(limit, 20))]
    except Exception:
        pass
    return []


def _topic_from_inputs(topic: str, media_name: str, niche: str) -> str:
    raw = (topic or "").strip()
    if raw:
        return raw
    base = os.path.splitext(os.path.basename(media_name or ""))[0]
    base = re.sub(r"[_\-]+", " ", base).strip()
    return base or (niche or "Trending Highlight Update").strip()


def _fallback_keywords(topic_clean: str, niche: str, extra: list[str]) -> list[str]:
    words = [w.lower() for w in re.findall(r"[a-zA-Z0-9]{3,}", f"{topic_clean} {niche}") if w.lower() not in _STOP_WORDS]
    merged: list[str] = []
    for k in [topic_clean.lower()] + list(extra) + words + [
        f"{topic_clean} tutorial",
        f"{topic_clean} tips",
        f"best {topic_clean}",
        "viral reels",
        "trending 2026",
    ]:
        k_clean = re.sub(r"\s+", " ", str(k or "").strip())
        if k_clean and k_clean.lower() not in {x.lower() for x in merged}:
            merged.append(k_clean)
    return merged[:16]


def _make_hashtags(keywords: list[str], platform: str) -> list[str]:
    cap = 5 if platform in ("tiktok", "youtube") else 8
    tags: list[str] = []
    for kw in keywords:
        slug = re.sub(r"[^a-zA-Z0-9]", "", kw.title())
        if len(slug) >= 3 and f"#{slug}" not in tags:
            tags.append(f"#{slug}")
        if len(tags) >= cap:
            break
    defaults = {
        "youtube": ["#Shorts", "#YouTube", "#Trending"],
        "tiktok": ["#FYP", "#ForYou", "#Viral", "#TikTok"],
        "facebook": ["#Reels", "#FacebookReels", "#ViralVideo"],
        "instagram": ["#Reels", "#Explore", "#InstaDaily"],
        "blog": ["#Guide", "#SEO", "#Insights"],
    }.get(platform, ["#Trending", "#Viral"])
    for d in defaults:
        if d not in tags and len(tags) < cap + 2:
            tags.append(d)
    return tags


def generate_seo_pack(
    topic: str = "",
    *,
    platform: str = "youtube",
    media_name: str = "",
    niche: str = "",
    language: str = "en",
    page_name: str = "",
    seed: str = "",
    llm=None,
    custom_prompt: str = "",
) -> dict[str, Any]:
    """Build complete SEO pack (A/B titles, hook, description, ranked tags, hashtags, thumbnail text)."""
    plat = (platform or "youtube").strip().lower()
    clean_topic = _topic_from_inputs(topic, media_name, niche)
    # Apply spintax if operator passed `{option1|option2}` in topic/custom_prompt
    effective_seed = seed or hashlib.md5(f"{plat}:{page_name}:{media_name}:{clean_topic}".encode("utf-8", "ignore")).hexdigest()[:10]
    clean_topic = render_spintax(clean_topic, seed=effective_seed)
    niche_clean = render_spintax(niche or "", seed=effective_seed)

    live_kw = fetch_suggest_keywords(clean_topic, plat, limit=10)
    keywords = _fallback_keywords(clean_topic, niche_clean, live_kw)
    hashtags = _make_hashtags(keywords, plat)

    hook_spin = render_spintax(
        "{Don't miss this|Watch till the end|Wait for the twist|Quick breakdown}: " + clean_topic,
        seed=effective_seed,
    )
    cta_spin = render_spintax(
        "{Follow for more daily updates!|Save & share this with a friend!|Comment your thoughts below!}",
        seed=effective_seed,
    )
    title_variants = [
        f"{clean_topic[:58]} | Full Guide" if len(clean_topic) < 55 else clean_topic[:68],
        render_spintax("{How to Master|Top Secrets of|Watch This Before Trying} " + clean_topic[:44], seed=effective_seed + "_a"),
        render_spintax("{Must Watch|Game Changer}: " + clean_topic[:50], seed=effective_seed + "_b"),
    ]
    default_pack = {
        "ok": True,
        "platform": plat,
        "topic": clean_topic,
        "title": title_variants[0],
        "title_variants": title_variants,
        "hook": hook_spin[:125],
        "caption": f"{hook_spin}\n\n{cta_spin}\n\n{' '.join(hashtags)}",
        "description": (
            f"{hook_spin}\n\n"
            f"In this {plat} upload{(f' on {page_name}' if page_name else '')}: {clean_topic}.\n"
            + (f"Niche focus: {niche_clean}\n" if niche_clean else "")
            + f"\n{cta_spin}\n\n"
            + f"Keywords: {', '.join(keywords[:10])}\n"
            + " ".join(hashtags)
        ),
        "tags": keywords[:15],
        "tags_csv": ", ".join(keywords)[:475],
        "hashtags": hashtags,
        "thumbnail_text": " ".join(clean_topic.split()[:4]).upper() or "MUST WATCH",
        "keywords": keywords,
        "live_suggest_count": len(live_kw),
        "language": language,
    }

    if llm is not None and getattr(llm, "is_available", lambda: False)():
        import concurrent.futures

        prompt = (
            f"Generate a unique high-CTR {plat.upper()} SEO package.\n"
            f"Topic: {clean_topic}\n"
            + (f"Niche: {niche_clean}\n" if niche_clean else "")
            + (f"Page/Channel: {page_name}\n" if page_name else "")
            + (f"Language style: {language}\n" if language else "")
            + (f"Real search keywords: {', '.join(keywords[:8])}\n" if keywords else "")
            + (f"Extra operator note: {custom_prompt}\n" if custom_prompt else "")
            + 'Return ONLY valid JSON: {"title":"max 70 chars","title_variants":["...","..."],'
            '"hook":"max 120 chars scroll stopper","caption":"engaging post/video caption with CTA + hashtags",'
            '"description":"SEO keyword-rich description","tags":["kw1","kw2"],"hashtags":["#tag1"],'
            '"thumbnail_text":"3-5 bold words"}'
        )
        pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        try:
            fut = pool.submit(llm.chat, [{"role": "user", "content": prompt}])
            raw = fut.result(timeout=7.0)
            m = re.search(r"\{.*\}", str(raw), re.S)
            if m:
                obj = json.loads(m.group(0))
                if isinstance(obj, dict) and obj.get("title"):
                    merged_tags = [str(t).strip() for t in (obj.get("tags") or keywords) if str(t).strip()][:15]
                    merged_hash = [
                        (str(h).strip() if str(h).strip().startswith("#") else "#" + re.sub(r"[^a-zA-Z0-9]", "", str(h)))
                        for h in (obj.get("hashtags") or hashtags)
                        if str(h).strip()
                    ][:10]
                    default_pack.update({
                        "title": str(obj.get("title") or default_pack["title"])[:95],
                        "title_variants": [str(v) for v in (obj.get("title_variants") or title_variants) if str(v).strip()][:3] or title_variants,
                        "hook": str(obj.get("hook") or default_pack["hook"])[:140],
                        "caption": str(obj.get("caption") or default_pack["caption"])[:2000],
                        "description": str(obj.get("description") or default_pack["description"])[:4500],
                        "tags": merged_tags or keywords[:15],
                        "tags_csv": ", ".join(merged_tags or keywords)[:475],
                        "hashtags": merged_hash or hashtags,
                        "thumbnail_text": str(obj.get("thumbnail_text") or default_pack["thumbnail_text"])[:40],
                        "ai_generated": True,
                    })
        except Exception:
            pass
        finally:
            pool.shutdown(wait=False, cancel_futures=True)

    return default_pack
