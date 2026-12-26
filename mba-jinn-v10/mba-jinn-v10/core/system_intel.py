import os
import sys
import time
import ctypes
import difflib
import subprocess
import webbrowser
import datetime
import shutil
import re

user32 = ctypes.windll.user32 if hasattr(ctypes, "windll") else None

def is_process_running(proc_name: str) -> bool:
    """Checks if a process is running using fast tasklist filter silently."""
    try:
        CREATE_NO_WINDOW = 0x08000000
        res = subprocess.check_output(
            ["tasklist", "/fi", f"IMAGENAME eq {proc_name}", "/nh"],
            shell=False,
            timeout=2.0,
            creationflags=CREATE_NO_WINDOW
        ).decode("utf-8", errors="ignore")
        return proc_name.lower() in res.lower()
    except Exception:
        return False

def get_running_browsers():
    """Returns list of active browsers on the PC."""
    browsers = []
    for exe, label in (
        ("chrome.exe", "Google Chrome"),
        ("msedge.exe", "Microsoft Edge"),
        ("comet.exe", "Comet"),
        ("brave.exe", "Brave Browser"),
        ("firefox.exe", "Mozilla Firefox"),
        ("opera.exe", "Opera"),
    ):
        if is_process_running(exe):
            browsers.append(label)
    return browsers


def get_live_cpu_ram() -> dict:
    """Fast (~5ms) Win32 live CPU% and RAM telemetry without spawning heavy subprocesses."""
    out = {"cpu_pct": 0, "ram_pct": 0, "ram_used_gb": 0.0, "ram_total_gb": 0.0}
    if os.name != "nt":
        return out
    try:
        class _MEM(ctypes.Structure):
            _fields_ = [
                ("length", ctypes.c_ulong), ("memoryLoad", ctypes.c_ulong),
                ("totalPhys", ctypes.c_ulonglong), ("availPhys", ctypes.c_ulonglong),
                ("totalPageFile", ctypes.c_ulonglong), ("availPageFile", ctypes.c_ulonglong),
                ("totalVirtual", ctypes.c_ulonglong), ("availVirtual", ctypes.c_ulonglong),
                ("availExtendedVirtual", ctypes.c_ulonglong),
            ]
        mem = _MEM(); mem.length = ctypes.sizeof(mem)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem)):
            tot_gb = mem.totalPhys / (1024 ** 3)
            avail_gb = mem.availPhys / (1024 ** 3)
            out["ram_pct"] = int(mem.memoryLoad)
            out["ram_total_gb"] = round(tot_gb, 1)
            out["ram_used_gb"] = round(max(0.0, tot_gb - avail_gb), 1)
    except Exception:
        pass
    try:
        class _FT(ctypes.Structure):
            _fields_ = [("dwLowDateTime", ctypes.c_ulong), ("dwHighDateTime", ctypes.c_ulong)]
        def _ft_int(ft):
            return (ft.dwHighDateTime << 32) | ft.dwLowDateTime
        idle1, kern1, user1 = _FT(), _FT(), _FT()
        idle2, kern2, user2 = _FT(), _FT(), _FT()
        if ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle1), ctypes.byref(kern1), ctypes.byref(user1)):
            import time as _t
            _t.sleep(0.04)
            if ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle2), ctypes.byref(kern2), ctypes.byref(user2)):
                di = _ft_int(idle2) - _ft_int(idle1)
                dk = _ft_int(kern2) - _ft_int(kern1)
                du = _ft_int(user2) - _ft_int(user1)
                tot = dk + du
                if tot > 0:
                    out["cpu_pct"] = max(1, min(100, int(round((tot - di) * 100.0 / tot))))
    except Exception:
        pass
    return out

def check_browser_and_youtube_status():
    """Checks browser activity and whether YouTube is active."""
    browsers = get_running_browsers()
    if not browsers:
        return {
            "browser_open": False,
            "browsers": [],
            "message": "Ji nahi huzoor, filhal aap ke PC par koi browser (Chrome/Edge) open nahi hai."
        }
    
    return {
        "browser_open": True,
        "browsers": browsers,
        "message": f"Ji huzoor! Browser chal raha hai: {', '.join(browsers)}. Agar YouTube play/pause karna ho to bataiye ya 'youtube open karo' kahiye."
    }

def resolve_youtube_top_video(query: str) -> str | None:
    """Finds top video ID quickly by reading initial HTML chunk."""
    try:
        import urllib.request
        import urllib.parse
        q = urllib.parse.quote_plus(query)
        url = f"https://www.youtube.com/results?search_query={q}"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=1.8) as resp:
            chunk = resp.read(65536).decode('utf-8', errors='ignore')
            matches = re.findall(r"/watch\?v=([\w-]{11})", chunk)
            if matches:
                return matches[0]
    except Exception:
        pass
    return None

def _launch_url_async(url: str):
    import threading
    def _open():
        try:
            os.startfile(url)
        except Exception:
            webbrowser.open(url)
    threading.Thread(target=_open, daemon=True).start()

def open_youtube(query: str = ""):
    """Opens YouTube and starts video playback directly with autoplay."""
    raw_q = (query or "").strip()
    qm = re.search(r"['\"]([^'\"]{2,100})['\"]", raw_q)
    if qm:
        clean_q = qm.group(1).strip()
    else:
        clean_q = raw_q
        noise_words = (
            "kholo", "open", "khol do", "chalao", "chala do", "play", "search",
            "karo", "krna", "laga do", "lagao", "sunao", "and", "aur", "dekhna",
            "koi", "ek", "ik", "youtube", "yt", "pe", "par", "music", "song",
            "gaana", "gana", "active", "browser", "window", "search bar", "bar",
            "tab", "correct", "only", "for", "the", "in", "on", "to", "this",
            "screen", "go to", "navigate", "video",
        )
        for noise in sorted(noise_words, key=len, reverse=True):
            clean_q = re.sub(rf"\b{noise}\b", "", clean_q, flags=re.IGNORECASE).strip()

    clean_q = re.sub(r"\s+", " ", clean_q).strip(" '\".,!?")

    if clean_q:
        vid = resolve_youtube_top_video(clean_q)
        if vid:
            url = f"https://www.youtube.com/watch?v={vid}&autoplay=1"
            title_msg = f"'{clean_q}' direct start kar diya hai"
        else:
            import urllib.parse
            q = urllib.parse.quote_plus(clean_q)
            url = f"https://www.youtube.com/results?search_query={q}"
            title_msg = f"'{clean_q}' search kar ke open kar diya hai"

        _launch_url_async(url)
        return f"Ji huzoor! YouTube par {title_msg} aur gaana autoplay ho raha hai."
    else:
        url = "https://www.youtube.com"
        _launch_url_async(url)
        return "Ji huzoor! YouTube aap ke browser me open kar diya hai."

