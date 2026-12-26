"""Persistent Interactive Browser Automation MCP Server (Playwright + Edge/Chrome).

Maintains a live persistent browser context with saved cookies/sessions across runs
(%APPDATA%/MBACopilotPro/browser_profile), indexed DOM snapshots [1..N] for click/type/
contenteditable/upload interactions, and strict anti-bot/CAPTCHA human handoff.
"""
from __future__ import annotations

import atexit
import json
import os
from pathlib import Path
import re
import sys
import time
import urllib.parse

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from core import site_vault  # noqa: E402

PROTOCOL_VERSION = "2024-11-05"


def _cli_profile_arg() -> str:
    for idx, arg in enumerate(sys.argv):
        if arg == "--profile" and idx + 1 < len(sys.argv):
            return sys.argv[idx + 1].strip()
        if arg.startswith("--profile="):
            return arg.split("=", 1)[1].strip()
    return os.environ.get("MBA_AGENT_ID", "").strip()


_AGENT_ID = _cli_profile_arg()
# APPDATA only exists on Windows; without it Path("")/"MBACopilotPro" is a
# RELATIVE path, so Linux/macOS runs created ./MBACopilotPro in the CWD and
# the "persistent" profile moved with the working directory.
_APPDATA_ROOT = (Path(os.environ["APPDATA"]) / "MBACopilotPro"
                 if os.environ.get("APPDATA")
                 else Path.home() / ".mba-jinn" / "MBACopilotPro")
_ENV_PROFILE_DIR = os.environ.get("MBA_AGENT_PROFILE_DIR", "").strip()
if _ENV_PROFILE_DIR:
    PROFILE_DIR = Path(os.path.expanduser(_ENV_PROFILE_DIR))
elif _AGENT_ID:
    PROFILE_DIR = _APPDATA_ROOT / "agent_profiles" / re.sub(r"[^A-Za-z0-9_-]", "_", _AGENT_ID)
else:
    PROFILE_DIR = _APPDATA_ROOT / "browser_profile"

_SCREEN_PATH = Path(
    os.path.expanduser(os.environ.get("MBA_AGENT_SCREEN_PATH", "").strip())
) if os.environ.get("MBA_AGENT_SCREEN_PATH", "").strip() else (PROFILE_DIR / "live_screen.jpg")
_META_PATH = PROFILE_DIR / "live_meta.json"

_PW = None
_CTX = None
_ACTIVE_PAGE = None
_LAST_CURSOR: dict = {"xNorm": 0.5, "yNorm": 0.5, "action": "", "label": "", "ts": 0.0}

_SNAPSHOT_JS = r"""
({ maxItems = 60, filterText = "" } = {}) => {
  const ft = (filterText || '').toLowerCase();
  const vw = Math.max(1, window.innerWidth || 1280);
  const vh = Math.max(1, window.innerHeight || 800);
  const isVisible = (el, offX, offY) => {
    try {
      if (typeof el.checkVisibility === 'function') {
        if (!el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true })) return false;
      }
    } catch (_) {}
    const doc = el.ownerDocument || document;
    const win = doc.defaultView || window;
    const style = win.getComputedStyle(el);
    if (!style || style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') return false;
    const r = el.getBoundingClientRect();
    if (r.width <= 2 || r.height <= 2) return false;
    const top = r.top + offY;
    const bottom = r.bottom + offY;
    return bottom >= -120 && top <= (vh + 900);
  };

  const clearRefs = (root) => {
    try {
      root.querySelectorAll('[data-mba-ref],[data-stonic-ref]').forEach(el => {
        el.removeAttribute('data-mba-ref');
        el.removeAttribute('data-stonic-ref');
      });
    } catch (_) {}
  };
  clearRefs(document);

  const selectors = [
    'a[href]', 'button', 'input', 'textarea', 'select', 'summary', 'details > summary',
    '[contenteditable="true"]', '[contenteditable=""]',
    '[role="button"]', '[role="textbox"]', '[role="link"]', '[role="combobox"]',
    '[role="menuitem"]', '[role="option"]', '[role="tab"]', '[role="checkbox"]', '[role="switch"]',
    '[role="row"]', 'tr[jsaction]', 'span[email]'
  ];
  const selJoined = selectors.join(',');
  const seen = new Set();
  const candidates = [];

  const collectRoot = (root, offX, offY, frameDepth) => {
    if (!root || frameDepth > 3) return;
    clearRefs(root);
    let matched = [];
    try { matched = root.querySelectorAll(selJoined); } catch (_) { matched = []; }
    for (const el of matched) {
      if (!seen.has(el) && isVisible(el, offX, offY)) {
        seen.add(el);
        candidates.push({ el, offX, offY, frameDepth });
      }
    }
    let allEls = [];
    try { allEls = root.querySelectorAll('*'); } catch (_) { allEls = []; }
    for (const node of allEls) {
      if (node.shadowRoot) collectRoot(node.shadowRoot, offX, offY, frameDepth + 1);
      if (node.tagName === 'IFRAME') {
        try {
          const doc = node.contentDocument;
          if (doc && doc.body) {
            const ir = node.getBoundingClientRect();
            collectRoot(doc, offX + ir.left, offY + ir.top, frameDepth + 1);
          }
        } catch (_) {}
      }
    }
  };
  collectRoot(document, 0, 0, 0);

  const items = [];
  const boxes = [];
  let idx = 0;
  for (const { el, offX, offY, frameDepth } of candidates) {
    const tag = el.tagName.toLowerCase();
    const type = (el.getAttribute('type') || '').toLowerCase();
    const role = el.getAttribute('role') || (el.isContentEditable ? 'textbox' : tag);
    const aria = el.getAttribute('aria-label') || el.getAttribute('placeholder') || el.getAttribute('title') || el.getAttribute('email') || '';
    const txt = (el.innerText || el.value || '').replace(/\s+/g, ' ').trim();
    const label = (aria || txt || el.getAttribute('name') || el.id || '').slice(0, 90);
    if (!label && tag !== 'input' && tag !== 'textarea' && tag !== 'select' && !el.isContentEditable) continue;
    const rowText = `${tag} ${role} ${type} ${label}`.toLowerCase();
    if (ft && !rowText.includes(ft)) continue;
    idx += 1;
    el.setAttribute('data-mba-ref', String(idx));
    el.setAttribute('data-stonic-ref', String(idx));
    const rect = el.getBoundingClientRect();
    const left = rect.left + offX;
    const top = rect.top + offY;
    if (top >= 0 && top < vh && left >= 0 && left < vw && boxes.length < 36) {
      boxes.push({
        ref: idx,
        role: String(role).slice(0, 20),
        label: label.slice(0, 48),
        xNorm: Number((left / vw).toFixed(4)),
        yNorm: Number((top / vh).toFixed(4)),
        wNorm: Number((Math.min(vw - left, rect.width) / vw).toFixed(4)),
        hNorm: Number((Math.min(vh - top, rect.height) / vh).toFixed(4)),
      });
    }
    const flags = [];
    if (el.disabled || el.getAttribute('aria-disabled') === 'true') flags.push('disabled');
    if (el.checked || el.getAttribute('aria-checked') === 'true') flags.push('checked');
    if (frameDepth > 0) flags.push(frameDepth === 1 ? 'nested' : `d${frameDepth}`);
    let info = `[${idx}] ${role}`;
    if (type && type !== role) info += `(${type})`;
    if (el.isContentEditable) info += '(editable)';
    if (flags.length) info += `[${flags.join(',')}]`;
    if (label) info += ` "${label}"`;
    if (tag === 'a' && el.getAttribute('href')) info += ` -> ${el.getAttribute('href').slice(0, 60)}`;
    items.push(info);
    if (items.length >= maxItems) break;
  }

  const bodyText = (document.body ? document.body.innerText : '').replace(/\n{3,}/g, '\n\n').trim().slice(0, 2600);
  const lowBody = bodyText.toLowerCase();
  const hrefLow = (location.href || '').toLowerCase();
  const hasCaptcha = Boolean(
    document.querySelector('iframe[src*="recaptcha"], iframe[src*="hcaptcha"], iframe[src*="turnstile"], .cf-turnstile, #challenge-form')
    || /\/checkpoint(\/|$|\?)|checkpoint\.facebook\.com|\/login\/identify/i.test(hrefLow)
    || /verify you are human|are you a robot|security check required|complete the captcha|suspicious login|verify your identity|confirm your identity|your account has been (locked|disabled)|complete a security check|action blocked/i.test(lowBody)
  );
  const hasPasswordInput = Boolean(document.querySelector('input[type="password"]'));
  const uploadPctMatch = bodyText.match(/(\d{1,3})\s*%\s*(?:uploaded|complete|processing|ready)?/i);
  const uploadDone = /upload complete|100%\s*(?:uploaded|complete|ready)|checks complete|finished uploading|video is ready/i.test(lowBody)
    || (Boolean(uploadPctMatch && uploadPctMatch[1] === '100') && !/processing video|checking your video/i.test(lowBody));
  const uploadPending = !uploadDone && /uploading|processing video|checking your video|sd version/i.test(lowBody);
  return {
    url: location.href,
    title: document.title,
    items,
    boxes,
    text: bodyText,
    hasCaptcha,
    hasPasswordInput,
    uploadPending,
    uploadPct: uploadPctMatch ? uploadPctMatch[1] : ""
  };
}
"""

