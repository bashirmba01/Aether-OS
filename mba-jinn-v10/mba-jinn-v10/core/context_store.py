# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Hierarchical Virtual Context Store (`mba://` URIs with L0 / L1 / L2 progressive tiers).

Architectural inspiration: OpenViking (virtual filesystem for agent context,
directory-scoped retrieval, L0 abstract / L1 overview / L2 detail tiers) and
agentmemory (reflection + typed structured recall). Clean MIT implementation
backed by `core.memory.Memory`.
"""
from __future__ import annotations

import os
import re
from typing import Any

from core.memory import Memory

DEFAULT_ROOTS = (
    "mba://resources",
    "mba://user/memories",
    "mba://user/preferences",
    "mba://agents",
    "mba://sessions",
    "mba://skills",
)


def normalize_uri(uri: str) -> str:
    raw = str(uri or "").strip().replace("\\", "/")
    if not raw:
        return "mba://"
    if raw.startswith("viking://"):
        raw = "mba://" + raw[len("viking://"):]
    elif not raw.startswith("mba://"):
        raw = "mba://" + raw.lstrip("/")
    raw = re.sub(r"/{2,}", "/", raw.replace("mba://", "mba_SCHEME_"))
    raw = raw.replace("mba_SCHEME_", "mba://")
    return raw.rstrip("/") if raw != "mba://" else "mba://"


def _infer_layer_and_type(uri: str) -> tuple[str, str]:
    low = uri.lower()
    if low.startswith("mba://resources"):
        return "resource", "architecture"
    if low.startswith("mba://skills"):
        return "skill", "procedure"
    if low.startswith("mba://sessions"):
        return "session", "lesson"
    if "gotcha" in low:
        return "memory", "gotcha"
    if "lesson" in low:
        return "memory", "lesson"
    if "preference" in low:
        return "memory", "preference"
    return "memory", "fact"


class ContextStore:
    """Progressive L0/L1/L2 virtual context filesystem backed by SQLite Memory."""

    def __init__(self, memory: Memory) -> None:
        self.mem = memory

    def write(
        self,
        uri: str,
        content: str,
        *,
        title: str = "",
        abstract_l0: str = "",
        overview_l1: str = "",
        importance: float = 0.65,
        tags: list[str] | None = None,
        project: str = "",
        agent_id: str = "",
        memory_type: str | None = None,
    ) -> dict[str, Any]:
        norm = normalize_uri(uri)
        layer, inferred_type = _infer_layer_and_type(norm)
        mtype = memory_type or inferred_type
        doc_title = title or os.path.basename(norm.rstrip("/")) or "context"
        mem_id = self.mem.upsert_uri_memory(
            norm,
            content,
            layer=layer,
            memory_type=mtype,
            title=doc_title,
            abstract_l0=abstract_l0,
            overview_l1=overview_l1,
            importance=importance,
            tags=tags,
            project=project,
            agent_id=agent_id,
        )
        return {"ok": True, "id": mem_id, "uri": norm, "layer": layer, "memory_type": mtype}

    def read(self, uri: str, *, tier: str = "l1") -> str:
        norm = normalize_uri(uri)
        item = self.mem.get_by_uri(norm)
        if not item:
            return f"URI not found: {norm}"
        t = str(tier or "l1").strip().lower()
        if t == "l0":
            return item["abstract_l0"] or item["content"][:160]
        if t in ("l2", "full"):
            return item["content"]
        return item["overview_l1"] or item["abstract_l0"] or item["content"][:500]

    def ls(self, uri_prefix: str = "mba://") -> list[dict[str, Any]]:
        norm = normalize_uri(uri_prefix)
        items = self.mem.list_by_uri_prefix(norm, limit=200)
        if not items and norm == "mba://":
            return [{"uri": r, "kind": "dir", "l0": ""} for r in DEFAULT_ROOTS]
        prefix_slash = norm if norm == "mba://" else norm + "/"
        children: dict[str, dict[str, Any]] = {}
        for it in items:
            u = it["uri"]
            if u == norm:
                children[u] = {"uri": u, "kind": "file", "type": it["memory_type"], "l0": it["abstract_l0"]}
                continue
            if not u.startswith(prefix_slash):
                continue
            rest = u[len(prefix_slash):]
            if "/" in rest:
                sub_dir = prefix_slash + rest.split("/", 1)[0]
                if sub_dir not in children:
                    children[sub_dir] = {"uri": sub_dir, "kind": "dir", "l0": it["abstract_l0"]}
            else:
                children[u] = {"uri": u, "kind": "file", "type": it["memory_type"], "l0": it["abstract_l0"]}
        return sorted(children.values(), key=lambda x: (x["kind"] != "dir", x["uri"]))

    def tree(self, uri_prefix: str = "mba://", *, max_depth: int = 3) -> str:
        norm = normalize_uri(uri_prefix)
        items = self.mem.list_by_uri_prefix(norm, limit=200)
        if not items:
            return "\n".join([norm] + [f"  +-- {r.replace('mba://', '')}/" for r in DEFAULT_ROOTS])
        lines = [norm]
        base_parts = len(norm.replace("mba://", "").strip("/").split("/")) if norm != "mba://" else 0
        for it in items:
            rel = it["uri"].replace("mba://", "").strip("/")
            parts = rel.split("/") if rel else []
            depth = max(0, len(parts) - base_parts)
            if depth > max_depth:
                continue
            indent = "  " * depth
            name = parts[-1] if parts else "root"
            l0 = (it["abstract_l0"] or "").replace("\n", " ")[:80]
            lines.append(f"{indent}+-- {name} [{it['memory_type']}]: {l0}")
        return "\n".join(lines)

    def grep(self, pattern: str, *, uri_prefix: str = "mba://", limit: int = 20) -> list[dict[str, Any]]:
        norm = normalize_uri(uri_prefix)
        items = self.mem.list_by_uri_prefix(norm, limit=400)
        rx = re.compile(pattern, re.IGNORECASE)
        hits: list[dict[str, Any]] = []
        for it in items:
            m = rx.search(it["content"]) or rx.search(it["title"])
            if m:
                start = max(0, m.start() - 50)
                end = min(len(it["content"]), m.end() + 90)
                hits.append({
                    "uri": it["uri"],
                    "title": it["title"],
                    "snippet": it["content"][start:end].replace("\n", " "),
                    "l0": it["abstract_l0"],
                })
                if len(hits) >= int(limit):
                    break
        return hits

    def find(
        self,
        query: str,
        *,
        uri_prefix: str = "mba://",
        token_budget: int = 1000,
        limit: int = 8,
        expand_top: int = 1,
    ) -> dict[str, Any]:
        """Two-stage hierarchical retrieval: scan L0/L1 first, expand top matches to L2."""
        norm = normalize_uri(uri_prefix)
        initial = self.mem.recall_smart(
            query,
            token_budget=token_budget,
            limit=limit,
            uri_prefix=None if norm == "mba://" else norm,
            fmt="compact",
        )
        items = initial.get("items") or []
        if expand_top > 0 and items:
            top_ids = [it["id"] for it in items[:expand_top]]
            return self.mem.recall_smart(
                query,
                token_budget=token_budget,
                limit=limit,
                uri_prefix=None if norm == "mba://" else norm,
                fmt="compact",
                expand_ids=top_ids,
            )
        return initial

    def commit_session(
        self,
        session_id: str,
        turns: list[dict[str, Any]],
        *,
        goal: str = "",
        outcome_ok: bool = True,
    ) -> dict[str, Any]:
        """Archive a session as L0/L1/L2 under mba://sessions/ and extract durable takeaways."""
        sid = re.sub(r"[^A-Za-z0-9_.-]", "_", str(session_id or "session"))[:48]
        clean_turns = [t for t in (turns or []) if isinstance(t, dict) and t.get("text")]
        body_lines = [f"# Session: {sid}"]
        if goal:
            body_lines.append(f"Goal: {goal}")
        body_lines.append(f"Status: {'completed' if outcome_ok else 'incomplete'} ({len(clean_turns)} turns)")
        for idx, t in enumerate(clean_turns[-24:], 1):
            role = str(t.get("role") or "step")
            txt = str(t.get("text") or "").strip()[:300]
            body_lines.append(f"{idx}. [{role}] {txt}")
        full_md = "\n".join(body_lines)
        l0 = f"Session {sid}: {goal[:110] if goal else (clean_turns[-1]['text'][:110] if clean_turns else 'empty')}"
        l1 = "\n".join(body_lines[:8])[:480]
        res = self.write(
            f"mba://sessions/{sid}",
            full_md,
            title=goal[:80] or sid,
            abstract_l0=l0,
            overview_l1=l1,
            importance=0.75 if outcome_ok else 0.65,
            tags=["session", "verified" if outcome_ok else "incomplete"],
            memory_type="lesson" if outcome_ok else "gotcha",
        )
        return res
