# MBA JINN — (c) 2026 Bashir — MIT License.
"""Haath — GUI automation: mouse + keyboard (click-by-click).

``pyautogui`` / ``pynput`` LAZY import hote hain (function ke andar), taake
ye module un ke baghair bhi import ho sake. Asal mouse/keyboard sirf tab
hilta hai jab:
  1. ``hands.enabled: true`` ho (default OFF),
  2. foreground window blocklist (bank/password/...) me na ho,
  3. replay interactive mode me ho + user ne confirm kiya ho.

``click_on_image`` kabhi andha click nahi karta — template screen par na
mile to ``HandsImageNotFoundError``.
"""

from __future__ import annotations

import os
import threading
import time

from .config import get


# ---------------------------------------------------------------- errors
class HandsError(Exception):
    """Base."""


class HandsDisabledError(HandsError):
    """hands.enabled false hai."""


class HandsBlockedError(HandsError):
    """Foreground window blocklist me hai — koi action nahi."""


class HandsRefusedError(HandsError):
    """Non-interactive replay refuse (fail-closed)."""


class HandsNotInstalledError(HandsError):
    """pyautogui/pynput install nahi."""


class HandsImageNotFoundError(HandsError):
    """Template screen par nahi mila — andha click nahi."""


class HandsInvalidCoordinatesError(HandsError):
    """Mouse coordinates screen bounds se bahar hain."""


# ------------------------------------------------------- lazy imports
def _load_pyautogui():
    try:
        import pyautogui  # noqa: WPS433 (lazy on purpose)
    except ImportError:
        raise HandsNotInstalledError(
            "pyautogui nahi mila — pehle `pip install -r requirements-gui.txt` chalao.")
    return pyautogui


def _load_pynput():
    try:
        from pynput import mouse as _m, keyboard as _k  # noqa: WPS433
    except ImportError:
        raise HandsNotInstalledError(
            "pynput nahi mila — pehle `pip install -r requirements-gui.txt` chalao.")
    return _m, _k


# ------------------------------------------------------- safety gates
def _blocklist_words(config: dict) -> list:
    from . import watcher as watcher_mod
    words = get(config, "watcher.exclude", None) or watcher_mod.DEFAULT_EXCLUDE
    extra = get(config, "hands.blocklist_extra", []) or []
    return [str(w).lower() for w in list(words) + list(extra) if w]


def active_window_blocked(config: dict) -> tuple | None:
    """Foreground window blocklisted ho to (app, title), warna None."""
    try:
        from . import watcher as watcher_mod
        win = watcher_mod._active_window_windows()
    except Exception:
        win = None
    if not win:
        if get(config, "hands.fail_closed_on_unknown_window", True):
            return ("unknown", "active window verify nahi ho saka")
        return None
    blob = f"{win.get('app', '')} {win.get('title', '')}".lower()
    for w in _blocklist_words(config):
        if w in blob:
            return (win.get("app", ""), win.get("title", ""))
    return None


def _gates(config: dict, for_replay: bool = False, interactive: bool = True) -> None:
    if not get(config, "hands.enabled", False):
        raise HandsDisabledError(
            "Haath OFF hai — pehle config.yaml me `hands.enabled: true` karo.")
    if for_replay and not interactive:
        raise HandsRefusedError(
            "Replay sirf tumhare samne (interactive mode) chal sakta hai — "
            "WhatsApp/remote par mana hai.")
    bw = active_window_blocked(config)
    if bw:
        raise HandsBlockedError(
            f"Samne '{bw[1] or bw[0]}' khula hai jo blocklist me hai — koi action nahi.")


# ------------------------------------------------------- primitives
def _screen_point(pg, x: int, y: int) -> tuple[int, int]:
    """Validate coordinates against the same display geometry used by PyAutoGUI."""
    try:
        px, py = int(x), int(y)
        width, height = pg.size()
    except (TypeError, ValueError, AttributeError) as exc:
        raise HandsInvalidCoordinatesError("Screen coordinates verify nahi ho sake.") from exc
    if width <= 0 or height <= 0 or not (0 <= px < width and 0 <= py < height):
        raise HandsInvalidCoordinatesError(
            f"Click roka gaya: ({px}, {py}) screen ke andar nahi hai ({width}x{height}).")
    return px, py


