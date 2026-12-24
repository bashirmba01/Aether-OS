# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Dukaan Brain — read-only business intelligence over the user's own shop data.

بشیر's shop software (pharmacy POS, khata apps) keeps data in SQLite files or
CSV exports. This module lets MBA JINN answer questions like "aaj ki sale
kitni hui?", "sab se zyada udhar kis ka hai?" or "konsa stock khatam honay
wala hai?" over that data — always in Roman Urdu.

SAFETY MODEL (read-only by construction):
  * Only ``SELECT`` / ``WITH ... SELECT`` statements are accepted — anything
    else is rejected by :func:`ensure_select_only` before it reaches the DB.
  * SQLite files are opened with ``mode=ro`` at the SQLite level, so even a
    bug in the guard cannot write a single byte.
  * One statement per call (no stacked queries), 10-second query timeout,
    100-row result cap.

Actual shop schemas differ, so ``config.yaml`` maps *named queries* to the
user's real tables (see README's "schema mapping" section). A generic
khata/POS example is provided.
"""

from __future__ import annotations

import csv
import datetime as _dt
import os
import re
import sqlite3
import time
import urllib.parse

from .config import get

ROW_CAP = 100
QUERY_TIMEOUT_S = 10

_FORBIDDEN_RE = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|REPLACE|ATTACH|DETACH"
    r"|VACUUM|PRAGMA|REINDEX|TRIGGER|SAVEPOINT)\b",
    re.IGNORECASE,
)


# ---------------------------------------------------------------------------
# Read-only SQL guard
# ---------------------------------------------------------------------------

def _strip_leading_comments(sql: str) -> str:
    s = sql.lstrip()
    while True:
        if s.startswith("--"):
            nl = s.find("\n")
            s = s[nl + 1:] if nl != -1 else ""
        elif s.startswith("/*"):
            end = s.find("*/")
            if end == -1:
                return ""
            s = s[end + 2:]
        else:
            break
        s = s.lstrip()
    return s


def ensure_select_only(sql: str) -> str:
    """Validate *sql* is a single read-only SELECT/WITH statement.

    Returns the cleaned SQL. Raises :class:`ValueError` otherwise (fail-closed:
    when in doubt we reject, never execute).
    """
    if not sql or not sql.strip():
        raise ValueError("Empty SQL.")
    body = _strip_leading_comments(sql).strip()
    if body.endswith(";"):
        body = body[:-1].rstrip()  # one trailing semicolon is harmless
    if ";" in body:
        raise ValueError("Multiple statements are not allowed (one query per call).")
    first = body.split(None, 1)[0].upper() if body.split() else ""
    if first not in ("SELECT", "WITH"):
        raise ValueError("Only SELECT queries are allowed — this source is read-only.")
    if _FORBIDDEN_RE.search(body):
        raise ValueError("Write/DDL keywords are not allowed — this source is read-only.")
    return body


# ---------------------------------------------------------------------------
# Data sources
# ---------------------------------------------------------------------------

class BusinessDataSource:
    """Base class for a read-only shop data source."""

    name = "source"

    def tables(self) -> list:
        raise NotImplementedError

    def columns(self, table: str) -> list:
        raise NotImplementedError

    def query(self, sql: str, params=()) -> dict:
        """Run a SELECT-only query. Returns {columns, rows, truncated}."""
        raise NotImplementedError


def _abort_after(conn: sqlite3.Connection, timeout: float):
    start = time.time()

    def _progress():
        return 1 if (time.time() - start) > timeout else 0

    conn.set_progress_handler(_progress, 1000)


class SQLiteSource(BusinessDataSource):
    """A SQLite database file, opened strictly read-only (``mode=ro``)."""

    def __init__(self, path: str, name: str = "sqlite", timeout: float = QUERY_TIMEOUT_S):
        self.path = os.path.expanduser(path or "")
        self.name = name
        self.timeout = timeout
        if not self.path or not os.path.exists(self.path):
            raise FileNotFoundError(f"Database file not found: {self.path or '(empty path)'}")

    def _connect(self) -> sqlite3.Connection:
        # Read-only open: SQLite itself refuses any write, regardless of bugs above.
        p = os.path.abspath(self.path).replace(os.sep, "/")
        uri = "file:" + urllib.parse.quote(p, safe="/:") + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True)
        conn.row_factory = sqlite3.Row
        return conn

    def _run(self, fn):
        conn = self._connect()
        try:
            _abort_after(conn, self.timeout)
            return fn(conn)
        except sqlite3.OperationalError as exc:
            if "interrupted" in str(exc).lower():
                raise TimeoutError(f"Query timed out after {self.timeout}s.")
            raise
        finally:
            try:
                conn.set_progress_handler(None, 0)
            finally:
                conn.close()

    def tables(self) -> list:
        def _go(conn):
            cur = conn.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
            return [r[0] for r in cur.fetchall()]

        return self._run(_go)

    def columns(self, table: str) -> list:
        safe = str(table).replace('"', "")

        def _go(conn):
            cur = conn.execute(f'SELECT * FROM "{safe}" LIMIT 0')
            return [d[0] for d in (cur.description or [])]

        return self._run(_go)

    def query(self, sql: str, params=()) -> dict:
        clean = ensure_select_only(sql)

        def _go(conn):
            cur = conn.execute(clean, params)
            cols = [d[0] for d in (cur.description or [])]
            rows, truncated = [], False
            for i, row in enumerate(cur):
                if i >= ROW_CAP:
                    truncated = True
                    break
                rows.append(dict(row))
            return {"columns": cols, "rows": rows, "truncated": truncated}

        return self._run(_go)


class CSVSource(BusinessDataSource):
    """A CSV file exposed as a read-only in-memory SQLite table."""

    def __init__(self, path: str, table: str = "data", name: str = "csv",
                 encoding: str = "utf-8-sig"):
        self.path = os.path.expanduser(path or "")
        self.table = table or "data"
        self.name = name
        if not self.path or not os.path.exists(self.path):
            raise FileNotFoundError(f"CSV file not found: {self.path or '(empty path)'}")
        self._db = sqlite3.connect(":memory:")
        self._db.row_factory = sqlite3.Row
        self._load(encoding)

    def _load(self, encoding: str):
        with open(self.path, newline="", encoding=encoding) as fh:
            reader = csv.DictReader(fh)
            cols = [c.replace('"', "").strip() for c in (reader.fieldnames or [])]
            if not cols:
                raise ValueError(f"CSV has no header row: {self.path}")
            col_defs = ", ".join(f'"{c}" TEXT' for c in cols)
            self._db.execute(f'CREATE TABLE "{self.table}" ({col_defs})')
            placeholders = ", ".join("?" for _ in cols)
            for row in reader:
                self._db.execute(
                    f'INSERT INTO "{self.table}" VALUES ({placeholders})',
                    [row.get(c) for c in (reader.fieldnames or [])],
                )
            self._db.commit()

    def tables(self) -> list:
        return [self.table]

    def columns(self, table: str) -> list:
        cur = self._db.execute(f'SELECT * FROM "{self.table}" LIMIT 0')
        return [d[0] for d in (cur.description or [])]

    def query(self, sql: str, params=()) -> dict:
        clean = ensure_select_only(sql)
        try:
            _abort_after(self._db, QUERY_TIMEOUT_S)
            cur = self._db.execute(clean, params)
            cols = [d[0] for d in (cur.description or [])]
            rows, truncated = [], False
            for i, row in enumerate(cur):
                if i >= ROW_CAP:
                    truncated = True
                    break
                rows.append(dict(row))
            return {"columns": cols, "rows": rows, "truncated": truncated}
        except sqlite3.OperationalError as exc:
            if "interrupted" in str(exc).lower():
                raise TimeoutError(f"Query timed out after {QUERY_TIMEOUT_S}s.")
            raise
        finally:
            self._db.set_progress_handler(None, 0)


def _build_source(name: str, spec: dict) -> BusinessDataSource:
    stype = str(spec.get("type") or "sqlite").lower()
    if stype == "sqlite":
        return SQLiteSource(spec.get("path", ""), name=name)
    if stype == "csv":
        return CSVSource(spec.get("path", ""), table=spec.get("table", "data"), name=name)
    raise ValueError(f"Unknown source type {stype!r} — use 'sqlite' or 'csv'.")


# ---------------------------------------------------------------------------
# Named queries + Roman Urdu summaries
# ---------------------------------------------------------------------------

def _template_vars() -> dict:
    today = _dt.date.today()
    return {
        "today": today.isoformat(),
        "yesterday": (today - _dt.timedelta(days=1)).isoformat(),
        "month": today.strftime("%Y-%m"),
        "year": today.strftime("%Y"),
    }


def _render_template(sql: str, variables: dict) -> str:
    """Substitute only known {var} placeholders from the trusted config template."""

    def _rep(match):
        key = match.group(1)
        if key not in variables:
            raise ValueError(f"Unknown template variable: {{{key}}}")
        return variables[key]

    return re.sub(r"\{([a-z_]+)\}", _rep, sql or "")


def _match_named_query(question: str, queries: dict):
    q = (question or "").lower()
    best, best_score = None, 0
    for name, spec in (queries or {}).items():
        triggers = spec.get("triggers", []) or []
        score = sum(1 for t in triggers if t and t.lower() in q)
        if score > best_score:
            best, best_score = name, score
    return best


def _fmt(value) -> str:
    if value is None:
        return "-"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _summarize(spec: dict, res: dict) -> str:
    rows = res["rows"]
    if not rows:
        return spec.get("empty") or "Koi record nahi mila."
    tpl = spec.get("summary")
    if tpl:
        try:
            return tpl.format(**{k: _fmt(v) for k, v in rows[0].items()})
        except (KeyError, ValueError, IndexError):
            pass  # fall through to generic listing
    lines = [", ".join(f"{k}={_fmt(v)}" for k, v in r.items()) for r in rows[:5]]
    note = " (pehle 100)" if res.get("truncated") else ""
    return f"{len(rows)} nataij{note}:\n" + "\n".join(lines)


_NO_SOURCES = (
    "Dukaan ka data abhi connect nahi hai. config.yaml me [business.sources] "
    "me apni SQLite/CSV file ka path likhein — README me schema mapping guide hai."
)


def answer_question(question: str, cfg: dict) -> str:
    """Answer a shop question via the best matching named query (Roman Urdu)."""
    bcfg = get(cfg, "business", {}) or {}
    sources_cfg = bcfg.get("sources", {}) or {}
    queries_cfg = bcfg.get("queries", {}) or {}
    if not sources_cfg:
        return _NO_SOURCES
    name = _match_named_query(question, queries_cfg)
    if not name:
        available = ", ".join(sorted(queries_cfg)) or "koi nahi"
        return (
            f"Is sawal ke liye koi query nahi mili. Available queries: {available}. "
            "Apna sawal in me se kisi se milta-julta likhein."
        )
    spec = queries_cfg[name] or {}
    src_name = spec.get("source")
    if src_name not in sources_cfg:
        return f"Query '{name}' ka source '{src_name}' config me nahi mila."
    try:
        source = _build_source(src_name, sources_cfg[src_name])
        sql = _render_template(spec.get("sql", ""), _template_vars())
        res = source.query(sql)
    except (ValueError, TimeoutError, FileNotFoundError, sqlite3.Error) as exc:
        return f"Query chalate waqt masla hua: {exc}"
    return _summarize(spec, res)


def run_custom_sql(sql: str, cfg: dict, source_name: str = None) -> str:
    """Run a caller-supplied SELECT (e.g. written by a strong LLM).

    The SELECT-only guard still applies — this can never write.
    """
    bcfg = get(cfg, "business", {}) or {}
    sources_cfg = bcfg.get("sources", {}) or {}
    if not sources_cfg:
        return _NO_SOURCES
    if source_name is None:
        source_name = next(iter(sources_cfg))
    if source_name not in sources_cfg:
        return f"Source '{source_name}' config me nahi mila."
    try:
        source = _build_source(source_name, sources_cfg[source_name])
        res = source.query(sql)
    except (ValueError, TimeoutError, FileNotFoundError, sqlite3.Error) as exc:
        return f"Query me masla: {exc}"
    return _summarize({}, res)


def describe_schema(cfg: dict) -> str:
    """Human-readable summary of configured sources, tables and columns."""
    bcfg = get(cfg, "business", {}) or {}
    sources_cfg = bcfg.get("sources", {}) or {}
    if not sources_cfg:
        return _NO_SOURCES
    out = ["Dukaan data sources (read-only):"]
    for name, spec in sources_cfg.items():
        try:
            src = _build_source(name, spec)
            tables = src.tables()
        except Exception as exc:  # never crash the assistant on a bad source
            out.append(f"- {name} ({spec.get('type')}): ERROR — {exc}")
            continue
        out.append(f"- {name} ({spec.get('type')}, {spec.get('path')}):")
        for t in tables:
            try:
                cols = src.columns(t)
            except Exception:
                cols = ["?"]
            out.append(f"    {t}({', '.join(cols)})")
    queries = bcfg.get("queries", {}) or {}
    if queries:
        out.append("Named queries: " + ", ".join(sorted(queries)))
    return "\n".join(out)
