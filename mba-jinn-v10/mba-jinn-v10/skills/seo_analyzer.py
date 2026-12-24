# MBA JINN / COPILOT PRO SKILL — SEO Analyzer & Technical Audit Suite
"""SEO & Content Optimization Skill inspired by every-app/open-seo.
Provides live HTML On-Page SEO crawling/audits, meta tag optimization, search-intent
keyword clustering (with Google Autocomplete when online), and valid JSON-LD schemas.
"""
from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import urlparse

SKILL_META = {
    "name": "seo_analyzer",
    "description": (
        "Technical SEO & Content Strategy Suite (open-seo architecture) — audit live webpage HTML or site URLs, "
        "optimize meta titles/descriptions, cluster keywords by searcher intent, and generate valid JSON-LD schema markup. "
        "Actions: 'audit_page', 'optimize_meta', 'generate_schema', 'keyword_cluster'."
    ),
    "args": {
        "action": "audit_page | optimize_meta | generate_schema | keyword_cluster",
        "url_or_topic": "Website URL (for live audit), HTML snippet, or topic/keyword",
        "schema_type": "(generate_schema) Organization | Product | LocalBusiness | FAQPage | Article | SoftwareApplication",
        "primary_keyword": "(optimize_meta | keyword_cluster) Main focus keyword",
    },
}


def audit_html_document(html_text: str, url: str = "") -> dict[str, Any]:
    """Run a deterministic OpenSEO technical & on-page audit on raw HTML."""
    from lxml import html as lxml_html

    doc = lxml_html.fromstring(html_text or "<html><body></body></html>")
    titles = [t.text_content().strip() for t in doc.xpath("//title") if t.text_content().strip()]
    title = titles[0] if titles else ""
    meta_desc = "".join(doc.xpath("//meta[translate(@name,'DESC','desc')='description']/@content")).strip()
    canon = "".join(doc.xpath("//link[translate(@rel,'CANONIL','canonil')='canonical']/@href")).strip()
    robots = "".join(doc.xpath("//meta[translate(@name,'ROBTS','robts')='robots']/@content")).strip()
    viewport = bool(doc.xpath("//meta[translate(@name,'VIEWPORT','viewport')='viewport']/@content"))

    h1s = [re.sub(r"\s+", " ", el.text_content()).strip() for el in doc.xpath("//h1")]
    h2s = [re.sub(r"\s+", " ", el.text_content()).strip() for el in doc.xpath("//h2")]
    imgs = doc.xpath("//img")
    missing_alt = sum(1 for im in imgs if not (im.attrib.get("alt") or "").strip())
    links = doc.xpath("//a[@href]")
    domain = urlparse(url).netloc.lower() if url else ""
    internal_links = 0
    external_links = 0
    for a in links:
        href = (a.attrib.get("href") or "").strip()
        if not href or href.startswith(("#", "javascript:", "mailto:")):
            continue
        netloc = urlparse(href).netloc.lower()
        if not netloc or (domain and netloc == domain):
            internal_links += 1
        else:
            external_links += 1

    og_title = "".join(doc.xpath("//meta[@property='og:title']/@content")).strip()
    ld_scripts = doc.xpath("//script[@type='application/ld+json']")
    valid_ld = 0
    for sc in ld_scripts:
        try:
            json.loads(sc.text_content() or "{}")
            valid_ld += 1
        except Exception:
            pass

    body_text = re.sub(r"\s+", " ", " ".join(doc.xpath("//body//text()"))).strip()
    words = len(body_text.split()) if body_text else 0

    issues: list[str] = []
    if not title:
        issues.append("CRITICAL: Missing <title> tag.")
    elif not (30 <= len(title) <= 62):
        issues.append(f"Title length is {len(title)} chars (target 30–60).")
    if not meta_desc:
        issues.append("HIGH: Missing meta description.")
    elif not (70 <= len(meta_desc) <= 160):
        issues.append(f"Meta description is {len(meta_desc)} chars (target 70–160).")
    if len(h1s) == 0:
        issues.append("HIGH: Missing <h1> heading.")
    elif len(h1s) > 1:
        issues.append(f"Multiple <h1> tags found ({len(h1s)}); prefer 1 primary <h1>.")
    if not canon:
        issues.append("MEDIUM: Missing rel='canonical' link tag.")
    if "noindex" in robots.lower():
        issues.append(f"WARNING: Robots meta contains noindex ({robots}).")
    if imgs and missing_alt:
        issues.append(f"{missing_alt}/{len(imgs)} image(s) missing descriptive alt text.")
    if not viewport:
        issues.append("HIGH: Missing responsive meta viewport tag.")
    if valid_ld == 0:
        issues.append("LOW: No valid JSON-LD structured data block found.")

    score = max(0, 100 - len(issues) * 9)
    return {
        "ok": True,
        "url": url,
        "score": score,
        "title": title,
        "title_len": len(title),
        "meta_description": meta_desc,
        "meta_desc_len": len(meta_desc),
        "canonical": canon,
        "robots": robots,
        "h1": h1s[:3],
        "h2_count": len(h2s),
        "word_count": words,
        "images_total": len(imgs),
        "images_missing_alt": missing_alt,
        "internal_links": internal_links,
        "external_links": external_links,
        "og_title": og_title,
        "jsonld_count": valid_ld,
        "issues": issues,
    }


