"""SQLite tracker for bulk social/Gmail/YouTube/TikTok runs, post IDs, failures & operator rules."""
from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

DB_PATH = Path.home() / ".stonic" / "campaigns.db"
_LOCK = threading.Lock()


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(DB_PATH), timeout=10.0)
    con.row_factory = sqlite3.Row
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS campaign_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts REAL NOT NULL,
            target_type TEXT NOT NULL,
            target_id TEXT NOT NULL,
            workflow TEXT NOT NULL,
            media_file TEXT,
            title TEXT,
            status TEXT NOT NULL,
            post_id TEXT,
            error TEXT
        )
        """
    )
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS campaign_rules (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            updated_at REAL NOT NULL
        )
        """
    )
    con.commit()
    return con


def record_run(
    target_type: str,
    target_id: str,
    workflow: str,
    media_file: str,
    title: str,
    status: str,
    *,
    post_id: str = "",
    error: str = "",
) -> int:
    with _LOCK:
        con = _connect()
        try:
            cur = con.execute(
                """
                INSERT INTO campaign_runs
                    (ts, target_type, target_id, workflow, media_file, title, status, post_id, error)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    time.time(),
                    str(target_type)[:40],
                    str(target_id)[:120],
                    str(workflow)[:80],
                    str(media_file)[:240],
                    str(title)[:240],
                    str(status)[:40],
                    str(post_id)[:160],
                    str(error)[:500],
                ),
            )
            con.commit()
            return int(cur.lastrowid or 0)
        finally:
            con.close()


def list_runs(limit: int = 50, target_id: str = "") -> list[dict[str, Any]]:
    with _LOCK:
        con = _connect()
        try:
            if target_id:
                rows = con.execute(
                    "SELECT * FROM campaign_runs WHERE target_id = ? ORDER BY id DESC LIMIT ?",
                    (target_id, max(1, min(int(limit), 200))),
                ).fetchall()
            else:
                rows = con.execute(
                    "SELECT * FROM campaign_runs ORDER BY id DESC LIMIT ?",
                    (max(1, min(int(limit), 200)),),
                ).fetchall()
            return [dict(r) for r in rows]
        finally:
            con.close()


def get_stats() -> dict[str, int]:
    with _LOCK:
        con = _connect()
        try:
            tot = con.execute("SELECT COUNT(*) FROM campaign_runs").fetchone()[0]
            ok = con.execute("SELECT COUNT(*) FROM campaign_runs WHERE status = 'completed'").fetchone()[0]
            fail = con.execute("SELECT COUNT(*) FROM campaign_runs WHERE status = 'failed'").fetchone()[0]
            return {"total": int(tot), "completed": int(ok), "failed": int(fail)}
        finally:
            con.close()


def set_rule(key: str, value: str) -> None:
    k = str(key or "").strip()
    if not k:
        return
    with _LOCK:
        con = _connect()
        try:
            con.execute(
                "INSERT OR REPLACE INTO campaign_rules (key, value, updated_at) VALUES (?, ?, ?)",
                (k, str(value), time.time()),
            )
            con.commit()
        finally:
            con.close()


def list_rules() -> dict[str, str]:
    with _LOCK:
        con = _connect()
        try:
            rows = con.execute("SELECT key, value FROM campaign_rules").fetchall()
            return {r["key"]: r["value"] for r in rows}
        finally:
            con.close()
