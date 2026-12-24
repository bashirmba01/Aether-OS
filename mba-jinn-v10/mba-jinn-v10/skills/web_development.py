# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Phase 3 (v11) skill — agency-agents format (SKILL_FRONTMATTER + companion .md).
Offline-first: plans, starter pages, components and the launch checklist are
all generated locally. Nothing is deployed — there is no deploy action and
no invented live URL; deployment is a checklist item for the user.
"""

from __future__ import annotations

import html as _html
import json

SKILL_META = {
    "name": 'web_development',
    "description": 'Plan a site or app, generate a starter HTML/CSS/JS page or component, and a launch checklist.',
    "args": {'action': 'plan | starter | component | checklist', 'name': 'Site/app name', 'kind': 'landing | blog | store | portfolio | app', 'pages': 'Comma-separated page names', 'component': 'hero | navbar | pricing | faq | contact-form'},
}

_STACKS = {
    "landing": "Single static HTML/CSS/JS page (no framework needed); host free on Cloudflare Pages or Netlify.",
    "blog": "Static site (HTML + a small JS post list); host free on Cloudflare Pages; add an RSS feed later.",
    "store": "Static storefront + a payment link (Stripe Payment Links) — no cart backend until sales justify one.",
    "portfolio": "Single static page with project cards; host free on Cloudflare Pages.",
    "app": "HTML/CSS/JS front end + a small Python/Node API only if logins or payments are needed; start static.",
}

_LAUNCH_CHECKLIST = [
    "Content: every page has real text — no lorem ipsum, no placeholder images.",
    "Title + meta description on every page (<= 60 / <= 160 chars).",
    "Mobile check: nav, hero and forms usable at 360px wide.",
    "Images compressed; every <img> has alt text.",
    "Forms: test one real submission end to end.",
    "Links: click every link — no 404s, no dead buttons.",
    "Favicon + social preview (og:title / og:image) set.",
    "Analytics added only after the user approves it.",
    "Deploy: upload the files to the host of your choice and open the live URL yourself.",
    "After launch: check the live site on a phone, not just on desktop.",
]

_COMPONENTS = {
    "hero": """<section class="hero">
  <h1>{name} — built for you</h1>
  <p>One clear promise, in one sentence. No jargon.</p>
  <a class="btn" href="#start">Get started</a>
</section>""",
    "navbar": """<header class="nav">
  <a class="logo" href="/">{name}</a>
  <nav><a href="#features">Features</a><a href="#pricing">Pricing</a><a href="#contact">Contact</a></nav>
</header>""",
    "pricing": """<section id="pricing" class="pricing">
  <div class="plan"><h3>Starter</h3><p class="price">$0</p><p>Try the basics.</p></div>
  <div class="plan featured"><h3>Pro</h3><p class="price">$9/mo</p><p>Everything, unlimited.</p></div>
  <div class="plan"><h3>Team</h3><p class="price">Contact us</p><p>For growing teams.</p></div>
</section>
<!-- NOTE: prices above are placeholders — replace with your real prices. -->""",
    "faq": """<section class="faq">
  <details><summary>What does it do?</summary><p>Answer in one or two plain sentences.</p></details>
  <details><summary>How much does it cost?</summary><p>State the real price — no hidden fees.</p></details>
</section>""",
    "contact-form": """<form class="contact" action="#" method="post">
  <label>Name <input name="name" required></label>
  <label>Email <input name="email" type="email" required></label>
  <label>Message <textarea name="message" required></textarea></label>
  <button type="submit">Send</button>