# ------------------------------------------------------- Stonic v3.1.26 Win32 DPI-aware SendInput
_DPI_AWARE_DONE = False
_LAST_AGENT_CURSOR: tuple[int, int] | None = None


def _is_mock_pyautogui(pg) -> bool:
    """True when ``pyautogui`` is an in-memory test stub without ``__file__``."""
    return pg is not None and not getattr(pg, "__file__", None)


def ensure_dpi_awareness() -> bool:
    """Enable PER_MONITOR_AWARE_V2 (-4) DPI awareness on Windows so pixel coords are true."""
    global _DPI_AWARE_DONE
    if _DPI_AWARE_DONE:
        return True
    if os.name != "nt":
        return False
    try:
        import ctypes
        user32 = ctypes.windll.user32
        try:
            user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        except Exception:
            try:
                user32.SetProcessDPIAware()
            except Exception:
                return False
        _DPI_AWARE_DONE = True
        return True
    except Exception:
        return False


def to_absolute_mouse_coords(
    x: int,
    y: int,
    width: int,
    height: int,
    *,
    origin_x: int = 0,
    origin_y: int = 0,
) -> tuple[int, int]:
    """Normalize screen coordinates into Win32 0..65535 absolute SendInput space."""
    w = max(2, int(width))
    h = max(2, int(height))
    ax = round((int(x) - int(origin_x)) * 65535 / (w - 1))
    ay = round((int(y) - int(origin_y)) * 65535 / (h - 1))
    return max(0, min(65535, ax)), max(0, min(65535, ay))


def get_cursor_pos() -> tuple[int, int] | None:
    """Return current physical Windows cursor ``(x, y)`` or None outside Windows."""
    if os.name != "nt":
        return None
    try:
        import ctypes
        from ctypes import wintypes
        pt = wintypes.POINT()
        if ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
            return int(pt.x), int(pt.y)
    except Exception:
        pass
    return None


def check_user_took_mouse(
    expected_xy: tuple[int, int] | None = None,
    *,
    threshold_px: int = 18,
) -> bool:
    """Return True if the human moved the physical cursor away from the agent's last target."""
    ref = expected_xy if expected_xy is not None else _LAST_AGENT_CURSOR
    if ref is None:
        return False
    cur = get_cursor_pos()
    if cur is None:
        return False
    import math
    return math.hypot(cur[0] - ref[0], cur[1] - ref[1]) > max(4, int(threshold_px))


def _win32_sendinput_types():
    import ctypes
    from ctypes import wintypes
    ULONG_PTR = ctypes.c_size_t

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class HARDWAREINPUT(ctypes.Structure):
        _fields_ = [
            ("uMsg", wintypes.DWORD),
            ("wParamL", wintypes.WORD),
            ("wParamH", wintypes.WORD),
        ]

    class _INPUT_UNION(ctypes.Union):
        _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]

    class INPUT(ctypes.Structure):
        _anonymous_ = ("_u",)
        _fields_ = [("type", wintypes.DWORD), ("_u", _INPUT_UNION)]

    return ctypes, INPUT, MOUSEINPUT, KEYBDINPUT


def sendinput_absolute_mouse(
    x: int,
    y: int,
    *,
    button: str = "left",
    clicks: int = 1,
    move_only: bool = False,
) -> bool:
    """Perform DPI-aware Win32 SendInput 0..65535 absolute mouse move/click."""
    global _LAST_AGENT_CURSOR
    if os.name != "nt":
        return False
    try:
        ensure_dpi_awareness()
        ctypes, INPUT, MOUSEINPUT, _ = _win32_sendinput_types()
        user32 = ctypes.windll.user32
        vx = int(user32.GetSystemMetrics(76))
        vy = int(user32.GetSystemMetrics(77))
        vw = int(user32.GetSystemMetrics(78)) or int(user32.GetSystemMetrics(0))
        vh = int(user32.GetSystemMetrics(79)) or int(user32.GetSystemMetrics(1))
        ax, ay = to_absolute_mouse_coords(x, y, vw, vh, origin_x=vx, origin_y=vy)

        INPUT_MOUSE = 0
        MOVE_ABS = 0x0001 | 0x8000 | 0x4000
        down_flag, up_flag = (0x0008, 0x0010) if button == "right" else (0x0002, 0x0004)
        TAG = 0x05C7D1FE

        events = [INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(dx=ax, dy=ay, mouseData=0, dwFlags=MOVE_ABS, time=0, dwExtraInfo=TAG))]
        if not move_only:
            for _ in range(max(1, int(clicks))):
                events.append(INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(dx=ax, dy=ay, mouseData=0, dwFlags=MOVE_ABS | down_flag, time=0, dwExtraInfo=TAG)))
                events.append(INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(dx=ax, dy=ay, mouseData=0, dwFlags=MOVE_ABS | up_flag, time=0, dwExtraInfo=TAG)))

        arr = (INPUT * len(events))(*events)
        sent = user32.SendInput(len(events), arr, ctypes.sizeof(INPUT))
        if sent > 0:
            _LAST_AGENT_CURSOR = (int(x), int(y))
            return True
    except Exception:
        pass
    return False