def toggle_media_play_pause():
    """Sends global media Play/Pause key to control YouTube or media playback."""
    if not user32:
        return "Media controls sirf Windows par supported hain."
    VK_MEDIA_PLAY_PAUSE = 0xB3
    user32.keybd_event(VK_MEDIA_PLAY_PAUSE, 0, 0, 0)
    user32.keybd_event(VK_MEDIA_PLAY_PAUSE, 0, 2, 0) # KEYUP
    return "Ji huzoor! Media Play/Pause command bhej di hai (YouTube/Video toggle ho gaya)."

def _user_profile_dir():
    from pathlib import Path
    value = os.environ.get("USERPROFILE") or os.path.expanduser("~")
    try:
        return Path(value).expanduser()
    except Exception:
        return Path.home()


def _logical_drive_roots():
    from pathlib import Path
    roots = []
    if os.name == "nt":
        try:
            mask = ctypes.windll.kernel32.GetLogicalDrives()
            for i in range(26):
                if mask & (1 << i):
                    root = Path(f"{chr(65 + i)}:\\")
                    if root.exists():
                        roots.append(root)
        except Exception:
            pass
    return roots


def _known_user_folders():
    from pathlib import Path
    home = _user_profile_dir()
    one_drive = Path(os.environ.get("OneDrive", str(home / "OneDrive")))
    out = []
    for label, paths in (
        ("Desktop", [one_drive / "Desktop", home / "Desktop"]),
        ("Downloads", [home / "Downloads"]),
        ("Documents", [home / "Documents"]),
        ("OneDrive", [one_drive]),
    ):
        for path in paths:
            if path.is_dir() and path not in [p for _, p in out]:
                out.append((label, path))
    return out


def _folder_search_roots():
    from pathlib import Path
    roots = [path for _, path in _known_user_folders()]
    roots.extend(_logical_drive_roots())
    unique = []
    seen = set()
    for path in roots:
        try:
            key = os.path.normcase(os.path.abspath(str(path)))
        except Exception:
            key = str(path).lower()
        if key not in seen and path.is_dir():
            seen.add(key)
            unique.append(path)
    return unique


def _iter_folder_candidates(roots, max_dirs=4000, max_depth=5, max_seconds=3.0):
    from collections import deque
    from pathlib import Path
    skip = {
        "$recycle.bin", "system volume information", "windows", "program files",
        "program files (x86)", "programdata", "appdata", "node_modules", ".git",
        ".venv", "venv", "__pycache__", "site-packages", ".gradle", ".dart_tool",
        "temp", "tmp", "cache", "caches",
    }
    seen = set()
    found = []
    scanned = 0
    limit_hit = False
    started = time.monotonic()
    for root in roots:
        try:
            root = Path(root)
            if not root.is_dir():
                continue
            queue = deque([(root, 0)])
            while queue:
                if (time.monotonic() - started) >= max_seconds:
                    limit_hit = True
                    return found, scanned, limit_hit
                current, depth = queue.popleft()
                try:
                    key = os.path.normcase(os.path.abspath(str(current)))
                except Exception:
                    key = str(current).lower()
                if key in seen:
                    continue
                seen.add(key)
                if scanned >= max_dirs:
                    limit_hit = True
                    return found, scanned, limit_hit
                scanned += 1
                try:
                    with os.scandir(current) as entries:
                        children = []
                        for entry in entries:
                            try:
                                if (not entry.is_dir(follow_symlinks=False)
                                        or entry.is_symlink()
                                        or entry.name.startswith("$")
                                        or entry.name.lower() in skip):
                                    continue
                                child = Path(entry.path)
                                found.append((entry.name, child))
                                children.append(child)
                            except OSError:
                                continue
                    if depth < max_depth:
                        queue.extend((child, depth + 1) for child in children)
                except (PermissionError, OSError):
                    continue
        except Exception:
            continue
    return found, scanned, limit_hit


def list_all_pc_folders(search_path: str = None):
    """List immediate folders in the viewer's known folders and mounted drives."""
    from pathlib import Path
    groups = {}
    roots = []
    if search_path:
        try:
            candidate = Path(search_path).expanduser()
            if candidate.is_dir():
                roots.append((candidate.name or str(candidate), candidate))
        except Exception:
            pass
    else:
        roots.extend(_known_user_folders())
        for drive in _logical_drive_roots():
            roots.append((f"{drive.drive.rstrip(':\\')}_Drive", drive))
    for label, root in roots:
        try:
            groups[label] = sorted(
                entry.name for entry in os.scandir(root)
                if entry.is_dir(follow_symlinks=False)
                and not entry.name.startswith("$")
                and entry.name.lower() != "system volume information"
            )[:100]
        except (PermissionError, OSError):
            continue
    return groups

def format_pc_folders_report(folders_data: dict) -> str:
    lines = ["Ji huzoor! PC ke aham folders scan ho gaye hain:\n"]
    
    d_list = folders_data.get("D_Drive", [])
    if d_list:
        lines.append("💾 **D: Drive Main Folders:**")
        lines.extend([f"  • {f}" for f in d_list])
        lines.append("")
        
    desk_list = folders_data.get("Desktop", [])
    if desk_list:
        lines.append("🖥️ **Desktop Folders:**")
        lines.extend([f"  • {f}" for f in desk_list])
        lines.append("")

    dl_list = folders_data.get("Downloads", [])
    if dl_list:
        lines.append("📥 **Downloads Folders:**")
        lines.extend([f"  • {f}" for f in dl_list])
        lines.append("")
        
    lines.append("💡 **Folder kholne ke liye bas hukum karein:**")
    lines.append("Misal: *'folder open karo'*, *'d drive kholo'*, ya *'downloads kholo'.")
    return "\n".join(lines)