_SELECT_JS = r"""
(el, targetVal) => {
  if (!el || el.tagName !== 'SELECT') return { ok: false, reason: 'not a <select> element' };
  const opts = Array.from(el.options || []);
  const tv = String(targetVal || '').trim();
  const tl = tv.toLowerCase();
  let chosen = opts.find(o => o.value === tv || o.text.trim() === tv)
    || opts.find(o => o.value.toLowerCase() === tl || o.text.trim().toLowerCase() === tl)
    || opts.find(o => o.value.toLowerCase().startsWith(tl) || o.text.trim().toLowerCase().startsWith(tl))
    || opts.find(o => o.value.toLowerCase().includes(tl) || o.text.trim().toLowerCase().includes(tl));
  if (!chosen) return { ok: false, reason: 'option not found', available: opts.slice(0, 15).map(o => o.text.trim()) };
  el.value = chosen.value;
  chosen.selected = true;
  el.dispatchEvent(new Event('input', { bubbles: true }));
  el.dispatchEvent(new Event('change', { bubbles: true }));
  return { ok: true, value: chosen.value, label: chosen.text.trim() };
}
"""

_EXTRACT_STRUCTURED_JS = r"""
() => {
  const headings = Array.from(document.querySelectorAll('h1,h2,h3')).slice(0, 25).map(h => ({
    tag: h.tagName.toLowerCase(),
    text: (h.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 140)
  })).filter(h => h.text);
  const links = Array.from(document.querySelectorAll('a[href]')).slice(0, 40).map(a => ({
    text: (a.innerText || a.getAttribute('aria-label') || '').replace(/\s+/g, ' ').trim().slice(0, 80),
    href: a.href
  })).filter(l => l.href && !l.href.startsWith('javascript:'));
  const tables = Array.from(document.querySelectorAll('table')).slice(0, 4).map(t =>
    Array.from(t.querySelectorAll('tr')).slice(0, 12).map(tr =>
      Array.from(tr.querySelectorAll('th,td')).slice(0, 8).map(c => (c.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 60))
    )
  );
  const metaDesc = (document.querySelector('meta[name="description"]') || {}).content || '';
  return {
    title: document.title,
    url: location.href,
    meta_description: metaDesc,
    headings,
    links,
    tables,
    text: (document.body ? document.body.innerText : '').replace(/\n{3,}/g, '\n\n').trim().slice(0, 5000)
  };
}
"""


