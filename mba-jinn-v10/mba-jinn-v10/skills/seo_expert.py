# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Phase 3 (v11) skill — agency-agents format (SKILL_FRONTMATTER + companion .md).
SEO orchestrator: runs keyword research -> on-page audit -> content brief ->
internal linking as ONE workflow, delegating each step to the skill that owns
it (openseo_keyword_research, seo_audit, openseo_content_brief,
openseo_internal_linking). Offline-first: the audit step is fully offline;
the DataForSEO steps return DATAFORSEO_NOT_CONFIGURED when no key is set
and never fake live data. `dry_run` shows the exact request each step would
make, with no network call. An injectable `client` (args['client']) is
accepted so tests can run the workflow end to end with a fake client.
"""

from __future__ import annotations

import importlib.util
import json
import os

SKILL_META = {
    "name": 'seo_expert',
    "description": 'SEO orchestrator: keyword research, audit, content brief and internal linking in one workflow.',
    "args": {'action': 'run | dry_run', 'keyword': 'Target keyword', 'url': 'Page URL to audit', 'html': 'Page HTML to audit (offline)', 'urls': 'Comma-separated URLs for internal linking', 'location': 'Location code e.g. 2840', 'language': 'Language e.g. en'},
}

_NOT_CONFIGURED = "DATAFORSEO_NOT_CONFIGURED"

# step, owning skill, DataForSEO method used by its dry_run payload
_STEPS = [
    ("keyword_research", "openseo_keyword_research", "keyword_data"),
    ("audit", "seo_audit", None),
    ("content_brief", "openseo_content_brief", "serp"),
    ("internal_linking", "openseo_internal_linking", "internal_links"),
]


def _load_subskill(name: str):
    """Load a sibling skill module: package import first, file import fallback."""
    try:
        import importlib
        return importlib.import_module(f"skills.{name}")
    except Exception:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), name + ".py")
        spec = importlib.util.spec_from_file_location(f"_seo_expert_sub_{name}", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module


def _step_status(out: str) -> str:
    if _NOT_CONFIGURED in str(out):
        return "not_configured"
    if str(out).startswith(("DRY RUN", "SEO audit")):
        return "ok"
    if "failed" in str(out).lower() or "error" in str(out).lower():
        return "error"
    return "ok"


def run_seo_workflow(params: dict, client=None) -> dict:
    """Run the four-step SEO workflow. No network unless a configured client
    is supplied; without one the DataForSEO steps report not_configured."""
    params = params or {}
    keyword = str(params.get("keyword") or "").strip()
    url = str(params.get("url") or "").strip()
    html = str(params.get("html") or "")
    urls = str(params.get("urls") or "").strip()
    steps = []

    def _call(skill_name, action_args):
        mod = _load_subskill(skill_name)
        args = dict(action_args)
        if client is not None:
            args["client"] = client
        return mod._run(args)

    # 1. Keyword research (DataForSEO).
    if not keyword:
        steps.append({"step": "keyword_research", "skill": "openseo_keyword_research",
                      "status": "skipped", "detail": "No keyword given — pass keyword=."})
    else:
        out = _call("openseo_keyword_research",
                    {"action": "run", "keyword": keyword,
                     "location": params.get("location"), "language": params.get("language")})
        steps.append({"step": "keyword_research", "skill": "openseo_keyword_research",
                      "status": _step_status(out), "detail": str(out)[:800]})

    # 2. On-page audit (offline, needs supplied HTML).
    if not html:
        steps.append({"step": "audit", "skill": "seo_audit", "status": "skipped",
                      "detail": "No HTML supplied — pass html= with the page source to audit it offline."})
    else:
        out = _call("seo_audit", {"action": "audit", "html": html, "url": url})
        steps.append({"step": "audit", "skill": "seo_audit",
                      "status": _step_status(out), "detail": str(out)[:800]})

    # 3. Content brief (DataForSEO SERP).
    if not keyword:
        steps.append({"step": "content_brief", "skill": "openseo_content_brief",
                      "status": "skipped", "detail": "No keyword given — pass keyword=."})
    else:
        out = _call("openseo_content_brief",
                    {"action": "run", "keyword": keyword,
                     "location": params.get("location")})
        steps.append({"step": "content_brief", "skill": "openseo_content_brief",
                      "status": _step_status(out), "detail": str(out)[:800]})

    # 4. Internal linking (DataForSEO; needs a URL list).
    if not urls:
        steps.append({"step": "internal_linking", "skill": "openseo_internal_linking",
                      "status": "skipped",
                      "detail": "No URLs given — pass urls= as a comma-separated list."})
    else:
        out = _call("openseo_internal_linking",
                    {"action": "run", "urls": urls, "keyword": keyword})
        steps.append({"step": "internal_linking", "skill": "openseo_internal_linking",
                      "status": _step_status(out), "detail": str(out)[:800]})

    done = sum(1 for s in steps if s["status"] == "ok")
    missing_key = sum(1 for s in steps if s["status"] == "not_configured")
    skipped = sum(1 for s in steps if s["status"] == "skipped")
    return {"keyword": keyword, "url": url, "steps": steps,
            "summary": {"ok": done, "not_configured": missing_key, "skipped": skipped}}


def _render(report: dict) -> str:
    lines = [f"SEO workflow for '{report['keyword'] or '(no keyword)' }':"]
    for s in report["steps"]:
        lines.append(f"\n[{s['step']}] ({s['skill']}): {s['status']}")
        lines.append("  " + s["detail"].replace("\n", "\n  ")[:600])
    s = report["summary"]
    lines.append(f"\nOverall: {s['ok']}/4 steps done, {s['not_configured']} need a "
                 f"DataForSEO key, {s['skipped']} skipped (missing inputs).")
    if s["not_configured"]:
        lines.append("Set DATAFORSEO_LOGIN and DATAFORSEO_PASSWORD to run the live "
                     "steps — no live data was faked.")
    return "\n".join(lines)


def _dry_run(params: dict) -> str:
    params = params or {}
    keyword = str(params.get("keyword") or "").strip()
    lines = ["SEO workflow DRY RUN (no network, no key used):",
             "Steps, in order:",
             "  1. keyword_research — openseo_keyword_research (DataForSEO keyword_data)",
             "  2. audit — seo_audit (offline, needs html=)",
             "  3. content_brief — openseo_content_brief (DataForSEO serp)",
             "  4. internal_linking — openseo_internal_linking (DataForSEO internal_links)"]
    for step, skill, method in _STEPS:
        if method is None:
            lines.append(f"\n[{step}] {skill}: offline — pass html= to audit; no request is sent.")
            continue
        mod = _load_subskill(skill)
        out = mod._run({"action": "dry_run", "keyword": keyword,
                        "urls": params.get("urls"),
                        "location": params.get("location"),
                        "language": params.get("language")})
        lines.append(f"\n[{step}] {skill} dry-run payload:")
        lines.append(str(out)[:1200])
    return "\n".join(lines)


def _run(args: dict) -> str:
    args = args or {}
    action = str(args.get("action") or "run").strip().lower()
    if action == "dry_run":
        return _dry_run(args)
    report = run_seo_workflow(args, client=args.get("client"))
    return _render(report)


def register() -> dict:
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run,
    }


SKILL_FRONTMATTER = {
    'name': 'seo_expert',
    'description': 'SEO orchestrator: keyword research, audit, content brief and internal linking in one workflow.',
    'color': '#0EA5E9',
    'emoji': '🔍',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'keyword', 'url', 'html', 'urls', 'location', 'language'],
}
