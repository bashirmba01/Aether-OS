"""Unified data-driven router connecting MBA UI SKILL.md & 50 Python skills."""

from __future__ import annotations

import os
import re
import socket
from pathlib import Path
from typing import Any, Callable


def _default_workspace_root() -> str:
    return str(Path(__file__).resolve().parents[2])


def _default_remote_url() -> str:
    ip = "127.0.0.1"
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
    except Exception:
        pass
    return f"http://{ip}:8765/remote"


def _stonic_custom_skills_dir() -> Path:
    docs = Path(os.path.expanduser("~")) / "OneDrive" / "Documents"
    if not docs.exists():
        docs = Path(os.path.expanduser("~")) / "Documents"
    for folder_name in ("MBA Copilot Data", "BA Copilot Data", "Stonic Data"):
        cand = docs / folder_name / "skills" / "custom"
        if cand.is_dir():
            return cand
    return docs / "MBA Copilot Data" / "skills" / "custom"


def _extract_path(text: str) -> str:
    m = re.search(r"([A-Za-z]:\\[^\r\n\"']+)", text)
    if m:
        return m.group(1).strip().rstrip(" ,.;")
    # POSIX absolute / home paths (Linux/macOS installs).
    m = re.search(r"((?:~|/)[^\s\r\n\"']+)", text)
    if m and ("/" in m.group(1)[1:] or m.group(1).startswith("~")):
        return m.group(1).strip().rstrip(" ,.;")
    return ""


_CITY_STOP = ("the", "city", "weather", "mausam", "mosam", "prayer", "namaz",
              "today", "aaj", "auqat", "waqt", "time", "forecast", "report",
              "kya", "hai", "batao", "bata", "mein", "ka", "ki", "ke")


def _extract_city(text: str) -> str:
    tl = text.lower()
    # Roman Urdu possessive first: "Quetta ka mausam", "Lahore ki namaz",
    # "namaz ke auqat Quetta" — the city comes BEFORE ka/ki/ke or after
    # auqat/waqt. The old extractor only looked after prepositions, so
    # "Quetta ka mausam batao" yielded no city (config default silently used).
    for pat in (r"\b([a-z]{3,24})\s+(?:ka|ki|ke)\s+(?:mausam|mosam|weather|namaz|prayer)",
                r"\b(?:auqat|waqt|times?)\s+(?:in\s+|of\s+|for\s+)?([a-z]{3,24})\b",
                r"\b(?:mausam|mosam|weather|namaz)\s+(?:in|of|for|mein)\s+([a-z]{3,24})\b"):
        m = re.search(pat, tl)
        if m and m.group(1) not in _CITY_STOP:
            return m.group(1).capitalize()
    for prep in ("in ", "of ", "for ", "me ", "mein ", "ka ", "ki "):
        m = re.search(rf"{re.escape(prep)}([a-zA-Z]{{3,24}})", tl)
        if m:
            cand = m.group(1).strip()
            if cand not in _CITY_STOP:
                return cand.capitalize()
    return ""


def _args_system_doctor(text: str) -> dict:
    tl = text.lower()
    if "cpu" in tl:
        return {"action": "cpu"}
    if "ram" in tl or "memory" in tl:
        return {"action": "ram"}
    if "disk" in tl or "storage" in tl or "drive" in tl:
        return {"action": "disk"}
    if "process" in tl:
        return {"action": "top_processes"}
    return {"action": "check_all"}


def _args_disk_cleaner(text: str) -> dict:
    tl = text.lower()
    wants_delete = (
        "dry_run=false" in tl
        or "actually delete" in tl
        or ("haan" in tl and "delete" in tl)
        or any(k in tl for k in ("clean temp", "junk files saaf", "saaf karo", "temp files clean", "remove junk"))
    ) and "dry_run=true" not in tl and "scan only" not in tl
    return {"dry_run": "false" if wants_delete else "true"}