def _find_browser_exe() -> tuple[str | None, str | None]:
    env_exe = os.environ.get("MBA_BROWSER_EXE", "").strip()
    if env_exe and os.path.isfile(env_exe):
        return env_exe, None
    if os.name != "nt":
        import shutil as _shutil
        for name in ("google-chrome", "google-chrome-stable", "chromium",
                     "chromium-browser", "microsoft-edge", "brave-browser"):
            found = _shutil.which(name)
            if found:
                return found, None
        for exe in ("/usr/bin/google-chrome", "/usr/bin/chromium",
                    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"):
            if os.path.isfile(exe):
                return exe, None
        return None, None  # Playwright's bundled Chromium will be used
    for exe in (
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ):
        if os.path.isfile(exe):
            return exe, None
    for exe in (
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ):
        if os.path.isfile(exe):
            return exe, "msedge"
    return None, None


def _parse_proxy_cfg(raw: str) -> dict | None:
    s = (raw or "").strip()
    if not s:
        return None
    if s.startswith("{"):
        try:
            obj = json.loads(s)
            if isinstance(obj, dict) and obj.get("server"):
                out = {"server": str(obj["server"]).strip()}
                if obj.get("username"):
                    out["username"] = str(obj["username"])
                if obj.get("password"):
                    out["password"] = str(obj["password"])
                return out
        except Exception:
            pass
    if "://" not in s:
        s = "http://" + s
    p = urllib.parse.urlparse(s)
    if not p.hostname:
        return None
    port_part = f":{p.port}" if p.port else ""
    out: dict = {"server": f"{p.scheme}://{p.hostname}{port_part}"}
    if p.username:
        out["username"] = urllib.parse.unquote(p.username)
    if p.password:
        out["password"] = urllib.parse.unquote(p.password)
    return out


def _note_cursor(page, x_norm: float, y_norm: float, action: str = "click", label: str = "") -> None:
    global _LAST_CURSOR
    _LAST_CURSOR = {
        "xNorm": max(0.01, min(0.99, float(x_norm))),
        "yNorm": max(0.01, min(0.99, float(y_norm))),
        "action": str(action or "click")[:24],
        "label": str(label or "")[:48],
        "ts": time.time(),
    }


def _note_locator_cursor(page, loc, action: str = "click", label: str = "") -> None:
    try:
        vp = page.viewport_size or {"width": 1280, "height": 800}
        box = loc.bounding_box(timeout=1200)
        if box:
            cx = (box["x"] + box["width"] * 0.5) / max(1, vp.get("width", 1280))
            cy = (box["y"] + box["height"] * 0.5) / max(1, vp.get("height", 800))
            _note_cursor(page, cx, cy, action=action, label=label)
    except Exception:
        pass


def _write_live_frame(page, *, has_captcha: bool = False, boxes: list | None = None) -> None:
    """Atomically capture compact JPEG + metadata + DOM boxes + AI cursor for Visual Hub."""
    if page is None:
        return
    try:
        if page.is_closed():
            return
        _SCREEN_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp_img = _SCREEN_PATH.with_suffix(".tmp.jpg")
        page.screenshot(path=str(tmp_img), type="jpeg", quality=62, full_page=False, timeout=5000)
        os.replace(tmp_img, _SCREEN_PATH)
        elem_boxes = boxes
        if elem_boxes is None:
            try:
                snap_res = page.evaluate(_SNAPSHOT_JS, {"maxItems": 36, "filterText": ""})
                if isinstance(snap_res, dict):
                    elem_boxes = snap_res.get("boxes") or []
            except Exception:
                elem_boxes = []
        meta = {
            "agent_id": _AGENT_ID or "default",
            "url": page.url,
            "title": (page.title() or "")[:120],
            "ts": time.time(),
            "hasCaptcha": bool(has_captcha),
            "aiCursor": _LAST_CURSOR if _LAST_CURSOR.get("ts") else None,
            "elements": (elem_boxes or [])[:36],
        }
        tmp_meta = _META_PATH.with_suffix(".tmp.json")
        tmp_meta.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp_meta, _META_PATH)
    except Exception:
        pass


def _ensure_page():
    global _PW, _CTX, _ACTIVE_PAGE
    if _CTX is not None:
        try:
            pages = [p for p in _CTX.pages if not p.is_closed()]
            if _ACTIVE_PAGE is not None and not _ACTIVE_PAGE.is_closed():
                return _ACTIVE_PAGE
            if pages:
                _ACTIVE_PAGE = pages[-1]
                return _ACTIVE_PAGE
            _ACTIVE_PAGE = _CTX.new_page()
            return _ACTIVE_PAGE
        except Exception:
            _close_browser()

    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError(
            "Playwright installed nahi hai — browser pilot ke liye chalao: "
            "pip install playwright (Windows par installed Chrome/Edge use "
            "hoga; Linux/macOS par 'playwright install chromium' bhi). "
            f"Import error: {exc}") from exc

    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    _PW = sync_playwright().start()
    exe, channel = _find_browser_exe()
    headless = str(os.environ.get("STONIC_BROWSER_HEADLESS", "0")).strip() == "1"
    vp_raw = os.environ.get("MBA_AGENT_VIEWPORT", "1366x840").lower()
    try:
        vw, vh = [int(x) for x in vp_raw.split("x", 1)]
    except Exception:
        vw, vh = 1366, 840
    launch_kwargs = {
        "user_data_dir": str(PROFILE_DIR),
        "headless": headless,
        "viewport": {"width": vw, "height": vh},
        "args": [
            "--disable-blink-features=AutomationControlled",
            "--no-first-run",
            "--no-default-browser-check",
        ],
    }
    ua = os.environ.get("MBA_AGENT_UA", "").strip()
    if ua:
        launch_kwargs["user_agent"] = ua
    loc_env = os.environ.get("MBA_AGENT_LOCALE", "").strip()
    if loc_env:
        launch_kwargs["locale"] = loc_env
    tz_env = os.environ.get("MBA_AGENT_TIMEZONE", "").strip()
    if tz_env:
        launch_kwargs["timezone_id"] = tz_env
    proxy_cfg = _parse_proxy_cfg(os.environ.get("MBA_AGENT_PROXY", ""))
    if proxy_cfg:
        launch_kwargs["proxy"] = proxy_cfg
    if exe:
        launch_kwargs["executable_path"] = exe
    elif channel:
        launch_kwargs["channel"] = channel

    cdp_url = os.environ.get("MBA_AGENT_CDP_URL", "").strip()
    if cdp_url:
        try:
            cdp_browser = _PW.chromium.connect_over_cdp(cdp_url, timeout=12000)
            ctx_opts: dict = {"viewport": {"width": vw, "height": vh}}
            if ua:
                ctx_opts["user_agent"] = ua
            if loc_env:
                ctx_opts["locale"] = loc_env
            if tz_env:
                ctx_opts["timezone_id"] = tz_env
            _CTX = cdp_browser.new_context(**ctx_opts)
            pages = [p for p in _CTX.pages if not p.is_closed()]
            _ACTIVE_PAGE = pages[0] if pages else _CTX.new_page()
            return _ACTIVE_PAGE
        except Exception:
            _CTX = None

    try:
        _CTX = _PW.chromium.launch_persistent_context(**launch_kwargs)
    except Exception:
        # Remove orphaned Chromium Singleton lock files ONLY if left behind on primary profile directory
        for lf in ("SingletonLock", "SingletonCookie", "SingletonSocket"):
            try:
                lp = PROFILE_DIR / lf
                if lp.exists():
                    lp.unlink()
            except Exception:
                pass
        try:
            _CTX = _PW.chromium.launch_persistent_context(**launch_kwargs)
        except Exception:
            alt_dir = PROFILE_DIR.parent / f"{PROFILE_DIR.name}_{os.getpid()}"
            alt_dir.mkdir(parents=True, exist_ok=True)
            launch_kwargs["user_data_dir"] = str(alt_dir)
            _CTX = _PW.chromium.launch_persistent_context(**launch_kwargs)

    pages = [p for p in _CTX.pages if not p.is_closed()]
    _ACTIVE_PAGE = pages[0] if pages else _CTX.new_page()
    return _ACTIVE_PAGE


def _close_browser():
    global _PW, _CTX, _ACTIVE_PAGE
    _ACTIVE_PAGE = None
    if _CTX is not None:
        try:
            _CTX.close()
        except Exception:
            pass
        _CTX = None
    if _PW is not None:
        try:
            _PW.stop()
        except Exception:
            pass
        _PW = None