_VK_MAP = {
    "ctrl": 0x11, "control": 0x11, "lcontrol": 0xA2, "rcontrol": 0xA3,
    "shift": 0x10, "lshift": 0xA0, "rshift": 0xA1,
    "alt": 0x12, "option": 0x12, "menu": 0x12, "lalt": 0xA4, "ralt": 0xA5,
    "win": 0x5B, "cmd": 0x5B, "super": 0x5B, "lwin": 0x5B, "rwin": 0x5C,
    "enter": 0x0D, "return": 0x0D, "tab": 0x09, "space": 0x20,
    "esc": 0x1B, "escape": 0x1B, "backspace": 0x08, "delete": 0x08, "forwarddelete": 0x2E, "del": 0x2E,
    "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
    "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22, "pgup": 0x21, "pgdn": 0x22,
    "f1": 0x70, "f2": 0x71, "f3": 0x72, "f4": 0x73, "f5": 0x74, "f6": 0x75,
    "f7": 0x76, "f8": 0x77, "f9": 0x78, "f10": 0x79, "f11": 0x7A, "f12": 0x7B,
    "=": 0xBB, "plus": 0xBB, "-": 0xBD, "minus": 0xBD, "/": 0xBF, ".": 0xBE, ",": 0xBC,
}


def _resolve_vk(name: str) -> int | None:
    k = str(name or "").strip().lower()
    if k in _VK_MAP:
        return _VK_MAP[k]
    if len(k) == 1:
        o = ord(k)
        if 97 <= o <= 122:
            return o - 32
        if 48 <= o <= 57:
            return o
    return None


def sendinput_key_combo(keys: list[str] | tuple[str, ...]) -> bool:
    """Press and release a hotkey combo via tagged Win32 SendInput."""
    if os.name != "nt":
        return False
    vks = [_resolve_vk(k) for k in keys]
    if not vks or any(v is None for v in vks):
        return False
    try:
        ctypes, INPUT, _, KEYBDINPUT = _win32_sendinput_types()
        user32 = ctypes.windll.user32
        TAG = 0x05C7D1FE
        KEYEVENTF_KEYUP = 0x0002
        KEYEVENTF_EXTENDEDKEY = 0x0001
        EXT = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2E}
        events = []
        for vk in vks:
            flags = KEYEVENTF_EXTENDEDKEY if vk in EXT else 0
            events.append(INPUT(type=1, ki=KEYBDINPUT(wVk=vk, wScan=user32.MapVirtualKeyW(vk, 0), dwFlags=flags, time=0, dwExtraInfo=TAG)))
        for vk in reversed(vks):
            flags = KEYEVENTF_KEYUP | (KEYEVENTF_EXTENDEDKEY if vk in EXT else 0)
            events.append(INPUT(type=1, ki=KEYBDINPUT(wVk=vk, wScan=user32.MapVirtualKeyW(vk, 0), dwFlags=flags, time=0, dwExtraInfo=TAG)))
        arr = (INPUT * len(events))(*events)
        return user32.SendInput(len(events), arr, ctypes.sizeof(INPUT)) > 0
    except Exception:
        return False


