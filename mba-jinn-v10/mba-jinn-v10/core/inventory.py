# MBA JINN — (c) 2026 Bashir — MIT License.
"""Computer inventory — installed apps, frequent/recent files, file search.

Sab local: Windows Start Menu scan + watcher activity log + chosen folders.
"""

from __future__ import annotations

import difflib
import json
import os
import sys

from . import watcher as watcher_mod
from .config import get


def _is_windows() -> bool:
    return sys.platform == "win32"


def installed_apps(config: dict | None = None, force_refresh: bool = False) -> list[str]:
    """Windows Start Menu se installed apps (cached daily). Non-Windows → []."""
    config = config or {}
    w = watcher_mod.Watcher(config)
    if not force_refresh:
        cached = w._state("apps_cache", "")
        if cached:
            try:
                data = json.loads(cached)
                if data.get("date") == _today() and data.get("apps"):
                    return data["apps"]
            except Exception:
                pass
    apps: list[str] = []
    if _is_windows():
        seen = set()
        for base in (os.environ.get("ProgramData", ""),
                     os.environ.get("APPDATA", "")):
            root = os.path.join(base, r"Microsoft\Windows\Start Menu\Programs")
            if not os.path.isdir(root):
                continue
            for dirpath, _dirs, files in os.walk(root):
                for f in files:
                    if f.lower().endswith(".lnk"):
                        name = os.path.splitext(f)[0].strip()
                        key = name.lower()
                        if name and key not in seen:
                            seen.add(key)
                            apps.append(name)
                if len(apps) > 2000:  # sanity cap
                    break
    apps = sorted(apps)
    try:
        w._set_state("apps_cache", json.dumps({"date": _today(), "apps": apps}))
    except Exception:
        pass
    return apps


def _today() -> str:
    import datetime as _dt
    return _dt.date.today().isoformat()


def frequent_files(config: dict | None = None, n: int = 10) -> list[dict]:
    """Sab se zyada use hui files (watcher file-events se)."""
    config = config or {}
    conn = watcher_mod._connect(config)
    try:
        rows = conn.execute(
            "SELECT path, title, COUNT(*) c FROM activity"
            " WHERE kind = 'file' AND path != ''"
            " GROUP BY path ORDER BY c DESC LIMIT ?", (max(1, n),)).fetchall()
        out = [{"path": r["path"], "name": r["title"], "uses": r["c"]}
               for r in rows]
    finally:
        conn.close()
    if not out:
        # fallback: folders me sab se nayi files
        out = [{"path": p, "name": os.path.basename(p), "uses": 0}
               for p in _newest_in_folders(config, n)]
    return out


def recent_files(config: dict | None = None, n: int = 10) -> list[dict]:
    """Haal me change/use hui files."""
    config = config or {}
    conn = watcher_mod._connect(config)
    try:
        rows = conn.execute(
            "SELECT ts, path, title FROM activity WHERE kind = 'file'"
            " ORDER BY id DESC LIMIT ?", (max(1, n),)).fetchall()
        out = [{"ts": r["ts"], "path": r["path"], "name": r["title"]}
               for r in rows if r["path"]]
    finally:
        conn.close()
    if not out:
        out = [{"ts": "", "path": p, "name": os.path.basename(p)}
               for p in _newest_in_folders(config, n)]
    return out


def _watched_folders(config: dict) -> list[str]:
    folders = get(config, "watcher.folders", []) or []
    return [os.path.expanduser(str(f)) for f in folders
            if os.path.isdir(os.path.expanduser(str(f)))]


def _newest_in_folders(config: dict, n: int) -> list[str]:
    found: list[tuple[float, str]] = []
    for folder in _watched_folders(config):
        try:
            for name in os.listdir(folder):
                p = os.path.join(folder, name)
                if os.path.isfile(p):
                    try:
                        found.append((os.path.getmtime(p), p))
                    except OSError:
                        pass
        except OSError:
            pass
    found.sort(reverse=True)
    return [p for _, p in found[: max(1, n)]]


def find_file(config: dict | None = None, name: str = "") -> list[str]:
    """Chosen folders me file ka fuzzy search. Top 5 paths."""
    config = config or {}
    name = (name or "").strip().lower()
    if not name:
        return []
    candidates: list[str] = []
    for folder in _watched_folders(config):
        try:
            for entry in os.listdir(folder):
                p = os.path.join(folder, entry)
                if os.path.isfile(p):
                    candidates.append(p)
        except OSError:
            pass
    scored: list[tuple[float, str]] = []
    for p in candidates:
        base = os.path.basename(p).lower()
        if name in base:
            scored.append((1.0, p))
        else:
            r = difflib.SequenceMatcher(None, name, base).ratio()
            if r > 0.55:
                scored.append((r, p))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [p for _, p in scored[:5]]


def launch_app(app: str) -> str:
    """App kholo (actions.open_app reuse)."""
    from . import actions as actions_mod
    res = actions_mod.dispatch("open_app", {"app": app})
    return str(res.get("result", res))


def open_path(path: str) -> str:
    """File/folder kholo (Windows startfile, else best-effort)."""
    if not path or not os.path.exists(path):
        return f"Path nahi mila: {path}"
    try:
        if _is_windows():
            os.startfile(path)  # type: ignore[attr-defined]
        else:
            import subprocess
            opener = "open" if sys.platform == "darwin" else "xdg-open"
            subprocess.Popen([opener, path])
        return f"Khol diya: {path}"
    except Exception as exc:
        return f"Khol nahi saka: {exc}"