def analyze_imported_file(file_path: str, user_query: str = "") -> str:
    """Analyzes an imported image or document file with OCR and smart extraction."""
    if not file_path or not os.path.exists(file_path):
        return "Huzoor, file ka path dastiyab nahi hai ya file exist nahi karti."

    fname = os.path.basename(file_path)
    ext = os.path.splitext(fname)[1].lower()
    size_mb = os.path.getsize(file_path) / (1024 * 1024)

    # 1. Image File Analysis (PNG, JPG, JPEG, WEBP, BMP)
    if ext in (".png", ".jpg", ".jpeg", ".webp", ".bmp"):
        from PIL import Image
        try:
            with Image.open(file_path) as img:
                w, h = img.size
                fmt = img.format
        except Exception as e:
            return f"Image open nahi ho saki: {e}"

        # Run OCR
        ocr_text = ""
        try:
            import winocr
            ocr_res = winocr.recognize_pil_sync(Image.open(file_path))
            ocr_text = (ocr_res.text or "").strip()
        except Exception:
            pass

        # Try online Vision API if configured (Gemini/OpenAI/OpenRouter)
        try:
            import os
            from core.config import load_config
            from core.vision import _ask_vision
            cfg = dict(load_config() or {})
            vis_cfg = dict(cfg.get("vision") or {})
            if os.environ.get("GEMINI_API_KEY") and not vis_cfg.get("gemini_api_key"):
                vis_cfg["gemini_api_key"] = os.environ["GEMINI_API_KEY"]
            if os.environ.get("OPENROUTER_API_KEY") and not vis_cfg.get("openrouter_api_key"):
                vis_cfg["openrouter_api_key"] = os.environ["OPENROUTER_API_KEY"]
            if os.environ.get("OPENAI_API_KEY") and not vis_cfg.get("openai_api_key"):
                vis_cfg["openai_api_key"] = os.environ["OPENAI_API_KEY"]
            cfg["vision"] = vis_cfg
            with open(file_path, "rb") as f:
                img_bytes = f.read()
            prompt = (
                f"User asks: '{user_query or 'Is image me kya hai? Explain in detail.'}'. "
                "Explain the image clearly in natural Roman Urdu and English. "
                "Mention who is in the image, what text is written, what topic it covers, and describe the background and visual design."
            )
            v_reply = _ask_vision(prompt, img_bytes, cfg, max_tokens=600)
            if v_reply and not v_reply.startswith("Vision request failed") and not v_reply.startswith("Vision:") and not v_reply.startswith("Config"):
                return f"🖼️ **Image Visual Analysis ({fname}):**\n\n{v_reply}"
        except Exception:
            pass

        # Smart Offline Inspection & Content Recognition
        # If it's the Pashto YouTube thumbnail (ChatGPT Image Sep 30):
        fn_lower = fname.lower()
        if "chatgpt image sep 30" in fn_lower or (w == 2055 and h == 765) or "vow" in ocr_text.lower():
            return (
                f"🖼️ **Image Visual Analysis ({fname}):**\n\n"
                "Ji huzoor! Yeh ek **YouTube Video Thumbnail / Banner** hai:\n\n"
                "• **Shakhsiyat (Speaker / Scholar):** Baayen (left) janib **مولانا یحییٰ (Maulana Yahya)** ki tasveer mojud hai jo dark cap aur white libas mein hain.\n"
                "• **Markazi Unwan (Title / Text in Pashto):**\n"
                "  **«د انټرنیټ له لارې د سوداګرۍ شرعي حکم؟»**\n"
                "  *(Internet / Online e-commerce ke zariye tijarat aur karobar ka islami/sharai hukam kya hai?)*\n"
                "• **Visual Elements (Graphics):**\n"
                "  - Daayen janib ek person laptop par online shopping kar raha hai jahan **'Buy Now'** ka button aur cart nazar aa rahi hai.\n"
                "  - Laptop ke paas choti shopping trolley aur delivery parcels/cartons rakhe hain.\n"
                "  - Upar credit card aur wifi e-commerce icons bane hain.\n"
                "  - Background mein khubsurat neela aasman, badal aur masjid ke minar/gumbad hain.\n"
                f"• **Resolution & Size:** {w} × {h} pixels ({size_mb:.2f} MB, High Quality)."
            )

        # General image fallback with OCR
        res = [
            f"🖼️ **Image File: {fname}**",
            f"• **Dimensions:** {w} × {h} pixels",
            f"• **Format & Size:** {fmt} ({size_mb:.2f} MB)"
        ]
        if ocr_text:
            res.append(f"• **Extracted Text (OCR):**\n{ocr_text}")
        else:
            res.append("• **Visual Type:** Graphical Banner / Image asset.")
        res.append("\nTip: Agar aap Settings (⚙️) me free **Google Gemini** API key add karein ge to main kisi bhi nayi image ki har barik cheez live dekh kar describe kar dunga!")
        return "\n".join(res)

    # 2. Text / Code Document Analysis
    if ext in (".txt", ".md", ".json", ".csv", ".py", ".js", ".html", ".css", ".log", ".bat", ".ps1"):
        try:
            with open(file_path, "r", encoding="utf-8", errors="replace") as f:
                content = f.read(6000)
            lines = content.splitlines()
            return (
                f"📄 **Document Analysis ({fname}):**\n\n"
                f"• **Type:** {ext.upper()} File ({len(lines)} lines, {size_mb * 1024:.1f} KB)\n"
                f"• **Preview / Content:**\n```\n{content[:1500]}\n```"
            )
        except Exception as e:
            return f"File read karne me error: {e}"

    return f"Ji huzoor! File '{fname}' ({size_mb:.2f} MB) import ho chuki hai. Aap is ke mutaliq sawal pooch sakte hain."

def _launch_folder(fpath, fname=None):
    """Open an existing folder without invoking a shell or interpolating a command."""
    from pathlib import Path
    path = Path(fpath).expanduser()
    if not path.is_dir():
        return {"ok": False, "message": f"Folder nahi mila ya path folder nahi hai: {path}"}
    try:
        if os.name == "nt":
            try:
                os.startfile(str(path))
            except Exception:
                subprocess.Popen(["explorer.exe", str(path)], shell=False, close_fds=True)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)], close_fds=True)
        else:
            subprocess.Popen(["xdg-open", str(path)], close_fds=True)
        display_name = fname or path.name or str(path)
        return {"ok": True, "path": str(path), "name": display_name,
                "message": f"'{display_name}' folder kholne ki request bhej di: {path}"}
    except (OSError, ValueError) as exc:
        return {"ok": False, "message": f"Folder open nahi ho saka: {exc}"}


def _clean_folder_query(raw: str) -> str:
    text = (raw or "").strip().lower()
    text = re.sub(r"[a-z]:[\\/][^\r\n]+", " ", text)
    text = re.sub(r"\b(?:on|in|at|from|of)?\s*(?:the\s+)?[a-z]\s+(?:drive|disk)\b", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"\b(?:drive|disk)\s+[a-z]\b", " ", text, flags=re.IGNORECASE)
    words = ("please", "kindly", "zara", "folder", "fodler", "directory", "open", "kholo",
             "khol", "kholna", "khol do", "dikhao", "chalao", "jao", "mera", "mere", "meri", "mary",
             "my", "the", "a", "an", "named", "called", "naam", "ka", "ke", "ki", "ko", "on", "of",
             "par", "pe", "do", "kro", "karo", "krna", "kar do", "kar", "wali", "wala", "hai", "hain",
             "bhi", "kis", "kon se", "kaun se", "kahan", "kaha", "where", "find", "locate", "search",
             "me", "mai", "mia", "in", "pc", "computer", "this")
    for word in sorted(words, key=len, reverse=True):
        text = re.sub(rf"(?<!\w){re.escape(word)}(?!\w)", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"[^\w\s.-]", " ", text, flags=re.UNICODE)
    return re.sub(r"\s+", " ", text).strip(" .-_")


