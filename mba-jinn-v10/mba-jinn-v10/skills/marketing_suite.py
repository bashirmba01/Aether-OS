# MBA JINN / COPILOT PRO SKILL — Marketing & Growth Suite
"""Marketing & Growth Skill Suite inspired by coreyhaines31/marketingskills.
Covers product-marketing positioning canvas, live URL/HTML landing page CRO
teardown, PAS / AIDA / BAB conversion copywriting, B2B cold email sequences,
and ICE-scored A/B experiment hypotheses.
"""
from __future__ import annotations

import re
from typing import Any

SKILL_META = {
    "name": "marketing_suite",
    "description": (
        "Professional Growth & Marketing Suite (marketingskills) — craft conversion copy (PAS, AIDA, BAB), "
        "build positioning canvases, generate cold email sequences, run real landing-page CRO teardowns "
        "(from URL or HTML/copy), and design ICE-scored A/B tests. "
        "Actions: 'write_pas', 'write_aida', 'cold_email_sequence', 'cro_audit', 'positioning', 'ab_test', 'ad_copy'."
    ),
    "args": {
        "action": "write_pas | write_aida | cold_email_sequence | cro_audit | positioning | ab_test | ad_copy",
        "product": "Product or service name (or URL for cro_audit)",
        "audience": "Target customer audience or persona",
        "problem": "Core pain point solved",
        "offer": "Special offer, pricing, or value proposition",
        "url": "(cro_audit optional) Live landing page URL to fetch and analyze",
    },
}


def analyze_landing_cro_html(html_or_text: str, label: str = "") -> dict[str, Any]:
    """Evaluate landing page HTML/copy across 6 marketingskills CRO dimensions."""
    txt = str(html_or_text or "")
    has_html = "<html" in txt.lower() or "<body" in txt.lower() or "<h1" in txt.lower()
    title = ""
    h1 = ""
    ctas: list[str] = []
    form_count = 0
    if has_html:
        try:
            from lxml import html as lxml_html
            doc = lxml_html.fromstring(txt)
            title = "".join(doc.xpath("//title/text()")).strip()
            h1 = " ".join(x.text_content().strip() for x in doc.xpath("//h1")[:1])
            ctas = [
                re.sub(r"\s+", " ", el.text_content()).strip()
                for el in doc.xpath("//a|//button")
                if re.search(r"start|try|book|get|sign|buy|demo|join|free", el.text_content() or "", re.I)
            ][:8]
            form_count = len(doc.xpath("//form"))
            plain = re.sub(r"\s+", " ", " ".join(doc.xpath("//body//text()"))).strip()
        except Exception:
            plain = re.sub(r"<[^>]+>", " ", txt)
    else:
        plain = re.sub(r"\s+", " ", txt).strip()

    low = plain.lower()
    checks = {
        "hero_clarity": bool(h1 or title or len(plain.split()) >= 12),
        "quantified_proof": bool(re.search(r"\b\d+(?:\.\d+)?[%x+]\b|\b(?:customers?|teams?|users?)\b", low)),
        "risk_reversal": bool(re.search(r"free trial|no credit card|guarantee|cancel anytime|refund|open[- ]source", low)),
        "action_cta": bool(ctas) or bool(re.search(r"get started|try free|book demo|sign up", low)),
        "social_proof": bool(re.search(r"testimonial|trusted by|case study|reviews?|rated", low)),
        "pricing_or_offer": bool(re.search(r"\$\d+|pricing|free|plan|tier", low)),
    }
    passed = sum(1 for v in checks.values() if v)
    recs: list[str] = []
    if not checks["hero_clarity"]:
        recs.append("Sharpen above-the-fold H1 to name [Who it's for] + [Specific outcome].")
    if not checks["quantified_proof"]:
        recs.append("Add concrete proof metrics (time saved, % lift, customer count) directly under the hero.")
    if not checks["action_cta"]:
        recs.append("Use one clear outcome-driven CTA button ('Start Free' / 'Book 15-min Demo').")
    if not checks["social_proof"]:
        recs.append("Add customer quotes or logos before asking visitors to convert.")
    if not checks["risk_reversal"]:
        recs.append("Reduce signup friction with explicit risk reversal ('No card needed', guarantee, or live preview).")
    return {
        "ok": True,
        "target": label or "Landing Copy",
        "cro_score": round(passed * 100 / len(checks)),
        "h1": h1 or title,
        "cta_matches": ctas[:5],
        "forms": form_count,
        "checks": checks,
        "recommendations": recs,
    }


def _write_pas(product: str, audience: str, problem: str, offer: str) -> str:
    return "\n".join([
        f"PAS Copywriting Framework — {product}",
        f"Target Persona: {audience}",
        f"1. PROBLEM: Teams in {audience} lose focus every week dealing with {problem}.",
        f"2. AGITATE: Manual workarounds compound errors, stall launches, and waste hours that belong on strategy.",
        f"3. SOLVE: {product} fixes this workflow end-to-end — {offer}.",
        "CTA: Start now and eliminate the bottleneck on your first run.",
    ])


def _write_aida(product: str, audience: str, problem: str, offer: str) -> str:
    return "\n".join([
        f"AIDA Sales Copy — {product}",
        f"ATTENTION: Stop letting {problem} slow down {audience}.",
        f"INTEREST: {product} turns multi-step busywork into verified execution without complex setup.",
        f"DESIRE: Reclaim hours every week with consistent output and {offer}.",
        "ACTION: Launch today and run your first automated workflow.",
    ])