def _optimize_meta(topic: str, primary_kw: str) -> str:
    kw = (primary_kw or topic or "Autonomous AI Agent").strip()
    t_clean = topic.strip().title() if topic.strip() else kw.title()
    title = f"{t_clean} — {kw.title()} Guide"
    if len(title) > 60:
        title = title[:57].rstrip() + "..."
    desc = f"Explore {kw}: practical architecture, real workflows, and proven results. Start faster with zero friction today."
    if len(desc) > 160:
        desc = desc[:157].rstrip() + "..."
    slug = "/" + re.sub(r"[^a-z0-9]+", "-", kw.lower()).strip("-")
    return (
        f"Optimized Meta Package for '{kw}':\n"
        f"- Title ({len(title)}/60 chars): `{title}`\n"
        f"- Meta Description ({len(desc)}/160 chars): `{desc}`\n"
        f"- Primary H1: `# {kw.title()}`\n"
        f"- Recommended Slug: `{slug}`"
    )


def _generate_schema(topic: str, schema_type: str) -> str:
    stype = (schema_type or "Organization").strip()
    low = stype.lower()
    name = (topic or "MBA Copilot Pro").strip()
    if low in ("faq", "faqpage"):
        data = {
            "@context": "https://schema.org",
            "@type": "FAQPage",
            "mainEntity": [
                {"@type": "Question", "name": f"What is {name}?", "acceptedAnswer": {"@type": "Answer", "text": f"{name} streamlines workflows and automation safely."}},
                {"@type": "Question", "name": f"Who is {name} built for?", "acceptedAnswer": {"@type": "Answer", "text": "Operators, teams, and developers seeking repeatable execution."}},
            ],
        }
    elif low == "article":
        data = {
            "@context": "https://schema.org",
            "@type": "Article",
            "headline": name[:110],
            "author": {"@type": "Person", "name": "Editorial Team"},
            "description": f"Technical overview and practical guide to {name}.",
        }
    elif low == "product":
        data = {
            "@context": "https://schema.org",
            "@type": "Product",
            "name": name,
            "description": f"{name} solution overview.",
            "offers": {"@type": "Offer", "priceCurrency": "USD", "availability": "https://schema.org/InStock"},
        }
    elif low == "softwareapplication":
        data = {
            "@context": "https://schema.org",
            "@type": "SoftwareApplication",
            "name": name,
            "applicationCategory": "ProductivityApplication",
            "operatingSystem": "Windows, macOS, Linux",
        }
    else:
        data = {
            "@context": "https://schema.org",
            "@type": "Organization",
            "name": name,
            "description": f"Official platform for {name}.",
        }
    return f"JSON-LD Schema ({data['@type']}):\n```html\n<script type=\"application/ld+json\">\n{json.dumps(data, indent=2)}\n</script>\n```"