</form>
<!-- NOTE: this form has no backend yet — wire it to your own endpoint before launch. -->""",
}


def _pages(raw) -> list:
    if isinstance(raw, list):
        pages = [str(p).strip() for p in raw]
    else:
        pages = [p.strip() for p in str(raw or "").split(",")]
    pages = [p for p in pages if p]
    return pages or ["Home"]


def build_site_plan(name: str, kind: str, pages: list) -> dict:
    """Offline site plan: structure, pages, stack, file tree."""
    kind = (kind or "landing").strip().lower()
    if kind not in _STACKS:
        kind = "landing"
    name = str(name or "").strip() or "My Site"
    pages = list(pages) or ["Home"]
    tree = ["index.html", "styles.css", "app.js"]
    for p in pages[1:]:
        slug = "".join(c.lower() if c.isalnum() else "-" for c in p).strip("-") or "page"
        tree.append(f"{slug}.html")
    return {"name": name, "kind": kind, "pages": pages, "stack": _STACKS[kind],
            "files": tree}


def build_starter_html(name: str, kind: str, pages: list) -> str:
    """Self-contained starter page: inline CSS/JS, no fetched resources."""
    plan = build_site_plan(name, kind, pages)
    safe = _html.escape(plan["name"])
    nav = " ".join(f'<a href="#{p.lower().replace(" ", "-")}">{_html.escape(p)}</a>'
                   for p in plan["pages"])
    sections = "\n".join(
        f'  <section id="{p.lower().replace(" ", "-")}"><h2>{_html.escape(p)}</h2>'
        f"<p>Write the real content for { _html.escape(p)} here.</p></section>"
        for p in plan["pages"])
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{safe}</title>
<meta name="description" content="{safe} — {plan["kind"]} site. Replace this description before launch.">
<style>
  * {{ box-sizing: border-box; }} body {{ font-family: system-ui, sans-serif; margin: 0; color: #111; }}
  header {{ display: flex; justify-content: space-between; padding: 1rem; border-bottom: 1px solid #ddd; }}
  nav a {{ margin-left: 1rem; color: #111; text-decoration: none; }}
  .hero {{ padding: 4rem 1rem; text-align: center; background: #f4f4f5; }}
  .btn {{ display: inline-block; padding: .6rem 1.2rem; background: #111; color: #fff; border-radius: 6px; text-decoration: none; }}
  section {{ padding: 2rem 1rem; max-width: 720px; margin: auto; }}
</style>
</head>
<body>
<header><strong>{safe}</strong><nav>{nav}</nav></header>
<section class="hero"><h1>{safe}</h1><p>One clear promise, in one sentence.</p>
<a class="btn" href="#start">Get started</a></section>
{sections}
<footer style="text-align:center;padding:2rem;color:#666">&copy; <span id="year"></span> {safe}</footer>
<script>document.getElementById('year').textContent = new Date().getFullYear();</script>
</body>
</html>
<!-- Starter generated offline by MBA Jinn web_development. No deploy was made. -->"""


def build_component(component: str, name: str) -> str:
    key = (component or "hero").strip().lower()
    if key not in _COMPONENTS:
        return (f"Unknown component '{component}'. Choose one: "
                + ", ".join(sorted(_COMPONENTS)))
    return _COMPONENTS[key].format(name=_html.escape(str(name or "My Site")))


def _plan_text(plan: dict) -> str:
    lines = [f"Site plan: {plan['name']} ({plan['kind']})", "",
             "Pages: " + ", ".join(plan["pages"]),
             f"Stack: {plan['stack']}", "",
             "Files:"]
    lines += [f"  - {f}" for f in plan["files"]]
    lines.append("\nNext: action='starter' generates the first HTML page; "
                 "action='checklist' gives the launch checklist.")
    return "\n".join(lines)


def _run(args: dict) -> str:
    args = args or {}
    action = str(args.get("action") or "plan").strip().lower()
    name = str(args.get("name") or "")
    kind = str(args.get("kind") or "landing")
    pages = _pages(args.get("pages"))
    if action == "starter":
        return build_starter_html(name, kind, pages)
    if action == "component":
        return build_component(str(args.get("component") or "hero"), name)
    if action == "checklist":
        return "Launch checklist:\n" + "\n".join(
            f"{i}. {c}" for i, c in enumerate(_LAUNCH_CHECKLIST, 1))
    return _plan_text(build_site_plan(name, kind, pages))


def register() -> dict:
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run,
    }


SKILL_FRONTMATTER = {
    'name': 'web_development',
    'description': 'Plan a site or app, generate a starter HTML/CSS/JS page or component, and a launch checklist.',
    'color': '#6366F1',
    'emoji': '💻',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'name', 'kind', 'pages', 'component'],
}
