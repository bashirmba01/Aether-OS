"""Global Non-Swallowing Win32 Esc-Twice KillSwitch & Human Takeover Monitor.

Installs passive WH_KEYBOARD_LL and WH_MOUSE_LL hooks (always passing input through
via CallNextHookEx) so:
  - Pressing Esc twice within `window_s` (1.0 s) immediately halts all active pilot /
    background / Drive tasks, clears pending actions, and triggers `hands.request_stop()`.
  - Any genuine human mouse move (> 24 px), click, scroll, or keypress NOT tagged with
    AETHER_EVENT_TAG (0x05C7D1FE) immediately signals takeover (`user_input`) so Drive
    mode yields control cleanly to the user.
"""
from __future__ import annotations

import os
import threading
import time
from typing import Callable

from core.event_bus import publish

AETHER_EVENT_TAG = 0x05C7D1FE


class GlobalKillSwitch:
    """Thread-safe Esc×2 kill-switch and human-input takeover detector."""

    def __init__(self, window_s: float = 1.0, move_threshold_px: int = 24) -> None:
        self.window_s = float(window_s)
        self.move_threshold_px = int(move_threshold_px)
        self._lock = threading.Lock()
        self._stopped = threading.Event()
        self._takeover = threading.Event()
        self._last_esc_t = 0.0
        self._esc_count = 0
        self._reason = ""
        self._last_mouse_xy: tuple[int, int] | None = None
        self._monitor_active = False
        self._drive_active = False
        self._hook_thread: threading.Thread | None = None
        self._hook_tid: int = 0
        self._hooks_ready = threading.Event()
        self._callbacks: list[Callable[[str, str], None]] = []

    def add_callback(self, cb: Callable[[str, str], None]) -> None:
        with self._lock:
            self._callbacks.append(cb)

    def set_drive_active(self, active: bool) -> None:
        with self._lock:
            self._drive_active = bool(active)
            if not active:
                self._takeover.clear()
                self._last_mouse_xy = None

    def reset(self) -> None:
        with self._lock:
            self._stopped.clear()
            self._takeover.clear()
            self._reason = ""
            self._last_esc_t = 0.0
            self._esc_count = 0
            self._last_mouse_xy = None

    @property
    def stopped(self) -> bool:
        return self._stopped.is_set()

    @property
    def took_over(self) -> bool:
        return self._takeover.is_set()

    @property
    def reason(self) -> str:
        return self._reason

    def observe_event(self, kind: str, *, vk_code: int = 0, extra_info: int = 0, xy: tuple[int, int] | None = None, now: float | None = None) -> str:
        """Pure state handler (also unit-testable off Windows hooks).

        Returns: "ignored" | "none" | "takeover" | "kill"
        """
        if int(extra_info or 0) == AETHER_EVENT_TAG:
            return "ignored"
        t = time.monotonic() if now is None else float(now)

        if kind == "key_down" and int(vk_code) == 0x1B:  # VK_ESCAPE
            with self._lock:
                if self._last_esc_t > 0.0 and (t - self._last_esc_t) <= self.window_s:
                    self._esc_count += 1
                    self._last_esc_t = 0.0
                    self._trigger_locked("escape", "Esc pressed twice — emergency stop")
                    return "kill"
                self._last_esc_t = t
                self._esc_count = 1
                return "none"

        with self._lock:
            drive = self._drive_active
            if not drive:
                return "none"
            if kind == "mouse_move" and xy is not None:
                if self._last_mouse_xy is None:
                    self._last_mouse_xy = xy
                    return "none"
                dx = abs(xy[0] - self._last_mouse_xy[0])
                dy = abs(xy[1] - self._last_mouse_xy[1])
                if dx + dy < self.move_threshold_px:
                    return "none"
                self._last_mouse_xy = xy
            if kind in ("key_down", "mouse_down", "mouse_wheel", "mouse_move"):
                self._takeover.set()
                self._reason = "Paused: human input detected"
                cbs = list(self._callbacks)
            else:
                return "none"
        for cb in cbs:
            try:
                cb("user_input", "Paused: human input detected")
            except Exception:
                pass
        return "takeover"

    def trigger(self, scope: str = "escape", reason: str = "Stopped by user") -> None:
        with self._lock:
            self._trigger_locked(scope, reason)

    def _trigger_locked(self, scope: str, reason: str) -> None:
        already = self._stopped.is_set()
        self._stopped.set()
        if not self._reason:
            self._reason = reason
        cbs = list(self._callbacks)
        if already:
            return

        def _halt_all():
            try:
                from core import hands as hands_mod
                hands_mod.request_stop()
                hands_mod.release_all()
            except Exception:
                pass
            try:
                from core import policy as policy_mod
                policy_mod.get_pilot_manager().stop_task(None)
            except Exception:
                pass
            try:
                publish("pilot_halted", scope=scope, reason=reason, ts=time.time())
                publish("target_preview", cleared=True, withdrawn=True)
            except Exception:
                pass
            for cb in cbs:
                try:
                    cb(scope, reason)
                except Exception:
                    pass

        threading.Thread(target=_halt_all, name="aether-killswitch-halt", daemon=True).start()

    def ensure_started(self) -> bool:
        """Start low-level Win32 passive keyboard/mouse hooks on Windows (once per process)."""
        if os.name != "nt":
            return False
        with self._lock:
            if self._monitor_active:
                return True
            self._monitor_active = True
        self._hooks_ready.clear()
        self._hook_thread = threading.Thread(target=self._run_win32_hooks, name="aether-win32-hooks", daemon=True)
        self._hook_thread.start()
        self._hooks_ready.wait(timeout=1.5)
        return self._hook_tid != 0

    def stop_hooks(self) -> None:
        tid = self._hook_tid
        self._monitor_active = False
        if tid and os.name == "nt":
            try:
                import ctypes
                ctypes.windll.user32.PostThreadMessageW(tid, 0x0012, 0, 0)  # WM_QUIT
            except Exception:
                pass

    def _run_win32_hooks(self) -> None:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        self._hook_tid = int(kernel32.GetCurrentThreadId())

        WH_KEYBOARD_LL = 13
        WH_MOUSE_LL = 14
        WM_KEYDOWN = 0x0100
        WM_SYSKEYDOWN = 0x0104
        WM_MOUSEMOVE = 0x0200
        WM_LBUTTONDOWN = 0x0201
        WM_RBUTTONDOWN = 0x0204
        WM_MBUTTONDOWN = 0x0207
        WM_MOUSEWHEEL = 0x020A
        WM_MOUSEHWHEEL = 0x020E
        ULONG_PTR = ctypes.c_size_t
        LRESULT = ctypes.c_ssize_t

        class KBDLLHOOKSTRUCT(ctypes.Structure):
            _fields_ = [
                ("vkCode", wintypes.DWORD),
                ("scanCode", wintypes.DWORD),
                ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD),
                ("dwExtraInfo", ULONG_PTR),
            ]

        class MSLLHOOKSTRUCT(ctypes.Structure):
            _fields_ = [
                ("pt", wintypes.POINT),
                ("mouseData", wintypes.DWORD),
                ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD),
                ("dwExtraInfo", ULONG_PTR),
            ]

        HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
        user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
        user32.CallNextHookEx.restype = LRESULT

        def _kb_proc(nCode, wParam, lParam):
            try:
                if nCode >= 0 and lParam and wParam in (WM_KEYDOWN, WM_SYSKEYDOWN):
                    info = ctypes.cast(lParam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                    self.observe_event("key_down", vk_code=int(info.vkCode), extra_info=int(info.dwExtraInfo))
            except Exception:
                pass
            return user32.CallNextHookEx(None, nCode, wParam, lParam)

        def _ms_proc(nCode, wParam, lParam):
            try:
                if nCode >= 0 and lParam:
                    info = ctypes.cast(lParam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                    if wParam in (WM_LBUTTONDOWN, WM_RBUTTONDOWN, WM_MBUTTONDOWN):
                        self.observe_event("mouse_down", extra_info=int(info.dwExtraInfo), xy=(int(info.pt.x), int(info.pt.y)))
                    elif wParam in (WM_MOUSEWHEEL, WM_MOUSEHWHEEL):
                        self.observe_event("mouse_wheel", extra_info=int(info.dwExtraInfo), xy=(int(info.pt.x), int(info.pt.y)))
                    elif wParam == WM_MOUSEMOVE:
                        self.observe_event("mouse_move", extra_info=int(info.dwExtraInfo), xy=(int(info.pt.x), int(info.pt.y)))
            except Exception:
                pass
            return user32.CallNextHookEx(None, nCode, wParam, lParam)

        kb_cb = HOOKPROC(_kb_proc)
        ms_cb = HOOKPROC(_ms_proc)
        hk_kb = user32.SetWindowsHookExW(WH_KEYBOARD_LL, kb_cb, None, 0)
        hk_ms = user32.SetWindowsHookExW(WH_MOUSE_LL, ms_cb, None, 0)
        self._hooks_ready.set()

        msg = wintypes.MSG()
        try:
            while self._monitor_active:
                ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret <= 0:
                    break
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            if hk_kb:
                user32.UnhookWindowsHookEx(hk_kb)
            if hk_ms:
                user32.UnhookWindowsHookEx(hk_ms)
            self._monitor_active = False


_KILLSWITCH = GlobalKillSwitch()


def get_killswitch() -> GlobalKillSwitch:
    return _KILLSWITCH
