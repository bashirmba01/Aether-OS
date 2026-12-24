# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""PC context service (Phase 3 backend, v11) — what the agent knows about
this PC, locally and only with the user's permission.

Privacy rules (non-negotiable):
  * OFF by default: ``pc_context.enabled`` is False and ``roots`` is empty.
    With no roots configured, nothing is indexed at all.
  * Only user-configured folder roots are indexed — never the whole disk.
  * Only file/folder NAMES and paths are recorded. File CONTENTS are never
    read unless a skill explicitly asks for a specific file (and that skill
    goes through its own approval/policy path).
  * Ignore list (always skipped): ``.git``, ``node_modules``, ``venv``,
    ``__pycache__``, ``*.db``, and anything that looks like a secret/key
    (``*secret*``, ``*credential*``, ``*.pem``, ``*.key``, ``id_rsa*``).
  * Local only — nothing is uploaded anywhere. Turn it off any time with
    ``pc_context.enabled: false`` (or by clearing ``roots``).
  * Open windows/apps are read via the existing Windows watcher
    (``core.watcher._active_window_windows``) where available; on Linux /
    macOS that call degrades gracefully to "unknown" — never a crash.

The brain sees this context as ``jinn://pc/`` URIs (folders, open_apps,
current_work) plus a short prompt summary — the same ``jinn://`` pattern
Phase 2 memory uses, local only.
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any, Callable

from core.config import get

DEFAULT_IGNORE_DIRS = {".git", "node_modules", "venv", ".venv", "__pycache__",
                       ".idea", ".vscode", "dist", "build"}
DEFAULT_IGNORE_SUFFIXES = (".db", ".sqlite", ".sqlite3", ".pem", ".key", ".p12", ".pfx")
SECRET_NAME_MARKERS = ("secret", "credential", "password", "passwd", "token",
                       "private", "id_rsa", ".env")


def _is_ignored(name: str, *, extra_ignore: list[str] | None = None) -> bool:
    low = name.lower()
    if name in DEFAULT_IGNORE_DIRS:
        return True
    if low.endswith(DEFAULT_IGNORE_SUFFIXES):
        return True
    if any(m in low for m in SECRET_NAME_MARKERS):
        return True
    for pat in (extra_ignore or []):
        if pat and pat.lower() in low:
            return True
    return False


