# MBA JINN skill — Haath (GUI automation): mouse + keyboard.
"""Thin wrapper — asal logic ``core/hands.py`` me hai.

Safety: sab actions ke liye `hands.enabled: true` zaroori; blocklisted
window (bank/password/...) samne ho to koi action nahi; `replay` sirf
interactive confirm ke baad; beech me 'ruko' → action='stop'.
"""

SKILL_META = {
    "name": "hands_gui",
    "description": (
        "Haath — JINN ka mouse/keyboard: click, double_click, right_click, move, "
        "scroll, click_image (button ki tasveer pehchan kar click — andha click "
        "kabhi nahi), type, key, hotkey (misal ctrl+s), screenshot. "
        "SAFETY: `hands.enabled: true` zaroori (default OFF); bank/password wali "
        "window samne ho to koi action nahi hota; pehle `dry_run=true` se dekho "
        "kya hoga. 'stop' action = emergency stop (user bole \"ruko\"). "
        "Kabhi andaze par click mat karo — coordinates user se lo ya click_image use karo."
    ),
    "args": {
        "action": "click | double_click | right_click | move | scroll | click_image | type | key | hotkey | screenshot | stop",
        "x": "(click/move) X coordinate",
        "y": "(click/move) Y coordinate",
        "clicks": "(scroll) kitna scroll, up positive",
        "text": "(type) likhne wala text",
        "key": "(key) misal 'enter', 'tab', 'esc'",
        "keys": "(hotkey) comma-separated, misal 'ctrl,s'",
        "template": "(click_image) template image ka path",
        "path": "(screenshot) save path (optional)",
        "dry_run": "true → sirf bataye kya hoga, kare kuch nahi",
    },
}


def _run(args):
    from core import hands as h
    from core.config import load_config

    try:
        cfg = load_config()
    except Exception as exc:
        return f"Config load nahi hui: {exc}"
    args = args or {}
    action = (args.get("action") or "").strip().lower()
    dry = str(args.get("dry_run", "")).lower() in ("true", "1", "yes", "haan")
    try:
        if action == "stop":
            return h.request_stop()
        if action == "click":
            return h.click(args.get("x"), args.get("y"), cfg)
        if action == "double_click":
            return h.double_click(args.get("x"), args.get("y"), cfg)
        if action == "right_click":
            return h.right_click(args.get("x"), args.get("y"), cfg)
        if action == "move":
            return h.move(args.get("x"), args.get("y"), cfg)
        if action == "scroll":
            return h.scroll(args.get("clicks", 3), cfg)
        if action == "click_image":
            return h.click_on_image(args.get("template", ""), cfg)
        if action == "type":
            return h.type_text(args.get("text", ""), cfg)
        if action == "key":
            return h.press(args.get("key", "enter"), cfg)
        if action == "hotkey":
            keys = [k.strip() for k in str(args.get("keys", "")).split(",") if k.strip()]
            return h.hotkey(*keys, config=cfg)
        if action == "screenshot":
            p = args.get("path") or None
            out = h.screenshot(p, cfg)
            return f"Screenshot: {out}"
        return "action do: click, double_click, right_click, move, scroll, click_image, type, key, hotkey, screenshot, stop."
    except h.HandsError as exc:
        return str(exc)


def register():
    return {"name": SKILL_META["name"], "description": SKILL_META["description"],
            "args": SKILL_META["args"], "run": _run}


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'hands',
    'description': 'Haath — JINN ka mouse/keyboard: click, double_click, right_click, move, scroll, click_image (button ki tasveer pehchan kar click — andha click kabh...',
    'color': '#6366F1',
    'emoji': '🎛️',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'x', 'y', 'clicks', 'text', 'key', 'keys', 'template'],
}