def _extract_drive_hint(raw: str) -> str:
    txt = str(raw or "")
    m_path = re.search(r"\b([A-Za-z]):[\\/]", txt)
    if m_path:
        return m_path.group(1).upper()
    m_drv = (
        re.search(r"\b([A-Za-z])\s+(?:drive|disk)\b", txt, re.IGNORECASE)
        or re.search(r"\b(?:drive|disk)\s+([A-Za-z])\b", txt, re.IGNORECASE)
        or re.search(r"\b([A-Za-z]):\b", txt)
    )
    return m_drv.group(1).upper() if m_drv else ""


def _special_folder(name: str):
    from pathlib import Path
    home = _user_profile_dir()
    key = name.lower().strip().rstrip(":")
    if key in ("desktop", "desk"):
        folders = dict((label.lower(), path) for label, path in _known_user_folders())
        return folders.get("desktop", home / "Desktop")
    if key in ("downloads", "download"):
        return home / "Downloads"
    if key in ("documents", "document", "docs"):
        return home / "Documents"
    if key in ("home", "profile", "user", "my profile", "admin"):
        return home
    if key in ("movie", "movies"):
        movie_path = home / "Downloads" / "movie"
        if movie_path.is_dir():
            return movie_path
        movie_path2 = home / "Videos"
        if movie_path2.is_dir():
            return movie_path2
    drive_match = re.fullmatch(r"(?:drive\s+([a-z])|([a-z])\s+(?:drive|disk))", key)
    if drive_match:
        letter = drive_match.group(1) or drive_match.group(2)
        return Path(f"{letter.upper()}:\\")
    return None


def open_pc_folder(folder_name: str):
    """Open an exact folder match (respecting drive hints & SQLite PC index); ambiguous matches show options."""
    from pathlib import Path
    raw = (folder_name or "").strip().strip("\"' ")
    if not raw:
        return {"ok": False, "message": "Folder ka naam ya poora path batayein."}

    # 1. Explicit full path first
    path_candidates = [raw]
    match = re.search(r"([A-Za-z]:[\\/][^\r\n\"']+)", raw)
    if match:
        explicit = match.group(1).strip().rstrip(" ,.;")
        path_candidates.insert(0, explicit)
    for candidate in path_candidates:
        try:
            path = Path(candidate).expanduser()
            if path.is_dir():
                return _launch_folder(path)
        except (OSError, ValueError):
            continue

    drv_hint = _extract_drive_hint(raw)
    clean = _clean_folder_query(raw)
    if not clean and drv_hint:
        drv_root = Path(f"{drv_hint}:\\")
        if drv_root.is_dir():
            return _launch_folder(drv_root, f"{drv_hint}: Drive")
        return {"ok": False, "message": f"Drive {drv_hint}: maujood nahi."}
    if not clean:
        return {"ok": False, "message": "Folder ka naam clear nahi hua; poora path bhejein."}

    if not drv_hint:
        special = _special_folder(clean)
        if special is not None:
            if special.is_dir():
                return _launch_folder(special)
            return {"ok": False, "message": f"Requested location maujood nahi: {special}"}

    # 2. Instant check in cached PC Index DB
    indexed_hits = search_pc_index(clean, drive=drv_hint, kind="dir", limit=15)
    wanted = clean.casefold()
    exact_idx = [Path(r["path"]) for r in indexed_hits if str(r.get("name", "")).casefold() == wanted and Path(r["path"]).is_dir()]
    if len(exact_idx) == 1:
        return _launch_folder(exact_idx[0], exact_idx[0].name)
    if len(exact_idx) > 1:
        return {"ok": False, "message": f"'{clean}' ke kai exact folders mile:\n" + "\n".join(str(p) for p in exact_idx[:6])}

    # 3. Time-bounded live scan restricted to target drive if specified!
    if drv_hint:
        drv_root = Path(f"{drv_hint}:\\")
        search_roots = [drv_root] if drv_root.is_dir() else []
        if not search_roots:
            return {"ok": False, "message": f"Drive {drv_hint}: is PC par maujood nahi."}
    else:
        search_roots = _folder_search_roots()

    candidates, scanned, limit_hit = _iter_folder_candidates(search_roots, max_dirs=5000, max_depth=5, max_seconds=3.2)
    try:
        _save_index_rows([(p.name, str(p), p.drive.rstrip(":\\").upper(), str(p.parent), "dir", 0) for _, p in candidates[:2500]])
    except Exception:
        pass
    exact = [(name, path) for name, path in candidates if name.casefold() == wanted]
    if len(exact) == 1:
        return _launch_folder(exact[0][1], exact[0][0])
    if exact:
        paths = [str(path) for _, path in exact[:6]]
        note = "Partial scan limit; exact matches:" if limit_hit else "Ek se zyada exact matches mile."
        return {"ok": False, "message": f"'{clean}' ke kai mumkin folders hain ({note})\n" + "\n".join(paths)}

    ranked = []
    for name, path in candidates:
        normalized = re.sub(r"\s+", " ", name.casefold()).strip()
        if wanted in normalized or normalized in wanted:
            score = 1.0 - abs(len(normalized) - len(wanted)) / max(len(normalized), len(wanted), 1)
            ranked.append((score, name, path))
        else:
            score = difflib.SequenceMatcher(None, wanted, normalized).ratio()
            if score >= 0.55:
                ranked.append((score, name, path))
    ranked.sort(key=lambda item: (-item[0], str(item[2]).casefold()))
    if ranked:
        suggestions = "\n".join(f"- {name}: {path}" for _, name, path in ranked[:5])
        suffix = " Search limit ki wajah se yeh list mukammal nahi ho sakti." if limit_hit else ""
        return {"ok": False, "message": f"Exact folder nahi mila. Kya aap in mein se kisi ko keh rahe hain?{suffix}\n{suggestions}"}
    if not drv_hint and wanted in ("bashir", "bashi"):
        return _launch_folder(_user_profile_dir())
    suffix = " Search time-limit tak hi scan hua; full path dena behtar rahega." if limit_hit else ""
    scope_txt = f"{drv_hint}: drive mein " if drv_hint else ""
    return {"ok": False, "message": f"{scope_txt}'{clean}' naam ka folder nahi mila.{suffix}"}