def _keyword_cluster(topic: str, primary_kw: str) -> str:
    seed = (primary_kw or topic or "ai automation").strip()
    try:
        from core.seo_engine import fetch_suggest_keywords
        suggestions = fetch_suggest_keywords(seed, "google", limit=12)
    except Exception:
        suggestions = []
    if not suggestions:
        suggestions = [
            f"what is {seed}",
            f"how to use {seed}",
            f"best {seed} tools",
            f"{seed} vs alternatives",
            f"{seed} pricing",
            f"{seed} tutorial",
        ]
    buckets: dict[str, list[str]] = {"transactional": [], "commercial": [], "informational": [], "navigational": []}
    for kw in suggestions:
        kl = kw.lower()
        if any(w in kl for w in ("buy", "price", "pricing", "download", "trial", "demo")):
            buckets["transactional"].append(kw)
        elif any(w in kl for w in ("best", "top", "vs", "review", "alternative", "compare")):
            buckets["commercial"].append(kw)
        elif any(w in kl for w in ("login", "official", "docs", "github")):
            buckets["navigational"].append(kw)
        else:
            buckets["informational"].append(kw)
    lines = [f"Keyword Intent Clusters for '{seed}' ({len(suggestions)} terms):"]
    for intent, kws in buckets.items():
        if kws:
            lines.append(f"- {intent.title()}: " + ", ".join(kws[:6]))
    return "\n".join(lines)


def _audit_page(target: str) -> str:
    t = str(target or "").strip()
    if "<html" in t.lower() or "<head" in t.lower() or "<h1" in t.lower():
        res = audit_html_document(t, url="")
    elif t.startswith(("http://", "https://")) or re.match(r"^[a-z0-9.-]+\.[a-z]{2,}(/|$)", t, re.I):
        import requests
        url = t if re.match(r"^https?://", t, re.I) else f"https://{t}"
        rendered_html = ""
        try:
            from core import obscura_browser as ob
            if ob.is_installed():
                ob_res = ob.fetch_page(url, dump="html", timeout_s=15)
                if ob_res.get("ok") and len(str(ob_res.get("content") or "")) > 80:
                    rendered_html = str(ob_res["content"])
        except Exception:
            rendered_html = ""
        if rendered_html:
            res = audit_html_document(rendered_html, url=url)
            res["render_engine"] = "obscura"
        else:
            try:
                r = requests.get(url, timeout=10, headers={"User-Agent": "MBA-OpenSEO-Audit/1.0"})
                res = audit_html_document(r.text, url=r.url)
                res["http_status"] = r.status_code
                res["render_engine"] = "requests"
            except Exception as exc:
                return f"Could not fetch {url} for SEO audit: {exc}"
    else:
        return _optimize_meta(t, t) + "\n\n" + _keyword_cluster(t, t)

    lines = [
        f"OpenSEO Technical Page Audit ({res.get('url') or 'HTML Input'}) — Score: {res['score']}/100",
        f"- Title ({res['title_len']} chars): {res['title'] or '(missing)'}",
        f"- Meta Description ({res['meta_desc_len']} chars): {res['meta_description'][:110] or '(missing)'}",
        f"- H1 count: {len(res['h1'])} | H2 count: {res['h2_count']} | Words: {res['word_count']}",
        f"- Canonical: {res['canonical'] or '(missing)'} | JSON-LD blocks: {res['jsonld_count']}",
        f"- Images: {res['images_total']} ({res['images_missing_alt']} missing alt) | Links: {res['internal_links']} internal, {res['external_links']} external",
    ]
    if res["issues"]:
        lines.append("Priority Fixes:\n" + "\n".join(f"  - {iss}" for iss in res["issues"]))
    else:
        lines.append("All core on-page SEO checks passed.")
    return "\n".join(lines)


def _run(args: dict) -> str:
    args = args or {}
    action = (args.get("action") or "audit_page").strip().lower()
    target = str(args.get("url_or_topic") or "MBA Copilot Pro").strip()
    stype = str(args.get("schema_type") or "Organization")
    kw = str(args.get("primary_keyword") or target)

    if action == "optimize_meta":
        return _optimize_meta(target, kw)
    if action in ("generate_schema", "schema"):
        return _generate_schema(target, stype)
    if action in ("keyword_cluster", "keywords", "cluster"):
        return _keyword_cluster(target, kw)
    if action in ("audit_page", "audit"):
        return _audit_page(target)
    return _optimize_meta(target, kw) + "\n\n" + _keyword_cluster(target, kw)


def register():
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run,
    }


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'seo_analyzer',
    'description': 'Technical SEO & Content Strategy Suite (open-seo architecture) — audit live webpage HTML or site URLs, optimize meta titles/descriptions, cluster k...',
    'color': '#0EA5E9',
    'emoji': '🔍',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'url_or_topic', 'schema_type', 'primary_keyword', 'audit', 'generate'],
}