def _args_file_organizer(text: str) -> dict:
    tl = text.lower()
    folder = _extract_path(text)
    if not folder:
        if "desktop" in tl:
            folder = os.path.join(os.path.expanduser("~"), "Desktop")
        elif "picture" in tl or "photo" in tl:
            folder = os.path.join(os.path.expanduser("~"), "Pictures")
        elif "document" in tl:
            folder = str(_stonic_custom_skills_dir().parent.parent.parent)
        else:
            folder = os.path.join(os.path.expanduser("~"), "Downloads")
    sim = "true" if any(k in tl for k in ("simulate", "preview", "dry run")) else "false"
    return {"folder": folder, "simulate": sim}


def _args_process_terminator(text: str) -> dict:
    tl = text.lower()
    m = re.search(r"([a-z0-9_.-]+\.exe)", tl)
    name = m.group(1) if m else ""
    if not name:
        for app in ("chrome", "msedge", "edge", "firefox", "brave", "notepad", "calc", "vlc", "code", "node", "discord", "spotify"):
            if app in tl:
                name = "msedge.exe" if app == "edge" else app
                break
    return {"name": name, "force": "true" if "force" in tl else "false"}


def _args_duplicate_finder(text: str) -> dict:
    folder = _extract_path(text) or os.path.join(os.path.expanduser("~"), "Downloads")
    return {"folder": folder, "min_size_kb": 100}


def _args_window_manager(text: str) -> dict:
    tl = text.lower()
    if any(k in tl for k in ("show desktop", "minimize all", "sab minimize")):
        return {"action": "show_desktop"}
    if any(k in tl for k in ("list", "dikhao", "open windows")):
        return {"action": "list"}
    m = re.search(r"(?:focus|bring|samne lao)\s+([a-zA-Z0-9 _.-]+?)(?:\s+(?:to front|window|ko|samne|$))", tl)
    title = m.group(1).strip() if m else ""
    if not title:
        for app in ("chrome", "edge", "brave", "notepad", "clip studio", "code", "explorer"):
            if app in tl:
                title = app
                break
    return {"action": "focus" if title else "list", "title": title}


def _args_clipboard(text: str) -> dict:
    tl = text.lower()
    if "clean" in tl or "format" in tl or "saaf" in tl:
        return {"action": "clean"}
    if "word" in tl or "count" in tl:
        return {"action": "word_count"}
    if tl.startswith("copy ") or "set clipboard" in tl:
        val = re.sub(r"^(?:copy|set clipboard(?: to)?)\s+", "", text.strip(), flags=re.IGNORECASE)
        return {"action": "set", "text": val}
    return {"action": "read"}


def _args_backup(text: str) -> dict:
    tl = text.lower()
    if any(k in tl for k in ("now", "banao", "backup lo", "create backup", "take backup")):
        return {"action": "now"}
    if "list" in tl or "dikhao" in tl:
        return {"action": "list"}
    return {"action": "status"}


def _args_watcher(text: str) -> dict:
    tl = text.lower()
    if "pause" in tl or "band" in tl or "stop" in tl:
        return {"action": "pause"}
    if "resume" in tl or "chalu" in tl or "start" in tl:
        return {"action": "resume"}
    if "recent" in tl or "events" in tl:
        return {"action": "recent", "n": 15}
    return {"action": "status"}


def _args_clip_studio(text: str) -> dict:
    tl = text.lower()
    if any(k in tl for k in ("open", "launch", "start", "chalao")):
        act = "launch"
    elif any(k in tl for k in ("backup", "recover", "celsys")):
        act = "backup_path"
    elif any(k in tl for k in ("shortcut", "hotkey", "brush", "key")):
        act = "shortcuts"
    else:
        act = "presets"
    return {"action": act, "query": text}


def _args_path_only(text: str) -> dict:
    return {"path": _extract_path(text)}


def _args_visual_designer(text: str) -> dict:
    tl = text.lower()
    if "arch" in tl or "topology" in tl:
        act = "render_architecture"
    elif "time" in tl or "roadmap" in tl:
        act = "render_timeline"
    elif "layer" in tl or "stack" in tl:
        act = "render_layers"
    elif "seq" in tl:
        act = "render_sequence"
    elif "quad" in tl or "matrix" in tl:
        act = "render_quadrant"
    else:
        act = "render_flowchart"
    return {"action": act, "title": text[:60]}


