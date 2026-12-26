# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Horizon Signal & News Intelligence Engine (inspired by Thysrael/Horizon).

Aggregates RSS/Atom feeds and public subreddit JSON streams across curated tech,
AI/ML, cybersecurity, systems, devtools, and science domains; deduplicates items
by canonical URL and Jaccard token similarity; scores importance; and synthesizes
structured daily briefings without paid API dependencies.
"""
from __future__ import annotations

from datetime import datetime
import os
import re
from typing import Any
from urllib.parse import quote, urlparse, urlunparse
import xml.etree.ElementTree as ET

HORIZON_DOMAINS: dict[str, dict[str, Any]] = {
    "pakistan": {
        "name": "Pakistan National & Current Affairs",
        "keywords": ["pakistan", "islamabad", "karachi", "lahore", "quetta", "economy", "sbp", "rupee", "govt", "education", "it", "tech"],
        "sources": [
            {"type": "rss", "name": "Google News PK", "url": "https://news.google.com/rss?hl=en-PK&gl=PK&ceid=PK:en"},
            {"type": "rss", "name": "Dawn News", "url": "https://www.dawn.com/feeds/home"},
        ],
    },
    "world": {
        "name": "World & Breaking News",
        "keywords": ["world", "global", "un", "diplomacy", "economy", "climate", "energy", "middle east", "asia", "europe", "us"],
        "sources": [
            {"type": "rss", "name": "BBC World", "url": "https://feeds.bbci.co.uk/news/world/rss.xml"},
            {"type": "rss", "name": "Google News World", "url": "https://news.google.com/rss/headlines/section/topic/WORLD?hl=en-US&gl=US&ceid=US:en"},
        ],
    },
    "business": {
        "name": "Business, Finance & Markets",
        "keywords": ["market", "stock", "inflation", "gdp", "bank", "oil", "gold", "dollar", "psx", "startup", "commerce", "trade"],
        "sources": [
            {"type": "rss", "name": "Google News Business", "url": "https://news.google.com/rss/headlines/section/topic/BUSINESS?hl=en-PK&gl=PK&ceid=PK:en"},
            {"type": "rss", "name": "Dawn Business", "url": "https://www.dawn.com/feeds/business"},
        ],
    },
    "urdu": {
        "name": "Urdu Headlines (Pakistan & World)",
        "keywords": ["پاکستان", "معیشت", "عالمی", "کرکٹ", "ٹیکنالوجی", "تعلیم", "کاروبار", "حکومت"],
        "sources": [
            {"type": "rss", "name": "BBC Urdu", "url": "https://feeds.bbci.co.uk/urdu/rss.xml"},
            {"type": "rss", "name": "Google News Urdu PK", "url": "https://news.google.com/rss?hl=ur&gl=PK&ceid=PK:ur"},
        ],
    },
    "ai-ml": {
        "name": "AI & Machine Learning",
        "keywords": ["ai", "llm", "agent", "transformer", "reasoning", "model", "benchmark", "inference"],
        "sources": [
            {"type": "rss", "name": "Simon Willison", "url": "https://simonwillison.net/atom/everything/"},
            {"type": "reddit", "name": "r/LocalLLaMA", "subreddit": "LocalLLaMA", "limit": 8},
            {"type": "reddit", "name": "r/MachineLearning", "subreddit": "MachineLearning", "limit": 8},
        ],
    },
    "security": {
        "name": "Cybersecurity & Privacy",
        "keywords": ["cve", "zero-day", "vulnerability", "ransomware", "exploit", "mitre", "malware", "auth", "breach"],
        "sources": [
            {"type": "rss", "name": "Schneier on Security", "url": "https://www.schneier.com/feed/atom/"},
            {"type": "reddit", "name": "r/netsec", "subreddit": "netsec", "limit": 8},
        ],
    },
    "systems": {
        "name": "Systems, DevTools & Open Source",
        "keywords": ["linux", "kernel", "windows", "performance", "rust", "python", "compiler", "docker", "cli"],
        "sources": [
            {"type": "rss", "name": "LWN.net", "url": "https://lwn.net/headlines/rss"},
            {"type": "reddit", "name": "r/programming", "subreddit": "programming", "limit": 8},
        ],
    },
    "science": {
        "name": "Science & Research",
        "keywords": ["study", "nature", "quantum", "biology", "physics", "discover", "paper", "clinical"],
        "sources": [
            {"type": "rss", "name": "Quanta Magazine", "url": "https://api.quantamagazine.org/feed/"},
            {"type": "reddit", "name": "r/science", "subreddit": "science", "limit": 8},
        ],
    },
}


def canonicalize_url(url: str) -> str:
    raw = str(url or "").strip()
    if not raw:
        return ""
    p = urlparse(raw)
    clean_q = "&".join(
        kv for kv in p.query.split("&") if kv and not kv.lower().startswith(("utm_", "ref=", "fbclid="))
    )
    return urlunparse((p.scheme.lower(), p.netloc.lower(), p.path.rstrip("/") or "/", "", clean_q, ""))


_STOP_WORDS = {"the", "and", "for", "with", "from", "that", "this", "into", "over", "aur", "hai", "hain", "mein", "kar"}


def _tokens(text: str) -> set[str]:
    return {
        t
        for t in re.findall(r"[a-z0-9\u0600-\u06FF]{2,}", (text or "").lower())
        if t not in _STOP_WORDS
    }


def jaccard_similarity(a: str, b: str) -> float:
    sa, sb = _tokens(a), _tokens(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def deduplicate_items(items: list[dict[str, Any]], *, title_threshold: float = 0.72) -> list[dict[str, Any]]:
    seen_urls: set[str] = set()
    kept: list[dict[str, Any]] = []
    for it in items:
        cu = canonicalize_url(str(it.get("url") or ""))
        title = str(it.get("title") or "").strip()
        if not title:
            continue
        if cu and cu in seen_urls:
            continue
        if any(jaccard_similarity(title, existing["title"]) >= title_threshold for existing in kept):
            continue
        if cu:
            seen_urls.add(cu)
        kept.append({**it, "canonical_url": cu})
    return kept


def score_items(items: list[dict[str, Any]], keywords: list[str] | None = None) -> list[dict[str, Any]]:
    kws = {k.lower() for k in (keywords or []) if k}
    scored: list[dict[str, Any]] = []
    for it in items:
        title = str(it.get("title") or "")
        summary = str(it.get("summary") or "")
        blob = f"{title} {summary}".lower()
        kw_hits = sum(1 for k in kws if k in blob) if kws else 0
        raw_votes = float(it.get("votes") or 0)
        vote_score = min(4.0, raw_votes / 120.0)
        score = round(1.0 + kw_hits * 1.2 + vote_score, 3)
        scored.append({**it, "signal_score": score})
    scored.sort(key=lambda x: x["signal_score"], reverse=True)
    return scored


def parse_rss_atom(xml_text: str, source_name: str = "") -> list[dict[str, Any]]:
    """Parse standard RSS 2.0 or Atom XML cleanly without third-party XML deps."""
    items: list[dict[str, Any]] = []
    if not xml_text or "<" not in xml_text:
        return items
    try:
        try:
            import defusedxml.ElementTree as DET
            root = DET.fromstring(xml_text)
        except Exception:
            root = ET.fromstring(xml_text)
    except Exception:
        return items

    # RSS <channel>/<item>
    for el in root.findall(".//item")[:15]:
        title = (el.findtext("title") or "").strip()
        link = (el.findtext("link") or "").strip()
        pub_date = (el.findtext("pubDate") or "").strip()
        desc = re.sub(r"<[^>]+>", " ", (el.findtext("description") or "")).strip()[:240]
        if title:
            items.append({
                "source": source_name or "rss",
                "title": title,
                "url": link,
                "summary": desc,
                "published_at": pub_date,
                "votes": 0,
            })
    if items:
        return items

    # Atom <entry>
    ns = {"a": "http://www.w3.org/2005/Atom"}
    for ent in (root.findall("a:entry", ns) or root.findall("entry"))[:15]:
        title = (ent.findtext("a:title", "", ns) or ent.findtext("title") or "").strip()
        link = ""
        for lnk in ent.findall("a:link", ns) + ent.findall("link"):
            href = lnk.attrib.get("href") or (lnk.text or "")
            if href:
                link = href.strip()
                break
        summary = re.sub(r"<[^>]+>", " ", ent.findtext("a:summary", "", ns) or ent.findtext("summary") or "").strip()[:240]
        published = (ent.findtext("a:published", "", ns) or ent.findtext("a:updated", "", ns)
                     or ent.findtext("published") or ent.findtext("updated") or "").strip()
        if title:
            items.append({"source": source_name or "atom", "title": title, "url": link,
                          "summary": summary, "published_at": published, "votes": 0})
    return items


def fetch_horizon_signals(domain: str = "ai-ml", *, limit: int = 8, timeout_s: float = 5.0) -> dict[str, Any]:
    import requests

    dkey = domain.strip().lower() if domain else "ai-ml"
    spec = HORIZON_DOMAINS.get(dkey) or HORIZON_DOMAINS["ai-ml"]
    raw_items: list[dict[str, Any]] = []
    errors: list[str] = []

    for src in spec["sources"]:
        stype = src.get("type")
        sname = str(src.get("name") or "")
        try:
            if stype == "rss":
                r = requests.get(src["url"], timeout=timeout_s, headers={"User-Agent": "MBA-Horizon/1.0"})
                if r.status_code == 200:
                    raw_items.extend(parse_rss_atom(r.text, source_name=sname))
                else:
                    errors.append(f"{sname}: HTTP {r.status_code}")
            elif stype == "reddit":
                sub = src["subreddit"]
                r = requests.get(
                    f"https://www.reddit.com/r/{sub}/hot.json",
                    params={"limit": int(src.get("limit") or 8)},
                    timeout=timeout_s,
                    headers={"User-Agent": "MBA-Horizon-Reader/1.0"},
                )
                if r.status_code != 200:
                    errors.append(f"{sname}: HTTP {r.status_code}")
                if r.status_code == 200:
                    for ch in r.json().get("data", {}).get("children", []):
                        d = ch.get("data") or {}
                        if d.get("stickied"):
                            continue
                        raw_items.append({
                            "source": sname,
                            "title": str(d.get("title") or "").strip(),
                            "url": str(d.get("url") or ""),
                            "summary": str(d.get("selftext") or "")[:200],
                            "votes": int(d.get("score") or 0),
                        })
        except Exception as exc:
            errors.append(f"{sname}: {exc}")

    deduped = deduplicate_items(raw_items)
    ranked = score_items(deduped, keywords=spec.get("keywords"))[: max(1, int(limit))]
    return {
        # Honest status: zero items (all sources down/blocked) is a failure,
        # not a successful empty briefing.
        "ok": bool(ranked),
        "domain": dkey,
        "domain_name": spec["name"],
        "fetched_raw": len(raw_items),
        "unique_count": len(deduped),
        "items": ranked,
        "errors": errors,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
    }


def _resolve_news_key(cfg: dict | None, cfg_key: str, env_var: str) -> str:
    env_val = (os.environ.get(env_var) or "").strip()
    if env_val:
        return env_val
    return str((((cfg or {}).get("research") or {}).get(cfg_key)) or "").strip()


def search_live_news(
    query: str,
    *,
    region: str = "PK",
    language: str = "en",
    limit: int = 8,
    timeout_s: float = 6.0,
    config: dict | None = None,
) -> dict[str, Any]:
    """Search live news topics using Google News RSS (free) plus optional GNews / NewsData API keys."""
    import requests

    q = str(query or "").strip()
    if not q:
        return {"ok": False, "domain": "search", "items": [], "errors": ["Missing query."], "generated_at": datetime.now().isoformat(timespec="seconds")}

    reg = (region or "PK").strip().upper()
    if reg not in {"PK", "US", "GB", "AE", "SA", "IN"}:
        reg = "PK"
    lang = (language or "en").strip().lower()
    if lang not in {"en", "ur"}:
        lang = "en"
    lim = max(1, min(int(limit or 8), 20))

    raw_items: list[dict[str, Any]] = []
    errors: list[str] = []

    gnews_key = _resolve_news_key(config, "gnews_api_key", "GNEWS_API_KEY")
    if gnews_key:
        try:
            r = requests.get(
                "https://gnews.io/api/v4/search",
                params={"q": q, "lang": lang, "country": reg.lower(), "max": lim, "apikey": gnews_key},
                timeout=timeout_s,
            )
            if r.status_code == 200:
                for art in r.json().get("articles") or []:
                    raw_items.append({
                        "source": (art.get("source") or {}).get("name") or "GNews",
                        "title": str(art.get("title") or "").strip(),
                        "url": str(art.get("url") or "").strip(),
                        "summary": str(art.get("description") or "")[:240],
                        "published_at": str(art.get("publishedAt") or ""),
                        "votes": 0,
                    })
        except Exception as exc:
            errors.append(f"GNews API: {exc}")

    newsdata_key = _resolve_news_key(config, "newsdata_api_key", "NEWSDATA_API_KEY")
    if not raw_items and newsdata_key:
        try:
            r = requests.get(
                "https://newsdata.io/api/1/latest",
                params={"apikey": newsdata_key, "q": q, "language": lang},
                timeout=timeout_s,
            )
            if r.status_code == 200:
                for art in r.json().get("results") or []:
                    raw_items.append({
                        "source": str(art.get("source_id") or "NewsData"),
                        "title": str(art.get("title") or "").strip(),
                        "url": str(art.get("link") or "").strip(),
                        "summary": str(art.get("description") or "")[:240],
                        "published_at": str(art.get("pubDate") or ""),
                        "votes": 0,
                    })
        except Exception as exc:
            errors.append(f"NewsData API: {exc}")

    try:
        ceid = f"{reg}:{lang}"
        hl = f"{lang}-{reg}" if lang == "en" else lang
        rss_url = f"https://news.google.com/rss/search?q={quote(q)}&hl={hl}&gl={reg}&ceid={ceid}"
        r = requests.get(rss_url, timeout=timeout_s, headers={"User-Agent": "MBA-Horizon/1.0"})
        if r.status_code == 200:
            raw_items.extend(parse_rss_atom(r.text, source_name=f"Google News ({reg})"))
        else:
            errors.append(f"Google News RSS: HTTP {r.status_code}")
    except Exception as exc:
        errors.append(f"Google News RSS: {exc}")

    deduped = deduplicate_items(raw_items)
    kws = [w for w in _tokens(q)]
    ranked = score_items(deduped, keywords=kws)[:lim]
    return {
        "ok": bool(ranked),
        "query": q,
        "region": reg,
        "language": lang,
        "fetched_raw": len(raw_items),
        "unique_count": len(deduped),
        "items": ranked,
        "errors": errors,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
    }


def _format_news_result(payload: dict[str, Any]) -> str:
    items = payload.get("items") or []
    header = payload.get("domain_name") or f"News search: {payload.get('query', '')}"
    if not items:
        errs = "; ".join(payload.get("errors") or [])
        return f"{header}: No fresh news items found." + (f" Errors: {errs}" if errs else "")
    lines = [f"{header} ({len(items)} headlines · {payload.get('generated_at', '')}):"]
    for idx, it in enumerate(items, 1):
        src = it.get("source") or "News"
        title = it.get("title") or ""
        pub = f" [{it['published_at']}]" if it.get("published_at") else ""
        url = it.get("url") or ""
        lines.append(f"{idx}. [{src}] {title}{pub}" + (f" — {url}" if url else ""))
    return "\n".join(lines)


TOOL_NAMES = {"fetch_live_news", "search_live_news"}


def list_tools() -> list[dict[str, Any]]:
    domains = ", ".join(HORIZON_DOMAINS.keys())
    return [
        {
            "name": "fetch_live_news",
            "description": (
                f"Fetch top live deduplicated news headlines across categories ({domains}). "
                "Use when user asks for today's news, Pakistan news, world news, business/market updates, Urdu news, or AI/tech news."
            ),
            "args": {
                "domain": f"optional category ({domains}); default 'pakistan'",
                "limit": "optional integer max headlines (1-15, default 8)",
            },
        },
        {
            "name": "search_live_news",
            "description": (
                "Search live news articles by topic/keywords (e.g., gold rate Pakistan, cricket match, dollar rate, AI release, school holiday). "
                "Uses Google News RSS plus user's optional GNews/NewsData keys."
            ),
            "args": {
                "query": "string (required) — news topic or keywords",
                "region": "optional country code: PK, US, GB, AE, SA, IN (default PK)",
                "language": "optional language: 'en' or 'ur' (default en)",
                "limit": "optional integer max results (1-15, default 8)",
            },
        },
    ]


def dispatch(name: str, args: dict[str, Any] | None = None, config: dict[str, Any] | None = None) -> dict[str, Any]:
    args = dict(args or {})
    try:
        limit = max(1, min(int(args.get("limit") or 8), 15))
    except (TypeError, ValueError):
        limit = 8
    try:
        if name == "fetch_live_news":
            domain = str(args.get("domain") or "pakistan").strip().lower()
            if domain not in HORIZON_DOMAINS:
                domain = "pakistan"
            data = fetch_horizon_signals(domain=domain, limit=limit)
            return {
                "ok": bool(data.get("ok")),
                "result": _format_news_result(data),
                "items": data.get("items") or [],
                "domain": domain,
                "needs_confirmation": False,
            }
        if name == "search_live_news":
            query = str(args.get("query") or "").strip()
            if not query:
                return {"ok": False, "result": "Missing 'query' for search_live_news.", "needs_confirmation": False}
            data = search_live_news(
                query,
                region=str(args.get("region") or "PK"),
                language=str(args.get("language") or "en"),
                limit=limit,
                config=config,
            )
            return {
                "ok": bool(data.get("ok")),
                "result": _format_news_result(data),
                "items": data.get("items") or [],
                "needs_confirmation": False,
            }
        return {"ok": False, "result": f"Unknown news tool '{name}'.", "needs_confirmation": False}
    except Exception as exc:
        return {"ok": False, "result": f"News tool '{name}' failed: {exc}", "needs_confirmation": False}