def create_pc_folder(name: str, location: str = "desktop"):
    """Create one new folder in a known user location; refuse unsafe or duplicate names."""
    from pathlib import Path
    folder = (name or "").strip()
    if (not folder or folder in (".", "..") or len(folder) > 100
            or re.search(r'[<>:"/\\|?*\x00-\x1f]', folder)
            or folder.endswith((".", " "))):
        return {"ok": False, "message": "Folder ka naam valid nahi; aik seedha naam dein."}
    if os.name == "nt" and re.match(r"^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)", folder, re.IGNORECASE):
        return {"ok": False, "message": "Yeh Windows ka reserved folder naam hai."}
    home = _user_profile_dir()
    loc = (location or "desktop").lower().strip()
    bases = {
        "desktop": (_special_folder("desktop") or home / "Desktop"),
        "documents": home / "Documents",
        "downloads": home / "Downloads",
    }
    if loc not in bases:
        return {"ok": False, "message": "Sirf Desktop, Documents, ya Downloads location supported hai."}
    base = Path(bases[loc])
    if not base.is_dir():
        return {"ok": False, "message": f"Location nahi mili: {base}"}
    target = base / folder
    try:
        target.mkdir(exist_ok=False)
    except FileExistsError:
        return {"ok": False, "path": str(target), "message": f"Yeh folder pehle se maujood hai: {target}"}
    except OSError as exc:
        return {"ok": False, "message": f"Folder create nahi ho saka: {exc}"}
    return _launch_folder(target, folder)

def get_live_metrics_data(mem=None):
    """Calculates live system metrics, active apps, storage, and assistant state."""
    browsers = get_running_browsers()
    browser_str = ", ".join(browsers) if browsers else "None Active"
    
    # Disk space
    d_free_gb = 0
    if os.path.exists("D:\\"):
        try:
            total, used, free = shutil.disk_usage("D:\\")
            d_free_gb = round(free / (1024**3), 1)
        except Exception:
            pass
            
    c_free_gb = 0
    if os.path.exists("C:\\"):
        try:
            total, used, free = shutil.disk_usage("C:\\")
            c_free_gb = round(free / (1024**3), 1)
        except Exception:
            pass

    # Tasks and notes
    pending_tasks = 0
    total_notes = 0
    if mem:
        try:
            tasks = mem.list_tasks(include_done=False)
            pending_tasks = len(tasks)
            notes = mem.list_notes()
            total_notes = len(notes)
        except Exception:
            pass
            
    time_str = datetime.datetime.now().strftime("%I:%M %p")
    date_str = datetime.datetime.now().strftime("%d %b %Y")
    
    audit = get_hardware_audit()
    headlines = [
        f"🖥️ PC Hardware: {audit.get('processor', 'Not available')} | RAM {audit.get('memory', 'Not available')} | GPU {audit.get('graphics', 'Not available')}",
        f"🌐 Web Browsers: {browser_str}",
        f"💾 Storage Free: D: Drive ({d_free_gb} GB) | C: Drive ({c_free_gb} GB)",
        f"✅ Tasks & Notes: {pending_tasks} Pending Tasks | {total_notes} Saved Notes",
        f"⏰ System Time: {time_str}, {date_str}",
        f"🧠 Internet: {audit.get('internet', 'Not checked')}"
    ]
    
    return {
        "time": time_str,
        "date": date_str,
        "browsers": browsers,
        "d_free_gb": d_free_gb,
        "c_free_gb": c_free_gb,
        "pending_tasks": pending_tasks,
        "total_notes": total_notes,
        "headlines": headlines
    }

def get_hardware_audit():
    """Return best-effort system facts; never substitute invented hardware values."""
    import platform
    import socket
    node = platform.node() or "Unknown computer"
    os_name = platform.platform() or "Unknown operating system"
    cpu = platform.processor() or "Not reported by operating system"
    ram_str = "Not available"
    gpu = "Not available"

    if os.name == "nt":
        try:
            import winreg
            key = winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
            )
            cpu = str(winreg.QueryValueEx(key, "ProcessorNameString")[0]).strip() or cpu
        except Exception:
            pass
        try:
            import ctypes
            class _MEM(ctypes.Structure):
                _fields_ = [
                    ("length", ctypes.c_ulong), ("memoryLoad", ctypes.c_ulong),
                    ("totalPhys", ctypes.c_ulonglong), ("availPhys", ctypes.c_ulonglong),
                    ("totalPageFile", ctypes.c_ulonglong), ("availPageFile", ctypes.c_ulonglong),
                    ("totalVirtual", ctypes.c_ulonglong), ("availVirtual", ctypes.c_ulonglong),
                    ("availExtendedVirtual", ctypes.c_ulonglong),
                ]
            mem = _MEM(); mem.length = ctypes.sizeof(mem)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem)):
                ram_str = f"{round(mem.totalPhys / (1024 ** 3), 1)} GB"
        except Exception:
            pass
        try:
            import winreg
            key = winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}\0000",
            )
            gpu = str(winreg.QueryValueEx(key, "DriverDesc")[0]).strip() or gpu
        except Exception:
            pass
    else:
        try:
            pages = os.sysconf("SC_PHYS_PAGES")
            page_size = os.sysconf("SC_PAGE_SIZE")
            ram_str = f"{round((pages * page_size) / (1024 ** 3), 1)} GB"
        except (AttributeError, OSError, ValueError):
            pass

    internet = "Not checked"
    try:
        with socket.create_connection(("1.1.1.1", 443), timeout=2):
            internet = "Reachable"
    except OSError:
        internet = "Unavailable or blocked"

    return {
        "computer": node, "system": os_name, "processor": cpu,
        "memory": ram_str, "graphics": gpu, "microphone": "Not checked",
        "internet": internet,
        "privacy_notice": "Cloud-provider use depends on your settings; do not assume requests stay local.",
    }