def release_all() -> None:
    """Release standard modifier keys & mouse buttons cleanly on abort/stop."""
    if os.name != "nt":
        return
    try:
        ctypes, INPUT, MOUSEINPUT, KEYBDINPUT = _win32_sendinput_types()
        user32 = ctypes.windll.user32
        TAG = 0x05C7D1FE
        events = [
            INPUT(type=0, mi=MOUSEINPUT(dx=0, dy=0, mouseData=0, dwFlags=0x0004 | 0x0010, time=0, dwExtraInfo=TAG)),
        ]
        for vk in (0x10, 0xA0, 0xA1, 0x11, 0xA2, 0xA3, 0x12, 0xA4, 0xA5, 0x5B, 0x5C):
            if user32.GetAsyncKeyState(vk) & 0x8000:
                events.append(INPUT(type=1, ki=KEYBDINPUT(wVk=vk, wScan=0, dwFlags=0x0002, time=0, dwExtraInfo=TAG)))
        arr = (INPUT * len(events))(*events)
        user32.SendInput(len(events), arr, ctypes.sizeof(INPUT))
    except Exception:
        pass


def sendinput_unicode_text(text: str, *, pace_s: float = 0.015, should_stop=None) -> bool:
    """Type UTF-16 Unicode text directly via tagged Win32 SendInput with 15 ms per-char pacing."""
    if os.name != "nt":
        return False
    s = str(text or "")
    if not s:
        return True
    try:
        ensure_dpi_awareness()
        ctypes, INPUT, _, KEYBDINPUT = _win32_sendinput_types()
        user32 = ctypes.windll.user32
        INPUT_KEYBOARD = 1
        KEYEVENTF_KEYUP = 0x0002
        KEYEVENTF_UNICODE = 0x0004
        VK_RETURN = 0x0D
        VK_TAB = 0x09
        TAG = 0x05C7D1FE
        normalized = s.replace("\r\n", "\n").replace("\r", "\n")
        for idx, ch in enumerate(normalized):
            if should_stop is not None and should_stop():
                return False
            if stop_requested():
                return False
            events = []
            if ch == "\n":
                events.append(INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(wVk=VK_RETURN, wScan=0, dwFlags=0, time=0, dwExtraInfo=TAG)))
                events.append(INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(wVk=VK_RETURN, wScan=0, dwFlags=KEYEVENTF_KEYUP, time=0, dwExtraInfo=TAG)))
            elif ch == "\t":
                events.append(INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(wVk=VK_TAB, wScan=0, dwFlags=0, time=0, dwExtraInfo=TAG)))
                events.append(INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(wVk=VK_TAB, wScan=0, dwFlags=KEYEVENTF_KEYUP, time=0, dwExtraInfo=TAG)))
            else:
                raw_u16 = ch.encode("utf-16-le")
                for off in range(0, len(raw_u16), 2):
                    cu = int.from_bytes(raw_u16[off:off + 2], "little")
                    events.append(INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(wVk=0, wScan=cu, dwFlags=KEYEVENTF_UNICODE, time=0, dwExtraInfo=TAG)))
                for off in range(0, len(raw_u16), 2):
                    cu = int.from_bytes(raw_u16[off:off + 2], "little")
                    events.append(INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(wVk=0, wScan=cu, dwFlags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, time=0, dwExtraInfo=TAG)))
            arr = (INPUT * len(events))(*events)
            if user32.SendInput(len(events), arr, ctypes.sizeof(INPUT)) <= 0:
                return False
            if pace_s > 0 and idx + 1 < len(normalized):
                time.sleep(min(0.03, pace_s))
        return True
    except Exception:
        return False


def click(x: int, y: int, config: dict | None = None) -> str:
    _gates(config or {})
    pg = _load_pyautogui()
    px, py = _screen_point(pg, x, y)
    if os.name == "nt" and not _is_mock_pyautogui(pg) and sendinput_absolute_mouse(px, py, button="left", clicks=1):
        return f"Click ({px}, {py})."
    pg.click(px, py)
    return f"Click ({px}, {py})."


def double_click(x: int, y: int, config: dict | None = None) -> str:
    _gates(config or {})
    pg = _load_pyautogui()
    px, py = _screen_point(pg, x, y)
    if os.name == "nt" and not _is_mock_pyautogui(pg) and sendinput_absolute_mouse(px, py, button="left", clicks=2):
        return f"Double-click ({px}, {py})."
    pg.doubleClick(px, py)
    return f"Double-click ({px}, {py})."


