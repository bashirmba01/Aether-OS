# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Example skill: warm greeting."""


def _run(args: dict) -> str:
    name = args.get("name") if isinstance(args, dict) else None
    if isinstance(name, str) and name.strip():
        return f"Hello, {name.strip()}! Warm regards from MBA JINN."
    return "Hello! Warm regards from MBA JINN."


def register() -> dict:
    return {
        "name": "hello",
        "description": "Greet the user warmly.",
        "args": {"name": "who to greet (optional)"},
        "run": _run,
    }


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'hello',
    'description': 'Greet the user warmly.',
    'color': '#6366F1',
    'emoji': '🎛️',
    'vibe': 'helpful, direct, plain-English',
    "services": ['name'],
}