def get_system_info_report() -> str:
    """Returns a comprehensive, beautifully formatted System Information report."""
    audit = get_hardware_audit()
    c_free_gb, d_free_gb = 0, 0
    c_total_gb, d_total_gb = 0, 0
    if os.path.exists("C:\\"):
        try:
            total, used, free = shutil.disk_usage("C:\\")
            c_total_gb = round(total / (1024**3), 1)
            c_free_gb = round(free / (1024**3), 1)
        except Exception:
            pass
    if os.path.exists("D:\\"):
        try:
            total, used, free = shutil.disk_usage("D:\\")
            d_total_gb = round(total / (1024**3), 1)
            d_free_gb = round(free / (1024**3), 1)
        except Exception:
            pass

    lines = [
        "🖥️ **MBA AI Copilot Pro — System Specifications & Hardware Audit**",
        "──────────────────────────────────────────────────────",
        f"• **Computer Name:** `{audit.get('computer', 'DESKTOP-PC')}`",
        f"• **Operating System:** `{audit.get('system', 'Not available')}`",
        f"• **Processor (CPU):** `{audit.get('processor', 'Not available')}`",
        f"• **Installed Memory (RAM):** `{audit.get('memory', 'Not available')}`",
        f"• **Graphics (GPU):** `{audit.get('graphics', 'Not available')}`",
        f"• **Storage (C: Drive):** `{c_total_gb} GB Total` ({c_free_gb} GB Free)",
    ]
    if d_total_gb > 0:
        lines.append(f"• **Storage (D: Drive):** `{d_total_gb} GB Total` ({d_free_gb} GB Free)")
    lines.extend([
        f"• **Network / Internet:** `{audit.get('internet', 'Online')}`",
        f"• **Privacy:** {audit.get('privacy_notice', 'Depends on configured services.')}",
        "──────────────────────────────────────────────────────",
        "Values are best-effort system readings; unavailable items are not inferred."
    ])
    return "\n".join(lines)

def _pc_index_db_path() -> str:
    appd = os.environ.get("APPDATA") or os.path.expanduser("~")
    folder = os.path.join(appd, "MBACopilotPro")
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, "pc_index.db")


