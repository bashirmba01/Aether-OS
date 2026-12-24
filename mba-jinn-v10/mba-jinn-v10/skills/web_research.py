# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Phase 3 (v11) skill — agency-agents format (SKILL_FRONTMATTER + companion .md).
Offline-first: the default `brief`/`plan` actions work only on supplied
sources (no network). `fetch` reuses the SSRF-guarded core/research.py
fetch_page; `search` reuses core/actions.py run_web_search and is the only
live action — it is never called by tests.
"""

from __future__ import annotations

import json
import re
from urllib.parse import urlparse

SKILL_META = {
    "name": 'web_research',
    "description": 'Multi-source web research: dedup sources, cite them, and return a structured brief.',
    "args": {'action': 'brief | search | fetch | plan', 'topic': 'Research topic', 'sources': 'JSON list of {title, url, text}', 'url': 'Page URL to fetch (fetch)', 'query': 'Search query (search)', 'questions': 'Comma-separated questions to answer'},
}


def _norm_url(url: str) -> str:
    """Normalise a URL for dedup: lowercase host, drop query/fragment/trailing slash."""
    try:
        p = urlparse(str(url or "").strip())
        host = (p.netloc or "").lower().lstrip("www.")
        path = (p.path or "").rstrip("/") or "/"
        return f"{p.scheme or 'https'}://{host}{path}"
    except Exception:
        return str(url or "").strip().lower()


def _norm_title(title: str) -> str:
    return re.sub(r"\s+", " ", str(title or "").strip().lower())


def _dedup_sources(sources: list) -> tuple[list, int]:
    """Dedup by normalised URL, then by normalised title. Returns (kept, dropped)."""
    seen_urls, seen_titles, kept, dropped = set(), set(), [], 0
    for src in sources or []:
        if not isinstance(src, dict):
            src = {"title": "", "url": "", "text": str(src)}
        url_key = _norm_url(src.get("url") or "")
        title_key = _norm_title(src.get("title") or "")
        if (url_key and url_key != "https://" and url_key in seen_urls) or \
                (title_key and title_key in seen_titles):
            dropped += 1
            continue
        if url_key and url_key != "https://":
            seen_urls.add(url_key)
        if title_key:
            seen_titles.add(title_key)
        kept.append(src)
    return kept, dropped


def _sentences(text: str) -> list:
    parts = re.split(r"(?<=[.!?])\s+", str(text or "").strip())
    return [p.strip() for p in parts if len(p.strip()) > 20]


def _key_points(text: str, topic: str, limit: int = 3) -> list:
    """Top sentences by topic-word overlap; falls back to the first sentences."""
    words = {w.lower() for w in re.findall(r"[a-zA-Z]{3,}", topic or "")}
    scored = []
    for i, s in enumerate(_sentences(text)):
        low = s.lower()
        overlap = sum(1 for w in words if w in low)
        scored.append((-overlap, i, s))
    scored.sort()
    return [s for _, _, s in scored[:max(1, int(limit))]]


def build_research_brief(topic: str, sources: list, questions: list | None = None) -> dict:
    """Dedup sources, extract cited key points, and build the structured brief.

    Pure offline function — no network, no keys. Returns a dict with the
    rendered brief text plus the structured findings.
    """
    topic = str(topic or "").strip() or "(no topic given)"
    kept, dropped = _dedup_sources(sources or [])
    findings = []
    for i, src in enumerate(kept, 1):
        findings.append({
            "n": i,
            "title": str(src.get("title") or src.get("url") or f"Source {i}"),
            "url": str(src.get("url") or ""),
            "points": _key_points(str(src.get("text") or ""), topic),
        })
    open_qs = [q.strip() for q in (questions or []) if str(q).strip()]
    lines = [f"Research brief: {topic}", "",
             f"Sources: {len(kept)} used, {dropped} dropped as duplicates."]
    if not kept:
        lines.append("No sources supplied — pass sources as a JSON list of "
                     "{title, url, text} objects, or use action='plan' first.")
    for f in findings:
        lines.append(f"\n[{f['n']}] {f['title']}" + (f" — {f['url']}" if f["url"] else ""))
        if f["points"]:
            for p in f["points"]:
                lines.append(f"    - {p}")
        else:
            lines.append("    - (no usable text in this source)")
    if open_qs:
        lines.append("\nOpen questions:")
        for q in open_qs:
            answered = any(q.lower().split()[0] in " ".join(f["points"]).lower()
                           for f in findings) if findings else False
            lines.append(f"    - {q}" + ("" if answered else " (not answered by the sources above)"))
    lines.append("\nSources:")
    for f in findings:
        lines.append(f"    [{f['n']}] {f['title']}" + (f" — {f['url']}" if f["url"] else ""))
    return {"topic": topic, "sources_used": len(kept), "sources_dropped": dropped,
            "findings": findings, "open_questions": open_qs,
            "brief": "\n".join(lines)}


def _parse_sources(raw) -> list:
    if raw is None:
        return []
    if isinstance(raw, list):
        return raw
    try:
        parsed = json.loads(str(raw))
        return parsed if isinstance(parsed, list) else [parsed]
    except Exception:
        return [{"title": "", "url": "", "text": line}
                for line in str(raw).splitlines() if line.strip()]


def _research_plan(topic: str) -> str:
    topic = str(topic or "").strip() or "(no topic given)"
    return "\n".join([
        f"Research plan: {topic}",
        "1. Questions to answer first:",
        "   - What is it, in one sentence? Who is it for?",
        "   - What are the key facts/figures, and who published them?",
        "   - What do at least two independent sources agree on?",
        "   - What is still unknown or disputed?",
        "2. Source types to check (in this order):",
        "   - Official docs / the product or organisation's own site",
        "   - Independent reviews or reputable news coverage",
        "   - Primary data (docs, papers, public datasets) where it exists",
        "3. Rules: keep every source URL for citations, drop duplicates,",
        "   and mark any claim that only one source supports as unverified.",
        "Run action='brief' with the gathered sources to get the cited brief."])


def _fetch(url: str, fetcher=None) -> str:
    url = str(url or "").strip()
    if not url:
        return "Pass url= to fetch a page."
    fn = fetcher
    if fn is None:
        from core.research import fetch_page
        fn = fetch_page
    try:
        res = fn(url)
    except Exception as exc:
        return f"Fetch failed for {url}: {exc}"
    if isinstance(res, dict):
        if not res.get("ok"):
            return f"Fetch failed for {url}: {res.get('result') or res.get('error') or 'unknown error'}"
        text = str(res.get("result") or res.get("text") or "")
    else:
        text = str(res)
    text = re.sub(r"\s+", " ", text).strip()
    return f"Fetched {url} ({len(text)} chars):\n{text[:600]}" + ("…" if len(text) > 600 else "")


def _run(args: dict) -> str:
    args = args or {}
    action = str(args.get("action") or "brief").strip().lower()
    if action == "plan":
        return _research_plan(args.get("topic"))
    if action == "fetch":
        return _fetch(str(args.get("url") or ""), fetcher=args.get("fetcher"))
    if action == "search":
        query = str(args.get("query") or args.get("topic") or "").strip()
        if not query:
            return "Pass query= to search the web."
        from core.actions import run_web_search
        res = run_web_search({"query": query}, dry_run=False)
        return str(res.get("result") or res)
    questions = [q.strip() for q in str(args.get("questions") or "").split(",") if q.strip()]
    return build_research_brief(str(args.get("topic") or ""),
                                _parse_sources(args.get("sources")), questions)["brief"]


def register() -> dict:
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run,
    }


SKILL_FRONTMATTER = {
    'name': 'web_research',
    'description': 'Multi-source web research: dedup sources, cite them, and return a structured brief.',
    'color': '#0EA5E9',
    'emoji': '🔍',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'topic', 'sources', 'url', 'query', 'questions'],
}
