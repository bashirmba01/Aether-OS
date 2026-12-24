# MBA JINN — (c) 2026 Bashir — MIT License.
"""Computer Memory — activity watcher (local only, privacy-first).

Har N seconds me active window (title + app name) note karta hai → SQLite.
- Capture Windows-only hai (stdlib ``ctypes`` — koi extra dependency nahi).
- Default OFF: ``watcher.enabled: true`` se on hota hai (user ki marzi).
- "nazar band karo" → pause (DB me persisted — restart par bhi band rahega).
- ``exclude`` keywords (bank/easypaisa/jazzcash/password/...) kabhi log nahi hote.
- ``retain_days`` se purana data auto-delete. **Koi cloud upload nahi — sab local.**
"""

from __future__ import annotations

import datetime as _dt
import os
import sqlite3
import threading
import time

from .config import get

DB_DEFAULT = os.path.expanduser("~/.stonic/mba-jinn.db")

DEFAULT_EXCLUDE = ["bank", "easypaisa", "jazzcash", "password", "1password",
                   "bitwarden", "keepass"]

_SCHEMA = """
CREATE TABLE IF NOT EXISTS activity (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'window',
    app TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    path TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_activity_ts ON activity(ts);
CREATE TABLE IF NOT EXISTS watcher_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS teach_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    started_at TEXT NOT NULL,
    ended_at TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'recording',
    steps_json TEXT NOT NULL DEFAULT '[]',
    summary TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS routines (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    spec TEXT NOT NULL DEFAULT '',
    steps_json TEXT NOT NULL DEFAULT '[]',
    job_id INTEGER
);
"""


def _db_path(config: dict | None) -> str:
    p = get(config or {}, "watcher.db_path", "") or DB_DEFAULT
    p = os.path.expanduser(str(p))
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    return p


