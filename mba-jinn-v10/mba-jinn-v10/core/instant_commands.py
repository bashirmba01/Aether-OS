"""Zero-LLM Instant Desktop & Browser Command Matcher for Aether Pilot.

Matches clear direct commands (~1 ms latency, no API call) and plans canonical
Freefall-style lines executed through the exact same SafetyGate and mode pipeline.
"""
from __future__ import annotations

from dataclasses import dataclass
import re
import time
from typing import Any
from urllib.parse import urlparse

REPEAT_WINDOW_S = 15.0
NOTCH_PX = 120
DEFAULT_NOTCHES = 3
MAX_NOTCHES = 30
MAX_OPEN_CHARS = 80

BROWSERS = frozenset({
    "chrome", "msedge", "edge", "comet", "brave", "firefox", "opera", "vivaldi",
    "arc", "chromium", "waterfox", "librewolf", "tor", "safari",
})
BROWSER_ONLY = frozenset({"find", "back", "forward", "reload", "new_tab"})

_POLITE_RE = re.compile(r"^(?:(?:hey|ok|okay|please|kindly|aether|mira|apex)\b[\s,!.:-]*)+", re.I)
_TRAIL_RE = re.compile(r"(?:[\s,]+(?:please|karo|kro|kar\s*do|kr\s*do|bhai|yaar|now|right\s+now))+[.!?]*$", re.I)

_SCROLL_RE = re.compile(
    r"^(?:scroll|scrol)(?:\s+(?:the\s+)?(?:page|screen))?\s+(up|down|left|right|upar|oopar|neeche|niche)"
    r"(?:\s+(?:by\s+)?(\d+|a\s+bit|a\s+little|a\s+lot|thora|thoda|zyada|more))?$",
    re.I,
)
_PAGE_RE = re.compile(r"^(half\s+(?:a\s+)?)?page\s+(up|down)$|^scroll\s+(half\s+a\s+page\s+)?(up|down)$", re.I)
_TAB_RE = re.compile(r"^(?:go\s+to\s+|switch\s+to\s+|open\s+)?(next|previous|prev|last|agla|pichla)\s+tab$", re.I)
_ZOOM_RE = re.compile(r"^zoom\s+(in|out|reset)$", re.I)
_CLICK_RE = re.compile(r"^(click|double[\s_-]*click|right[\s_-]*click)(?:\s+(?:here|there|now))?$", re.I)
_TYPE_RE = re.compile(r"^type\s+(.+)$", re.I)
_PRESS_RE = re.compile(r"^press\s+(?:key\s+)?([a-z0-9_+ -]+)$", re.I)
_OPEN_RE = re.compile(r"^(?:open|launch|kholo)\s+(.+)$", re.I)
_OPEN_SUFFIX_RE = re.compile(r"^(.+?)\s+(?:open(?:\s+(?:karo|kr\s*do|kar\s*do|kro))?|kholo|khol\s*do)$", re.I)
_REPEAT_RE = re.compile(r"^(again|one\s+more|a\s+little\s+more|thora\s+aur|aur)$", re.I)
_SHOW_NUMBERS_RE = re.compile(r"^(?:show\s+(?:the\s+)?numbers?|numbers?\s+(?:dikhao|dikha\s*do|show\s*karo))$", re.I)
_HIDE_NUMBERS_RE = re.compile(r"^(?:hide\s+(?:the\s+)?numbers?|numbers?\s+(?:chupao|hatao|band\s*karo|hide\s*karo))$", re.I)
_CLICK_NUM_RE = re.compile(
    r"^(?:click(?:\s+number|\s+no\.?)?\s+#?(\d{1,2})|#?(\d{1,2})\s+(?:par|pe)\s+click(?:\s+(?:karo|kro|kar\s*do))?)$",
    re.I,
)

_SITE_SHORTCUTS = {
    "youtube": "https://www.youtube.com/",
    "yt": "https://www.youtube.com/",
    "gmail": "https://mail.google.com/",
    "google": "https://www.google.com/",
    "whatsapp web": "https://web.whatsapp.com/",
    "github": "https://github.com/",
    "chatgpt": "https://chatgpt.com/",
    "facebook": "https://www.facebook.com/",
    "instagram": "https://www.instagram.com/",
}

_SHORTCUT_PHRASES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"^(?:find(?:\s+on\s+page|\s+in\s+page)?|open\s+find\s+bar)$", re.I), "find"),
    (re.compile(r"^(?:go\s+back|back|pichlay\s+page)$", re.I), "back"),
    (re.compile(r"^(?:go\s+forward|forward)$", re.I), "forward"),
    (re.compile(r"^(?:reload|refresh)(?:\s+(?:the\s+)?page)?$", re.I), "reload"),
    (re.compile(r"^(?:new\s+tab|open\s+(?:a\s+)?new\s+tab)$", re.I), "new_tab"),
    (re.compile(r"^(?:undo|wapas\s+undo)$", re.I), "undo"),
]