atexit.register(_close_browser)


def _format_snapshot(page, max_items: int = 55, filter_text: str = "") -> str:
    try:
        data = page.evaluate(_SNAPSHOT_JS, {"maxItems": max_items, "filterText": filter_text})
    except Exception as exc:
        _write_live_frame(page)
        return f"URL: {page.url}\nSnapshot error: {exc}"

    _write_live_frame(page, has_captcha=bool(data.get("hasCaptcha")))
    lines = [
        f"Title: {data.get('title') or '(untitled)'}",
        f"URL: {data.get('url')}",
    ]
    if data.get("hasCaptcha"):
        lines.append(
            "NOTICE: HUMAN_VERIFICATION_REQUIRED — Website ne CAPTCHA / anti-bot verification dikhayi hai. "
            "Bypass mat karo; user se kahen ke visible browser window mein khud verify karein, phir continue karein."
        )
    elif data.get("hasPasswordInput"):
        lines.append(
            "NOTICE: LOGIN_PAGE_DETECTED — Login form nazar aa raha hai. Agar site_vault mein account saved hai to "
            "web_fill_saved_login use karein, warna user ko browser mein login karne dein."
        )
    if data.get("uploadPending") or data.get("uploadPct"):
        pct = data.get("uploadPct") or "..."
        lines.append(f"UPLOAD_STATUS: In progress ({pct}%). Call web_wait_upload before clicking Publish/Post.")

    items = data.get("items") or []
    lines.append(f"Interactive Elements ({len(items)} shown):")
    lines.extend(items[:max_items] if items else ["(no visible interactive elements)"])
    txt = (data.get("text") or "").strip()
    if txt:
        lines.append("\nVisible Page Excerpt:\n" + txt[:1200])
    return "\n".join(lines)


def _locate_target(page, target: str | int, index: int = 0):
    raw = str(target or "").strip()
    if not raw:
        raise ValueError("Target ref or selector is required.")
    ref_num = raw.lstrip("#").strip()
    if ref_num.isdigit():
        loc = page.locator(f'[data-mba-ref="{ref_num}"]').first
        try:
            if loc.count() > 0:
                return loc
        except Exception:
            pass
        for fr in page.frames:
            floc = fr.locator(f'[data-mba-ref="{ref_num}"]').first
            try:
                if floc.count() > 0:
                    return floc
            except Exception:
                continue
        return page.locator(f'[data-stonic-ref="{ref_num}"]').first
    if raw.startswith(("//", "xpath=", "css=", "#", ".", "[")):
        return page.locator(raw).nth(int(index))
    for getter in (
        lambda: page.get_by_role("button", name=re.compile(re.escape(raw), re.I)).nth(int(index)),
        lambda: page.get_by_role("link", name=re.compile(re.escape(raw), re.I)).nth(int(index)),
        lambda: page.get_by_label(re.compile(re.escape(raw), re.I)).nth(int(index)),
        lambda: page.get_by_placeholder(re.compile(re.escape(raw), re.I)).nth(int(index)),
        lambda: page.get_by_text(re.compile(re.escape(raw), re.I)).nth(int(index)),
    ):
        loc = getter()
        try:
            if loc.count() > 0:
                return loc
        except Exception:
            pass
    return page.locator(raw).nth(int(index))


def _web_open(args: dict) -> str:
    url = str(args.get("url") or "").strip()
    if not url:
        return "Error: 'url' is required."
    if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", url) and not re.match(r"^https?://", url, re.I):
        return f"Error: sirf http/https URLs khul sakte hain (mila: {url.split('://')[0]}://...)."
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    page = _ensure_page()
    try:
        page.bring_to_front()
    except Exception:
        pass
    wait_until = str(args.get("wait_until") or "domcontentloaded")
    proxy_val = os.environ.get("MBA_AGENT_PROXY", "").strip()
    nav_err = ""
    try:
        page.goto(url, wait_until=wait_until, timeout=38000)
        page.wait_for_timeout(800)
    except Exception as exc:
        err_s = str(exc)
        cur_after = str(page.url or "")
        # Ignore benign redirect aborts if target page actually loaded cleanly
        if "ERR_ABORTED" in err_s and cur_after.startswith(("http://", "https://")) and cur_after != "about:blank":
            try:
                page.wait_for_timeout(900)
            except Exception:
                pass
        else:
            nav_err = err_s
    cur_url = str(page.url or "")
    is_proxy_err = (
        cur_url.startswith("chrome-error://")
        or any(tok in nav_err for tok in (
            "ERR_PROXY_", "ERR_TUNNEL_CONNECTION_FAILED", "ERR_NO_SUPPORTED_PROXIES",
            "ERR_TIMED_OUT", "ERR_INVALID_AUTH_CREDENTIALS", "407",
        ))
    )
    if is_proxy_err or nav_err:
        _write_live_frame(page)
        try:
            meta = json.loads(_META_PATH.read_text(encoding="utf-8")) if _META_PATH.is_file() else {}
            meta["proxyError"] = bool(proxy_val) and (is_proxy_err or "PROXY" in nav_err.upper() or "407" in nav_err)
            meta["proxy"] = proxy_val
            meta["error"] = (nav_err or cur_url)[:240]
            _META_PATH.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass
        if proxy_val and (is_proxy_err or "PROXY" in nav_err.upper() or "407" in nav_err):
            return f"PROXY_UNREACHABLE: Proxy '{proxy_val}' failed to load {url} ({nav_err or cur_url}). Update proxy or switch this agent to Direct IP."
        if nav_err:
            return f"Browser navigation error for {url}: {nav_err}"
    return _format_snapshot(page)


def _web_snapshot(args: dict) -> str:
    page = _ensure_page()
    return _format_snapshot(page, max_items=int(args.get("max_elements") or 60), filter_text=str(args.get("filter_text") or ""))


def _web_click(args: dict) -> str:
    target = args.get("ref") if args.get("ref") is not None else args.get("target")
    page = _ensure_page()
    loc = _locate_target(page, target, index=int(args.get("index") or 0))
    loc.scroll_into_view_if_needed(timeout=5000)
    _note_locator_cursor(page, loc, action="click", label=str(target or ""))
    try:
        loc.click(timeout=6000)
    except Exception:
        loc.evaluate("el => el.click()")
    page.wait_for_timeout(900)
    return _format_snapshot(page)