def _args_notes_exporter(text: str) -> dict:
    tl = text.lower()
    fmt = "json" if "json" in tl else ("csv" if "csv" in tl else "markdown")
    return {"format": fmt}


def _args_smart_reminder(text: str) -> dict:
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:min|minute|minutes|ghant|hour)", text.lower())
    mins = float(m.group(1)) if m else 5.0
    if m and ("hour" in m.group(0) or "ghant" in m.group(0)):
        mins *= 60
    msg = text
    for sep in (":", "that ", "ke ", "for "):
        parts = re.split(re.escape(sep), text, maxsplit=1, flags=re.IGNORECASE)
        if len(parts) == 2 and parts[1].strip():
            msg = parts[1].strip()
            break
    return {"minutes": mins, "message": msg or text}


def _args_archive(text: str) -> dict:
    tl = text.lower()
    act = "unzip" if any(k in tl for k in ("unzip", "extract", "uncompress")) else "zip"
    return {"action": act, "source": _extract_path(text)}


def _args_qr(text: str) -> dict:
    m = re.search(r"(https?://\S+)", text)
    if m:
        payload = m.group(1)
    else:
        payload = re.sub(r"(?:qr\s*code|generate|banao|ka|link|for|create|make|follow the user'?s qr-generator skill:?)", "", text, flags=re.IGNORECASE).strip(" :-")
    return {"text": payload or _default_remote_url()}


def _args_password(text: str) -> dict:
    tl = text.lower()
    m = re.search(r"\b(\d{1,2})\b", tl)
    length = int(m.group(1)) if m else 16
    p_type = "pin" if "pin" in tl else ("passphrase" if "passphrase" in tl or "memorable" in tl else ("alphanumeric" if "alphanumeric" in tl else "complex"))
    return {"length": length, "type": p_type}


def _args_calc(text: str) -> dict:
    expr = re.sub(r"^(?:.*?\bskill\s*:?\s*)", "", text, flags=re.IGNORECASE)
    expr = re.sub(r"(?:calculate|calc|hisab\s*karo|hisab|evaluate|what\s+is|kitna\s+hota\s+hai|\?)", "", expr, flags=re.IGNORECASE)
    expr = expr.replace("percent of", "* 0.01 *").replace("x", "*").strip()
    return {"expression": expr}


def _args_receipts(text: str) -> dict:
    tl = text.lower()
    if any(k in tl for k in ("darj", "add", "note", "spend", "kharch kiya")):
        m = re.search(r"(\d+(?:\.\d+)?)", tl)
        amt = float(m.group(1)) if m else 0
        return {"action": "add", "amount": amt, "note": text}
    return {"action": "summary", "period": "month" if "month" in tl or "mahin" in tl else "today"}


def _args_translate(text: str) -> dict:
    tl = text.lower()
    target = "ur"
    for lang, code in (("english", "en"), ("urdu", "ur"), ("arabic", "ar"), ("hindi", "hi"), ("chinese", "zh")):
        if lang in tl:
            target = code
            break
    cleaned = re.sub(r"(?:follow the user'?s text-translator skill:?|translate(?:\s+this)?|into\s+\w+|to\s+\w+|ka\s+\w+\s+tarjuma\s*karo|tarjuma\s*karo)", "", text, flags=re.IGNORECASE).strip(" :\"'")
    return {"text": cleaned or text, "target_lang": target}


def _args_network(text: str) -> dict:
    m = re.search(r"((?:[a-z0-9-]+\.)+[a-z]{2,}|\d+\.\d+\.\d+\.\d+)", text.lower())
    return {"host": m.group(1) if m else "8.8.8.8"}


def _args_city(text: str) -> dict:
    return {"city": _extract_city(text)}