def right_click(x: int, y: int, config: dict | None = None) -> str:
    _gates(config or {})
    pg = _load_pyautogui()
    px, py = _screen_point(pg, x, y)
    if os.name == "nt" and not _is_mock_pyautogui(pg) and sendinput_absolute_mouse(px, py, button="right", clicks=1):
        return f"Right-click ({px}, {py})."
    pg.rightClick(px, py)
    return f"Right-click ({px}, {py})."


def move(x: int, y: int, config: dict | None = None) -> str:
    _gates(config or {})
    pg = _load_pyautogui()
    px, py = _screen_point(pg, x, y)
    if os.name == "nt" and not _is_mock_pyautogui(pg) and sendinput_absolute_mouse(px, py, move_only=True):
        return f"Mouse ({px}, {py})."
    pg.moveTo(px, py)
    return f"Mouse ({px}, {py})."


def move_human(
    x: int,
    y: int,
    config: dict | None = None,
    *,
    slow: bool = False,
    should_stop=None,
    settle: bool = False,
) -> str:
    """Move cursor cleanly along a Fitts's-law curved trajectory (stops immediately on KillSwitch/takeover)."""
    cfg = config or {}
    _gates(cfg)
    pg = _load_pyautogui()
    px, py = _screen_point(pg, x, y)
    start = get_cursor_pos()
    if os.name != "nt" or _is_mock_pyautogui(pg) or start is None:
        return move(px, py, cfg)
    try:
        from core.motion_guard import human_pointer_path, settle_before_click_s
        route = human_pointer_path(start, (px, py), slow=slow)
        t0 = time.monotonic()
        for ix, iy, rt_ms in route:
            if should_stop is not None and should_stop():
                return f"Mouse paused ({ix}, {iy})."
            if stop_requested():
                return f"Mouse stopped ({ix}, {iy})."
            wait_s = (t0 + rt_ms / 1000.0) - time.monotonic()
            if wait_s > 0.002:
                time.sleep(min(0.04, wait_s))
            sendinput_absolute_mouse(ix, iy, move_only=True)
        if settle:
            time.sleep(settle_before_click_s())
        return f"Mouse ({px}, {py})."
    except Exception:
        return move(px, py, cfg)


def scroll(clicks: int, config: dict | None = None) -> str:
    _gates(config or {})
    _load_pyautogui().scroll(int(clicks))
    return f"Scroll {clicks}."


_BLOCKED_HOTKEYS = (
    frozenset({"win", "l"}),
    frozenset({"ctrl", "alt", "del"}),
    frozenset({"ctrl", "alt", "delete"}),
    frozenset({"cmd", "shift", "backspace"}),
)
_HOTKEY_ALIASES = {"command": "cmd", "control": "ctrl", "windows": "win", "super": "win", "option": "alt"}
_DANGEROUS_TYPE_RX = (
    r"curl\s+[^|\n]*\|\s*(?:bash|sh|pwsh)",
    r"powershell[^\n]*-enc(?:odedcommand)?\s+",
    r"\bformat\s+[a-z]:",
)


def _check_safe_type(text: str) -> None:
    import re
    s = str(text or "")
    for pat in _DANGEROUS_TYPE_RX:
        if re.search(pat, s, re.I):
            raise HandsBlockedError(f"Dangerous shell text typing blocked ({pat}).")


def _check_safe_hotkey(keys: tuple[str, ...]) -> None:
    canon = frozenset(_HOTKEY_ALIASES.get(str(k).strip().lower(), str(k).strip().lower()) for k in keys if str(k).strip())
    for b in _BLOCKED_HOTKEYS:
        if b.issubset(canon):
            raise HandsBlockedError(f"Destructive hotkey blocked: {'+'.join(sorted(b))}")


def type_text(text: str, config: dict | None = None) -> str:
    _gates(config or {})
    _check_safe_type(text)
    s = str(text)
    import sys as _sys
    pg_loaded = _sys.modules.get("pyautogui")
    if os.name == "nt" and not _is_mock_pyautogui(pg_loaded) and sendinput_unicode_text(s):
        return f"Type kiya ({len(s)} chars)."
    _load_pyautogui().write(s)
    return f"Type kiya ({len(s)} chars)."


