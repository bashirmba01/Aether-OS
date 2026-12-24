# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""MBA JINN skills: drop-in capabilities for the assistant.

To add a new skill, drop any ``<name>.py`` file into this directory that
defines a ``register()`` function returning::

    {
        "name": "my_skill",            # str, unique skill name
        "description": "What it does.", # str, shown to the LLM planner
        "args": {"arg1": "..."},       # dict of arg name -> description (may be {})
        "run": my_run_function,        # callable: takes dict of args, returns str
    }

The loader (``core/skills.py``: ``load_skills``) picks it up automatically.
Invalid skill files are skipped with a warning and never crash the loader.
"""