def _cold_email_sequence(product: str, audience: str, problem: str, offer: str) -> str:
    return "\n".join([
        f"B2B 3-Touch Cold Outbound Sequence — {product}",
        "",
        "Touch 1 (Observation + Question, Day 1):",
        f"  Subject: {{company}} + {problem[:32]}",
        f"  Hi {{first_name}}, noticed how many {audience} teams still handle {problem} manually.",
        f"  We built {product} ({offer}). Worth a 2-minute async walkthrough?",
        "",
        "Touch 2 (Mechanism + Proof, Day 4):",
        "  Subject: Re: quick breakdown",
        f"  Hi {{first_name}}, one detail I skipped: {product} runs locally with verification checks before finishing.",
        "  Happy to share a short before/after example tailored to {{company}}.",
        "",
        "Touch 3 (Clean Exit, Day 9):",
        "  Subject: Closing the loop",
        "  Hi {{first_name}}, assuming timing isn't right — I'll close this thread for now. Ping anytime if priorities shift.",
    ])


def _positioning_canvas(product: str, audience: str, problem: str, offer: str) -> str:
    return "\n".join([
        f"Product Marketing Positioning Canvas — {product}",
        f"- ICP / Buyer: {audience}",
        f"- Status Quo Alternative: Manual scripts, scattered tabs, unverified checklists",
        f"- Core Pain Trigger: {problem}",
        f"- Unique Mechanism: {product} combines persistent context, browser/PC execution, and verification gates",
        f"- Value Anchor / Offer: {offer}",
        f"- Primary Proof Metric to Highlight: Hours saved/week + Verified completion rate",
    ])


def _ab_test_matrix(product: str) -> str:
    return "\n".join([
        f"Prioritized A/B Experiment Backlog (ICE Score 1–10) — {product}",
        "1. [ICE 8.7] Hero Value Prop: Specificity ('Automate X in 60s') vs generic tagline — Measure signup conversion.",
        "2. [ICE 8.0] Risk Reversal near CTA: Add 'No setup fee / Local privacy first' — Measure CTA click-through.",
        "3. [ICE 7.3] Proof placement: Move interactive demo/testimonial above fold — Measure scroll-to-signup rate.",
    ])


def _cro_audit(product: str, url: str = "") -> str:
    target_url = str(url or "").strip()
    if not target_url and re.match(r"^(?:https?://|[a-z0-9.-]+\.[a-z]{2,})", str(product or "").strip(), re.I):
        target_url = str(product).strip()
    if target_url:
        import requests
        u = target_url if re.match(r"^https?://", target_url, re.I) else f"https://{target_url}"
        try:
            r = requests.get(u, timeout=10, headers={"User-Agent": "MBA-Marketing-CRO/1.0"})
            res = analyze_landing_cro_html(r.text, label=r.url)
        except Exception as exc:
            return f"Could not fetch {u} for CRO teardown: {exc}"
    else:
        res = analyze_landing_cro_html(product, label=product[:48] or "Landing Page")

    lines = [
        f"Landing Page CRO Teardown ({res['target']}) — Score: {res['cro_score']}/100",
        f"- Detected H1/Title: {res['h1'] or '(none)'}",
        f"- Detected CTAs ({len(res['cta_matches'])}): {', '.join(res['cta_matches']) or '(none)'}",
        "- Dimensions: " + ", ".join(f"{k}={'OK' if v else 'GAP'}" for k, v in res["checks"].items()),
    ]
    if res["recommendations"]:
        lines.append("Highest-Leverage CRO Improvements:\n" + "\n".join(f"  - {rec}" for rec in res["recommendations"]))
    return "\n".join(lines)


def _run(args: dict) -> str:
    args = args or {}
    action = (args.get("action") or "write_pas").strip().lower()
    prod = str(args.get("product") or "MBA Copilot Pro")
    aud = str(args.get("audience") or "Modern Business Owners")
    prob = str(args.get("problem") or "wasting hours on repetitive desktop tasks")
    off = str(args.get("offer") or "1-click autonomous execution with local privacy")

    if action == "write_pas":
        return _write_pas(prod, aud, prob, off)
    if action == "write_aida":
        return _write_aida(prod, aud, prob, off)
    if action == "cold_email_sequence":
        return _cold_email_sequence(prod, aud, prob, off)
    if action in ("cro_audit", "cro"):
        return _cro_audit(prod, url=str(args.get("url") or ""))
    if action in ("positioning", "canvas"):
        return _positioning_canvas(prod, aud, prob, off)
    if action in ("ab_test", "experiments"):
        return _ab_test_matrix(prod)
    if action == "ad_copy":
        return _write_pas(prod, aud, prob, off) + "\n\n" + _write_aida(prod, aud, prob, off)
    return _write_pas(prod, aud, prob, off)


def register():
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run,
    }


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'marketing_suite',
    'description': 'Professional Growth & Marketing Suite (marketingskills) — craft conversion copy (PAS, AIDA, BAB), build positioning canvases, generate cold email s...',
    'color': '#E11D48',
    'emoji': '📣',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'product', 'audience', 'problem', 'offer', 'url', 'build', 'generate'],
}