def _connect(config: dict | None) -> sqlite3.Connection:
    conn = sqlite3.connect(_db_path(config), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.executescript(_SCHEMA)
    return conn


def _utcnow() -> str:
    return _dt.datetime.now().isoformat(timespec="seconds")


# ---------------------------------------------------------------------------
# Active-window capture (Windows, ctypes — no pywin32 needed)
# ---------------------------------------------------------------------------

def _active_window_windows() -> dict | None:
    """Return {'app': exe name, 'title': window title} or None."""
    try:
        import ctypes
        from ctypes import wintypes
    except Exception:
        return None
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return None
        n = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        title = buf.value or ""
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        app = ""
        try:
            kernel32 = ctypes.windll.kernel32
            psapi = ctypes.windll.psapi
            h = kernel32.OpenProcess(0x1000, False, pid.value)  # QUERY_LIMITED
            if h:
                name_buf = ctypes.create_unicode_buffer(260)
                if psapi.GetModuleBaseNameW(h, None, name_buf, 260):
                    app = name_buf.value or ""
                kernel32.CloseHandle(h)
        except Exception:
            pass
        return {"app": app or "unknown", "title": title}
    except Exception:
        return None


class Watcher:
    """Background activity logger. ``window_fn`` injectable for tests."""

    def __init__(self, config: dict | None = None, window_fn=None,
                 on_tick=None):
        self.config = config or {}
        self._window_fn = window_fn or _active_window_windows
        self._on_tick = on_tick
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._folder_snapshot: dict[str, float] = {}
        self._folders_baselined: set[str] = set()
        self._warned_nonwindows = False

    # -- state ----------------------------------------------------------
    def _state(self, key: str, default: str = "") -> str:
        conn = _connect(self.config)
        try:
            r = conn.execute("SELECT value FROM watcher_state WHERE key = ?",
                             (key,)).fetchone()
            return r["value"] if r else default
        finally:
            conn.close()

    def _set_state(self, key: str, value: str) -> None:
        conn = _connect(self.config)
        try:
            conn.execute("INSERT OR REPLACE INTO watcher_state (key, value)"
                         " VALUES (?, ?)", (key, value))
            conn.commit()
        finally:
            conn.close()

    def is_paused(self) -> bool:
        return self._state("paused", "0") == "1"

    def pause(self) -> str:
        self._set_state("paused", "1")
        return "Nazar band kar di — ab kuch log nahi hoga. \"nazar chalu karo\" se wapas on karein."

    def resume(self) -> str:
        self._set_state("paused", "0")
        return "Nazar chalu kar di — activity dobara note ho rahi hai."

    # -- filtering ------------------------------------------------------
    def _excluded(self, app: str, title: str) -> bool:
        hay = f"{app} {title}".lower()
        words = get(self.config, "watcher.exclude", None)
        if words is None:
            words = DEFAULT_EXCLUDE
        return any(str(w).lower() in hay for w in words)

    # -- one capture cycle (testable without the thread) -----------------
    def capture_once(self) -> dict | None:
        """Capture active window once. Returns event dict or None."""
        if self.is_paused():
            return None
        try:
            info = self._window_fn()
        except Exception:
            info = None
        if not info:
            return None
        app = str(info.get("app", "") or "unknown")
        title = str(info.get("title", "") or "")
        if self._excluded(app, title):
            return {"excluded": True, "app": app}
        event = {"kind": "window", "app": app, "title": title[:300],
                 "path": "", "ts": _utcnow()}
        self._log_event(event)
        if self._on_tick:
            try:
                self._on_tick(event)
            except Exception:
                pass
        return event

    def _log_event(self, event: dict) -> None:
        conn = _connect(self.config)
        try:
            conn.execute(
                "INSERT INTO activity (ts, kind, app, title, path)"
                " VALUES (?, ?, ?, ?, ?)",
                (event.get("ts") or _utcnow(), event.get("kind", "window"),
                 event.get("app", ""), event.get("title", ""),
                 event.get("path", "")))
            conn.commit()
        finally:
            conn.close()

    # -- folder polling (optional, default OFF) ---------------------------
    def poll_folders(self) -> list[dict]:
        """Note new/changed files in configured folders. Returns events.

        Pehli poll sirf baseline snapshot hai (flood se bachne ke liye);
        us ke baad nayi ya changed files events banti hain.
        """
        folders = get(self.config, "watcher.folders", []) or []
        events: list[dict] = []
        for folder in folders:
            folder = os.path.expanduser(str(folder))
            if not os.path.isdir(folder):
                continue
            baselined = folder in self._folders_baselined
            try:
                names = sorted(os.listdir(folder))[:500]
            except OSError:
                continue
            for name in names:
                p = os.path.join(folder, name)
                try:
                    mt = os.path.getmtime(p)
                except OSError:
                    continue
                old = self._folder_snapshot.get(p)
                if old is None:
                    self._folder_snapshot[p] = mt
                    if baselined and not self._excluded("", name):
                        ev = {"kind": "file", "app": "", "title": name,
                              "path": p, "ts": _utcnow()}
                        self._log_event(ev)
                        events.append(ev)
                elif mt > old + 1:
                    self._folder_snapshot[p] = mt
                    ev = {"kind": "file", "app": "", "title": name,
                          "path": p, "ts": _utcnow()}
                    if not self._excluded("", name):
                        self._log_event(ev)
                        events.append(ev)
            self._folders_baselined.add(folder)
        # snapshot me se gayab files saaf karo
        for p in [k for k in self._folder_snapshot
                  if not os.path.exists(k)]:
            self._folder_snapshot.pop(p, None)
        return events

    def purge(self) -> int:
        """Delete activity older than retain_days. Returns deleted count."""
        try:
            days = int(get(self.config, "watcher.retain_days", 30) or 30)
        except (TypeError, ValueError):
            days = 30
        cutoff = (_dt.datetime.now() - _dt.timedelta(days=days)).isoformat(
            timespec="seconds")
        conn = _connect(self.config)
        try:
            cur = conn.execute("DELETE FROM activity WHERE ts < ?", (cutoff,))
            conn.commit()
            return cur.rowcount or 0
        finally:
            conn.close()

    def tick(self) -> str:
        """One full cycle: capture + folders + purge. Returns short status."""
        if self.is_paused():
            return "paused"
        ev = self.capture_once()
        self.poll_folders()
        self.purge()
        if ev is None:
            if not self._warned_nonwindows:
                self._warned_nonwindows = True
                return "no-window (Windows capture nahi mila — watcher Windows-only hai)"
            return "no-window"
        if ev.get("excluded"):
            return f"excluded: {ev['app']}"
        return f"logged: {ev['app']} — {ev['title'][:40]}"

    # -- thread ----------------------------------------------------------
    def start(self) -> str:
        if self._thread and self._thread.is_alive():
            return "Watcher pehle se chal raha hai."
        try:
            interval = int(get(self.config, "watcher.interval_sec", 10) or 10)
        except (TypeError, ValueError):
            interval = 10
        interval = max(2, interval)
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, args=(interval,),
                                        daemon=True, name="mba-jinn-watcher")
        self._thread.start()
        return f"Watcher chalu (har {interval}s)."

    def _loop(self, interval: int) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:
                pass
            self._stop.wait(interval)

    def stop(self) -> str:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)
            self._thread = None
        return "Watcher band."

    # -- queries ----------------------------------------------------------
    def recent(self, n: int = 20) -> list[dict]:
        conn = _connect(self.config)
        try:
            rows = conn.execute(
                "SELECT ts, kind, app, title, path FROM activity"
                " ORDER BY id DESC LIMIT ?", (max(1, n),)).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def count(self) -> int:
        conn = _connect(self.config)
        try:
            return conn.execute("SELECT COUNT(*) c FROM activity").fetchone()["c"]
        finally:
            conn.close()


# ---------------------------------------------------------------------------
# Module-level helpers (skills call these)
# ---------------------------------------------------------------------------

def pause_watcher(config: dict) -> str:
    return Watcher(config).pause()


def resume_watcher(config: dict) -> str:
    return Watcher(config).resume()


def watcher_status(config: dict) -> str:
    w = Watcher(config)
    enabled = bool(get(config, "watcher.enabled", False))
    state = "PAUSED (nazar band)" if w.is_paused() else "active"
    return (f"Watcher: {'ON' if enabled else 'OFF (config me watcher.enabled: true karein)'} | "
            f"state: {state} | logged events: {w.count()}")


def maybe_start_watcher(config: dict):
    """Boot hook: enabled ho to background watcher shuru karo. Safe no-op otherwise."""
    try:
        if not get(config, "watcher.enabled", False):
            return None
        w = Watcher(config)
        if w.is_paused():
            print("[watcher] paused hai (nazar band) — capture nahi hoga.")
            return w
        print("[watcher] " + w.start() + " (local only, koi cloud upload nahi)")
        return w
    except Exception as exc:
        print(f"[watcher] start nahi ho saka: {exc}")
        return None