def _args_currency(text: str) -> dict:
    aliases = {"dollar": "USD", "dollars": "USD", "usd": "USD", "euro": "EUR",
               "euros": "EUR", "eur": "EUR", "riyal": "SAR", "riyals": "SAR",
               "sar": "SAR", "aed": "AED", "dirham": "AED", "gbp": "GBP",
               "pound": "GBP", "pounds": "GBP", "rupee": "PKR",
               "rupees": "PKR", "pkr": "PKR"}
    # Named currencies must win over the generic 3-letter code: the old
    # pattern matched "dol" out of "100 dollar" -> from_cur="DOL".
    m = re.search(
        r"(\d+(?:\.\d+)?)\s*(dollars?|usd|euros?|eur|riyals?|sar|aed|dirham|"
        r"gbp|pounds?|rupees?|pkr|[a-z]{3})\b", text.lower())
    amt = float(m.group(1)) if m else 1
    from_cur = aliases.get(m.group(2), m.group(2).upper()) if m else "USD"
    to_cur = "USD" if from_cur == "PKR" else "PKR"
    m2 = re.search(
        r"\b(?:to|in|mein)\s+(dollars?|usd|euros?|eur|riyals?|sar|aed|dirham|"
        r"gbp|pounds?|rupees?|pkr|[a-z]{3})\b", text.lower())
    if m2:
        to_cur = aliases.get(m2.group(1), m2.group(1).upper())
    return {"amount": amt, "from_cur": from_cur, "to_cur": to_cur}


def _args_browser(text: str) -> dict:
    m = re.search(r"(https?://\S+)", text)
    if m:
        return {"action": "navigate", "url": m.group(1)}
    if "youtube" in text.lower():
        return {"action": "autoplay_video", "query": text}
    return {"action": "search_web", "query": text}


def _args_git(text: str) -> dict:
    tl = text.lower()
    repo = _extract_path(text) or _default_workspace_root()
    act = "log" if "log" in tl or "commit" in tl else ("branches" if "branch" in tl else ("diff" if "diff" in tl or "changes" in tl else "status"))
    return {"repo_path": repo, "action": act}


def _args_security(text: str) -> dict:
    tl = text.lower()
    p = _extract_path(text)
    if "port" in tl:
        return {"action": "scan_listening_ports"}
    if "process" in tl:
        return {"action": "audit_processes"}
    if "persist" in tl or "startup" in tl:
        return {"action": "audit_persistence"}
    if p or "code review" in tl or "secret scan" in tl or "sast" in tl:
        return {"action": "code_review", "target": p or text}
    if "mitre" in tl:
        return {"action": "mitre_lookup", "target": text}
    m_url = re.search(r"(https?://\S+)", text)
    if m_url or "header" in tl:
        return {"action": "audit_url", "target": m_url.group(1) if m_url else text}
    return {"action": "security_assessment"}


def _args_stats(text: str) -> dict:
    tl = text.lower()
    p = _extract_path(text)
    if p:
        return {"action": "inspect_dataset", "file_path": p}
    if any(k in tl for k in ("arxiv", "pubmed", "crossref", "papers", "literature")):
        q = re.sub(r"(?:search|papers|literature|arxiv|pubmed|crossref|for|on)\s+", "", tl).strip() or text
        return {"action": "search_papers", "query": q}
    nums = re.findall(r"-?\d+(?:\.\d+)?", text)
    return {"action": "stats", "numbers": ", ".join(nums) if nums else "10, 20, 30, 40, 50"}


def _args_code_pilot(text: str) -> dict:
    tl = text.lower()
    p = _extract_path(text)
    if p and os.path.isfile(p):
        return {"action": "read_file", "path": p}
    if p and os.path.isdir(p):
        return {"action": "list_dir", "path": p, "depth": 2}
    if "process" in tl:
        return {"action": "process_status", "name": "python"}
    return {"action": "list_dir", "path": _default_workspace_root(), "depth": 1}


def _args_business(text: str) -> dict:
    return {"question": text}


def _args_youtube_seo(text: str) -> dict:
    return {"action": "latest"}


