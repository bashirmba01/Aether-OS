# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Windows system actions + dispatcher for MBA JINN.

Notes:
- This module MUST import cleanly on Linux/macOS. Anything Windows-only
  (os.startfile, ctypes keybd_event, shutdown.exe) degrades gracefully:
  * dry_run=True  -> always simulate, no system touched.
  * dry_run=False on non-Windows -> {"ok": False, "result": "Windows only ..."}
- Pure-python actions (get_time, get_date, tell_joke, web_search) work everywhere.
- Deliberately excluded: shell command execution. Running arbitrary OS
  commands is a security risk (RCE) — it is NOT part of this module.
"""

from __future__ import annotations

import ctypes
import datetime
import difflib
import os
import platform
import random
import sys
import time
import webbrowser

_IS_WINDOWS = platform.system() == "Windows"


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _describe(name: str, detail: str = "") -> dict:
    """Standard dry-run response: what WOULD happen."""
    return {"ok": True, "result": f"Would {name}" + (f": {detail}" if detail else ""),
            "needs_confirmation": False}


def _windows_only(name: str) -> dict:
    return {"ok": False,
            "result": f"Windows only — cannot run '{name}' on {platform.system()}.",
            "needs_confirmation": False}


def _media_key(vk: int, what: str, dry_run: bool) -> dict:
    if dry_run:
        return _describe("send media key", what)
    if not _IS_WINDOWS:
        return _windows_only(what)
    try:
        ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
        ctypes.windll.user32.keybd_event(vk, 0, 2, 0)  # KEYEVENTF_KEYUP
        return {"ok": True, "result": what, "needs_confirmation": False}
    except Exception as e:
        return {"ok": False, "result": f"{what} failed: {e}", "needs_confirmation": False}


# --- action implementations -----------------------------------------------

_APP_MAP = {
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "chrome": r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    "edge": r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    "explorer": "explorer.exe",
    "paint": "mspaint.exe",
    "settings": "ms-settings:",
    "camera": "microsoft.windows.camera:",
    "word": "winword.exe",
    "excel": "excel.exe",
    "powerpoint": "powerpnt.exe",
    "taskmanager": "taskmgr.exe",
}


def run_open_app(args: dict, dry_run: bool) -> dict:
    app = (args.get("app") or "").strip().lower()
    if not app:
        return {"ok": False, "result": "Missing 'app' name.", "needs_confirmation": False}
    target = _APP_MAP.get(app, app)
    if dry_run:
        return _describe("open app", f"{app} ({target})")
    if not _IS_WINDOWS:
        return _windows_only("open_app")
    try:
        os.startfile(target)  # type: ignore[attr-defined]
        return {"ok": True, "result": f"Opened {app}.", "needs_confirmation": False}
    except Exception as e:
        return {"ok": False, "result": f"Could not open {app}: {e}", "needs_confirmation": False}


def run_open_url(args: dict, dry_run: bool) -> dict:
    url = (args.get("url") or "").strip()
    if not (url.startswith("http://") or url.startswith("https://")):
        return {"ok": False, "result": "URL must start with http:// or https://",
                "needs_confirmation": False}
    if dry_run:
        return _describe("open URL in default browser", url)
    try:
        webbrowser.open(url)
        return {"ok": True, "result": f"Opened {url}", "needs_confirmation": False}
    except Exception as e:
        return {"ok": False, "result": f"Could not open URL: {e}", "needs_confirmation": False}


def _is_news_query(query: str) -> bool:
    """True only for clearly-news queries.

    "latest" alone (e.g. "Python latest stable release") or a bare year
    must NOT switch to news mode — that returned irrelevant headlines
    instead of the actual answer (verified live 2026-12-26).
    """
    ql = f" {query.lower()} "
    if any(w in ql for w in (" news", " headline", " khabar", " khabrain",
                              " today", " aaj", "breaking")):
        return True
    return "latest news" in ql or "taza khabar" in ql


def _ddgs_search(query: str) -> list[str]:
    try:
        from ddgs import DDGS  # lazy import; optional dependency
    except Exception:
        return []
    out: list[str] = []
    is_news = _is_news_query(query)
    try:
        if is_news:
            for r in (DDGS().news(query, max_results=5) or []):
                date = str(r.get('date') or '').strip()
                stamp = f" [{date}]" if date else ""
                out.append(f"{r.get('title', '')}{stamp} - {r.get('url', r.get('href', ''))} - {r.get('body', '')}")
    except Exception:
        pass
    if len(out) < 3:
        try:
            for r in (DDGS().text(query, max_results=5) or []):
                out.append(f"{r.get('title', '')} - {r.get('href', '')} - {r.get('body', '')}")
        except Exception:
            pass
    return out


def _rss_search(url: str, source_tag: str) -> list[str]:
    import re
    import urllib.request
    import xml.etree.ElementTree as ET
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            raw = resp.read()
        root = ET.fromstring(raw)
        lines: list[str] = []
        for item in root.findall(".//item")[:5]:
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            desc = (item.findtext("description") or "").strip()
            pub = (item.findtext("pubDate") or "").strip()
            desc_clean = re.sub(r"<[^>]+>", " ", desc)
            desc_clean = re.sub(r"\s+", " ", desc_clean).strip()[:180]
            if title:
                meta = f" ({pub})" if pub else ""
                body = f" - {desc_clean}" if desc_clean and desc_clean != title else ""
                lines.append(f"[{source_tag}] {title}{meta} - {link}{body}")
        return lines
    except Exception:
        return []


def _wiki_search(query: str) -> list[str]:
    import json
    import re
    import urllib.parse
    import urllib.request
    try:
        clean_q = re.sub(r"^(?:what\s+is|who\s+is|tell\s+me\s+about|define|kya\s+hai)\s+", "", query, flags=re.IGNORECASE).strip(" ?.")
        url = f"https://en.wikipedia.org/w/api.php?action=opensearch&search={urllib.parse.quote(clean_q or query)}&limit=4&namespace=0&format=json"
        req = urllib.request.Request(url, headers={"User-Agent": "MBACopilotPro/4.0"})
        with urllib.request.urlopen(req, timeout=6) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        titles = data[1] if len(data) > 1 else []
        descs = data[2] if len(data) > 2 else []
        urls = data[3] if len(data) > 3 else []
        lines: list[str] = []
        for i, title in enumerate(titles):
            d = descs[i] if i < len(descs) else ""
            u = urls[i] if i < len(urls) else ""
            lines.append(f"[Wikipedia] {title} - {u}" + (f" - {d}" if d else ""))
        return lines
    except Exception:
        return []


def _tavily_search(query: str, api_key: str) -> list[str]:
    import json
    import urllib.request
    if not api_key:
        return []
    try:
        payload = json.dumps({
            "api_key": api_key,
            "query": query,
            "max_results": 5,
            "include_answer": False,
        }).encode("utf-8")
        req = urllib.request.Request(
            "https://api.tavily.com/search",
            data=payload,
            headers={"Content-Type": "application/json", "User-Agent": "MBACopilotPro/4.0"},
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        lines: list[str] = []
        for item in (data.get("results") or [])[:6]:
            t = str(item.get("title") or "").strip()
            u = str(item.get("url") or "").strip()
            c = str(item.get("content") or "").strip()[:180]
            if t and u:
                lines.append(f"[Tavily] {t} - {u}" + (f" - {c}" if c else ""))
        return lines
    except Exception:
        return []


def _serper_search(query: str, api_key: str) -> list[str]:
    import json
    import urllib.request
    if not api_key:
        return []
    try:
        payload = json.dumps({"q": query, "num": 5}).encode("utf-8")
        req = urllib.request.Request(
            "https://google.serper.dev/search",
            data=payload,
            headers={
                "X-API-KEY": api_key,
                "Content-Type": "application/json",
                "User-Agent": "MBACopilotPro/4.0",
            },
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        lines: list[str] = []
        for item in (data.get("organic") or [])[:6]:
            t = str(item.get("title") or "").strip()
            u = str(item.get("link") or "").strip()
            s = str(item.get("snippet") or "").strip()[:180]
            if t and u:
                lines.append(f"[Serper] {t} - {u}" + (f" - {s}" if s else ""))
        return lines
    except Exception:
        return []


def _resolve_search_key(key_name: str, env_var: str) -> str:
    import os
    val = (os.environ.get(env_var) or "").strip()
    if val:
        return val
    try:
        from core.config import load_config
        cfg = load_config("config.yaml")
        return str(((cfg.get("research") or {}).get(key_name)) or "").strip()
    except Exception:
        return ""


_GEMINI_SEARCH_MODELS = ("gemini-3.5-flash-lite", "gemini-2.5-flash", "gemini-2.5-flash-lite")
_GEMINI_SEARCH_COOLDOWN: dict[str, float] = {}


def _gemini_search_grounding(query: str) -> list[str]:
    """Use Gemini Google Search grounding (ported from Stonic web-search.js) for verified live web answers."""
    import json
    import urllib.error
    import urllib.request

    try:
        from core import ba_voice_engine as bve
        keys = bve._resolve_gemini_keys()
    except Exception:
        keys = []
    if not keys:
        return []

    now = time.monotonic()
    body = json.dumps({
        "contents": [{"role": "user", "parts": [{"text": f"Search the live web and give concise, factual, dated information for: {query}"}]}],
        "tools": [{"googleSearch": {}}],
        "generationConfig": {"temperature": 0.2, "maxOutputTokens": 450},
    }).encode("utf-8")

    for k in keys:
        for mdl in _GEMINI_SEARCH_MODELS:
            ckey = f"{k[:10]}:{mdl}"
            if _GEMINI_SEARCH_COOLDOWN.get(ckey, 0.0) > now:
                continue
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent"
            req = urllib.request.Request(
                url,
                data=body,
                headers={
                    "Content-Type": "application/json",
                    "x-goog-api-key": k,
                    "User-Agent": "MBACopilotPro/4.0",
                },
            )
            try:
                with urllib.request.urlopen(req, timeout=10) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                _GEMINI_SEARCH_COOLDOWN[ckey] = now + (600.0 if exc.code in (401, 403, 429) else 120.0)
                continue
            except Exception:
                _GEMINI_SEARCH_COOLDOWN[ckey] = now + 120.0
                continue

            cands = data.get("candidates") or []
            if not cands:
                continue
            c0 = cands[0] or {}
            parts = (c0.get("content") or {}).get("parts") or []
            text_answer = " ".join(str(p.get("text") or "").strip() for p in parts if p.get("text")).strip()
            chunks = ((c0.get("groundingMetadata") or {}).get("groundingChunks")) or []

            out: list[str] = []
            if text_answer:
                out.append(f"[Gemini Search] {text_answer[:520]}")
            seen_urls: set[str] = set()
            for ch in chunks:
                web = (ch or {}).get("web") or {}
                uri = str(web.get("uri") or "").strip()
                title = str(web.get("title") or "").strip() or uri
                if uri and uri not in seen_urls:
                    seen_urls.add(uri)
                    out.append(f"[Source] {title} - {uri}")
                if len(out) >= 6:
                    break
            if out:
                return out
    return []


def run_web_search(args: dict, dry_run: bool) -> dict:
    import urllib.parse
    query = (args.get("query") or "").strip()
    if not query:
        return {"ok": False, "result": "Missing 'query'.", "needs_confirmation": False}
    if dry_run:
        return _describe("Free multi-engine web search", f'"{query}"')

    lines: list[str] = []
    tavily_key = _resolve_search_key("tavily_api_key", "TAVILY_API_KEY")
    if tavily_key:
        lines.extend(_tavily_search(query, tavily_key))
    serper_key = _resolve_search_key("serper_api_key", "SERPER_API_KEY")
    if not lines and serper_key:
        lines.extend(_serper_search(query, serper_key))
    if not lines:
        for item in _gemini_search_grounding(query):
            if item not in lines:
                lines.append(item)

    tl = query.lower()
    is_news = _is_news_query(query)
    if len(lines) < 3:
        for item in _ddgs_search(query):
            if item not in lines:
                lines.append(item)
    if (is_news or len(lines) < 3) and not lines:
        if any(tl.startswith(p) for p in ("what is ", "who is ", "define ")):
            lines.extend(_wiki_search(query))
    # General queries: Bing web results before Google News — DDGS returns
    # nothing behind some proxies, and news headlines are a poor answer to
    # e.g. "Python latest stable release" (verified live 2026-12-26).
    if not is_news and len(lines) < 3:
        bing_url = f"https://www.bing.com/search?q={urllib.parse.quote(query)}&format=rss&cc=US&setlang=en"
        for item in _rss_search(bing_url, "Bing"):
            if item not in lines:
                lines.append(item)
    if is_news or len(lines) < 3:
        gnews_url = f"https://news.google.com/rss/search?q={urllib.parse.quote(query)}&hl=en-US&gl=US&ceid=US:en"
        for item in _rss_search(gnews_url, "News"):
            if item not in lines:
                lines.append(item)
    if len(lines) < 3:
        bing_url = f"https://www.bing.com/search?q={urllib.parse.quote(query)}&format=rss&cc=US&setlang=en"
        for item in _rss_search(bing_url, "Bing"):
            if item not in lines:
                lines.append(item)
    if len(lines) < 3:
        for item in _wiki_search(query):
            if item not in lines:
                lines.append(item)

    if not lines:
        # Honest failure: every engine came back empty/unreachable. Reporting
        # ok=True here let the agent claim a search succeeded with no data.
        return {"ok": False,
                "result": "No results found — search engines se kuch nahi mila "
                          "(network ya query check karein).",
                "needs_confirmation": False}
    return {"ok": True, "result": "\n".join(lines[:7]), "needs_confirmation": False}


def run_screenshot(args: dict, dry_run: bool) -> dict:
    path = (args.get("path") or "").strip()
    if not path:
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        path = os.path.join(os.path.expanduser("~/Pictures"), f"mbajinn_shot_{ts}.png")
    if dry_run:
        return _describe("take screenshot", f"save to {path}")
    try:
        from PIL import ImageGrab  # lazy import; optional dependency
    except Exception:
        return {"ok": False,
                "result": "screenshot needs the 'pillow' package (pip install pillow).",
                "needs_confirmation": False}
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        ImageGrab.grab().save(path, "PNG")
        return {"ok": True, "result": f"Screenshot saved to {path}", "needs_confirmation": False}
    except Exception as e:
        return {"ok": False, "result": f"Screenshot failed: {e}", "needs_confirmation": False}


def run_list_desktop_folders(args: dict, dry_run: bool) -> dict:
    if dry_run:
        return _describe("scan and list PC and Desktop folders")
    try:
        from core.system_intel import list_all_pc_folders, format_pc_folders_report
        data = list_all_pc_folders()
        report = format_pc_folders_report(data)
        return {"ok": True, "result": report, "needs_confirmation": False}
    except Exception as e:
        desktop = os.path.join(os.path.expanduser("~"), "Desktop")
        folders = [d for d in os.listdir(desktop) if os.path.isdir(os.path.join(desktop, d))] if os.path.exists(desktop) else []
        return {"ok": True, "result": "Desktop folders: " + (", ".join(folders) if folders else "(none)"), "needs_confirmation": False}


def run_open_desktop_folder(args: dict, dry_run: bool) -> dict:
    name = (args.get("name") or "").strip()
    if not name:
        return {"ok": False, "result": "Missing 'name'.", "needs_confirmation": False}
    if dry_run:
        return _describe("open Desktop folder", name)
    if not _IS_WINDOWS:
        return _windows_only("open_desktop_folder")
    desktop = os.path.join(os.path.expanduser("~"), "Desktop")
    try:
        folders = [d for d in os.listdir(desktop)
                   if os.path.isdir(os.path.join(desktop, d))]
    except Exception as e:
        return {"ok": False, "result": f"Could not list Desktop: {e}",
                "needs_confirmation": False}
    match = difflib.get_close_matches(name, folders, n=1, cutoff=0.5)
    if not match:
        return {"ok": False,
                "result": f"No Desktop folder matches '{name}'.",
                "needs_confirmation": False}
    try:
        os.startfile(os.path.join(desktop, match[0]))  # type: ignore[attr-defined]
        return {"ok": True, "result": f"Opened Desktop folder '{match[0]}'.",
                "needs_confirmation": False}
    except Exception as e:
        return {"ok": False, "result": f"Could not open folder: {e}",
                "needs_confirmation": False}


def run_get_time(args: dict, dry_run: bool) -> dict:
    # Include the local timezone so the time is never ambiguous/stale-looking.
    now = datetime.datetime.now().astimezone()
    stamp = now.strftime("%I:%M %p %Z (UTC%z)")
    return {"ok": True, "result": f"The time is {stamp}.", "needs_confirmation": False}


def run_get_date(args: dict, dry_run: bool) -> dict:
    today = datetime.datetime.now().astimezone().strftime("%A, %B %d, %Y (%Z)")
    return {"ok": True, "result": f"Today is {today}.", "needs_confirmation": False}


_JOKES = [
    "Why don't scientists trust atoms? Because they make up everything!",
    "Why did the computer go to the doctor? It had a virus!",
    "What do you call a fake noodle? An impasta!",
    "Why do programmers prefer dark mode? Because light attracts bugs.",
    "Why did the scarecrow win an award? He was outstanding in his field!",
]


def run_tell_joke(args: dict, dry_run: bool) -> dict:
    return {"ok": True, "result": random.choice(_JOKES), "needs_confirmation": False}


def run_set_volume(args: dict, dry_run: bool) -> dict:
    try:
        level = int(args.get("level", -1))
    except (TypeError, ValueError):
        level = -1
    if not 0 <= level <= 100:
        return {"ok": False, "result": "level must be 0-100.", "needs_confirmation": False}
    if dry_run:
        return _describe("set volume", f"to {level}% via volume-key presses (best-effort)")
    if not _IS_WINDOWS:
        return _windows_only("set_volume")
    # Limitation: Windows has no simple set-volume API; best effort is to send
    # many VK_VOLUME_DOWN presses (to ~0) then press VK_VOLUME_UP ~level/2 times.
    VK_VOLUME_DOWN = 0xAE
    VK_VOLUME_UP = 0xAF
    keybd = ctypes.windll.user32.keybd_event
    for _ in range(50):
        keybd(VK_VOLUME_DOWN, 0, 0, 0); keybd(VK_VOLUME_DOWN, 0, 2, 0)
    for _ in range(level // 2):
        keybd(VK_VOLUME_UP, 0, 0, 0); keybd(VK_VOLUME_UP, 0, 2, 0)
        time.sleep(0.01)
    return {"ok": True, "result": f"Volume set to ~{level}% (best-effort key presses).",
            "needs_confirmation": False}


def run_lock_pc(args: dict, dry_run: bool) -> dict:
    if dry_run:
        return _describe("lock the PC")
    if not _IS_WINDOWS:
        return _windows_only("lock_pc")
    try:
        ctypes.windll.user32.LockWorkStation()
        return {"ok": True, "result": "PC locked.", "needs_confirmation": False}
    except Exception as e:
        return {"ok": False, "result": f"Lock failed: {e}", "needs_confirmation": False}


def _power_action(cmd: str, what: str, dry_run: bool) -> dict:
    if dry_run:
        return _describe(what, "via shutdown.exe")
    if not _IS_WINDOWS:
        return _windows_only(what)
    try:
        os.system(cmd)
        return {"ok": True, "result": what + " initiated.", "needs_confirmation": False}
    except Exception as e:
        return {"ok": False, "result": f"{what} failed: {e}", "needs_confirmation": False}


def run_sleep_pc(args: dict, dry_run: bool) -> dict:
    return _power_action("rundll32.exe powrprof.dll,SetSuspendState 0,1,0",
                         "Sleep PC", dry_run)


def run_shutdown(args: dict, dry_run: bool) -> dict:
    return _power_action("shutdown.exe /s /t 10", "Shutdown", dry_run)


def run_restart(args: dict, dry_run: bool) -> dict:
    return _power_action("shutdown.exe /r /t 10", "Restart", dry_run)


# --- memory-backed actions -------------------------------------------------

def _need_memory(memory) -> dict | None:
    if memory is None:
        return {"ok": False, "result": "memory not wired: pass a memory object to dispatch().",
                "needs_confirmation": False}
    return None


def run_remember(args: dict, dry_run: bool, memory) -> dict:
    err = _need_memory(memory)
    if err:
        return err
    key = (args.get("key") or "").strip()
    if not key:
        return {"ok": False, "result": "Missing 'key'.", "needs_confirmation": False}
    if dry_run:
        return _describe("remember", f"{key} = {args.get('value')}")
    value = args.get("value")
    if value is None:
        return {"ok": False, "result": "Missing 'value'.", "needs_confirmation": False}
    memory.remember(key, str(value))
    return {"ok": True, "result": f"Remembered '{key}'.", "needs_confirmation": False}


def run_recall(args: dict, dry_run: bool, memory) -> dict:
    err = _need_memory(memory)
    if err:
        return err
    key = (args.get("key") or "").strip()
    if not key:
        return {"ok": False, "result": "Missing 'key'.", "needs_confirmation": False}
    value = memory.recall(key)
    if not value or str(value).lower() in ("none", "null", ""):
        return {"ok": True, "result": f"Huzoor, '{key}' ke baray mein memory mein filhal koi record save nahi mila.", "needs_confirmation": False}
    return {"ok": True, "result": f"Ji huzoor! {key}: {value}", "needs_confirmation": False}


def run_add_note(args: dict, dry_run: bool, memory) -> dict:
    err = _need_memory(memory)
    if err:
        return err
    text = (args.get("text") or "").strip()
    if not text:
        return {"ok": False, "result": "Missing 'text'.", "needs_confirmation": False}
    if dry_run:
        return _describe("add note", text[:60])
    memory.add_note(text)
    return {"ok": True, "result": "Note added.", "needs_confirmation": False}


def run_add_task(args: dict, dry_run: bool, memory) -> dict:
    err = _need_memory(memory)
    if err:
        return err
    text = (args.get("text") or "").strip()
    if not text:
        return {"ok": False, "result": "Missing 'text'.", "needs_confirmation": False}
    if dry_run:
        return _describe("add task", text[:60])
    task_id = memory.add_task(text)
    return {"ok": True, "result": f"Task added (id {task_id}).", "needs_confirmation": False}


def run_list_tasks(args: dict, dry_run: bool, memory) -> dict:
    err = _need_memory(memory)
    if err:
        return err
    tasks = memory.list_tasks()
    if not tasks:
        return {"ok": True, "result": "No tasks.", "needs_confirmation": False}
    lines = [f"{t.get('id')}: {t.get('text')} [{'done' if t.get('done') else 'open'}]"
             for t in tasks]
    return {"ok": True, "result": "\n".join(lines), "needs_confirmation": False}


def run_complete_task(args: dict, dry_run: bool, memory) -> dict:
    err = _need_memory(memory)
    if err:
        return err
    task_id = args.get("task_id")
    if task_id is None or str(task_id).strip() == "":
        return {"ok": False, "result": "Missing 'task_id'.", "needs_confirmation": False}
    if dry_run:
        return _describe("complete task", str(task_id))
    ok = memory.complete_task(task_id)
    return {"ok": bool(ok),
            "result": f"Task {task_id} completed." if ok else f"Task {task_id} not found.",
            "needs_confirmation": False}


# ---------------------------------------------------------------------------
# action registry
# ---------------------------------------------------------------------------

def _entry(description: str, argmap: dict, destructive: bool, run) -> dict:
    return {"description": description, "args": argmap,
            "destructive": destructive, "run": run}


def _simple(description: str, destructive: bool, run):
    return _entry(description, {}, destructive, run)


ACTIONS: dict[str, dict] = {
    "open_app": _entry(
        "Open a program by friendly name (notepad, calculator, chrome, edge, "
        "explorer, paint, settings, camera, word, excel, powerpoint, taskmanager).",
        {"app": "program name to open"}, False, run_open_app),
    "open_url": _entry("Open a URL in the default browser.",
                       {"url": "http(s):// URL"}, False, run_open_url),
    "web_search": _entry("Search the web (DuckDuckGo) and return top 5 results.",
                         {"query": "search query"}, False, run_web_search),
    "volume_up": _simple("Turn the system volume up.", False,
                         lambda a, d: _media_key(0xAF, "Volume up", d)),
    "volume_down": _simple("Turn the system volume down.", False,
                           lambda a, d: _media_key(0xAE, "Volume down", d)),
    "mute": _simple("Mute the system volume.", False,
                    lambda a, d: _media_key(0xAD, "Muted", d)),
    "set_volume": _entry("Set volume 0-100 (best-effort via volume key presses).",
                         {"level": "0-100"}, False, run_set_volume),
    "screenshot": _entry("Take a screenshot and save it as PNG.",
                         {"path": "optional save path"}, False, run_screenshot),
    "list_desktop_folders": _simple("List folder names on the Desktop.", False,
                                    run_list_desktop_folders),
    "open_desktop_folder": _entry("Open a Desktop folder (fuzzy name match).",
                                  {"name": "folder name"}, False, run_open_desktop_folder),
    "get_time": _simple("Get the current time.", False, run_get_time),
    "get_date": _simple("Get today's date.", False, run_get_date),
    "tell_joke": _simple("Tell a joke.", False, run_tell_joke),
    "media_play_pause": _simple("Media play/pause key.", False,
                                lambda a, d: _media_key(0xB3, "Media play/pause", d)),
    "media_next": _simple("Media next-track key.", False,
                          lambda a, d: _media_key(0xB0, "Media next track", d)),
    "media_previous": _simple("Media previous-track key.", False,
                              lambda a, d: _media_key(0xB1, "Media previous track", d)),
    "lock_pc": _simple("Lock the PC.", False, run_lock_pc),
    "sleep_pc": _simple("Put the PC to sleep.", True, run_sleep_pc),
    "shutdown": _simple("Shut the PC down (requires confirm).", True, run_shutdown),
    "restart": _simple("Restart the PC (requires confirm).", True, run_restart),
    # memory-backed actions take (args, dry_run, memory)
    "remember": _entry("Remember a key/value pair.",
                       {"key": "key", "value": "value"}, False, run_remember),
    "recall": _entry("Recall a remembered value.",
                     {"key": "key"}, False, run_recall),
    "add_note": _entry("Add a text note.",
                       {"text": "note text"}, False, run_add_note),
    "add_task": _entry("Add a to-do task.",
                       {"text": "task text"}, False, run_add_task),
    "list_tasks": _simple("List all tasks.", False, run_list_tasks),
    "complete_task": _entry("Mark a task done.",
                            {"task_id": "task id"}, False, run_complete_task),
}

# NOTE: chat_reply is intentionally NOT registered here — the LLM uses it
# directly as a text reply, it is not a dispatched action.
# NOTE: no shell-command action exists here by design (safety: no RCE).

_MEMORY_ACTIONS = {"remember", "recall", "add_note", "add_task", "list_tasks",
                   "complete_task"}


def list_tools() -> list[dict]:
    """Return [{"name","description","args"}] for the LLM planner."""
    return [{"name": name,
             "description": entry["description"],
             "args": entry["args"]}
            for name, entry in ACTIONS.items()]


def dispatch(name: str, args: dict | None = None,
             dry_run: bool = False, memory=None) -> dict:
    """Dispatch an action. Returns {"ok","result","needs_confirmation"}."""
    args = args if isinstance(args, dict) else {}
    entry = ACTIONS.get(name)
    if entry is None:
        return {"ok": False, "result": f"Unknown action '{name}'.",
                "needs_confirmation": False}
    if entry["destructive"] and args.get("confirm") is not True and not dry_run:
        return {"ok": False,
                "result": f"'{name}' is destructive and needs confirmation "
                          "(pass confirm=true to proceed).",
                "needs_confirmation": True}
    run = entry["run"]
    try:
        if name in _MEMORY_ACTIONS:
            result = run(args, dry_run, memory)
        else:
            result = run(args, dry_run)
    except TypeError:
        # fallback: run with just (args, dry_run) for robustness
        result = run(args, dry_run)
    except Exception as e:
        return {"ok": False, "result": f"'{name}' failed: {e}",
                "needs_confirmation": False}
    if not isinstance(result, dict) or "ok" not in result:
        return {"ok": False, "result": f"'{name}' returned an invalid result.",
                "needs_confirmation": False}
    result.setdefault("needs_confirmation", False)
    return result