def _web_type(args: dict) -> str:
    target = args.get("ref") if args.get("ref") is not None else args.get("target")
    text = str(args.get("text") or "")
    clear_first = args.get("clear_first", True) is not False
    press_enter = bool(args.get("press_enter"))
    page = _ensure_page()
    loc = _locate_target(page, target, index=int(args.get("index") or 0))
    loc.scroll_into_view_if_needed(timeout=5000)
    _note_locator_cursor(page, loc, action="type", label=str(target or text[:18]))
    loc.click(timeout=5000)
    if clear_first:
        try:
            page.keyboard.press("Control+A")
            page.keyboard.press("Backspace")
        except Exception:
            pass
    is_ce = False
    try:
        is_ce = bool(loc.evaluate("el => Boolean(el.isContentEditable)"))
    except Exception:
        pass
    if is_ce:
        page.keyboard.insert_text(text)
    else:
        try:
            loc.fill(text, timeout=5000)
        except Exception:
            page.keyboard.insert_text(text)
    if press_enter:
        page.keyboard.press("Enter")
        page.wait_for_timeout(900)
    else:
        page.wait_for_timeout(300)
    return _format_snapshot(page)


def _web_press(args: dict) -> str:
    key = str(args.get("key") or "").strip()
    if not key:
        return "Error: 'key' is required (e.g. 'Enter', 'Tab', 'Escape', 'PageDown')."
    page = _ensure_page()
    page.keyboard.press(key)
    page.wait_for_timeout(400)
    _write_live_frame(page)
    return f"Pressed key '{key}'. Active URL: {page.url}"


def _web_click_xy(args: dict) -> str:
    """Click normalized (0..1) or pixel coordinates on the active Jarvis Browser viewport & refresh frame."""
    page = _ensure_page()
    vp = page.viewport_size or {"width": 1366, "height": 840}
    w = max(1, int(vp.get("width") or 1366))
    h = max(1, int(vp.get("height") or 840))
    if args.get("xNorm") is not None and args.get("yNorm") is not None:
        xn = float(args["xNorm"])
        yn = float(args["yNorm"])
        px = max(1.0, min(w - 1.0, xn * w))
        py = max(1.0, min(h - 1.0, yn * h))
    else:
        px = max(1.0, min(w - 1.0, float(args.get("x") or 0)))
        py = max(1.0, min(h - 1.0, float(args.get("y") or 0)))
        xn = px / w
        yn = py / h
    _note_cursor(page, xn, yn, action=str(args.get("action") or "click"), label=str(args.get("label") or ""))
    button = str(args.get("button") or "left").lower()
    if args.get("dblclick"):
        page.mouse.dblclick(px, py)
    elif button in ("right", "middle"):
        page.mouse.click(px, py, button=button)
    else:
        page.mouse.click(px, py)
    page.wait_for_timeout(550)
    _write_live_frame(page)
    return json.dumps({
        "ok": True,
        "x": round(px, 1),
        "y": round(py, 1),
        "url": page.url,
        "title": page.title(),
    })


def _web_type_active(args: dict) -> str:
    """Type directly into the currently focused browser element (after a viewport click) or target selector."""
    target = args.get("target")
    text = str(args.get("text") or "")
    press_enter = bool(args.get("press_enter"))
    if target and str(target).strip() not in ("__active__", ""):
        return _web_type(args)
    page = _ensure_page()
    if args.get("clear_first"):
        try:
            page.keyboard.press("Control+A")
            page.keyboard.press("Backspace")
        except Exception:
            pass
    if text:
        page.keyboard.insert_text(text)
    if press_enter:
        page.keyboard.press("Enter")
        page.wait_for_timeout(650)
    else:
        page.wait_for_timeout(250)
    _write_live_frame(page)
    return json.dumps({"ok": True, "url": page.url, "title": page.title(), "typed": len(text)})


def _web_wa_status(_args: dict) -> str:
    """Inspect whether WhatsApp Web inside this Playwright session is logged in or showing QR."""
    page = _ensure_page()
    url = str(page.url or "")
    info = {"url": url, "title": page.title(), "onWhatsApp": "web.whatsapp.com" in url.lower(), "loggedIn": False, "hasQr": False}
    if info["onWhatsApp"]:
        try:
            st = page.evaluate("""() => {
                const hasPane = Boolean(document.querySelector('#pane-side, [aria-label*="Chat list"], [data-testid="chat-list"]'));
                const hasQr = Boolean(document.querySelector('canvas[aria-label*="Scan"], [data-testid="qrcode"], [data-ref] canvas'));
                return { loggedIn: hasPane, hasQr: hasQr };
            }""")
            if isinstance(st, dict):
                info["loggedIn"] = bool(st.get("loggedIn"))
                info["hasQr"] = bool(st.get("hasQr"))
        except Exception:
            pass
    _write_live_frame(page)
    return json.dumps(info)


def _web_scroll(args: dict) -> str:
    direction = str(args.get("direction") or "down").lower()
    amount = int(args.get("amount") or 650)
    page = _ensure_page()
    if direction == "top":
        page.evaluate("window.scrollTo(0, 0)")
    elif direction == "bottom":
        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
    elif direction == "up":
        page.mouse.wheel(0, -abs(amount))
    else:
        page.mouse.wheel(0, abs(amount))
    page.wait_for_timeout(500)
    return _format_snapshot(page)


def _web_upload(args: dict) -> str:
    target = args.get("ref") if args.get("ref") is not None else args.get("target")
    raw_files = args.get("file_paths") or args.get("path") or ""
    if isinstance(raw_files, str):
        files = [f.strip().strip('"') for f in raw_files.split(",") if f.strip()]
    else:
        files = [str(f).strip() for f in raw_files if str(f).strip()]
    files = [os.path.abspath(os.path.expanduser(f)) for f in files]
    missing = [f for f in files if not os.path.isfile(f)]
    if not files or missing:
        return f"Error: Upload file(s) not found: {missing or raw_files}"

    page = _ensure_page()
    loc = _locate_target(page, target or 'input[type="file"]', index=int(args.get("index") or 0))
    tag = ""
    try:
        tag = str(loc.evaluate("el => el.tagName.toLowerCase() + ':' + (el.type || '')"))
    except Exception:
        pass
    if tag == "input:file":
        loc.set_input_files(files, timeout=10000)
    else:
        with page.expect_file_chooser(timeout=8000) as fc_info:
            loc.click(timeout=6000)
        fc_info.value.set_files(files)
    page.wait_for_timeout(1200)
    return f"Uploaded {len(files)} file(s): {', '.join(os.path.basename(x) for x in files)}\n\n" + _format_snapshot(page)


def _web_select(args: dict) -> str:
    target = args.get("ref") if args.get("ref") is not None else args.get("target")
    value = str(args.get("value") or "")
    page = _ensure_page()
    loc = _locate_target(page, target, index=int(args.get("index") or 0))
    res = None
    try:
        res = loc.evaluate(_SELECT_JS, value)
    except Exception:
        res = None
    if isinstance(res, dict) and not res.get("ok"):
        try:
            loc.select_option(label=value, timeout=5000)
        except Exception:
            loc.select_option(value=value, timeout=5000)
    page.wait_for_timeout(400)
    return _format_snapshot(page)


