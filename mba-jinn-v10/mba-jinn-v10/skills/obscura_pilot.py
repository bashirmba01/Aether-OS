# MBA JINN / COPILOT PRO SKILL — Obscura Multi-Task Headless Browser
"""Thin dispatcher for `core.obscura_browser` (~30 MB RAM Rust+V8 multi-task engine)."""
from __future__ import annotations

import json

SKILL_META = {
    "name": "obscura_pilot",
    "description": (
        "Lightweight Rust+V8 headless browser (~30 MB RAM) for fast multi-task web fetching, "
        "parallel multi-URL scraping, JS rendering, screenshots, and CDP worker daemon. "
        "Actions: 'status', 'install', 'fetch', 'scrape_parallel', 'screenshot', 'serve_start', 'serve_stop'."
    ),
    "args": {
        "action": "status | install | fetch | scrape_parallel | screenshot | serve_start | serve_stop",
        "url": "(fetch | screenshot) target webpage URL",
        "urls": "(scrape_parallel) comma/newline-separated URLs or list",
        "mode": "(fetch) markdown | text | links | html | assets (default markdown)",
        "eval_js": "(fetch | scrape_parallel) JavaScript expression to run in page V8",
        "concurrency": "(scrape_parallel) parallel workers 1-25 (default 8)",
        "workers": "(serve_start) CDP worker processes 1-16 (default 2)",
        "port": "(serve_start) CDP port (default 9222)",
        "proxy": "(optional) http/socks5 proxy URL",
    },
}


def _run(args: dict) -> str:
    from core import obscura_browser as ob

    args = args or {}
    action = (args.get("action") or "status").strip().lower()

    if action == "status":
        return json.dumps(ob.get_daemon().status(), ensure_ascii=False, indent=2)

    if action == "install":
        res = ob.install_obscura(force=bool(args.get("force")))
        return json.dumps(res, ensure_ascii=False, indent=2)

    if action == "fetch":
        url = str(args.get("url") or "").strip()
        mode = str(args.get("mode") or "markdown").strip().lower()
        res = ob.fetch_page(
            url,
            dump=mode,
            eval_js=str(args.get("eval_js") or ""),
            proxy=str(args.get("proxy") or ""),
        )
        if not res.get("ok"):
            return f"Obscura fetch failed: {res.get('error')}"
        return (
            f"Obscura Fetch ({res.get('elapsed_ms')} ms | {res.get('mode')} | {res.get('url')}):\n\n"
            + str(res.get("content") or "")[:7500]
        )

    if action in ("scrape_parallel", "scrape", "batch"):
        urls = args.get("urls") or args.get("url") or ""
        try:
            conc = int(args.get("concurrency") or 8)
        except (TypeError, ValueError):
            conc = 8
        res = ob.scrape_many(
            urls,
            concurrency=conc,
            eval_js=str(args.get("eval_js") or ""),
            proxy=str(args.get("proxy") or ""),
        )
        if not res.get("ok"):
            return f"Obscura parallel scrape failed: {res.get('error')}"
        return (
            f"Obscura Parallel Scrape ({res.get('count')} URLs, concurrency={res.get('concurrency')}, "
            f"{res.get('elapsed_ms')} ms):\n" + str(res.get("raw") or "")[:7500]
        )

    if action == "screenshot":
        url = str(args.get("url") or "").strip()
        res = ob.screenshot_url(url, str(args.get("path") or ""), proxy=str(args.get("proxy") or ""))
        if not res.get("ok"):
            return f"Obscura screenshot failed: {res.get('error')}"
        return f"Obscura screenshot saved at: {res.get('screenshot')} ({res.get('elapsed_ms')} ms)"

    if action == "serve_start":
        try:
            port = int(args.get("port") or 9222)
        except (TypeError, ValueError):
            port = 9222
        try:
            workers = int(args.get("workers") or 2)
        except (TypeError, ValueError):
            workers = 2
        res = ob.get_daemon().start(port=port, workers=workers, proxy=str(args.get("proxy") or ""))
        return json.dumps(res, ensure_ascii=False, indent=2)

    if action == "serve_stop":
        return json.dumps(ob.get_daemon().stop(), ensure_ascii=False, indent=2)

    return "Unknown obscura_pilot action. Use: status, install, fetch, scrape_parallel, screenshot, serve_start, serve_stop."


def register():
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run,
    }


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'obscura_pilot',
    'description': 'Lightweight Rust+V8 headless browser (~30 MB RAM) for fast multi-task web fetching, parallel multi-URL scraping, JS rendering, screenshots, and CDP...',
    'color': '#6366F1',
    'emoji': '🎛️',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'url', 'urls', 'mode', 'eval_js', 'concurrency', 'workers', 'port'],
}