def _args_image_gen(text: str) -> dict:
    clean = re.sub(
        r"^(?:please\s+)?(?:can\s+you\s+)?(?:generate|create|make|draw|banao|bana\s*do)\s+(?:a\s+|an\s+|me\s+(?:a|an)\s+)?(?:free\s+)?(?:ai\s+)?(?:image|images|picture|photo|tasveer)(?:\s+of|\s+for|\s+about)?\s*",
        "",
        text.strip(),
        flags=re.IGNORECASE,
    ).strip(" :.'\"")
    return {"prompt": clean or text.strip(), "provider": "auto"}


def _args_obscura(text: str) -> dict:
    tl = text.lower()
    urls = re.findall(r"https?://[^\s,'\"\)]+", text, re.IGNORECASE)
    if "install" in tl:
        return {"action": "install"}
    if "stop" in tl and ("serve" in tl or "daemon" in tl or "server" in tl):
        return {"action": "serve_stop"}
    if "serve" in tl or "cdp" in tl or ("start" in tl and "server" in tl):
        wm = re.search(r"(\d+)\s*worker", tl)
        return {"action": "serve_start", "workers": int(wm.group(1)) if wm else 2}
    if "screenshot" in tl and urls:
        return {"action": "screenshot", "url": urls[0]}
    if len(urls) > 1 or any(k in tl for k in ("scrape", "parallel", "batch", "multi")):
        return {"action": "scrape_parallel", "urls": urls or text}
    if urls:
        mode = "html" if "html" in tl else ("links" if "links" in tl else ("text" if "text" in tl else "markdown"))
        return {"action": "fetch", "url": urls[0], "mode": mode}
    return {"action": "status"}


def _args_vision(text: str) -> dict:
    return {"action": "status" if "status" in text.lower() else "describe"}