def _web_wait_idle(args: dict) -> str:
    """Wait for network idle and DOM mutations to settle (browser-use network_idle pattern)."""
    page = _ensure_page()
    timeout_ms = int(min(15000, max(500, float(args.get("timeout_seconds") or 5.0) * 1000)))
    try:
        page.wait_for_load_state("networkidle", timeout=timeout_ms)
    except Exception:
        pass
    try:
        page.evaluate(
            """(ms) => new Promise(resolve => {
                let timer = setTimeout(done, Math.min(ms, 450));
                const obs = new MutationObserver(() => {
                    clearTimeout(timer);
                    timer = setTimeout(done, 250);
                });
                function done() { obs.disconnect(); resolve(true); }
                if (document.body) obs.observe(document.body, { childList: true, subtree: true });
                else resolve(true);
            })""",
            min(timeout_ms, 1500),
        )
    except Exception:
        page.wait_for_timeout(350)
    return _format_snapshot(page)


def _web_extract_structured(args: dict) -> str:
    """Extract clean article text (trafilatura when available) plus headings, links, and tables."""
    url = str(args.get("url") or "").strip()
    page = _ensure_page()
    if url:
        if not re.match(r"^https?://", url, re.I):
            url = "https://" + url
        page.goto(url, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(700)
    data = page.evaluate(_EXTRACT_STRUCTURED_JS)
    try:
        import trafilatura
        html_raw = page.content()
        clean = trafilatura.extract(html_raw, include_links=True, include_tables=True)
        if clean:
            data["clean_article"] = clean[:5500]
    except Exception:
        pass
    _write_live_frame(page)
    return json.dumps(data, ensure_ascii=False, indent=2)


def _web_tabs(args: dict) -> str:
    global _ACTIVE_PAGE
    _ensure_page()
    action = str(args.get("action") or "list").lower()
    pages = [p for p in _CTX.pages if not p.is_closed()]
    if action == "new":
        _ACTIVE_PAGE = _CTX.new_page()
        url = str(args.get("url") or "").strip()
        if url:
            if not re.match(r"^https?://", url, re.I):
                url = "https://" + url
            _ACTIVE_PAGE.goto(url, wait_until="domcontentloaded", timeout=30000)
        return _format_snapshot(_ACTIVE_PAGE)
    if action == "switch":
        idx = int(args.get("index") or 0)
        if idx < 0 or idx >= len(pages):
            return f"Error: Tab index {idx} out of range (0..{len(pages) - 1})."
        _ACTIVE_PAGE = pages[idx]
        _ACTIVE_PAGE.bring_to_front()
        return _format_snapshot(_ACTIVE_PAGE)
    if action == "close":
        idx = int(args.get("index") if args.get("index") is not None else len(pages) - 1)
        if 0 <= idx < len(pages) and len(pages) > 1:
            pages[idx].close()
            pages = [p for p in _CTX.pages if not p.is_closed()]
            _ACTIVE_PAGE = pages[-1]
        return f"Active tabs remaining: {len(pages)}"
    return "\n".join(f"[{i}] {'(active) ' if p == _ACTIVE_PAGE else ''}{p.title()} — {p.url}" for i, p in enumerate(pages))


def _web_wait(args: dict) -> str:
    secs = min(15.0, max(0.5, float(args.get("seconds") or 2.0)))
    text = str(args.get("text") or "").strip()
    page = _ensure_page()
    if text:
        page.get_by_text(re.compile(re.escape(text), re.I)).first.wait_for(timeout=int(secs * 1000))
    else:
        page.wait_for_timeout(int(secs * 1000))
    return _format_snapshot(page)


def _web_screenshot(args: dict) -> str:
    page = _ensure_page()
    # expanduser(r"~\.mba-jinn\screenshots") never expands on POSIX and
    # created a literal backslash directory in the CWD.
    out_dir = os.environ.get("MBA_SCREENSHOT_DIR", "").strip() or str(
        Path.home() / ".mba-jinn" / "screenshots")
    os.makedirs(out_dir, exist_ok=True)
    fname = os.path.basename(str(args.get("filename") or f"web_{int(time.time())}.png"))
    if not fname.lower().endswith(".png"):
        fname += ".png"
    out_path = os.path.join(out_dir, fname)
    page.screenshot(path=out_path, full_page=bool(args.get("full_page")))
    return f"Browser screenshot saved at: {out_path} (URL: {page.url})"


def _web_fill_saved_login(args: dict) -> str:
    page = _ensure_page()
    site = str(args.get("site") or page.url or "").strip()
    snap = page.evaluate(_SNAPSHOT_JS, {"maxItems": 25, "filterText": ""})
    if snap.get("hasCaptcha"):
        return (
            "HUMAN_VERIFICATION_REQUIRED: Is page par CAPTCHA / anti-bot gate hai. "
            "User khud browser mein verify aur login karein."
        )
    cred = site_vault.resolve_for_browser(site, agent_id=_AGENT_ID)
    if not cred:
        return (
            f"No saved credential in DPAPI Site Vault for '{site}'. "
            "Ask the user to sign in directly in the visible browser window (session cookies will stay saved)."
        )
    user_val = cred["username"]
    pw_val = cred["password"]
    filled_user = False
    filled_pw = False

    for sel in ('input[type="email"]', 'input[name*="user" i]', 'input[name*="email" i]', 'input[autocomplete="username"]', 'input[type="text"]'):
        loc = page.locator(sel).first
        try:
            if loc.count() > 0 and loc.is_visible():
                loc.fill(user_val, timeout=3000)
                filled_user = True
                break
        except Exception:
            continue

    pw_loc = page.locator('input[type="password"]').first
    try:
        if pw_loc.count() > 0 and pw_loc.is_visible():
            pw_loc.fill(pw_val, timeout=3000)
            filled_pw = True
    except Exception:
        pass

    filled_totp = False
    if cred.get("totp_seed"):
        for tsel in ('input[name*="approvals_code" i]', 'input[name*="otp" i]', 'input[autocomplete="one-time-code"]', 'input[name*="code" i]'):
            tloc = page.locator(tsel).first
            try:
                if tloc.count() > 0 and tloc.is_visible():
                    code = site_vault.generate_totp_code(cred["totp_seed"])
                    if code:
                        tloc.fill(code, timeout=3000)
                        filled_totp = True
                        break
            except Exception:
                continue

    return (
        f"DPAPI Vault autofill for '{cred['site']}' ({user_val}): "
        f"username_filled={filled_user}, password_filled={filled_pw}, totp_filled={filled_totp}. "
        "Review and click Login/Submit or ask user to confirm if 2FA appears."
    )


def _web_extract_text(args: dict) -> str:
    url = str(args.get("url") or "").strip()
    page = _ensure_page()
    if url:
        if not re.match(r"^https?://", url, re.I):
            url = "https://" + url
        page.goto(url, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(700)
    txt = page.evaluate("() => (document.body ? document.body.innerText : '').trim().slice(0, 6000)")
    return f"Title: {page.title()}\nURL: {page.url}\n\n{txt}"


def _web_social_post(args: dict) -> str:
    """Compose a social/blog post in a rich Draft.js/React/ContentEditable editor via native insert_text."""
    text = str(args.get("text") or "").strip()
    publish = str(args.get("publish") or "").strip().lower() in ("true", "1", "yes")
    if not text:
        return "Error: 'text' is required."
    page = _ensure_page()
    composer = None
    for getter in (
        lambda: page.locator('[contenteditable="true"][role="textbox"]').first,
        lambda: page.locator('div[contenteditable="true"]').first,
        lambda: page.get_by_role("textbox").first,
        lambda: page.get_by_text(re.compile(r"what's on your mind|create a post|write something", re.I)).first,
    ):
        try:
            loc = getter()
            if loc.count() > 0 and loc.is_visible():
                composer = loc
                break
        except Exception:
            continue
    if composer is None:
        return "Could not find a post composer box on the current page.\n\n" + _format_snapshot(page)

    composer.scroll_into_view_if_needed(timeout=5000)
    composer.click(timeout=5000)
    page.wait_for_timeout(450)
    # Re-focus active editable after modal opens (e.g. Facebook composer modal)
    active_ed = page.locator('[role="dialog"] [contenteditable="true"], [contenteditable="true"]').first
    try:
        if active_ed.count() > 0 and active_ed.is_visible():
            active_ed.click(timeout=3000)
    except Exception:
        pass
    # Native Chromium insert_text prevents Draft.js/Lexical character drop/caret races
    page.keyboard.insert_text(text)
    page.wait_for_timeout(400)
    if publish:
        for btn_label in (r"^Post$", r"^Publish$", r"^Share$", r"^Tweet$"):
            btn = page.get_by_role("button", name=re.compile(btn_label, re.I)).first
            try:
                if btn.count() > 0 and btn.is_visible():
                    btn.click(timeout=5000)
                    page.wait_for_timeout(1200)
                    return f"Published social post ({len(text)} chars) at {page.url}\n\n" + _format_snapshot(page)
            except Exception:
                continue
        return "Inserted text into composer, but Publish/Post button was not auto-clicked. Snapshot:\n" + _format_snapshot(page)
    return f"Drafted post ({len(text)} chars) in composer (not published yet). Review and confirm to post.\n\n" + _format_snapshot(page)


def _load_vision_cfg() -> dict:
    try:
        from core.config import load_config
        cfg_file = Path(__file__).resolve().parent.parent / "config.yaml"
        return load_config(str(cfg_file))
    except Exception:
        return {}


def _web_vision_click(args: dict) -> str:
    """Visually locate a UI target on the live browser screenshot via Vision AI and click it."""
    target = str(args.get("target") or args.get("description") or "").strip()
    if not target:
        return "Error: 'target' visual description is required (e.g. 'blue Publish button')."
    page = _ensure_page()
    snap = page.evaluate(_SNAPSHOT_JS, {"maxItems": 25, "filterText": ""})
    if snap.get("hasCaptcha"):
        _write_live_frame(page, has_captcha=True)
        return "HUMAN_VERIFICATION_REQUIRED: Security checkpoint/CAPTCHA present — never bypassed."

    png = page.screenshot(type="png", full_page=False)
    from core import vision as vision_mod
    cfg = _load_vision_cfg()
    # Try Vision locator on screenshot
    loc_res = vision_mod.locate_in_png(png, target, cfg, allow_cloud=True)
    if loc_res.get("found"):
        vp = page.viewport_size or {"width": 1366, "height": 840}
        px = max(2, min(vp["width"] - 2, round((loc_res["x"] / 1000.0) * vp["width"])))
        py = max(2, min(vp["height"] - 2, round((loc_res["y"] / 1000.0) * vp["height"])))
        page.mouse.click(px, py)
        page.wait_for_timeout(1000)
        return f"Vision clicked '{target}' at ({px}, {py}) [norm {loc_res['x']},{loc_res['y']}].\n\n" + _format_snapshot(page)

    # Smart DOM fallback if vision quota/model unavailable
    try:
        dom_loc = _locate_target(page, target)
        dom_loc.scroll_into_view_if_needed(timeout=4000)
        dom_loc.click(timeout=5000)
        page.wait_for_timeout(900)
        return f"DOM fallback clicked '{target}' (vision reason: {loc_res.get('reason')}).\n\n" + _format_snapshot(page)
    except Exception as exc:
        _write_live_frame(page)
        return f"Could not visually locate or click '{target}': {loc_res.get('reason')} | DOM: {exc}"


def _web_wait_upload(args: dict) -> str:
    """Poll active tab until media upload completes and target button (e.g. Publish/Next) is ready."""
    max_sec = min(180.0, max(5.0, float(args.get("max_seconds") or 60.0)))
    ready_btn = str(args.get("ready_button") or "").strip()
    page = _ensure_page()
    deadline = time.monotonic() + max_sec
    last_snap = {}
    while time.monotonic() < deadline:
        try:
            last_snap = page.evaluate(_SNAPSHOT_JS, {"maxItems": 40, "filterText": ""})
        except Exception:
            last_snap = {}
        _write_live_frame(page, has_captcha=bool(last_snap.get("hasCaptcha")))
        if last_snap.get("hasCaptcha"):
            return "HUMAN_VERIFICATION_REQUIRED: Security check appeared during upload.\n\n" + _format_snapshot(page)
        still_uploading = bool(last_snap.get("uploadPending"))
        btn_ready = True
        if ready_btn:
            btn_ready = False
            try:
                loc = page.get_by_role("button", name=re.compile(re.escape(ready_btn), re.I)).first
                if loc.count() > 0 and loc.is_visible() and loc.is_enabled():
                    aria_dis = (loc.get_attribute("aria-disabled") or "").lower()
                    if aria_dis != "true":
                        btn_ready = True
            except Exception:
                pass
        if not still_uploading and btn_ready:
            return f"Upload ready (button={ready_btn or 'any'}).\n\n" + _format_snapshot(page)
        page.wait_for_timeout(2500)
    return f"Timed out after {int(max_sec)}s waiting for upload ({last_snap.get('uploadPct') or '...'}%).\n\n" + _format_snapshot(page)


def _web_verify_screen(args: dict) -> str:
    """Inspect current browser screenshot visually (Vision AI + DOM text) to verify expected outcome."""
    expectation = str(args.get("expectation") or "Check current page status, errors, upload completion, or published confirmation.").strip()
    page = _ensure_page()
    _write_live_frame(page)
    png = page.screenshot(type="png", full_page=False)
    from core import vision as vision_mod
    cfg = _load_vision_cfg()
    try:
        ans = vision_mod._ask_vision(
            f"Analyze this browser screenshot carefully. Expectation to verify: '{expectation}'. "
            "Reply concisely: 1) VERIFIED: yes/no, 2) Upload progress or errors visible, 3) Exact next action if needed.",
            png,
            cfg,
            max_tokens=240,
        )
        return f"Visual Verify ({page.url}):\n{ans}\n\n" + _format_snapshot(page)
    except Exception as exc:
        return f"Visual fallback (DOM text check, VLM note: {exc}):\n" + _format_snapshot(page)


def _web_live_frame(_args: dict) -> str:
    page = _ensure_page()
    _write_live_frame(page)
    return json.dumps({"ok": True, "url": page.url, "title": page.title(), "screen_path": str(_SCREEN_PATH)})


BROWSER_TOOLS = [
    ("web_live_frame", "Refresh the live JPEG screen frame for Agent Monitor UI without disturbing inputs.", {}, _web_live_frame),
    ("web_click_xy", "Click exact viewport pixel or normalized (0..1) coordinates inside active browser frame.", {"xNorm": "0..1 horizontal fraction", "yNorm": "0..1 vertical fraction"}, _web_click_xy),
    ("web_type_active", "Type text into the currently focused browser element or optional target.", {"text": "text to type", "press_enter": "bool optional", "target": "optional selector"}, _web_type_active),
    ("web_wa_status", "Inspect whether WhatsApp Web is logged in or waiting for QR scan.", {}, _web_wa_status),
    ("web_vision_click", "See screenshot with Vision AI and click visual buttons (Publish, Next, Upload icon, Post) even when DOM selectors change.", {"target": "visual description of button e.g. 'blue Publish button'"}, _web_vision_click),
    ("web_wait_upload", "Wait for video/photo upload progress to finish and Publish/Next button to enable.", {"max_seconds": "max wait 5-180 default 60", "ready_button": "optional button name e.g. 'Publish' or 'Next'"}, _web_wait_upload),
    ("web_verify_screen", "Look at browser screenshot with Vision AI to verify upload/publish success or errors.", {"expectation": "what should be visible on screen now"}, _web_verify_screen),
    ("web_open", "Open URL in persistent logged-in browser (cookies/sessions stay saved across restarts) and return interactive elements.", {"url": "website URL"}, _web_open),
    ("web_snapshot", "Inspect visible interactive elements [1..N] and text on the current browser tab.", {"filter_text": "optional keyword filter", "max_elements": "int max items"}, _web_snapshot),
    ("web_click", "Click a button, link, tab, or menu item by [ref] number from snapshot or visible text/selector.", {"target": "ref number e.g. '3' or button text"}, _web_click),
    ("web_type", "Type text into input, textarea, or Facebook/YouTube/blog contenteditable editor.", {"target": "ref number or field label", "text": "text to type", "press_enter": "bool optional"}, _web_type),
    ("web_press", "Press keyboard key or shortcut in browser (Enter, Tab, Escape, PageDown, Control+A).", {"key": "key name"}, _web_press),
    ("web_scroll", "Scroll browser page up, down, top, or bottom.", {"direction": "down|up|top|bottom", "amount": "pixels optional"}, _web_scroll),
    ("web_upload", "Upload local image/video/file to a file input or upload button in browser.", {"target": "ref number or 'Photo/video' button text", "file_paths": "local file path(s)"}, _web_upload),
    ("web_select", "Select an option from a dropdown/select control.", {"target": "ref number or selector", "value": "option text or value"}, _web_select),
    ("web_tabs", "List, open new tab, switch tab index, or close browser tab.", {"action": "list|new|switch|close", "index": "tab index optional", "url": "optional url for new tab"}, _web_tabs),
    ("web_wait", "Wait seconds or wait until specific text appears in browser.", {"seconds": "number 1-15", "text": "optional text to wait for"}, _web_wait),
    ("web_wait_idle", "Wait for network requests and dynamic DOM mutations to settle.", {"timeout_seconds": "max wait 0.5-15 default 5"}, _web_wait_idle),
    ("web_screenshot", "Save a screenshot of the active browser page.", {"filename": "optional png name", "full_page": "bool optional"}, _web_screenshot),
    ("web_fill_saved_login", "Fill saved username and password from encrypted DPAPI vault into visible login form without exposing password.", {"site": "optional site domain"}, _web_fill_saved_login),
    ("web_extract_text", "Extract full readable text from current page or URL.", {"url": "optional url"}, _web_extract_text),
    ("web_extract_structured", "Extract structured headings, links, tables, metadata, and clean Markdown article text.", {"url": "optional url"}, _web_extract_structured),
    ("web_social_post", "Draft or publish a post inside Facebook/Instagram/YouTube/blog rich editor using Draft.js-safe insert_text.", {"text": "post body text", "publish": "true to submit Post/Publish button, false for preview"}, _web_social_post),
]


def _registry() -> dict:
    out = {}
    for name, desc, args, fn in BROWSER_TOOLS:
        out[name] = {
            "name": name,
            "description": desc,
            "inputSchema": {
                "type": "object",
                "properties": {k: {"type": "string", "description": v} for k, v in args.items()},
            },
            "fn": fn,
        }
    return out


def _handle(msg: dict, reg: dict) -> dict | None:
    mid = msg.get("id")
    method = msg.get("method") or ""
    params = msg.get("params") or {}
    if method == "notifications/initialized" or mid is None:
        return None
    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": mid,
            "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "stonic-playwright", "version": "2.0.0"},
            },
        }
    if method == "ping":
        return {"jsonrpc": "2.0", "id": mid, "result": {}}
    if method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": mid,
            "result": {
                "tools": [
                    {"name": t["name"], "description": t["description"], "inputSchema": t["inputSchema"]}
                    for t in reg.values()
                ]
            },
        }
    if method == "tools/call":
        tname = params.get("name") or ""
        targs = params.get("arguments") or {}
        tool = reg.get(tname)
        if not tool:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Unknown tool: {tname}"}}
        try:
            text = str(tool["fn"](targs))
            return {"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": text}], "isError": False}}
        except Exception as exc:
            return {"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": f"Browser error: {exc}"}], "isError": True}}
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Method not found: {method}"}}


def main() -> None:
    reg = _registry()
    while True:
        line = sys.stdin.readline()
        if not line:
            break
        raw = line.strip()
        if not raw:
            continue
        try:
            req = json.loads(raw)
        except Exception:
            continue
        resp = _handle(req, reg)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
