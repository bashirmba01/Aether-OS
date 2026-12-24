# MBA JINN skill — Vision: screen dekh kar samajhna ("aankhein").
"""Thin wrapper — asal logic ``core/vision.py`` me hai."""

SKILL_META = {
    "name": "vision",
    "description": (
        "JINN Vision — screen DEKH kar samajhna. Actions: 'describe' (screen par kya "
        "hai — \"ye kya hai?\", \"screen dekho\"), 'locate' (description — kisi cheez "
        "ki approx position dhoondo), 'smart_click' (description — dhoond kar click "
        "karo, misal \"Save wala button dabao\"), 'status'. DEKHNA mehfooz hai; "
        "'smart_click' me pehle preview milta hai, 'confirmed=true' SIRF user ke "
        "'haan dabao' ke baad. Coords approx hote hain (README). Provider: "
        "openai/gemini(openai-compatible)/ollama(openrouter) — config vision.provider."
    ),
    "args": {
        "action": "describe | locate | smart_click | status | dry_run",
        "description": "(locate/smart_click/dry_run) kya dhoondna hai",
        "confirmed": "(smart_click) true sirf user ke 'haan dabao' ke baad",
    },
}


def _run(args):
    from core import vision as v
    from core.config import load_config

    try:
        cfg = load_config()
    except Exception as exc:
        return f"Config load nahi hui: {exc}"
    args = args or {}
    action = (args.get("action") or "describe").strip().lower()
    desc = args.get("description", "")
    confirmed = str(args.get("confirmed", "")).lower() in ("true", "1", "yes", "haan")
    if action == "describe":
        return v.describe_screen(cfg)
    if action == "locate":
        return str(v.locate(desc, cfg))
    if action == "dry_run":
        return v.smart_click(desc, cfg, dry_run=True)
    if action == "smart_click":
        return v.smart_click(desc, cfg, confirmed=confirmed)
    if action == "status":
        return v.vision_status(cfg)
    return "Action: describe | locate | smart_click | dry_run | status"


def register():
    return {"name": SKILL_META["name"], "description": SKILL_META["description"],
            "args": SKILL_META["args"], "run": _run}


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'vision',
    'description': 'JINN Vision — screen DEKH kar samajhna. Actions: \'describe\' (screen par kya hai — "ye kya hai?", "screen dekho"), \'locate\' (description — kisi chee...',
    'color': '#0891B2',
    'emoji': '🖼️',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'description', 'confirmed'],
}