# (ui_slug, python_skill_name, trigger_keywords, arg_extractor)
SKILL_SPECS: list[tuple[str, str, tuple[str, ...], Callable[[str], dict]]] = [
    ("system-doctor", "system_doctor", ("pc health", "pc ki health", "system doctor", "ram kitni free", "free ram", "cpu usage", "top processes"), _args_system_doctor),
    ("disk-cleaner", "disk_cleaner", ("temp files clean", "temp files scan", "junk files", "disk cleaner", "clean temp"), _args_disk_cleaner),
    ("file-organizer", "file_organizer", ("organize downloads", "downloads organize", "downloads folder organize", "organize folder", "file organizer", "desktop clean karo"), _args_file_organizer),
    ("process-terminator", "process_terminator", ("kill process", "process kill", "terminate process", "hanging process", "close chrome", "chrome close kardo", "close edge", "edge close", "notepad close"), _args_process_terminator),
    ("duplicate-finder", "duplicate_finder", ("duplicate file", "duplicate files", "duplicate scan", "duplicate dhoondo"), _args_duplicate_finder),
    ("window-manager", "window_manager", ("show desktop", "minimize all windows", "open windows list", "list windows", "bring window", "samne lao"), _args_window_manager),
    ("clipboard-manager", "clipboard_manager", ("clipboard par kya", "clipboard clean", "clipboard word count", "read clipboard", "clipboard manager"), _args_clipboard),
    ("audio-device-checker", "audio_device_checker", ("audio device", "mic check karo", "speaker status", "sound devices"), lambda _t: {"action": "list"}),
    ("backup-guard", "backup_guard", ("backup guard", "backup lo", "backup ka haal", "list backups", "backup status"), _args_backup),
    ("computer-watcher", "computer_watcher", ("watcher status", "nazar band karo", "nazar chalu karo", "computer watcher"), _args_watcher),
    ("clip-studio-helper", "clip_studio_helper", ("clip studio", "brush shortcut", "webtoon canvas", "manga canvas", "celsys"), _args_clip_studio),
    ("media-info", "media_info", ("media info", "video duration", "video ki duration", "video resolution", "ffprobe", "image dimensions"), _args_path_only),
    ("visual-designer", "visual_designer", ("draw diagram", "diagram", "architecture map", "flowchart", "blueprint draw", "visual hub"), _args_visual_designer),
    ("synvoice-studio", "synvoice", ("synvoice", "voice credits", "voice studio"), lambda _t: {"action": "info"}),
    ("screen-vision", "vision", ("vision describe", "screen dekho", "screen vision", "vision status"), _args_vision),
    ("computer-use", "computer_use", ("computer use task", "computer-use"), lambda t: {"action": "take_screenshot"}),
    ("pdf-toolkit", "pdf_toolkit", ("pdf toolkit", "pdf parho", "pdf ka text", "count pdf pages", "extract pdf"), lambda t: {"path": _extract_path(t), "max_pages": 5}),
    ("notes-exporter", "notes_exporter", ("notes export", "export notes", "backup notes", "notes markdown"), _args_notes_exporter),
    ("smart-reminder", "smart_reminder", ("reminder lagao", "yaad dilao", "set reminder", "smart reminder"), _args_smart_reminder),
    ("archive-compressor", "archive_compressor", ("zip karo", "unzip", "extract zip", "archive compressor", "compress folder"), _args_archive),
    ("qr-generator", "qr_generator", ("qr code banao", "qr code generate", "generate qr", "qr-generator", "ka qr code"), _args_qr),
    ("password-vault", "password_vault", ("password generate", "strong password", "generate password", "secure pin", "passphrase banao"), _args_password),
    ("smart-calculator", "calculate", ("calculate ", "calc ", "hisab karo", "smart calculator"), _args_calc),
    ("expense-receipts", "receipts", ("kharcha darj", "kharcha dikhao", "receipts summary", "expense receipt", "aaj ka kharcha"), _args_receipts),
    ("text-translator", "text_translator", ("translate ", "tarjuma karo", "text translator"), _args_translate),
    ("network-doctor", "network_doctor", ("network doctor", "network check", "internet speed test", "ping google", "wifi health"), _args_network),
    ("weather-forecast", "weather", ("mausam", "mosam", "ka mausam", "weather in", "weather of", "weather forecast", "aaj ka weather", "weather today", "weather kya", "weather bata", "weather report", "weather update"), _args_city),
    ("prayer-times", "prayer_times", ("namaz", "prayer times", "fajr", "maghrib", "asar", "asr ka waqt"), _args_city),
    ("currency-converter", "convert_currency", ("convert currency", "usd to pkr", "eur to pkr", "sar to pkr", "dollar rate", "kitne rupees"), _args_currency),
    ("browser-pilot", "browser_pilot", ("browser pilot", "navigate to http", "autoplay video"), _args_browser),
    ("obscura-pilot", "obscura_pilot", ("obscura", "parallel scrape", "scrape multiple", "headless fetch"), _args_obscura),
    ("image-generator", "image_generator", ("generate image", "generate a free image", "generate an image", "create image", "create a free image", "create an image", "free image", "free images", "image banao", "tasveer banao", "photo banao", "make an image"), _args_image_gen),
    ("task-scheduler", "scheduler", ("scheduled kaam", "list schedules", "task scheduler", "daily briefing schedule"), lambda _t: {"action": "list"}),
    ("routine-automation", "routines", ("meri routine", "list routines", "suggest routines", "routine automation"), lambda _t: {"action": "list"}),
    ("seo-analyzer", "seo_analyzer", ("seo audit", "seo check", "meta tags", "schema markup", "open seo", "seo analyzer"), lambda t: {"url_or_topic": t}),
    ("youtube-seo", "youtube_seo", ("youtube seo", "youtube tags", "latest youtube video"), _args_youtube_seo),
    ("marketing-suite", "marketing_suite", ("marketing copy", "pas framework", "aida", "cold email", "cro audit", "ad copy", "sales copy"), lambda t: {"product": t}),
    ("email-marketing", "email_marketing", ("email marketing", "campaign status", "contacts list"), lambda _t: {"action": "list_campaigns"}),
    ("facebook-manager", "facebook", ("facebook page", "facebook digest", "facebook posts"), lambda _t: {"action": "digest"}),
    ("inbox-guard", "inbox_guard", ("inbox guard", "inbox-guard"), lambda _t: {"action": "summarize", "n": 5}),
    ("business-query", "business_query", ("business hisab", "aaj ki total sales", "shop sales", "business query"), _args_business),
    ("business-schema", "business_schema", ("business schema", "business data sources", "business tables"), lambda _t: {}),
    ("code-pilot", "code_pilot", ("code pilot", "code-pilot", "list project dir"), _args_code_pilot),
    ("git-pilot", "git_pilot", ("git status", "git log", "git branch", "git diff", "git-pilot"), _args_git),
    ("cybersecurity-guard", "cybersecurity_guard", ("cybersecurity", "security audit", "port scan", "listening ports", "process audit", "mitre"), _args_security),
    ("scientific-research", "scientific_research", ("calculate stats", "statistics", "dataset inspect", "scientific calc", "stdev", "variance"), _args_stats),
    ("api-health-doctor", "check_apis", ("apis check", "api health", "kaunsi api", "check apis"), lambda _t: {}),
    ("daily-radar", "daily_radar", ("morning briefing", "daily briefing", "tech radar", "aaj ka radar", "daily radar"), lambda _t: {}),
    ("hands-gui", "hands_gui", ("hands gui", "hands-gui"), lambda _t: {"action": "status"}),
    ("teach-gui", "teach_gui", ("teach gui", "teach-gui", "list taught gui"), lambda _t: {"action": "list"}),
    ("teach-mode", "teach_mode", ("teach mode", "teach-mode", "list taught workflows"), lambda _t: {"action": "list"}),
    ("friendly-greeting", "hello", ("skill system test", "friendly-greeting"), lambda _t: {"name": "Bashir"}),
]

