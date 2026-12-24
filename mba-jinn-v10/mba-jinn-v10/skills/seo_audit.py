# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Phase 2 (v11) skill — agency-agents format (SKILL_FRONTMATTER + companion .md).
Offline-first: no live API calls unless a credential/client is explicitly configured.
"""

from __future__ import annotations

import json
import re

SKILL_META = {
    "name": 'seo_audit',
    "description": 'Offline on-page SEO audit of supplied HTML: title, meta, headings, links, images, schema.',
    "args": {'action': 'audit', 'html': 'HTML text to audit', 'url': 'Page URL (label only)'},
}

def _audit(html, url):
    txt = str(html or "")
    def _find(pat):
        m = re.search(pat, txt, re.I | re.S)
        return m.group(1).strip() if m else ""
    title = _find(r"<title[^>]*>(.*?)</title>")
    desc = _find(r'<meta[^>]+name=["\']description["\'][^>]+content=["\'](.*?)["\']')
    h1s = re.findall(r"<h1[^>]*>(.*?)</h1>", txt, re.I | re.S)
    imgs = len(re.findall(r"<img\b", txt, re.I))
    no_alt = len(re.findall(r"<img(?![^>]*alt=)", txt, re.I))
    links = len(re.findall(r"<a\b[^>]*href=", txt, re.I))
    issues, score = [], 100
    if not title:
        issues.append("Missing <title>."); score -= 25
    elif len(title) > 60:
        issues.append(f"Title too long ({len(title)} chars; aim <= 60)."); score -= 10
    if not desc:
        issues.append("Missing meta description."); score -= 15
    if not h1s:
        issues.append("No H1 heading."); score -= 15
    if len(h1s) > 1:
        issues.append(f"{len(h1s)} H1s — keep exactly one."); score -= 5
    if no_alt:
        issues.append(f"{no_alt}/{imgs} images missing alt text."); score -= 5
    verdict = "PASS" if score >= 80 else ("NEEDS WORK" if score >= 60 else "POOR")
    return "\n".join([f"SEO audit for {url or '(supplied HTML)'}: {score}/100 — {verdict}",
                       f"Title: {title or '(missing)'}", f"Meta: {desc[:120] or '(missing)'}",
                       f"H1s: {len(h1s)}, links: {links}, images: {imgs}",
                       "Issues: " + ("; ".join(issues) if issues else "none found")])

def _run(args: dict) -> str:
        return _audit((args or {}).get("html"), str((args or {}).get("url") or ""))


def register() -> dict:
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run,
    }


SKILL_FRONTMATTER = {
    'name': 'seo_audit',
    'description': 'Offline on-page SEO audit of supplied HTML: title, meta, headings, links, images, schema.',
    'color': '#0EA5E9',
    'emoji': '🔍',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'html', 'url', 'audit'],
}
