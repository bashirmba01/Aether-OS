# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""SQLite-backed hybrid memory: notes, tasks, KV, chat log, FTS5 search,
knowledge graph entities/relations, L0/L1/L2 tiers, and token-budgeted recall.

Stdlib only (sqlite3). Linux + Windows safe. Thread-synchronized via lock.
"""

from __future__ import annotations

import functools
import json
import math
import os
import re
import sqlite3
import threading
from collections import Counter, deque
from datetime import datetime, timezone
from typing import Any

VALID_MEMORY_TYPES = frozenset({
    "fact",
    "preference",
    "decision",
    "lesson",
    "gotcha",
    "architecture",
    "procedure",
    "note",
})
VALID_LAYERS = frozenset({"memory", "observation", "resource", "skill", "session"})

# Phase 2: 4-tier consolidation (agentmemory pattern).
#   working    — last N turns, in-memory only (fast, volatile)
#   episodic   — chat_log + episodes (what happened, in order)
#   semantic   — structured_memories (facts / preferences / decisions)
#   procedural — structured_memories with memory_type="procedure"
#              (how to do repeated things; promoted on repetition)
WORKING_TURNS = 10
PROCEDURE_REPEAT_THRESHOLD = 2

# Lightweight synonym expansion for tiered recall (no embeddings here —
# this is honest keyword+synonym recall, not vector search; see
# tests/test_phase2_memory_eval.py for the measured difference vs the
# old keyword-only search()).
STOPWORDS = frozenset({
    "the", "a", "an", "is", "are", "was", "were", "do", "does", "did",
    "how", "what", "when", "why", "who", "my", "i", "to", "of", "in",
    "at", "on", "for", "me", "it", "and", "or", "am", "much", "many",
    "each", "per", "should", "would", "could", "please",
})

QUERY_SYNONYMS: dict[str, tuple[str, ...]] = {
    "store": ("shop",),
    "shop": ("store",),
    "start": ("open", "opens", "opening"),
    "trading": ("hours", "open"),
    "courier": ("delivery",),
    "delivery": ("courier",),
    "fee": ("charge", "price", "cost"),
    "cost": ("price", "charge", "fee"),
    "provides": ("supplier",),
    "provide": ("supplier",),
    "supplier": ("provides", "provider"),
    "bills": ("invoice", "invoices"),
    "bill": ("invoice",),
    "money": ("pkr", "rupees", "currency"),
    "ring": ("phone", "call"),
    "closed": ("off", "close"),
    "week": ("friday", "weekly"),
    "charge": ("price", "fee", "cost"),
    "prefer": ("preference", "likes"),
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _estimate_tokens(text: str) -> int:
    s = str(text or "")
    return max(1, (len(s) + 3) // 4)


def _auto_abstract_l0(text: str, title: str = "") -> str:
    s = re.sub(r"\s+", " ", (text or "").strip())
    if title and not s.lower().startswith(title.strip().lower()):
        s = f"{title.strip()}: {s}" if s else title.strip()
    if len(s) <= 160:
        return s
    # Split on sentence boundary cleanly
    m = re.match(r"^(.{25,155}?[.!?])(?:\s|$)", s)
    if m:
        return m.group(1).strip()
    return s[:157].rstrip() + "..."


def _auto_overview_l1(text: str, title: str = "") -> str:
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    if not lines:
        return title.strip()[:480]
    bullets: list[str] = []
    if title:
        bullets.append(f"# {title.strip()}")
    for ln in lines[:8]:
        bullets.append(ln[:140])
    out = "\n".join(bullets)
    return out[:500]


def _fts_query(query: str) -> str:
    tokens = re.findall(r"[A-Za-z0-9_]{2,}", (query or "").strip())
    if not tokens:
        return ""
    return " OR ".join(f'"{t}"' for t in tokens[:10])


def _age_days(iso_ts: str) -> float:
    if not iso_ts:
        return 0.0
    try:
        dt = datetime.fromisoformat(iso_ts.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        delta = (datetime.now(timezone.utc) - dt).total_seconds()
        return max(0.0, delta / 86400.0)
    except Exception:
        return 0.0


def _synchronize_methods(cls):
    """Serialize all instance SQLite operations on shared Memory instances across HTTP/worker threads."""
    for attr_name, val in list(vars(cls).items()):
        if not attr_name.startswith("__") and callable(val) and not isinstance(val, (staticmethod, classmethod)):
            @functools.wraps(val)
            def _wrapped(self, *args, __fn=val, **kwargs):
                with self._lock:
                    return __fn(self, *args, **kwargs)
            setattr(cls, attr_name, _wrapped)
    return cls


@_synchronize_methods
class Memory:
    """Persistent hybrid memory store for MBA JINN.

    Legacy Tables (preserved):
        notes(id INTEGER PK, text TEXT, created_at TEXT)
        tasks(id INTEGER PK, text TEXT, done INTEGER DEFAULT 0, created_at TEXT)
        kv(key TEXT PRIMARY KEY, value TEXT, updated_at TEXT)
        chat_log(id INTEGER PK, role TEXT, text TEXT, created_at TEXT)
        contacts(id INTEGER PK, name TEXT, phone TEXT, role TEXT, created_at TEXT)
        episodes(id INTEGER PK, session_id TEXT, summary TEXT, created_at TEXT)

    Hybrid Tables (v10+):
        structured_memories(...)  — typed facts/decisions/lessons/gotchas + L0/L1/L2 + URI
        kg_entities(...)          — knowledge graph nodes
        kg_relations(...)         — weighted typed entity edges
        memories_fts              — optional SQLite FTS5 BM25 index
    """

    VALID_ROLES = ("user", "jinn")

    def __init__(self, db_path: str) -> None:
        self._lock = threading.RLock()
        # Phase 2 working tier: last N turns, in-memory only.
        self._working: deque = deque(maxlen=WORKING_TURNS)
        parent = os.path.dirname(os.path.abspath(db_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        self._conn = sqlite3.connect(db_path, check_same_thread=False, timeout=15.0)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.row_factory = sqlite3.Row
        self._fts_enabled = False
        self._create_tables()

    # ------------------------------------------------------------------ setup
    def _create_tables(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS notes (
                id INTEGER PRIMARY KEY,
                text TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY,
                text TEXT NOT NULL,
                done INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS kv (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS chat_log (
                id INTEGER PRIMARY KEY,
                role TEXT NOT NULL,
                text TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS contacts (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                phone TEXT NOT NULL,
                role TEXT DEFAULT '',
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS episodes (
                id INTEGER PRIMARY KEY,
                session_id TEXT DEFAULT '',
                summary TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS structured_memories (
                id INTEGER PRIMARY KEY,
                layer TEXT NOT NULL DEFAULT 'memory',
                memory_type TEXT NOT NULL DEFAULT 'fact',
                uri TEXT DEFAULT '',
                project TEXT DEFAULT '',
                agent_id TEXT DEFAULT '',
                title TEXT DEFAULT '',
                abstract_l0 TEXT DEFAULT '',
                overview_l1 TEXT DEFAULT '',
                content TEXT NOT NULL,
                importance REAL NOT NULL DEFAULT 0.5,
                confidence REAL NOT NULL DEFAULT 0.9,
                access_count INTEGER NOT NULL DEFAULT 0,
                tags_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                last_accessed_at TEXT DEFAULT ''
            );
            CREATE INDEX IF NOT EXISTS idx_sm_uri ON structured_memories(uri);
            CREATE INDEX IF NOT EXISTS idx_sm_layer_type ON structured_memories(layer, memory_type);
            CREATE INDEX IF NOT EXISTS idx_sm_project ON structured_memories(project);

            CREATE TABLE IF NOT EXISTS kg_entities (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL UNIQUE,
                entity_type TEXT NOT NULL DEFAULT 'entity',
                summary TEXT DEFAULT '',
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS kg_relations (
                id INTEGER PRIMARY KEY,
                source_id INTEGER NOT NULL,
                relation TEXT NOT NULL,
                target_id INTEGER NOT NULL,
                weight REAL NOT NULL DEFAULT 1.0,
                context TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                UNIQUE(source_id, relation, target_id)
            );
            CREATE TABLE IF NOT EXISTS instincts (
                id INTEGER PRIMARY KEY,
                pattern TEXT NOT NULL,
                action TEXT NOT NULL DEFAULT '',
                scope TEXT NOT NULL DEFAULT 'global',
                project_id TEXT NOT NULL DEFAULT '',
                confidence REAL NOT NULL DEFAULT 0.55,
                hits INTEGER NOT NULL DEFAULT 1,
                misses INTEGER NOT NULL DEFAULT 0,
                source TEXT NOT NULL DEFAULT 'judge',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(pattern, scope, project_id)
            );
            CREATE TABLE IF NOT EXISTS skill_telemetry (
                id INTEGER PRIMARY KEY,
                skill_name TEXT NOT NULL UNIQUE,
                successes INTEGER NOT NULL DEFAULT 0,
                failures INTEGER NOT NULL DEFAULT 0,
                total_ms INTEGER NOT NULL DEFAULT 0,
                last_task TEXT DEFAULT '',
                last_error TEXT DEFAULT '',
                last_used_at TEXT NOT NULL
            );
            """
        )
        try:
            self._conn.execute(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(
                    title,
                    abstract_l0,
                    overview_l1,
                    content,
                    tags_json,
                    uri,
                    content='structured_memories',
                    content_rowid='id'
                )
                """
            )
            self._conn.executescript(
                """
                CREATE TRIGGER IF NOT EXISTS sm_ai AFTER INSERT ON structured_memories BEGIN
                    INSERT INTO memories_fts(rowid, title, abstract_l0, overview_l1, content, tags_json, uri)
                    VALUES (new.id, new.title, new.abstract_l0, new.overview_l1, new.content, new.tags_json, new.uri);
                END;
                CREATE TRIGGER IF NOT EXISTS sm_ad AFTER DELETE ON structured_memories BEGIN
                    INSERT INTO memories_fts(memories_fts, rowid, title, abstract_l0, overview_l1, content, tags_json, uri)
                    VALUES ('delete', old.id, old.title, old.abstract_l0, old.overview_l1, old.content, old.tags_json, old.uri);
                END;
                CREATE TRIGGER IF NOT EXISTS sm_au AFTER UPDATE ON structured_memories BEGIN
                    INSERT INTO memories_fts(memories_fts, rowid, title, abstract_l0, overview_l1, content, tags_json, uri)
                    VALUES ('delete', old.id, old.title, old.abstract_l0, old.overview_l1, old.content, old.tags_json, old.uri);
                    INSERT INTO memories_fts(rowid, title, abstract_l0, overview_l1, content, tags_json, uri)
                    VALUES (new.id, new.title, new.abstract_l0, new.overview_l1, new.content, new.tags_json, new.uri);
                END;
                """
            )
            self._fts_enabled = True
        except sqlite3.OperationalError:
            self._fts_enabled = False
        self._conn.commit()

    # ------------------------------------------------------------------ notes
    @staticmethod
    def _require_text(text: str, field: str = "text") -> str:
        if not isinstance(text, str) or not text.strip():
            raise ValueError(f"{field} must be a non-empty string")
        return text

    def add_note(self, text: str) -> int:
        text = self._require_text(text, "text")
        cur = self._conn.execute(
            "INSERT INTO notes (text, created_at) VALUES (?, ?)", (text, _utc_now())
        )
        self._conn.commit()
        return int(cur.lastrowid)

    def list_notes(self, limit: int = 20) -> list[dict]:
        rows = self._conn.execute(
            "SELECT id, text, created_at FROM notes ORDER BY id DESC LIMIT ?",
            (int(limit),),
        ).fetchall()
        return [
            {"id": r["id"], "text": r["text"], "created_at": r["created_at"]}
            for r in rows
        ]

    def delete_note(self, note_id: int) -> bool:
        cur = self._conn.execute("DELETE FROM notes WHERE id = ?", (int(note_id),))
        self._conn.commit()
        return cur.rowcount > 0

    # ------------------------------------------------------------------ tasks
    def add_task(self, text: str) -> int:
        text = self._require_text(text, "text")
        cur = self._conn.execute(
            "INSERT INTO tasks (text, done, created_at) VALUES (?, 0, ?)",
            (text, _utc_now()),
        )
        self._conn.commit()
        return int(cur.lastrowid)

    def list_tasks(self, include_done: bool = False) -> list[dict]:
        if include_done:
            rows = self._conn.execute(
                "SELECT id, text, done, created_at FROM tasks ORDER BY id"
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT id, text, done, created_at FROM tasks WHERE done = 0 ORDER BY id"
            ).fetchall()
        return [
            {
                "id": r["id"],
                "text": r["text"],
                "done": bool(r["done"]),
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    def complete_task(self, task_id: int) -> bool:
        cur = self._conn.execute(
            "UPDATE tasks SET done = 1 WHERE id = ?", (task_id,)
        )
        self._conn.commit()
        return cur.rowcount > 0

    def delete_task(self, task_id: int) -> bool:
        cur = self._conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
        self._conn.commit()
        return cur.rowcount > 0

    # -------------------------------------------------------------------- kv
    def remember(self, key: str, value: str) -> None:
        key = self._require_text(key, "key")
        if not isinstance(value, str):
            raise ValueError("value must be a string")
        self._conn.execute(
            "INSERT INTO kv (key, value, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
            "updated_at = excluded.updated_at",
            (key, value, _utc_now()),
        )
        self._conn.commit()

    def recall(self, key: str) -> str | None:
        row = self._conn.execute(
            "SELECT value FROM kv WHERE key = ?", (key,)
        ).fetchone()
        return row["value"] if row else None

    def forget(self, key: str) -> bool:
        cur = self._conn.execute("DELETE FROM kv WHERE key = ?", (key,))
        self._conn.commit()
        return cur.rowcount > 0

    def list_all_kv(self) -> list[dict]:
        rows = self._conn.execute(
            "SELECT key, value, updated_at FROM kv ORDER BY updated_at DESC"
        ).fetchall()
        return [
            {"key": r["key"], "value": r["value"], "updated_at": r["updated_at"]}
            for r in rows
        ]

    # ---------------------------------------------------------------- contacts
    def add_contact(self, name: str, phone: str, role: str = "") -> int:
        name = self._require_text(name, "name")
        phone = self._require_text(phone, "phone")
        cur = self._conn.execute(
            "INSERT INTO contacts (name, phone, role, created_at) VALUES (?, ?, ?, ?)",
            (name, phone, role or "", _utc_now()),
        )
        self._conn.commit()
        return int(cur.lastrowid)

    def list_contacts(self) -> list[dict]:
        rows = self._conn.execute(
            "SELECT id, name, phone, role, created_at FROM contacts ORDER BY name ASC"
        ).fetchall()
        return [
            {
                "id": r["id"],
                "name": r["name"],
                "phone": r["phone"],
                "role": r["role"],
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    def delete_contact(self, contact_id: int) -> bool:
        cur = self._conn.execute("DELETE FROM contacts WHERE id = ?", (int(contact_id),))
        self._conn.commit()
        return cur.rowcount > 0

    # -------------------------------------------------------------- chat log
    def log(self, role: str, text: str) -> None:
        if role not in self.VALID_ROLES:
            raise ValueError(f'role must be one of {self.VALID_ROLES}')
        text = self._require_text(text, "text")
        self._conn.execute(
            "INSERT INTO chat_log (role, text, created_at) VALUES (?, ?, ?)",
            (role, text, _utc_now()),
        )
        self._conn.commit()

    def recent(self, n: int = 20) -> list[dict]:
        rows = self._conn.execute(
            "SELECT role, text, created_at FROM chat_log ORDER BY id DESC LIMIT ?",
            (int(n),),
        ).fetchall()
        return [
            {"role": r["role"], "text": r["text"], "created_at": r["created_at"]}
            for r in reversed(rows)
        ]

    def clear_log(self) -> None:
        self._conn.execute("DELETE FROM chat_log")
        self._conn.commit()

    # ----------------------------------- Phase 2: 4-tier consolidation
    def record_turn(self, role: str, text: str) -> None:
        """Log one turn to the episodic tier AND the working buffer."""
        self.log(role, text)
        self._working.append({"role": role, "text": str(text or ""),
                              "created_at": _utc_now()})

    def working_memory(self) -> list[dict]:
        """Current working tier (last N turns, oldest first)."""
        return list(self._working)

    @staticmethod
    def expand_query_tokens(query: str) -> list[str]:
        """Query tokens + synonym expansions (deduped, order kept, stopwords dropped)."""
        toks = [t.lower() for t in re.findall(r"[A-Za-z0-9_]{2,}", query or "")
                if t.lower() not in STOPWORDS]
        out: list[str] = []
        for t in toks:
            if t not in out:
                out.append(t)
            for syn in QUERY_SYNONYMS.get(t, ()):  # noqa: B905 - dict order kept
                if syn not in out:
                    out.append(syn)
        return out

    @staticmethod
    def _token_overlap_score(tokens: list[str], text: str) -> float:
        hay = {w for w in re.findall(r"[A-Za-z0-9_]{2,}", str(text or "").lower())
               if w not in STOPWORDS}
        toks = [t for t in tokens if t not in STOPWORDS]
        if not toks:
            return 0.0
        return len(set(toks) & hay) / len(set(toks))

    def consolidate(self) -> dict[str, int]:
        """Promote working -> episodic -> semantic -> procedural.

        * Every working user turn becomes one episodic summary (if not
          already stored) and one semantic fact memory (tags = its tokens).
        * A repeated user request (same first 6 words, >= threshold) is
          promoted to a procedural memory ("how the user asks for X").
        Returns counts: {"episodes": n, "semantic": n, "procedural": n}.
        """
        turns = list(self._working)
        user_turns = [t for t in turns if t.get("role") == "user"]
        counts = {"episodes": 0, "semantic": 0, "procedural": 0}
        if not user_turns:
            return counts
        summary = " | ".join(t["text"][:120] for t in user_turns)
        existing = {e["summary"] for e in self.list_episodes(limit=50)}
        if summary and summary not in existing:
            self.add_episode("consolidated", summary[:900])
            counts["episodes"] = 1
        for t in user_turns:
            text = t["text"]
            tags = sorted({w.lower() for w in re.findall(r"[A-Za-z0-9_]{3,}", text)})[:12]
            mtype = "preference" if re.search(r"\b(prefer|always|never|like|love)\b", text, re.I) else "fact"
            self.add_memory(text, memory_type=mtype, layer="memory",
                            title=text[:60], importance=0.6, tags=tags)
            counts["semantic"] += 1
        # Procedural promotion on repetition.
        heads = Counter(" ".join(t["text"].lower().split()[:6]) for t in user_turns)
        for head, n in heads.items():
            if n >= PROCEDURE_REPEAT_THRESHOLD and head.strip():
                have = self.recall_smart(head, memory_type="procedure", limit=4)
                if not any(head in (it.get("content") or "").lower() for it in have.get("items", [])):
                    self.add_memory(
                        f"Repeated user request pattern: '{head}' (seen {n}x). "
                        f"Handle it the same way each time; ask once if ambiguous.",
                        memory_type="procedure", layer="memory",
                        title=f"Procedure: {head[:48]}",
                        uri=f"jinn://memory/procedures/{re.sub(r'[^a-z0-9]+', '-', head.lower()).strip('-')[:48]}",
                        importance=0.7, tags=["procedure", "repeated"])
                    counts["procedural"] += 1
        return counts

    def recall_tiered(self, query: str, *, limit: int = 8, token_budget: int = 1200) -> dict[str, Any]:
        """Recall across all 4 tiers, best tier first.

        Working (synonym token match on recent turns) -> episodic (chat log
        + episode summaries) -> semantic (recall_smart on expanded query) ->
        procedural (recall_smart filtered to memory_type=procedure).
        Returns items (deduped, each with a ``tier``) + per-tier hit counts.
        """
        expanded = self.expand_query_tokens(query)
        by_tier: dict[str, int] = {"working": 0, "episodic": 0, "semantic": 0, "procedural": 0}
        items: list[dict] = []
        seen_texts: set[str] = set()

        def _add(tier: str, text: str, score: float, ref: str = ""):
            key = re.sub(r"\s+", " ", str(text or "").strip().lower())[:160]
            if not key or key in seen_texts:
                return
            seen_texts.add(key)
            by_tier[tier] += 1
            items.append({"tier": tier, "text": str(text), "score": round(float(score), 3), "ref": ref})

        for turn in self._working:
            s = self._token_overlap_score(expanded, turn["text"])
            if s > 0:
                _add("working", turn["text"], s, ref=f"working:{turn['role']}")
        for row in self.recent(20):
            s = self._token_overlap_score(expanded, row["text"])
            if s > 0:
                _add("episodic", row["text"], s, ref="chat_log")
        for ep in self.list_episodes(limit=10):
            s = self._token_overlap_score(expanded, ep["summary"])
            if s > 0:
                _add("episodic", ep["summary"], s, ref=f"episode:{ep['id']}")
        expanded_q = " ".join(expanded)
        sem = self.recall_smart(expanded_q, limit=limit, token_budget=token_budget)
        for it in sem.get("items", []):
            tier = "procedural" if it.get("memory_type") == "procedure" else "semantic"
            _add(tier, it.get("rendered") or it.get("content") or "", it.get("score", 0.5),
                 ref=f"memory:{it.get('id')}")
        proc = self.recall_smart(expanded_q, limit=4, memory_type="procedure")
        for it in proc.get("items", []):
            _add("procedural", it.get("rendered") or it.get("content") or "", it.get("score", 0.5),
                 ref=f"memory:{it.get('id')}")
        items.sort(key=lambda d: d["score"], reverse=True)
        items = items[: max(1, int(limit))]
        return {"items": items, "count": len(items), "by_tier": by_tier,
                "expanded_query": expanded_q,
                "narrative": "\n".join(f"- [{it['tier']}] {it['text'][:220]}" for it in items)}

    # ----------------------------------- Phase 2: jinn:// virtual filesystem
    # OpenViking-style L0/L1/L2 pattern, local SQLite only (no OpenViking
    # server, no second runtime): URIs resolve into this same store.
    def resolve_jinn_uri(self, uri: str, *, skills_dir: str | None = None) -> dict | None:
        """Resolve a ``jinn://`` URI to a record, or None.

        * ``jinn://memory/abstracts/<id>`` -> L0 abstract of a memory
        * ``jinn://memory/overviews/<id>`` -> L1 overview of a memory
        * ``jinn://memory/procedures/<slug>`` -> procedural memory by slug
        * ``jinn://memory/<id>`` -> full memory record
        * ``jinn://skills/<name>`` -> skill index entry (needs skills_dir)
        """
        u = str(uri or "").strip()
        if not u.startswith("jinn://"):
            return None
        rest = u[len("jinn://"):]
        if rest.startswith("memory/abstracts/"):
            _id = rest.split("/")[-1]
            mem = self.get_memory(_id) if _id.isdigit() else None
            return {"uri": u, "tier": "L0", "abstract": mem["abstract_l0"], "id": mem["id"]} if mem else None
        if rest.startswith("memory/overviews/"):
            _id = rest.split("/")[-1]
            mem = self.get_memory(_id) if _id.isdigit() else None
            return {"uri": u, "tier": "L1", "overview": mem["overview_l1"], "id": mem["id"]} if mem else None
        if rest.startswith("memory/procedures/"):
            slug = rest.split("/", 2)[-1]
            rows = self.list_by_uri_prefix("jinn://memory/procedures/")
            for r in rows:
                if slug in r.get("uri", ""):
                    return {"uri": r["uri"], "tier": "procedural", **r}
            return None
        if rest.startswith("memory/"):
            _id = rest.split("/")[-1]
            mem = self.get_memory(_id) if _id.isdigit() else None
            return {"uri": u, "tier": "L2", **mem} if mem else None
        if rest.startswith("skills/"):
            name = rest.split("/")[-1]
            if not skills_dir:
                return {"uri": u, "tier": "skill", "name": name,
                        "note": "pass skills_dir to resolve skill entries"}
            from .skills import build_skill_index
            for e in build_skill_index(skills_dir):
                if e.get("name") == name:
                    return {"uri": u, "tier": "skill", **e}
            return None
        return None

    def list_jinn_uris(self, prefix: str = "jinn://memory/", limit: int = 100) -> list[str]:
        """List stored URIs under a prefix (virtual-FS listing)."""
        rows = self.list_by_uri_prefix(prefix, limit=limit)
        return [r["uri"] for r in rows if r.get("uri")]

    # -------------------------------------------------------------- episodes
    def add_episode(self, session_id: str, summary: str) -> int:
        summary = self._require_text(summary, "summary")
        cur = self._conn.execute(
            "INSERT INTO episodes (session_id, summary, created_at) VALUES (?, ?, ?)",
            (str(session_id or ""), summary.strip(), _utc_now()),
        )
        self._conn.commit()
        return int(cur.lastrowid)

    def list_episodes(self, limit: int = 10) -> list[dict]:
        rows = self._conn.execute(
            "SELECT id, session_id, summary, created_at FROM episodes ORDER BY id DESC LIMIT ?",
            (int(limit),),
        ).fetchall()
        return [
            {
                "id": r["id"],
                "session_id": r["session_id"],
                "summary": r["summary"],
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    # ----------------------------------- hybrid structured memories & L0/L1/L2
    def add_memory(
        self,
        content: str,
        *,
        memory_type: str = "fact",
        layer: str = "memory",
        title: str = "",
        uri: str = "",
        project: str = "",
        agent_id: str = "",
        abstract_l0: str = "",
        overview_l1: str = "",
        importance: float = 0.5,
        confidence: float = 0.9,
        tags: list[str] | tuple[str, ...] | None = None,
        entities: list[str] | None = None,
    ) -> int:
        content = self._require_text(content, "content")
        mtype = str(memory_type or "fact").strip().lower()
        if mtype not in VALID_MEMORY_TYPES:
            mtype = "fact"
        lyr = str(layer or "memory").strip().lower()
        if lyr not in VALID_LAYERS:
            lyr = "memory"
        imp = max(0.0, min(1.0, float(importance)))
        conf = max(0.0, min(1.0, float(confidence)))
        l0 = (abstract_l0 or "").strip() or _auto_abstract_l0(content, title)
        l1 = (overview_l1 or "").strip() or _auto_overview_l1(content, title)
        tags_list = [str(t).strip() for t in (tags or []) if str(t).strip()][:20]
        now = _utc_now()
        cur = self._conn.execute(
            """
            INSERT INTO structured_memories
            (layer, memory_type, uri, project, agent_id, title, abstract_l0, overview_l1,
             content, importance, confidence, access_count, tags_json, created_at, updated_at, last_accessed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?)
            """,
            (
                lyr,
                mtype,
                str(uri or "").strip(),
                str(project or "").strip(),
                str(agent_id or "").strip(),
                str(title or "").strip(),
                l0,
                l1,
                content,
                imp,
                conf,
                json.dumps(tags_list, ensure_ascii=False),
                now,
                now,
                now,
            ),
        )
        mem_id = int(cur.lastrowid)
        if entities:
            cleaned = [str(e).strip() for e in entities if str(e).strip()][:8]
            for e in cleaned:
                self._ensure_entity(e)
            for idx in range(len(cleaned) - 1):
                self._link_entities(cleaned[idx], "co_occurs", cleaned[idx + 1], weight=0.6, context=l0[:120])
        self._conn.commit()
        return mem_id

    def upsert_uri_memory(
        self,
        uri: str,
        content: str,
        *,
        layer: str = "resource",
        memory_type: str = "fact",
        title: str = "",
        abstract_l0: str = "",
        overview_l1: str = "",
        importance: float = 0.6,
        tags: list[str] | None = None,
        project: str = "",
        agent_id: str = "",
    ) -> int:
        uri = self._require_text(uri, "uri").strip()
        content = self._require_text(content, "content")
        row = self._conn.execute(
            "SELECT id FROM structured_memories WHERE uri = ? ORDER BY id DESC LIMIT 1",
            (uri,),
        ).fetchone()
        if not row:
            return self.add_memory(
                content,
                memory_type=memory_type,
                layer=layer,
                title=title,
                uri=uri,
                project=project,
                agent_id=agent_id,
                abstract_l0=abstract_l0,
                overview_l1=overview_l1,
                importance=importance,
                tags=tags,
            )
        mem_id = int(row["id"])
        l0 = (abstract_l0 or "").strip() or _auto_abstract_l0(content, title)
        l1 = (overview_l1 or "").strip() or _auto_overview_l1(content, title)
        tags_list = [str(t).strip() for t in (tags or []) if str(t).strip()][:20]
        now = _utc_now()
        self._conn.execute(
            """
            UPDATE structured_memories
            SET layer = ?, memory_type = ?, project = ?, agent_id = ?, title = ?,
                abstract_l0 = ?, overview_l1 = ?, content = ?, importance = ?,
                tags_json = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                layer if layer in VALID_LAYERS else "resource",
                memory_type if memory_type in VALID_MEMORY_TYPES else "fact",
                str(project or "").strip(),
                str(agent_id or "").strip(),
                str(title or "").strip(),
                l0,
                l1,
                content,
                max(0.0, min(1.0, float(importance))),
                json.dumps(tags_list, ensure_ascii=False),
                now,
                mem_id,
            ),
        )
        self._conn.commit()
        return mem_id

    def get_memory(self, mem_id: int, *, bump_access: bool = False) -> dict | None:
        row = self._conn.execute(
            "SELECT * FROM structured_memories WHERE id = ?", (int(mem_id),)
        ).fetchone()
        if not row:
            return None
        if bump_access:
            self._conn.execute(
                "UPDATE structured_memories SET access_count = access_count + 1, last_accessed_at = ? WHERE id = ?",
                (_utc_now(), int(mem_id)),
            )
            self._conn.commit()
        return self._row_to_memory_dict(row)

    def get_by_uri(self, uri: str) -> dict | None:
        row = self._conn.execute(
            "SELECT * FROM structured_memories WHERE uri = ? ORDER BY id DESC LIMIT 1",
            (str(uri or "").strip(),),
        ).fetchone()
        return self._row_to_memory_dict(row) if row else None

    def list_by_uri_prefix(self, uri_prefix: str, limit: int = 100) -> list[dict]:
        pref = str(uri_prefix or "").strip()
        rows = self._conn.execute(
            "SELECT * FROM structured_memories WHERE uri LIKE ? ORDER BY uri ASC, id DESC LIMIT ?",
            (f"{pref}%", int(limit)),
        ).fetchall()
        return [self._row_to_memory_dict(r) for r in rows]

    def delete_structured_memory(self, mem_id: int) -> bool:
        cur = self._conn.execute("DELETE FROM structured_memories WHERE id = ?", (int(mem_id),))
        self._conn.commit()
        return cur.rowcount > 0

    def _row_to_memory_dict(self, r: sqlite3.Row) -> dict[str, Any]:
        try:
            tags = json.loads(r["tags_json"] or "[]")
        except Exception:
            tags = []
        return {
            "id": int(r["id"]),
            "layer": r["layer"],
            "memory_type": r["memory_type"],
            "uri": r["uri"],
            "project": r["project"],
            "agent_id": r["agent_id"],
            "title": r["title"],
            "abstract_l0": r["abstract_l0"],
            "overview_l1": r["overview_l1"],
            "content": r["content"],
            "importance": float(r["importance"]),
            "confidence": float(r["confidence"]),
            "access_count": int(r["access_count"]),
            "tags": tags,
            "created_at": r["created_at"],
            "updated_at": r["updated_at"],
            "last_accessed_at": r["last_accessed_at"],
        }

    # ---------------------------------------------------- knowledge graph API
    def _ensure_entity(self, name: str, entity_type: str = "entity", summary: str = "") -> int:
        clean = self._require_text(name, "entity name").strip()
        row = self._conn.execute("SELECT id FROM kg_entities WHERE name = ?", (clean,)).fetchone()
        now = _utc_now()
        if row:
            if summary:
                self._conn.execute(
                    "UPDATE kg_entities SET summary = ?, updated_at = ? WHERE id = ?",
                    (summary, now, int(row["id"])),
                )
            return int(row["id"])
        cur = self._conn.execute(
            "INSERT INTO kg_entities (name, entity_type, summary, updated_at) VALUES (?, ?, ?, ?)",
            (clean, str(entity_type or "entity"), str(summary or ""), now),
        )
        return int(cur.lastrowid)

    def _link_entities(self, source: str, relation: str, target: str, *, weight: float = 1.0, context: str = "") -> int:
        sid = self._ensure_entity(source)
        tid = self._ensure_entity(target)
        rel = self._require_text(relation, "relation").strip().lower().replace(" ", "_")
        now = _utc_now()
        self._conn.execute(
            """
            INSERT INTO kg_relations (source_id, relation, target_id, weight, context, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(source_id, relation, target_id) DO UPDATE SET
                weight = MIN(5.0, kg_relations.weight + 0.25),
                context = CASE WHEN excluded.context != '' THEN excluded.context ELSE kg_relations.context END
            """,
            (sid, rel, tid, float(weight), str(context or "")[:300], now),
        )
        row = self._conn.execute(
            "SELECT id FROM kg_relations WHERE source_id = ? AND relation = ? AND target_id = ?",
            (sid, rel, tid),
        ).fetchone()
        return int(row["id"]) if row else 0

    def add_relation(
        self,
        source: str,
        relation: str,
        target: str,
        *,
        source_type: str = "entity",
        target_type: str = "entity",
        weight: float = 1.0,
        context: str = "",
    ) -> int:
        self._ensure_entity(source, entity_type=source_type)
        self._ensure_entity(target, entity_type=target_type)
        rid = self._link_entities(source, relation, target, weight=weight, context=context)
        self._conn.commit()
        return rid

    def related_entities(self, name: str, *, limit: int = 20) -> list[dict]:
        q = str(name or "").strip()
        if not q:
            return []
        rows = self._conn.execute(
            """
            SELECT e1.name AS source, r.relation, e2.name AS target, r.weight, r.context
            FROM kg_relations r
            JOIN kg_entities e1 ON r.source_id = e1.id
            JOIN kg_entities e2 ON r.target_id = e2.id
            WHERE lower(e1.name) = lower(?) OR lower(e2.name) = lower(?)
            ORDER BY r.weight DESC, r.id DESC
            LIMIT ?
            """,
            (q, q, int(limit)),
        ).fetchall()
        return [
            {
                "source": r["source"],
                "relation": r["relation"],
                "target": r["target"],
                "weight": float(r["weight"]),
                "context": r["context"],
            }
            for r in rows
        ]

    # ---------------------------------------------- budgeted hybrid recall API
    def recall_smart(
        self,
        query: str = "",
        *,
        token_budget: int = 1200,
        limit: int = 12,
        layer: str = "all",
        memory_type: str | None = None,
        project: str | None = None,
        agent_id: str | None = None,
        uri_prefix: str | None = None,
        fmt: str = "compact",
        expand_ids: list[int] | None = None,
        excluded_ids: list[int] | None = None,
        minimum_budget: int = 120,
    ) -> dict[str, Any]:
        """Hybrid BM25 (FTS5) + recency + importance + graph-boosted budgeted recall."""
        q_raw = (query or "").strip()
        budget = max(int(minimum_budget), int(token_budget))
        lim = max(1, min(100, int(limit)))
        expand_set = {int(x) for x in (expand_ids or [])}
        excl_set = {int(x) for x in (excluded_ids or [])}

        filters: list[str] = []
        params: list[Any] = []
        if layer and layer != "all":
            filters.append("sm.layer = ?")
            params.append(layer)
        if memory_type:
            filters.append("sm.memory_type = ?")
            params.append(memory_type)
        if project:
            filters.append("sm.project = ?")
            params.append(project)
        if agent_id:
            filters.append("sm.agent_id = ?")
            params.append(agent_id)
        if uri_prefix:
            filters.append("sm.uri LIKE ?")
            params.append(f"{uri_prefix}%")

        where_sql = ("WHERE " + " AND ".join(filters)) if filters else ""
        candidates: list[tuple[float, sqlite3.Row]] = []
        fts_q = _fts_query(q_raw)

        if q_raw and self._fts_enabled and fts_q:
            try:
                sql = f"""
                    SELECT sm.*, (-bm25(memories_fts)) AS fts_score
                    FROM memories_fts f
                    JOIN structured_memories sm ON sm.id = f.rowid
                    {where_sql + (' AND ' if where_sql else 'WHERE ')} memories_fts MATCH ?
                    ORDER BY fts_score DESC
                    LIMIT ?
                """
                rows = self._conn.execute(sql, [*params, fts_q, lim * 4]).fetchall()
                for r in rows:
                    candidates.append((float(r["fts_score"] or 0.5), r))
            except sqlite3.OperationalError:
                pass

        if not candidates:
            if q_raw:
                tokens = re.findall(r"[A-Za-z0-9_]{2,}", q_raw.lower())[:6]
                if tokens:
                    like_clauses = [
                        "(lower(sm.title) LIKE ? OR lower(sm.content) LIKE ? OR lower(sm.tags_json) LIKE ? OR lower(sm.uri) LIKE ?)"
                        for _ in tokens
                    ]
                    like_sql = " OR ".join(like_clauses)
                    like_params: list[Any] = []
                    for t in tokens:
                        pat = f"%{t}%"
                        like_params.extend([pat, pat, pat, pat])
                    sql = f"""
                        SELECT sm.*, 0.5 AS fts_score FROM structured_memories sm
                        {where_sql + (' AND ' if where_sql else 'WHERE ')} ({like_sql})
                        ORDER BY sm.importance DESC, sm.id DESC
                        LIMIT ?
                    """
                    rows = self._conn.execute(sql, [*params, *like_params, lim * 4]).fetchall()
                else:
                    rows = self._conn.execute(
                        f"SELECT sm.*, 0.4 AS fts_score FROM structured_memories sm {where_sql} ORDER BY sm.importance DESC, sm.id DESC LIMIT ?",
                        [*params, lim * 3],
                    ).fetchall()
            else:
                rows = self._conn.execute(
                    f"SELECT sm.*, 0.5 AS fts_score FROM structured_memories sm {where_sql} ORDER BY sm.importance DESC, sm.updated_at DESC LIMIT ?",
                    [*params, lim * 3],
                ).fetchall()
            for r in rows:
                candidates.append((float(r["fts_score"] or 0.3), r))

        # 1-hop KG entity boost for query terms
        graph_terms: set[str] = set()
        if q_raw:
            for tok in re.findall(r"[A-Za-z0-9_.-]{3,}", q_raw)[:5]:
                for edge in self.related_entities(tok, limit=6):
                    graph_terms.add(edge["source"].lower())
                    graph_terms.add(edge["target"].lower())

        scored: list[tuple[float, dict[str, Any]]] = []
        seen_ids: set[int] = set()
        for fts_raw, r in candidates:
            mid = int(r["id"])
            if mid in excl_set or mid in seen_ids:
                continue
            seen_ids.add(mid)
            d = self._row_to_memory_dict(r)
            recency = math.exp(-_age_days(d["updated_at"]) / 30.0)
            freq_boost = min(0.25, math.log1p(d["access_count"]) * 0.08)
            bm25_norm = max(0.0, min(1.5, abs(fts_raw) / 5.0 if fts_raw else 0.35))
            graph_boost = 0.0
            if graph_terms:
                hay = f"{d['title']} {d['content']}".lower()
                if any(gt in hay for gt in graph_terms):
                    graph_boost = 0.25
            total = round(0.45 * bm25_norm + 0.25 * d["importance"] + 0.20 * recency + freq_boost + graph_boost, 4)
            d["score"] = total
            scored.append((total, d))

        scored.sort(key=lambda pair: pair[0], reverse=True)

        selected: list[dict[str, Any]] = []
        used_tokens = 0
        omitted = 0
        for _score, item in scored[:lim]:
            use_full = fmt == "full" or item["id"] in expand_set
            text_repr = item["content"] if use_full else (item["overview_l1"] or item["abstract_l0"] or item["content"][:220])
            tok = _estimate_tokens(text_repr) + 12
            if selected and (used_tokens + tok) > budget:
                omitted += 1
                continue
            item_out = {**item, "rendered": text_repr, "tier": "L2" if use_full else "L1"}
            selected.append(item_out)
            used_tokens += tok

        # Update access tracking for surfaced items
        if selected:
            now = _utc_now()
            for it in selected:
                self._conn.execute(
                    "UPDATE structured_memories SET access_count = access_count + 1, last_accessed_at = ? WHERE id = ?",
                    (now, it["id"]),
                )
            self._conn.commit()

        narrative_lines = []
        for it in selected:
            tag_str = f"[{it['memory_type']}/{it['layer']}]"
            uri_str = f" ({it['uri']})" if it.get("uri") else ""
            narrative_lines.append(f"- #{it['id']} {tag_str}{uri_str}: {it['rendered']}")

        return {
            "items": selected,
            "count": len(selected),
            "omitted": omitted,
            "tokens_used": used_tokens,
            "token_budget": budget,
            "narrative": "\n".join(narrative_lines),
            "graph_terms": sorted(graph_terms)[:12],
        }

    def search(self, query: str, limit: int = 12) -> list[dict]:
        q_raw = (query or "").strip()
        q = f"%{q_raw.lower()}%"
        results: list[dict] = []
        if not q_raw:
            return results

        # Search new hybrid structured memories first (FTS5 / ranked)
        smart = self.recall_smart(q_raw, limit=max(4, int(limit) // 2), fmt="compact")
        for it in smart.get("items", []):
            results.append({
                "id": it["id"],
                "kind": f"{it['memory_type']}:{it['layer']}",
                "uri": it.get("uri", ""),
                "text": it.get("abstract_l0") or it["content"][:220],
                "score": it.get("score", 0.5),
                "ts": it["updated_at"],
            })

        for r in self._conn.execute(
            "SELECT key, value, updated_at FROM kv WHERE lower(key) LIKE ? OR lower(value) LIKE ? ORDER BY updated_at DESC LIMIT ?",
            (q, q, int(limit)),
        ).fetchall():
            results.append({"kind": "fact", "text": f"{r['key']}: {r['value']}", "ts": r["updated_at"]})
        for r in self._conn.execute(
            "SELECT text, created_at FROM notes WHERE lower(text) LIKE ? ORDER BY id DESC LIMIT ?",
            (q, int(limit)),
        ).fetchall():
            results.append({"kind": "note", "text": r["text"], "ts": r["created_at"]})
        for r in self._conn.execute(
            "SELECT summary, created_at FROM episodes WHERE lower(summary) LIKE ? ORDER BY id DESC LIMIT ?",
            (q, int(limit)),
        ).fetchall():
            results.append({"kind": "episode", "text": r["summary"], "ts": r["created_at"]})
        for r in self._conn.execute(
            "SELECT role, text, created_at FROM chat_log WHERE lower(text) LIKE ? ORDER BY id DESC LIMIT ?",
            (q, int(limit)),
        ).fetchall():
            results.append({"kind": f"chat:{r['role']}", "text": r["text"], "ts": r["created_at"]})
        return results[: int(limit)]

    # ---------------------------------------- ECC instincts & skill telemetry
    def upsert_instinct(
        self,
        pattern: str,
        *,
        action: str = "",
        scope: str = "global",
        project_id: str = "",
        delta: float = 0.08,
        initial_confidence: float = 0.55,
        source: str = "judge",
    ) -> dict[str, Any]:
        """Insert or reinforce/weaken a reusable behavioral instinct (clamped 0.30..0.90)."""
        pat = " ".join(str(pattern or "").split())[:220]
        if not pat:
            return {"ok": False}
        eff_scope = "project" if (scope == "project" and project_id) else "global"
        eff_proj = str(project_id or "")[:80] if eff_scope == "project" else ""
        now = _utc_now()
        with self._lock:
            row = self._conn.execute(
                "SELECT id, confidence, hits, misses, action FROM instincts WHERE pattern=? AND scope=? AND project_id=?",
                (pat, eff_scope, eff_proj),
            ).fetchone()
            if row is not None:
                new_conf = round(max(0.30, min(0.90, float(row["confidence"]) + float(delta))), 3)
                hits = int(row["hits"]) + (1 if delta >= 0 else 0)
                misses = int(row["misses"]) + (1 if delta < 0 else 0)
                act = str(action or row["action"] or "")[:160]
                self._conn.execute(
                    "UPDATE instincts SET confidence=?, hits=?, misses=?, action=?, source=?, updated_at=? WHERE id=?",
                    (new_conf, hits, misses, act, str(source or "judge")[:40], now, int(row["id"])),
                )
                self._conn.commit()
                return {"id": int(row["id"]), "pattern": pat, "confidence": new_conf, "hits": hits, "misses": misses, "scope": eff_scope}
            init_conf = round(max(0.30, min(0.90, float(initial_confidence))), 3)
            cur = self._conn.execute(
                "INSERT INTO instincts (pattern, action, scope, project_id, confidence, hits, misses, source, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (pat, str(action or "")[:160], eff_scope, eff_proj, init_conf, 1 if delta >= 0 else 0, 1 if delta < 0 else 0, str(source or "judge")[:40], now, now),
            )
            self._conn.commit()
            return {"id": int(cur.lastrowid), "pattern": pat, "confidence": init_conf, "hits": 1 if delta >= 0 else 0, "misses": 1 if delta < 0 else 0, "scope": eff_scope}

    def query_instincts(
        self,
        *,
        min_confidence: float = 0.70,
        limit: int = 6,
        project_id: str = "",
    ) -> list[dict[str, Any]]:
        """Return highest-confidence instincts applicable to global / current project scope."""
        eff_proj = str(project_id or "")[:80]
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, pattern, action, scope, project_id, confidence, hits, misses, updated_at "
                "FROM instincts "
                "WHERE confidence >= ? AND (scope = 'global' OR (scope = 'project' AND project_id = ?)) "
                "ORDER BY confidence DESC, hits DESC, updated_at DESC LIMIT ?",
                (float(min_confidence), eff_proj, max(1, int(limit))),
            ).fetchall()
        return [dict(r) for r in rows]

    def count_instincts(self, *, min_confidence: float = 0.0) -> int:
        with self._lock:
            r = self._conn.execute(
                "SELECT COUNT(*) FROM instincts WHERE confidence >= ?",
                (float(min_confidence),),
            ).fetchone()
        return int(r[0]) if r else 0

    def decay_stale_instincts(self, *, ttl_days: int = 30, decay_step: float = 0.08) -> int:
        """Decay confidence on instincts not reinforced within ``ttl_days``."""
        from datetime import timedelta
        cutoff = (datetime.now(timezone.utc) - timedelta(days=max(1, int(ttl_days)))).isoformat()
        with self._lock:
            cur = self._conn.execute(
                "UPDATE instincts SET confidence = MAX(0.30, ROUND(confidence - ?, 3)) "
                "WHERE updated_at < ? AND confidence > 0.30",
                (abs(float(decay_step)), cutoff),
            )
            self._conn.commit()
            return int(cur.rowcount or 0)

    def record_skill_run(
        self,
        skill_name: str,
        ok: bool,
        *,
        task: str = "",
        error: str = "",
        duration_ms: int = 0,
    ) -> None:
        """Track per-tool success/failure counts and execution latency."""
        nm = str(skill_name or "").strip()[:100]
        if not nm:
            return
        now = _utc_now()
        ms = max(0, int(duration_ms or 0))
        with self._lock:
            self._conn.execute(
                "INSERT INTO skill_telemetry (skill_name, successes, failures, total_ms, last_task, last_error, last_used_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(skill_name) DO UPDATE SET "
                "successes = successes + excluded.successes, "
                "failures = failures + excluded.failures, "
                "total_ms = total_ms + excluded.total_ms, "
                "last_task = CASE WHEN excluded.last_task != '' THEN excluded.last_task ELSE skill_telemetry.last_task END, "
                "last_error = CASE WHEN excluded.last_error != '' THEN excluded.last_error ELSE skill_telemetry.last_error END, "
                "last_used_at = excluded.last_used_at",
                (nm, 1 if ok else 0, 0 if ok else 1, ms, str(task or "")[:140], "" if ok else str(error or "")[:200], now),
            )
            self._conn.commit()

    def get_skill_stats(self, limit: int = 15) -> list[dict[str, Any]]:
        """Return top exercised skills with computed success rates."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT skill_name, successes, failures, total_ms, last_task, last_error, last_used_at "
                "FROM skill_telemetry ORDER BY (successes + failures) DESC, last_used_at DESC LIMIT ?",
                (max(1, int(limit)),),
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            total = int(d["successes"]) + int(d["failures"])
            d["calls"] = total
            d["success_rate"] = round(d["successes"] / total, 3) if total > 0 else 0.0
            d["avg_ms"] = int(d["total_ms"] / total) if total > 0 else 0
            out.append(d)
        return out

    # ------------------------------------------------------------------- misc
    def close(self) -> None:
        self._conn.close()