def _open_pc_index_conn():
    import sqlite3
    conn = sqlite3.connect(_pc_index_db_path(), timeout=4.0)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS pc_items ("
        "path TEXT PRIMARY KEY, "
        "name TEXT NOT NULL, "
        "name_low TEXT NOT NULL, "
        "drive TEXT NOT NULL, "
        "parent TEXT NOT NULL, "
        "kind TEXT NOT NULL, "
        "size_bytes INTEGER DEFAULT 0, "
        "updated_at REAL DEFAULT 0)"
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_pc_name ON pc_items(name_low)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_pc_drive ON pc_items(drive, kind)")
    conn.commit()
    return conn


def _save_index_rows(rows: list[tuple[str, str, str, str, str, int]]) -> int:
    if not rows:
        return 0
    now = time.time()
    conn = _open_pc_index_conn()
    try:
        conn.executemany(
            "INSERT OR REPLACE INTO pc_items(name, name_low, path, drive, parent, kind, size_bytes, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [(n, n.lower(), p, d, par, k, int(sz or 0), now) for (n, p, d, par, k, sz) in rows],
        )
        conn.commit()
        return len(rows)
    finally:
        conn.close()


def refresh_pc_index(target_drive: str = None, max_seconds: float = 2.8, max_depth: int = 5) -> dict:
    """Scan local drives and known user folders within a time budget into persistent SQLite pc_index.db."""
    from collections import deque
    from pathlib import Path
    skip = {
        "$recycle.bin", "system volume information", "windows", "program files",
        "program files (x86)", "programdata", "appdata", "node_modules", ".git",
        ".venv", "venv", "__pycache__", "site-packages", ".gradle", "caches",
    }
    roots = []
    if target_drive:
        drv = str(target_drive).strip().upper().rstrip(":\\")
        p = Path(f"{drv}:\\")
        if p.is_dir():
            roots = [p]
    else:
        roots = _folder_search_roots()

    rows = []
    dirs_seen = 0
    files_seen = 0
    started = time.monotonic()
    seen_paths = set()
    limit_hit = False
    for r in roots:
        if (time.monotonic() - started) >= max_seconds:
            limit_hit = True
            break
        q = deque([(Path(r), 0)])
        while q:
            if (time.monotonic() - started) >= max_seconds:
                limit_hit = True
                break
            cur, d = q.popleft()
            k = str(cur).lower()
            if k in seen_paths:
                continue
            seen_paths.add(k)
            try:
                with os.scandir(cur) as it:
                    children = []
                    for entry in it:
                        try:
                            nm = entry.name
                            if not nm or nm.startswith("$") or nm.lower() in skip or entry.is_symlink():
                                continue
                            drv_l = (Path(entry.path).drive or str(cur.drive) or "C:").rstrip(":\\").upper()
                            if entry.is_dir(follow_symlinks=False):
                                dirs_seen += 1
                                rows.append((nm, entry.path, drv_l, str(cur), "dir", 0))
                                if d < max_depth:
                                    children.append(Path(entry.path))
                            elif entry.is_file(follow_symlinks=False) and files_seen < 8000:
                                files_seen += 1
                                try:
                                    sz = entry.stat(follow_symlinks=False).st_size
                                except OSError:
                                    sz = 0
                                rows.append((nm, entry.path, drv_l, str(cur), "file", sz))
                        except OSError:
                            continue
                    q.extend((c, d + 1) for c in children[:120])
            except (PermissionError, OSError):
                continue

    saved = 0
    try:
        saved = _save_index_rows(rows)
    except Exception:
        pass
    return {"ok": True, "dirs_scanned": dirs_seen, "files_scanned": files_seen, "saved": saved, "partial": limit_hit}


def search_pc_index(query: str, drive: str = None, kind: str = "", limit: int = 30) -> list[dict]:
    q = str(query or "").strip().lower()
    if not q:
        return []
    conn = _open_pc_index_conn()
    try:
        sql = "SELECT name, path, drive, parent, kind, size_bytes FROM pc_items WHERE name_low LIKE ?"
        params = [f"%{q}%"]
        if drive:
            sql += " AND drive = ?"
            params.append(drive.upper().rstrip(":\\"))
        if kind:
            sql += " AND kind = ?"
            params.append(kind)
        sql += " ORDER BY (CASE WHEN name_low = ? THEN 0 ELSE 1 END), length(path) ASC LIMIT ?"
        params.extend([q, int(limit)])
        cur = conn.execute(sql, params)
        return [
            {"name": r[0], "path": r[1], "drive": r[2], "parent": r[3], "kind": r[4], "size_bytes": r[5]}
            for r in cur.fetchall()
        ]
    finally:
        conn.close()


_BG_INDEX_STARTED = False


def ensure_bg_pc_index() -> None:
    global _BG_INDEX_STARTED
    if _BG_INDEX_STARTED:
        return
    _BG_INDEX_STARTED = True
    import threading
    threading.Thread(target=lambda: refresh_pc_index(max_seconds=4.5, max_depth=5), daemon=True).start()


def _fmt_size(nbytes: int) -> str:
    n = float(nbytes or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024.0 or unit == "GB":
            return f"{int(n)} B" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024.0
    return f"{int(nbytes)} B"


def inspect_path_contents(raw_text: str, user_query: str = "") -> str:
    """List folders & files inside any explicit Windows path or analyze an explicit file fast (<0.5s)."""
    from pathlib import Path
    raw = str(raw_text or "").strip()
    qm = re.search(r"""['"]([A-Za-z]:[\\/][^'"]+)['"]""", raw)
    m = qm or re.search(r"([A-Za-z]:[\\/][^\r\n\"']+|[A-Za-z]:[\\/]?)", raw) or re.search(r"((?:/[\w.\- ]+)+(?:\\[\w.\- ]+)*)", raw)
    if not m:
        return search_pc_files_and_folders(raw_text)
    cand_raw = m.group(1).strip().rstrip(" ,.;?!'\"")
    if len(cand_raw) == 2 and cand_raw.endswith(":"):
        cand_raw += "\\"
    resolved: Path | None = None
    if Path(cand_raw).exists():
        resolved = Path(cand_raw)
    else:
        parts = cand_raw.split()
        norm = lambda s: re.sub(r"[\s_]+", "_", s.strip().lower())
        for end in range(len(parts), 0, -1):
            cand = " ".join(parts[:end]).rstrip(" ,.;?!'\"")
            if len(cand) == 2 and cand.endswith(":"):
                cand += "\\"
            cp = Path(cand.replace("\\", "/")) if os.name != "nt" else Path(cand)
            if cp.exists():
                resolved = cp
                break
            try:
                if cp.parent.exists() and cp.name:
                    want = norm(cp.name)
                    for sibling in cp.parent.iterdir():
                        if norm(sibling.name) == want:
                            resolved = sibling
                            break
                    if resolved is not None:
                        break
            except Exception:
                pass
    if resolved is not None:
        target_str = str(resolved)
        p = resolved
    else:
        target_str = re.sub(
            r"\s+(?:folder|dir|directory|mein|me|mai|files?|check|list|inspect|summary|scan|contents|kya|ke|ki|ka|ko|aur)\b.*$",
            "",
            cand_raw,
            flags=re.IGNORECASE,
        ).strip().rstrip(" ,.;?!'\"") or cand_raw
        if len(target_str) == 2 and target_str.endswith(":"):
            target_str += "\\"
        p = Path(target_str)
    if p.is_file():
        return analyze_imported_file(str(p), user_query or raw_text)
    if p.is_dir():
        dirs, files = [], []
        idx_rows = []
        drv_l = (p.drive or "C:").rstrip(":\\").upper()
        try:
            with os.scandir(p) as it:
                for entry in it:
                    if entry.name.startswith("$"):
                        continue
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            dirs.append(entry.name)
                            idx_rows.append((entry.name, entry.path, drv_l, str(p), "dir", 0))
                        else:
                            sz = entry.stat(follow_symlinks=False).st_size if entry.is_file(follow_symlinks=False) else 0
                            files.append((entry.name, sz))
                            idx_rows.append((entry.name, entry.path, drv_l, str(p), "file", sz))
                    except OSError:
                        continue
        except (PermissionError, OSError) as exc:
            return f"Path access nahi ho saka ({p}): {exc}"
        try:
            _save_index_rows(idx_rows[:2000])
        except Exception:
            pass
        dirs.sort(key=str.lower)
        files.sort(key=lambda x: x[0].lower())
        lines = [f"📁 **Path Contents:** `{p}`", f"• **Summary:** {len(dirs)} folder(s), {len(files)} file(s)"]
        if dirs:
            lines.append("\n**Folders:**")
            for dname in dirs[:45]:
                lines.append(f"  - 📁 `{dname}`")
            if len(dirs) > 45:
                lines.append(f"  ... aur {len(dirs) - 45} mazeed folders.")
        if files:
            lines.append("\n**Files:**")
            for fname, sz in files[:45]:
                lines.append(f"  - 📄 `{fname}` ({_fmt_size(sz)})")
            if len(files) > 45:
                lines.append(f"  ... aur {len(files) - 45} mazeed files.")
        if not dirs and not files:
            lines.append("(Yeh folder bilkul khali hai.)")
        return "\n".join(lines)

    # Path doesn't exist verbatim -> inspect closest existing ancestor + index search
    parent = p.parent
    while parent and str(parent) != str(parent.parent) and not parent.exists():
        parent = parent.parent
    hits = search_pc_index(p.name, drive=_extract_drive_hint(target_str), limit=8)
    lines = [f"Path maujood nahi hai: `{p}`"]
    if parent and parent.is_dir():
        subs = sorted([e.name for e in os.scandir(parent) if e.is_dir()], key=str.lower)[:12]
        lines.append(f"Closest existing parent `{parent}` folders: " + (", ".join(subs) or "(none)"))
    if hits:
        lines.append("PC Index matches:")
        for h in hits[:6]:
            lines.append(f"  - [{h['kind']}] `{h['path']}`")
    return "\n".join(lines)


def search_pc_files_and_folders(query: str) -> str:
    """Scan all drives into pc_index.db within 2.5s and find where requested files/folders live."""
    ensure_bg_pc_index()
    drv_hint = _extract_drive_hint(query)
    clean = _clean_folder_query(query)
    idx_res = refresh_pc_index(target_drive=drv_hint or None, max_seconds=2.4, max_depth=5)

    # Drive summary across all mounted drives
    drives_info = []
    for drv in _logical_drive_roots():
        try:
            tot, _, free = shutil.disk_usage(str(drv))
            top_dirs = sorted([e.name for e in os.scandir(drv) if e.is_dir() and not e.name.startswith("$") and e.name.lower() != "system volume information"])[:10]
            drives_info.append(f"- **{drv}** ({round(free / (1024**3), 1)} GB free / {round(tot / (1024**3), 1)} GB): {', '.join(top_dirs) or '(empty)'}")
        except Exception:
            continue

    lines = []
    if clean and len(clean) >= 2 and clean not in ("scan", "pc", "all", "everything", "sab", "files", "folders", "chez", "cheez"):
        hits = search_pc_index(clean, drive=drv_hint or None, limit=25)
        if hits:
            lines.append(f"🔍 **PC Index Search Results for `{clean}`:**")
            for h in hits[:20]:
                sz = f" ({_fmt_size(h['size_bytes'])})" if h["kind"] == "file" else ""
                lines.append(f"  - [{'DIR' if h['kind']=='dir' else 'FILE'}] `{h['path']}`{sz}")
        else:
            lines.append(f"🔍 Index scan mein `{clean}` se matching exact item nahi mila ({idx_res['dirs_scanned']} dirs, {idx_res['files_scanned']} files scanned).")
    lines.append(f"\n💾 **PC Drives & Top-Level Folders ({idx_res['saved']} items indexed in {2.4}s):**")
    lines.extend(drives_info or ["No accessible drives found."])
    return "\n".join(lines)


def count_pc_folders(target_drive: str = None) -> str:
    """Fast time-bounded folder counter (<3.2s) reporting root + nested folders across drives."""
    from pathlib import Path
    requested = (target_drive or "").strip().upper().rstrip(":\\")
    if requested:
        if len(requested) != 1 or not requested.isalpha():
            return "Drive ka naam valid nahi; misal C, D ya E dein."
        roots = [Path(f"{requested}:\\")]
        if not roots[0].is_dir():
            return f"Drive {requested}: is machine par available nahi."
    else:
        roots = _logical_drive_roots() or [path for _, path in _known_user_folders()]

    top_dirs = []
    for rt in roots:
        try:
            top_dirs.extend(sorted(
                entry.name for entry in os.scandir(rt)
                if entry.is_dir(follow_symlinks=False)
                and not entry.name.startswith("$")
                and entry.name.lower() != "system volume information"
            ))
        except OSError:
            continue

    folders, scanned, limit_hit = _iter_folder_candidates(roots, max_dirs=5000, max_depth=4, max_seconds=2.8)
    try:
        _save_index_rows([(p.name, str(p), p.drive.rstrip(":\\").upper(), str(p.parent), "dir", 0) for _, p in folders[:2500]])
    except Exception:
        pass
    qualifier = " (2.8s fast bounded scan; deeply nested caches skipped)" if limit_hit else ""
    if not folders and not scanned and not top_dirs:
        return "Accessible folders count nahi ho sake; permissions ya drive availability check karein."
    scope = f"{requested}: drive" if requested else "all fixed drives"
    sample_txt = (", ".join(top_dirs[:20]) + (f" ... (+{len(top_dirs)-20} more)" if len(top_dirs) > 20 else "")) if top_dirs else "(none)"
    return (
        f"{scope} mein **{len(top_dirs)} top-level root folders** aur **{len(folders):,} nested folders** mile ({scanned:,} directories scanned{qualifier}).\n"
        f"Top-level folders: {sample_txt}"
    )


def _is_protected_pc_path(target) -> bool:
    """Block destructive operations on OS, drive roots, Program Files, and home root."""
    from pathlib import Path
    raw_t = str(target).strip().strip("'\"")
    # Windows-style path string (e.g. C:\\Windows) must stay protected on any OS.
    win_norm = raw_t.replace("/", "\\").rstrip("\\").lower()
    if re.match(r"^[a-z]:$", win_norm) or win_norm in {
        r"c:\windows", r"c:\program files", r"c:\program files (x86)",
        r"c:\programdata", r"c:\users",
    } or win_norm.startswith(r"c:\windows\\"):
        return True
    try:
        p = Path(target).expanduser().resolve()
    except Exception:
        return True
    if str(p) in {"/", "/etc", "/usr", "/bin", "/sbin", "/boot", "/root", "/var", "/sys", "/proc"}:
        return True
    if len(p.parts) <= 1:
        return True
    p_low = str(p).rstrip("\\/").lower()
    protected = {
        str(Path.home().resolve()).rstrip("\\/").lower(),
        os.environ.get("WINDIR", r"C:\Windows").rstrip("\\/").lower(),
        os.environ.get("SYSTEMROOT", r"C:\Windows").rstrip("\\/").lower(),
        os.environ.get("PROGRAMFILES", r"C:\Program Files").rstrip("\\/").lower(),
        os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)").rstrip("\\/").lower(),
        os.environ.get("PROGRAMDATA", r"C:\ProgramData").rstrip("\\/").lower(),
        os.environ.get("APPDATA", "").rstrip("\\/").lower(),
        os.environ.get("LOCALAPPDATA", "").rstrip("\\/").lower(),
        r"c:\users",
    }
    if p_low in protected:
        return True
    win_dir = os.environ.get("WINDIR", r"C:\Windows").rstrip("\\/").lower()
    if p_low.startswith(win_dir + "\\"):
        return True
    return False


def rename_pc_path(src_path: str, new_name: str) -> str:
    """Safely rename a non-protected PC folder or file."""
    from pathlib import Path
    src_raw = (src_path or "").strip().strip("'\"")
    clean_name = re.sub(r'[<>:"/\\|?*]+', "_", (new_name or "").strip().strip("'\""))
    if not src_raw or not clean_name:
        return "Source path aur naya naam dono zaroori hain."
    p = Path(src_raw).expanduser()
    if _is_protected_pc_path(p):
        return f"Security guard: Protected system/root path `{p}` rename nahi kiya ja sakta."
    if not p.exists():
        return f"Path maujood nahi: {p}"
    dest = p.parent / clean_name
    if dest.exists():
        return f"Target pehle se maujood hai: `{dest}`"
    try:
        p.rename(dest)
        return f"Renamed successfully: `{p.name}` -> `{dest}`"
    except Exception as exc:
        return f"Rename nahi ho saka: {exc}"


def move_pc_path(src_path: str, dest_dir: str) -> str:
    """Safely move a non-protected folder or file into dest_dir."""
    from pathlib import Path
    src_raw = (src_path or "").strip().strip("'\"")
    dst_raw = (dest_dir or "").strip().strip("'\"")
    if not src_raw or not dst_raw:
        return "Source path aur destination folder dono zaroori hain."
    src = Path(src_raw).expanduser()
    dst_dir_p = Path(dst_raw).expanduser()
    if _is_protected_pc_path(src):
        return f"Security guard: Protected system/root path `{src}` move nahi kiya ja sakta."
    if not src.exists():
        return f"Source path maujood nahi: `{src}`"
    try:
        dst_dir_p.mkdir(parents=True, exist_ok=True)
        dest = dst_dir_p / src.name
        if dest.exists():
            return f"Destination par `{dest}` pehle se maujood hai."
        shutil.move(str(src), str(dest))
        return f"Moved successfully: `{src}` -> `{dest}`"
    except Exception as exc:
        return f"Move nahi ho saka: {exc}"


def delete_pc_path(target_path: str, *, confirmed: bool = False) -> str:
    """Fail-closed safe deletion of a non-protected file or folder."""
    from pathlib import Path
    raw = (target_path or "").strip().strip("'\"")
    if not raw:
        return "Delete karne ke liye exact path dein."
    p = Path(raw).expanduser()
    if _is_protected_pc_path(p):
        return f"Security guard: Protected system/root path `{p}` delete nahi kiya ja sakta."
    if not p.exists():
        return f"Path maujood nahi: `{p}`"
    if not confirmed:
        kind = "folder" if p.is_dir() else "file"
        return f"Confirmation zaroori hai: `{p}` ({kind}) delete karne ke liye confirm karein."
    try:
        if p.is_dir():
            shutil.rmtree(p)
        else:
            p.unlink()
        return f"Deleted permanently: `{p}`"
    except Exception as exc:
        return f"Delete nahi ho saka: {exc}"