def press(key: str, config: dict | None = None) -> str:
    _gates(config or {})
    _load_pyautogui().press(str(key))
    return f"Key '{key}' dabai."


def hotkey(*keys: str, config: dict | None = None) -> str:
    _gates(config or {})
    _check_safe_hotkey(keys)
    _load_pyautogui().hotkey(*[str(k) for k in keys])
    return f"Hotkey {'+'.join(keys)}."


def click_on_image(template_path: str, config: dict | None = None,
                   confidence: float | None = None) -> str:
    """Template ki tasveer screen par dhoond kar click. Na mile → error, andha click kabhi nahi."""
    cfg = config or {}
    _gates(cfg)
    pg = _load_pyautogui()
    conf = get(cfg, "hands.click_confidence", 0.8) if confidence is None else confidence
    box = None
    try:
        box = pg.locateOnScreen(str(template_path), confidence=float(conf))
    except Exception:
        # confidence ke liye opencv chahiye; na ho to exact match try karo
        try:
            box = pg.locateOnScreen(str(template_path))
        except Exception:
            box = None
    if not box:
        raise HandsImageNotFoundError(
            f"Tasveer screen par nahi mili: {template_path} — andha click nahi karunga.")
    cx, cy = pg.center(box)
    pg.click(cx, cy)
    return f"Tasveer pehchani aur click ({cx}, {cy})."


def screenshot(path: str | None = None, config: dict | None = None):
    """Screenshot lo. path diya to file save, warna PIL image return."""
    _gates(config or {})
    img = _load_pyautogui().screenshot(path)
    return path or img


# ------------------------------------------------------- emergency stop
_stop_event = threading.Event()


def request_stop() -> str:
    """Emergency stop — chal raha replay foran ruk jayega. Voice trigger: 'ruko'."""
    _stop_event.set()
    return "Rok diya — replay ruk jayega."


def reset_stop() -> None:
    _stop_event.clear()


def stop_requested() -> bool:
    return _stop_event.is_set()


# ------------------------------------------------------- recorder
class Recorder:
    """pynput se mouse+keyboard record karo. Listeners lazy start hote hain."""

    def __init__(self, config: dict | None = None):
        self.config = config or {}
        self.events: list = []
        self._mouse_listener = None
        self._kb_listener = None
        self._keybuf: list = []
        self._last_move = 0.0
        self._last_pos = (0, 0)
        self.recording = False

    # -- internal callbacks (tests inhe direct call kar sakte hain) --
    def _context(self) -> dict:
        try:
            from . import watcher as watcher_mod
            win = watcher_mod._active_window_windows() or {}
            return {"app": win.get("app", ""), "title": (win.get("title", "") or "")[:120]}
        except Exception:
            return {"app": "", "title": ""}

    def _on_click(self, x, y, button, pressed):
        if not pressed or not self.recording:
            return
        self._flush_keys()
        b = str(button).split(".")[-1]
        kind = {"left": "click", "right": "right_click"}.get(b, "click")
        self.events.append({"ts": time.time(), "kind": kind, "x": int(x), "y": int(y),
                            **self._context()})

    def _on_move(self, x, y):
        if not self.recording:
            return
        now = time.time()
        dx = abs(x - self._last_pos[0]) + abs(y - self._last_pos[1])
        if now - self._last_move > 0.75 and dx > 40:
            self._last_move = now
            self._last_pos = (x, y)
            self.events.append({"ts": now, "kind": "move", "x": int(x), "y": int(y)})

    def _on_scroll(self, x, y, dx, dy):
        if not self.recording:
            return
        self._flush_keys()
        self.events.append({"ts": time.time(), "kind": "scroll", "clicks": int(dy)})

    def _on_key(self, key):
        if not self.recording:
            return
        try:
            ch = key.char
        except Exception:
            ch = None
        if ch:
            self._keybuf.append(ch)
        else:
            self._flush_keys()
            name = str(key).split(".")[-1].strip("<>").lower().replace("_", "")
            self.events.append({"ts": time.time(), "kind": "key", "key": name})

    def _flush_keys(self):
        if self._keybuf:
            self.events.append({"ts": time.time(), "kind": "type",
                                "text": "".join(self._keybuf)})
            self._keybuf = []

    # -- public --
    def start(self) -> str:
        _gates(self.config)
        _m, _k = _load_pynput()
        self.recording = True
        self._mouse_listener = _m.Listener(on_click=self._on_click,
                                           on_move=self._on_move,
                                           on_scroll=self._on_scroll)
        self._kb_listener = _k.Listener(on_press=self._on_key)
        self._mouse_listener.start()
        self._kb_listener.start()
        return "Record ho raha hai — apna kaam karo."

    def stop(self) -> list:
        self.recording = False
        self._flush_keys()
        for lst in (self._mouse_listener, self._kb_listener):
            try:
                if lst:
                    lst.stop()
            except Exception:
                pass
        self._mouse_listener = self._kb_listener = None
        return self.events