_TASKY_TYPE = re.compile(r"\b(in|into|on|under|search\s+bar|the\s+field|mein|me)\b", re.I)
_COMMON_TLDS = frozenset({"com", "org", "net", "io", "ai", "dev", "app", "edu", "gov", "pk", "uk", "co", "run", "site", "info", "me", "xyz"})


@dataclass(frozen=True)
class InstantIntent:
    kind: str
    lines: tuple[str, ...]
    summary: str
    scroll_delta: tuple[int, int] | None = None


def is_browser(app_name: str) -> bool:
    low = str(app_name or "").lower().removesuffix(".exe")
    return any(b in low for b in BROWSERS)


def _quote(text: str) -> str:
    return '"' + str(text or "").replace("\\", "\\\\").replace('"', '\\"') + '"'


def _unquote(s: str) -> str | None:
    t = s.strip()
    if len(t) >= 2 and ((t[0] == '"' and t[-1] == '"') or (t[0] == "'" and t[-1] == "'")):
        return t[1:-1]
    return None


def _shortcut_combo(action: str) -> str:
    mapping = {
        "find": "control+f",
        "back": "alt+left",
        "forward": "alt+right",
        "reload": "control+r",
        "new_tab": "control+t",
        "undo": "control+z",
    }
    return mapping[action]


def _normalize_open_target(raw: str) -> str | None:
    s = raw.strip().strip('"').strip("'").rstrip(".")
    if not s or len(s) > MAX_OPEN_CHARS or any(ord(c) < 32 for c in s):
        return None
    if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", s):
        u = urlparse(s)
        if u.scheme.lower() not in ("http", "https", "mailto"):
            return None
        return s
    # Reject compound instructions ("gmail and send...")
    if re.search(r"\b(and|aur|then|phir|send|type|click|write|script|file|research|search|trend\w*)\b", s, re.I):
        return None
    low_clean = re.sub(r"\s+", " ", s.lower()).strip()
    if low_clean in _SITE_SHORTCUTS:
        return _SITE_SHORTCUTS[low_clean]
    # Bare domain (e.g. "github.com", "openai.com/pricing") -> https://
    if " " not in s and "." in s and not s.lower().endswith((".app", ".exe", ".txt", ".md", ".pdf", ".docx", ".xlsx")):
        host = s.split("/", 1)[0].split(":", 1)[0].lower()
        parts = [p for p in host.split(".") if p]
        if len(parts) >= 2 and parts[-1] in _COMMON_TLDS:
            return "https://" + s
    return s


