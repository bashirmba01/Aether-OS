# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Plugin system for MBA JINN skills (v11: indexed registry + lazy loading).

v11 adds :class:`IndexedSkillRegistry`: at startup only each skill file's
``name`` + ``description`` (+ arg names) are read — parsed with ``ast``,
never by importing the module — and the full skill body is imported only
on demand (:meth:`IndexedSkillRegistry.get`). :func:`load_skills` keeps
its original eager behaviour for callers that need every skill at once.

A skill is a small, self-contained capability the AI assistant can call
(e.g. greet the user, evaluate arithmetic, check disk space). Skills live as
individual ``*.py`` files in the skills directory and are discovered at
runtime — no code changes needed to add new ones.

How to add a skill:
    1. Create a file ``skills/<name>.py``.
    2. Define a top-level ``register()`` function that returns a dict with:
       - ``name``: str — unique skill name (used by the planner).
       - ``description``: str — what the skill does (shown to the LLM planner).
       - ``args``: dict — argument names -> human-readable descriptions
         (may be ``{}`` if the skill takes no arguments).
       - ``run``: callable — takes a dict of arguments, returns a str result.
    3. Restart (or re-run load_skills); the skill is picked up automatically.

Broken skill files never crash the loader — they are skipped with a warning.
"""

from __future__ import annotations

import importlib.util
import os
import traceback
from pathlib import Path


def _is_valid_registration(reg) -> bool:
    """Check that a register() result has the required shape."""
    if not isinstance(reg, dict):
        return False
    name = reg.get("name")
    description = reg.get("description")
    args = reg.get("args")
    run = reg.get("run")
    return (
        isinstance(name, str)
        and bool(name.strip())
        and isinstance(description, str)
        and isinstance(args, dict)
        and callable(run)
    )


def load_skills(skills_dir: str) -> dict[str, dict]:
    """Scan ``skills_dir`` for ``*.py`` skill files and load them.

    Files skipped: ``__init__.py`` and any file starting with ``_``.
    Each remaining file is imported via ``importlib.util.spec_from_file_location``
    and its ``register()`` function is called. The returned dict must contain
    ``name`` (str), ``description`` (str), ``args`` (dict), and ``run``
    (callable taking a dict and returning a str).

    Invalid skill files (missing/unusable register(), bad registration shape,
    import errors) are SKIPPED with a printed warning — the loader never
    crashes because of one bad file.

    Returns:
        {skill_name: {"description": ..., "args": ..., "run": callable}}
    """
    skills: dict[str, dict] = {}

    try:
        entries = sorted(os.listdir(skills_dir))
    except OSError as exc:
        print(f"[skills] warning: cannot list skills dir '{skills_dir}': {exc}")
        return skills

    for filename in entries:
        if not filename.endswith(".py"):
            continue
        if filename == "__init__.py" or filename.startswith("_"):
            continue

        path = os.path.join(skills_dir, filename)
        module_name = f"stonic_skill_{filename[:-3]}"

        try:
            raw_src = Path(path).read_text(encoding="utf-8", errors="replace")
            from core.harness import scan_skill_content
            norm_dir = str(skills_dir).replace("\\", "/").lower()
            eff_source = "community" if "/custom" in norm_dir or norm_dir.endswith("custom") else "builtin"
            scan = scan_skill_content(filename[:-3], raw_src, source=eff_source)
            if not scan.get("allowed", True):
                reasons = "; ".join(f"{f.get('id', f.get('rule', '?'))}" for f in (scan.get("findings") or [])[:3])
                print(f"[skills] security gate blocked '{filename}': {reasons or scan.get('verdict')}")
                continue
        except Exception:
            pass

        try:
            spec = importlib.util.spec_from_file_location(module_name, path)
            if spec is None or spec.loader is None:
                raise ImportError(f"could not build import spec for {filename}")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        except Exception as exc:
            print(f"[skills] warning: skipping '{filename}' (import failed: {exc})")
            traceback.print_exc()
            continue

        register = getattr(module, "register", None)
        if not callable(register):
            print(f"[skills] warning: skipping '{filename}' (no register() function)")
            continue

        try:
            registration = register()
        except Exception as exc:
            print(f"[skills] warning: skipping '{filename}' (register() raised: {exc})")
            traceback.print_exc()
            continue

        if not _is_valid_registration(registration):
            print(
                f"[skills] warning: skipping '{filename}' "
                "(register() must return dict with name:str, description:str, "
                "args:dict, run:callable)"
            )
            continue

        name = registration["name"]
        if name in skills:
            print(f"[skills] warning: duplicate skill name '{name}' in '{filename}' — overwriting")

        skills[name] = {
            "description": registration["description"],
            "args": registration["args"],
            "run": registration["run"],
        }

    return skills


def skills_as_tools(skills: dict) -> list[dict]:
    """Convert loaded skills into tool descriptors for the LLM planner.

    Args:
        skills: mapping returned by :func:`load_skills`.

    Returns:
        [{"name": ..., "description": ..., "args": {...}}, ...]
    """
    return [
        {
            "name": name,
            "description": info["description"],
            "args": info["args"],
        }
        for name, info in skills.items()
    ]


# ---------------------------------------------------------------------------
# v11: Indexed skill registry (name+description at startup, body on demand)
# ---------------------------------------------------------------------------
import ast as _ast


def _parse_skill_index_entry(path: str) -> dict | None:
    """Parse name/description/arg-names from a skill file WITHOUT importing it.

    Handles both shapes used in this repo: a ``register()`` returning a
    dict literal, and the common ``SKILL_META = {...}`` module dict that
    ``register()`` subscripts (``SKILL_META["name"]`` etc.). Only string
    constants are read; anything else yields None (load on demand).
    """
    try:
        tree = _ast.parse(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return None

    def _const(node):
        return node.value if isinstance(node, _ast.Constant) else None

    def _dict_fields(node):
        if not isinstance(node, _ast.Dict):
            return None
        out = {}
        for k, v in zip(node.keys, node.values):
            if isinstance(k, _ast.Constant) and isinstance(k.value, str):
                out[k.value] = v
        return out

    # Module-level dict literals (SKILL_META and friends) for subscript lookup.
    meta: dict[str, dict] = {}
    for node in tree.body:
        if isinstance(node, _ast.Assign) and isinstance(node.value, _ast.Dict):
            fields = _dict_fields(node.value)
            for tgt in node.targets:
                if isinstance(tgt, _ast.Name) and fields is not None:
                    meta[tgt.id] = fields

    def _resolve(node):
        if isinstance(node, _ast.Constant):
            return node.value
        if isinstance(node, _ast.BinOp) and isinstance(node.op, _ast.Add):
            # Static string concatenation ("a" + ", ".join(...) + "b"): keep
            # the static parts, drop the dynamic part (empty string).
            left = _resolve(node.left)
            right = _resolve(node.right)
            return (left if isinstance(left, str) else "") + (right if isinstance(right, str) else "")
        if isinstance(node, _ast.JoinedStr):
            parts = []
            for v in node.values:
                if isinstance(v, _ast.Constant) and isinstance(v.value, str):
                    parts.append(v.value)
            return "".join(parts)
        if isinstance(node, _ast.Subscript) and isinstance(node.value, _ast.Name):
            fields = meta.get(node.value.id) or {}
            key = _const(node.slice)
            if isinstance(key, str) and key in fields:
                return _resolve(fields[key])
        return None

    for node in _ast.walk(tree):
        if not isinstance(node, _ast.FunctionDef) or node.name != "register":
            continue
        for stmt in _ast.walk(node):
            if not isinstance(stmt, _ast.Return):
                continue
            fields = _dict_fields(stmt.value)
            if fields is None:
                continue
            name = _resolve(fields.get("name"))
            if not isinstance(name, str) or not name:
                continue
            desc = _resolve(fields.get("description")) or ""
            args: dict = {}
            args_node = fields.get("args")
            args_fields = _dict_fields(args_node) if args_node is not None else None
            if args_fields is None and isinstance(args_node, _ast.Subscript):
                resolved = _resolve(args_node)
                args_fields = resolved if isinstance(resolved, dict) else None
            if args_fields:
                for k, v in args_fields.items():
                    val = _resolve(v)
                    args[k] = val if isinstance(val, str) else ""
            # args may itself be a SKILL_META subscript resolving to a dict node
            if not args and isinstance(args_node, _ast.Subscript) and isinstance(args_node.value, _ast.Name):
                sub = meta.get(args_node.value.id) or {}
                key = _const(args_node.slice)
                if isinstance(key, str):
                    sub_fields = _dict_fields(sub.get(key)) if key in sub else None
                    if sub_fields:
                        for k, v in sub_fields.items():
                            val = _resolve(v)
                            args[k] = val if isinstance(val, str) else ""
            return {
                "name": str(name),
                "description": str(desc) if isinstance(desc, str) else "",
                "args": args,
                "file": str(Path(path).name),
            }
    return None


def build_skill_index(skills_dir: str) -> list[dict]:
    """Return the lightweight index: [{name, description, args, file, loaded}].

    No skill module is imported. Files that cannot be parsed statically are
    listed with an empty description and ``parse_ok: False`` so the router
    can still load them on demand.
    """
    index: list[dict] = []
    try:
        entries = sorted(os.listdir(skills_dir))
    except OSError:
        return index
    for filename in entries:
        if not filename.endswith(".py") or filename == "__init__.py" or filename.startswith("_"):
            continue
        entry = _parse_skill_index_entry(os.path.join(skills_dir, filename))
        if entry is None:
            entry = {"name": filename[:-3], "description": "", "args": {}, "file": filename, "parse_ok": False}
        else:
            entry["parse_ok"] = True
        entry["loaded"] = False
        index.append(entry)
    return index


def load_skill_on_demand(skills_dir: str, name: str) -> dict | None:
    """Import and register ONE skill by name; None when it cannot be loaded."""
    skills = load_skills(skills_dir)
    return skills.get(name)


class IndexedSkillRegistry:
    """Startup-light registry: index (name+description) now, bodies on demand."""

    def __init__(self, skills_dir: str):
        self.skills_dir = skills_dir
        self.index: list[dict] = build_skill_index(skills_dir)
        self._loaded: dict[str, dict] = {}

    def list_index(self) -> list[dict]:
        return [dict(e) for e in self.index]

    def names(self) -> list[str]:
        return [e["name"] for e in self.index]

    def describe(self, name: str) -> dict | None:
        for e in self.index:
            if e["name"] == name:
                return dict(e)
        return None

    def get(self, name: str) -> dict | None:
        """Load (once, cached) and return the full skill registration."""
        if name in self._loaded:
            return self._loaded[name]
        reg = load_skill_on_demand(self.skills_dir, name)
        if reg is not None:
            self._loaded[name] = reg
            for e in self.index:
                if e["name"] == name:
                    e["loaded"] = True
        return reg

    def load_all(self) -> dict[str, dict]:
        skills = load_skills(self.skills_dir)
        self._loaded.update(skills)
        for e in self.index:
            if e["name"] in skills:
                e["loaded"] = True
        return skills

    def as_tools(self) -> list[dict]:
        """Tool descriptors built from the index only (no bodies loaded)."""
        return [
            {"name": e["name"], "description": e.get("description", ""), "args": e.get("args", {})}
            for e in self.index
        ]