# ------------------------------------------------------- replay
def execute_action(ev: dict, config: dict | None = None) -> str:
    """Ek recorded action chalao. Gates yahan bhi lagte hain."""
    cfg = config or {}
    kind = ev.get("kind")
    if kind == "click":
        return click(ev["x"], ev["y"], cfg)
    if kind == "double_click":
        return double_click(ev["x"], ev["y"], cfg)
    if kind == "right_click":
        return right_click(ev["x"], ev["y"], cfg)
    if kind == "move":
        return move(ev["x"], ev["y"], cfg)
    if kind == "scroll":
        return scroll(ev.get("clicks", 0), cfg)
    if kind == "click_image":
        return click_on_image(ev["template"], cfg)
    if kind == "type":
        return type_text(ev.get("text", ""), cfg)
    if kind == "key":
        return press(ev.get("key", "enter"), cfg)
    if kind == "hotkey":
        return hotkey(*ev.get("keys", []), config=cfg)
    return f"Unknown action '{kind}' — skip."


def describe_action(ev: dict) -> str:
    kind = ev.get("kind")
    if kind in ("click", "double_click", "right_click", "move"):
        return f"{kind} ({ev.get('x')}, {ev.get('y')})"
    if kind == "click_image":
        return f"click_image [{os.path.basename(str(ev.get('template')))}]"
    if kind == "scroll":
        return f"scroll {ev.get('clicks')}"
    if kind == "type":
        return f"type '{str(ev.get('text', ''))[:40]}'"
    if kind == "key":
        return f"key '{ev.get('key')}'"
    if kind == "hotkey":
        return f"hotkey {'+'.join(ev.get('keys', []))}"
    return f"? {kind}"


def describe_events(events: list, config: dict | None = None) -> str:
    """Bina gates ke dry-run jaisa khulasa (confirmation preview ke liye)."""
    cfg = config or {}
    max_actions = int(get(cfg, "hands.max_actions", 200) or 200)
    todo = list(events or [])[:max_actions]
    lines = [f"{i+1}. {describe_action(e)}" for i, e in enumerate(todo)]
    extra = f"\n...aur {len(events)-len(todo)} mazeed (cap {max_actions})" \
        if len(events or []) > len(todo) else ""
    return "\n".join(lines) + extra


def replay(events: list, config: dict | None = None, stop_flag=None,
           dry_run: bool = False, interactive: bool = True) -> str:
    """Recorded events dobara chalao. Safety gates FAIL-CLOSED."""
    cfg = config or {}
    _gates(cfg, for_replay=True, interactive=interactive)
    flag = stop_flag if stop_flag is not None else _stop_event
    max_actions = int(get(cfg, "hands.max_actions", 200) or 200)
    delay = float(get(cfg, "hands.action_delay", 0.4) or 0.4)

    todo = list(events or [])[:max_actions]
    if dry_run:
        return "Dry-run — kuch nahi chalaya. Ye hota:\n" + describe_events(events, cfg)

    done, skipped = 0, 0
    for ev in todo:
        if flag.is_set():
            return f"Rok diya gaya — {done} actions chale, {skipped} skip."
        bw = active_window_blocked(cfg)
        if bw:
            skipped += 1
            continue
        try:
            execute_action(ev, cfg)
            done += 1
        except HandsBlockedError:
            skipped += 1
        except HandsError as exc:
            skipped += 1
            if isinstance(exc, HandsImageNotFoundError):
                continue
        time.sleep(delay)
    reset_stop()
    tail = f", {skipped} skip (blocked/missing)" if skipped else ""
    return f"Replay mukammal — {done} actions chale{tail}."