_BY_SLUG = {slug: (py_name, extractor) for slug, py_name, _kws, extractor in SKILL_SPECS}
_BY_PY = {py_name: (py_name, extractor) for _slug, py_name, _kws, extractor in SKILL_SPECS}


def _read_custom_skill_md(slug: str) -> str | None:
    path = _stonic_custom_skills_dir() / slug / "SKILL.md"
    if not path.is_file():
        return None
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return None


def route_explicit_skill(user_text: str, ctx: dict) -> str | None:
    """Run an explicitly named skill (from Classic Voice's `Follow the user's <slug> skill:` or UI name)."""
    skills = ctx.get("skills") or {}
    m = re.search(
        r"(?:follow\s+(?:the\s+user'?s\s+)?|use\s+|run\s+)([a-z0-9][a-z0-9-]{1,63})\s+skill(?:\s*[:\-]\s*(.*))?$",
        user_text.strip(),
        re.IGNORECASE | re.DOTALL,
    )
    if not m:
        return None

    slug = m.group(1).strip().lower()
    remainder = (m.group(2) or "").strip() or user_text

    entry = _BY_SLUG.get(slug) or _BY_PY.get(slug.replace("-", "_"))
    if entry:
        py_name, extractor = entry
        if py_name in skills:
            try:
                args = extractor(remainder)
                return str(skills[py_name]["run"](args))
            except Exception as exc:
                return f"Skill '{slug}' error: {exc}"

    custom_md = _read_custom_skill_md(slug)
    if custom_md:
        llm = ctx.get("llm")
        if llm and hasattr(llm, "is_available") and llm.is_available():
            from main import handle_turn
            return handle_turn(f"Follow these instructions carefully:\n{custom_md}\n\nUser Request: {remainder}", ctx)
        return f"Loaded custom skill '{slug}':\n\n{custom_md}"
    return None


def route_keyword_skill(user_text: str, ctx: dict) -> str | None:
    """Match natural Roman Urdu or English skill triggers directly without LLM credits."""
    skills = ctx.get("skills") or {}
    tl = re.sub(r"[!?.]+$", "", (user_text or "").lower().strip()).strip()
    is_compound_file_task = bool(
        (" and " in tl or " aur " in tl or " then " in tl or " phir " in tl)
        and re.search(r"\b(?:script|write|save|create|document|docoment|file|\.txt|\.md|\.py|banao|likho)\b", tl)
    )
    if is_compound_file_task:
        return None
    for _slug, py_name, keywords, extractor in SKILL_SPECS:
        if any(k in tl for k in keywords) and py_name in skills:
            try:
                return str(skills[py_name]["run"](extractor(user_text)))
            except Exception as exc:
                return f"Skill '{py_name}' error: {exc}"
    return None