class PCContext:
    """Indexes configured roots (names/paths only) + open-app snapshot."""

    def __init__(self, config: dict | None = None, *,
                 window_fn: Callable[[], dict | None] | None = None):
        cfg = config or {}
        self.enabled = bool(get(cfg, "pc_context.enabled", False))
        raw_roots = get(cfg, "pc_context.roots", []) or []
        self.roots: list[str] = [str(r) for r in raw_roots if str(r).strip()]
        self.ignore: list[str] = [str(x) for x in (get(cfg, "pc_context.ignore", []) or [])]
        self.max_files_per_root = int(get(cfg, "pc_context.max_files_per_root", 500) or 500)
        self.max_depth = int(get(cfg, "pc_context.max_depth", 3) or 3)
        self._window_fn = window_fn  # injectable for tests; default: watcher
        self._index: dict[str, Any] = {"folders": [], "files": [], "roots": []}
        self._last_scan: float = 0.0
        self.current_work: str = ""
        self._open_apps: list[dict[str, str]] = []

    # -- indexing ---------------------------------------------------------
    def scan(self) -> dict[str, Any]:
        """(Re)index the configured roots. Returns the index dict.
        Disabled or no roots -> empty index, no disk walk at all."""
        self._index = {"folders": [], "files": [], "roots": []}
        if not self.enabled or not self.roots:
            self._last_scan = time.time()
            return self._index
        folders: list[str] = []
        files: list[str] = []
        for root in self.roots:
            root_p = Path(os.path.expanduser(root))
            self._index["roots"].append(str(root_p))
            if not root_p.is_dir():
                continue
            for dirpath, dirnames, filenames in os.walk(root_p):
                depth = len(Path(dirpath).relative_to(root_p).parts)
                if depth > self.max_depth:
                    dirnames[:] = []
                    continue
                dirnames[:] = [d for d in dirnames if not _is_ignored(d, extra_ignore=self.ignore)]
                rel_dir = os.path.relpath(dirpath, root_p)
                if rel_dir != ".":
                    folders.append(str(Path(root_p) / rel_dir))
                for fn in filenames:
                    if _is_ignored(fn, extra_ignore=self.ignore):
                        continue
                    files.append(str(Path(dirpath) / fn))
                    if len(files) >= self.max_files_per_root * len(self.roots):
                        break
                if len(files) >= self.max_files_per_root * len(self.roots):
                    break
        self._index = {"folders": sorted(folders), "files": sorted(files),
                       "roots": self._index["roots"]}
        self._last_scan = time.time()
        return self._index

    @property
    def index(self) -> dict[str, Any]:
        return self._index

    # -- open windows / apps ----------------------------------------------
    def refresh_open_apps(self) -> list[dict[str, str]]:
        """Snapshot the foreground window/app. Windows via the existing
        watcher helper; graceful 'unknown' elsewhere (Linux/macOS)."""
        fn = self._window_fn
        if fn is None:
            try:
                from core.watcher import _active_window_windows
                fn = _active_window_windows
            except Exception:
                fn = None
        self._open_apps = []
        if fn is not None:
            try:
                info = fn() or {}
                if info.get("app") or info.get("title"):
                    self._open_apps = [{"app": str(info.get("app") or "unknown"),
                                        "title": str(info.get("title") or "")}]
            except Exception:
                self._open_apps = []
        return list(self._open_apps)

    def note_work(self, description: str) -> None:
        """Record what the user/agent is currently working on (short label)."""
        self.current_work = str(description or "")[:280]

    # -- brain-facing views -------------------------------------------------
    def jinn_uris(self) -> list[str]:
        """``jinn://pc/`` URIs the brain can reference (names only)."""
        uris = ["jinn://pc/folders", "jinn://pc/open_apps", "jinn://pc/current_work"]
        for folder in self._index.get("folders", [])[:50]:
            uris.append(f"jinn://pc/folders/{Path(folder).name}")
        return uris

    def resolve_jinn_uri(self, uri: str) -> dict[str, Any] | None:
        """Resolve a ``jinn://pc/...`` URI to a small local dict."""
        if uri == "jinn://pc/folders":
            return {"uri": uri, "folders": list(self._index.get("folders", []))}
        if uri == "jinn://pc/open_apps":
            return {"uri": uri, "open_apps": self.refresh_open_apps()}
        if uri == "jinn://pc/current_work":
            return {"uri": uri, "current_work": self.current_work}
        return None

    def context_summary(self, *, max_chars: int = 800) -> str:
        """Short prompt-sized summary for the brain. Empty when off."""
        if not self.enabled:
            return ""
        parts: list[str] = []
        if self._index.get("roots"):
            parts.append("PC folders (user-configured): " + ", ".join(self._index["roots"]))
            if self._index.get("folders"):
                parts.append("Subfolders: " + ", ".join(
                    Path(f).name for f in self._index["folders"][:10]))
            if self._index.get("files"):
                parts.append(f"Files indexed (names only): {len(self._index['files'])}")
        apps = self.refresh_open_apps()
        if apps:
            parts.append("Open app: " + ", ".join(
                f"{a['app']} ({a['title']})" if a.get("title") else a["app"] for a in apps))
        if self.current_work:
            parts.append(f"Current work: {self.current_work}")
        out = " | ".join(parts)
        return out[:max_chars]

    def to_dict(self) -> dict[str, Any]:
        return {"enabled": self.enabled, "roots": list(self.roots),
                "folders": len(self._index.get("folders", [])),
                "files": len(self._index.get("files", [])),
                "open_apps": self.refresh_open_apps(),
                "current_work": self.current_work,
                "last_scan": self._last_scan}