def match_instant(
    text: str,
    *,
    active_app: str = "",
    cursor: tuple[int, int] | None = None,
    screen_size: tuple[int, int] = (1920, 1080),
    last_scroll: tuple[int, int, float] | None = None,
    now: float | None = None,
) -> InstantIntent | None:
    """Match an unambiguous direct desktop command for ~1 ms execution."""
    raw = str(text or "").strip()
    if not raw or len(raw) > 220:
        return None
    try:
        from core.hinglish_norm import romanize_hinglish
        raw = romanize_hinglish(raw)
    except Exception:
        pass

    clean = _POLITE_RE.sub("", raw).strip()
    clean = _TRAIL_RE.sub("", clean).strip().rstrip("!.").strip()
    if not clean:
        return None

    w, h = max(1, int(screen_size[0])), max(1, int(screen_size[1]))
    cx, cy = cursor if cursor else (w // 2, h // 2)
    cx = max(0, min(w - 1, int(cx)))
    cy = max(0, min(h - 1, int(cy)))
    t_now = time.monotonic() if now is None else float(now)

    # 0. Set-of-Marks numbered badges overlay & pick-by-number
    if _SHOW_NUMBERS_RE.match(clean):
        return InstantIntent("numbers", ("numbers",), "Show numbered control badges")
    if _HIDE_NUMBERS_RE.match(clean):
        return InstantIntent("clear", ("clear",), "Hide numbered control badges")
    cnm = _CLICK_NUM_RE.match(clean)
    if cnm:
        num = int(cnm.group(1) or cnm.group(2))
        if 1 <= num <= 48:
            return InstantIntent("click_num", (f"click_num {num}",), f"Click numbered badge #{num}")

    # 1. Repeat last scroll
    rm = _REPEAT_RE.match(clean)
    if rm and last_scroll is not None:
        ldx, ldy, ts = last_scroll
        if (t_now - ts) <= REPEAT_WINDOW_S and (ldx != 0 or ldy != 0):
            half = "little" in clean.lower() or "thora" in clean.lower() or "thoda" in clean.lower()
            ndx = int(round(ldx * (0.5 if half else 1.0)))
            ndy = int(round(ldy * (0.5 if half else 1.0)))
            if ndx == 0 and ldx != 0:
                ndx = 1 if ldx > 0 else -1
            if ndy == 0 and ldy != 0:
                ndy = 1 if ldy > 0 else -1
            return InstantIntent(
                kind="repeat_scroll",
                lines=(f"scroll {cx} {cy} {ndx} {ndy}",),
                summary=f"Scroll again ({ndx}, {ndy})",
                scroll_delta=(ndx, ndy),
            )

    # 2. Scroll
    sm = _SCROLL_RE.match(clean)
    if sm:
        dword = sm.group(1).lower()
        amt = (sm.group(2) or "").lower().strip()
        notches = DEFAULT_NOTCHES
        if amt.isdigit():
            notches = max(1, min(MAX_NOTCHES, int(amt)))
        elif amt in ("a bit", "a little", "thora", "thoda"):
            notches = 1
        elif amt in ("a lot", "more", "zyada"):
            notches = 6
        px = notches * NOTCH_PX
        dx, dy = 0, 0
        if dword in ("down", "neeche", "niche"):
            dy = px
        elif dword in ("up", "upar", "oopar"):
            dy = -px
        elif dword == "left":
            dx = -px
        else:
            dx = px
        return InstantIntent(
            kind="scroll",
            lines=(f"scroll {cx} {cy} {dx} {dy}",),
            summary=f"Scroll {dword} ({notches}x)",
            scroll_delta=(dx, dy),
        )

    # 3. Page / half-page
    pm = _PAGE_RE.match(clean)
    if pm:
        is_half = bool(pm.group(1) or pm.group(3))
        dword = (pm.group(2) or pm.group(4) or "down").lower()
        if not is_half:
            key = "pagedown" if dword == "down" else "pageup"
            return InstantIntent("page_key", (f"press {key}",), f"Page {dword}")
        dy = int(h * 0.42) * (1 if dword == "down" else -1)
        return InstantIntent("scroll", (f"scroll {cx} {cy} 0 {dy}",), f"Half page {dword}", (0, dy))

    # 4. Tabs
    tm = _TAB_RE.match(clean)
    if tm:
        which = tm.group(1).lower()
        combo = "control+shift+tab" if which in ("previous", "prev", "last", "pichla") else "control+tab"
        return InstantIntent("tab", (f"press {combo}",), f"Switch to {which} tab")

    # 5. Zoom
    zm = _ZOOM_RE.match(clean)
    if zm:
        zdir = zm.group(1).lower()
        key = "control+0" if zdir == "reset" else ("control+=" if zdir == "in" else "control+-")
        return InstantIntent("zoom", (f"press {key}",), f"Zoom {zdir}")

    # 6. Shortcuts (find/back/forward/reload/new tab only when browser is focused, undo always)
    for rx, action in _SHORTCUT_PHRASES:
        if rx.match(clean):
            if action in BROWSER_ONLY and active_app and not is_browser(active_app):
                return None
            if action in BROWSER_ONLY and not active_app:
                return None
            return InstantIntent("shortcut", (f"press {_shortcut_combo(action)}",), f"Shortcut {action}")

    # 7. Direct clicks
    cm = _CLICK_RE.match(clean)
    if cm:
        what = cm.group(1).lower()
        if "double" in what:
            return InstantIntent("double", (f"double {cx} {cy}",), f"Double-click ({cx}, {cy})")
        if "right" in what:
            return InstantIntent("click", (f"click {cx} {cy} right",), f"Right-click ({cx}, {cy})")
        return InstantIntent("click", (f"click {cx} {cy}",), f"Click ({cx}, {cy})")

    # 8. Direct `press <combo>`
    km = _PRESS_RE.match(clean)
    if km:
        combo = "+".join(p.strip().lower() for p in re.split(r"[+\s]+", km.group(1)) if p.strip())
        if combo and len(combo.split("+")) <= 5:
            return InstantIntent("press", (f"press {combo}",), f"Press {combo}")

    # 9. Explicit `type "..."` (or simple short unquoted text without target locator words)
    ym = _TYPE_RE.match(clean)
    if ym:
        rest = ym.group(1).strip()
        q = _unquote(rest)
        if q is not None:
            return InstantIntent("type", (f"type {_quote(q)}",), f"Type {len(q)} chars")
        if len(rest) <= 120 and not _TASKY_TYPE.search(rest):
            return InstantIntent("type", (f"type {_quote(rest)}",), f"Type '{rest[:30]}'")
        return None

    # 10. Simple `open <app|url|folder>` (or Roman Urdu `<app> open karo`)
    om = _OPEN_RE.match(clean) or _OPEN_SUFFIX_RE.match(clean)
    if om:
        target = _normalize_open_target(om.group(1))
        if target and (len(target.split()) <= 3 or target.startswith(("http://", "https://", "mailto:"))):
            return InstantIntent("open", (f"open {_quote(target)}",), f"Open {target}")

    return None