_STOPWORDS = frozenset(
    "the a an and or for to of in on me my please can you could would should "
    "is are was were do does did what how when where which who whom this that "
    "it its with without from by at as be been being have has had will shall "
    "karo karna batao dikhao mujhe mera meri mere ka ki ke ko se ne bhi abhi "
    "please kindly just".split()
)


def _tokens(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9_]{2,}", (text or "").lower())
    return {w for w in words if w not in _STOPWORDS}


def _score_spec(text: str, spec, description: str = "") -> float:
    _slug, py_name, keywords, _extractor = spec
    toks = _tokens(text)
    score = 0.0
    for token in _tokens(py_name.replace("_", " ")):
        if token in toks:
            score += 4.0
    for kw in keywords:
        kw_toks = _tokens(kw)
        if kw_toks and kw_toks <= toks:
            score += 6.0
        else:
            score += sum(1.0 for t in kw_toks if t in toks)
    if description:
        desc_toks = _tokens(description)
        score += sum(1.0 for t in toks if t in desc_toks) * 0.5
    all_ref = set()
    for kw in keywords:
        all_ref |= _tokens(kw)
    all_ref |= _tokens(description) | _tokens(py_name.replace("_", " "))
    for t in toks:
        if len(t) >= 4 and any(r != t and len(r) >= 4 and (r.startswith(t[:5]) or t.startswith(r[:5])) for r in all_ref):
            score += 1.5
    return score


def route_by_meaning(user_text: str, ctx: dict | None = None, llm=None) -> dict | None:
    """Pick the best skill by meaning: LLM native -> token scoring -> keyword."""
    ctx = ctx or {}
    skills = ctx.get("skills") or {}

    if llm is not None and hasattr(llm, "is_available"):
        try:
            if llm.is_available():
                tools = []
                for _slug, py_name, _kws, _ext in SKILL_SPECS:
                    desc = str(skills[py_name].get("description") or "") if py_name in skills else ""
                    tools.append({"name": py_name, "description": desc or py_name, "args": {}})
                plan = llm.plan(user_text, tools)
                act = (plan or {}).get("action")
                if act and act != "chat" and any(py == act for _s, py, _k, _e in SKILL_SPECS):
                    _slug, _py, _k, extractor = next(s for s in SKILL_SPECS if s[1] == act)
                    return {"skill": act, "method": "llm", "score": 1.0, "args": extractor(user_text)}
        except Exception:
            pass

    scored: list[tuple[float, tuple]] = []
    for spec in SKILL_SPECS:
        desc = str(skills[spec[1]].get("description") or "") if spec[1] in skills else ""
        scored.append((_score_spec(user_text, spec, desc), spec))
    scored.sort(key=lambda item: item[0], reverse=True)
    if scored and scored[0][0] >= 4.0:
        best_score, best_spec = scored[0]
        _slug, py_name, _kws, extractor = best_spec
        return {"skill": py_name, "method": "scored", "score": best_score, "args": extractor(user_text)}

    tl = re.sub(r"[!?.]+$", "", (user_text or "").lower().strip()).strip()
    for _slug, py_name, keywords, extractor in SKILL_SPECS:
        if any(k in tl for k in keywords):
            return {"skill": py_name, "method": "keyword", "score": 1.0, "args": extractor(user_text)}
    return None


def route_skill(user_text: str, ctx: dict, llm=None) -> str | None:
    """Route *user_text* to one skill and run it. None when nothing matches."""
    picked = route_by_meaning(user_text, ctx, llm=llm)
    if not picked:
        return None
    skills = ctx.get("skills") or {}
    name = picked["skill"]
    if name not in skills:
        return None
    try:
        return str(skills[name]["run"](picked["args"]))
    except Exception as exc:
        return f"Skill '{name}' error: {exc}"
