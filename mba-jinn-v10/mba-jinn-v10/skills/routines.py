# MBA JINN skill — Routine learning: roz ke kaam pehchano, auto-routine banao.
"""Thin wrapper — asal logic ``core/routines.py`` me hai."""

SKILL_META = {
    "name": "routines",
    "description": (
        "Routine learning: user ke doharaye hue computer kaam pehchano aur "
        "auto-routine banao. Actions: 'detect' (\"meri routine batao\" — repeated "
        "app-chains, ≥3 din), 'suggest' (Roman Urdu offer), 'create' (name, "
        "spec misal 'daily@09:00', steps: [{tool, args}] — sirf safe actions), "
        "'list', 'delete' (name). Steps v6 scheduler par chalte hain. "
        "Misal: 'meri routine batao', 'routine banao'."
    ),
    "args": {
        "action": "detect | suggest | create | list | delete",
        "name": "(create/delete) routine ka naam",
        "spec": "(create) schedule spec, misal 'daily@09:00' ya '1d'",
        "steps": "(create) list of {tool, args} — sirf safe actions",
    },
}


def _run(args):
    from core import routines as rt
    from core.config import load_config

    try:
        cfg = load_config()
    except Exception as exc:
        return f"Config load nahi hui: {exc}"
    args = args or {}
    action = (args.get("action") or "detect").strip().lower()
    if action == "suggest":
        return rt.suggest_routines(cfg)
    if action == "create":
        steps = args.get("steps") or []
        if isinstance(steps, str):
            import json
            try:
                steps = json.loads(steps)
            except Exception:
                return "steps JSON list me do."
        return rt.create_routine(args.get("name", ""), steps,
                                 args.get("spec", "daily@09:00"), cfg)
    if action == "list":
        return rt.list_routines(cfg)
    if action == "delete":
        return rt.delete_routine(args.get("name", ""), cfg)
    found = rt.detect_routines(cfg)
    if not found:
        return ("Koi clear routine nahi mili. Watcher ko kuch din chalne do "
                "(config: watcher.enabled: true).")
    lines = [f"{i + 1}. Roz ~{r['hour']}:00 ({r['days']} din): "
             f"{' → '.join(r['apps'])}" for i, r in enumerate(found[:5])]
    return "Detected routines:\n" + "\n".join(lines)


def register():
    return {"name": SKILL_META["name"], "description": SKILL_META["description"],
            "args": SKILL_META["args"], "run": _run}


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'routines',
    'description': 'Routine learning: user ke doharaye hue computer kaam pehchano aur auto-routine banao. Actions: \'detect\' ("meri routine batao" — repeated app-chains...',
    'color': '#65A30D',
    'emoji': '🧮',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'name', 'spec', 'steps'],
}
