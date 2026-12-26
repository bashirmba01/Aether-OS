# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source.
"""Mini scheduler — repeat hone wale kaam khud chalayein.

MBA JINN v6 (Marketing Autopilot): "roz subah 9 baje inbox summary WhatsApp
karo", "har hafte campaign bhejo" jaise kaam. Koi heavy dependency nahi —
sirf ``threading`` + SQLite jobs table.

Job spec formats:
  * interval: ``"30s"``, ``"10m"``, ``"1h"``, ``"1d"``, ``"2d12h"``
  * daily:    ``"daily@09:00"`` (24h clock, local time)

Jobs SQLite me persist hote hain — restart ke baad bhi wapas ate hain.
Tasks naam se register hote hain (``TASK_REGISTRY``); built-in tasks:
  * ``marketing.send_due``   — due scheduled email campaigns bhejo
  * ``inbox.daily_summary``  — inbox summary (LLM) — args: {"n": 10}
  * ``business.report``      — business question ka jawab — args: {"question": "..."}

``Scheduler.run_due()`` ek pass chalata hai (tests ke liye bina thread ke);
``Scheduler.start()`` background daemon thread shuru karta hai.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import re
import sqlite3
import threading
import time
import traceback

from .config import get

DEFAULT_DB = os.path.expanduser("~/.mba-jinn/scheduler/jobs.db")
TICK_S = 30

TASK_REGISTRY: dict[str, object] = {}


def register_task(name: str, fn) -> None:
    """Apna task register karo: fn(config, args_dict) -> str."""
    TASK_REGISTRY[name] = fn


# ---------------------------------------------------------------------------
# Spec parsing
# ---------------------------------------------------------------------------

_INTERVAL_RE = re.compile(r"^(?:(\d+)d)?(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?$")


def parse_spec(spec: str, now: _dt.datetime | None = None) -> tuple[str, int, _dt.datetime]:
    """spec -> (kind, interval_seconds, first_next_run).

    kind: "interval" | "daily". Raises ValueError on bad spec.
    """
    now = now or _dt.datetime.now()
    s = (spec or "").strip().lower().replace(" ", "")
    if s.startswith("daily@"):
        hm = s[len("daily@"):]
        m = re.match(r"^(\d{1,2}):(\d{2})$", hm)
        if not m:
            raise ValueError(f"Ghalat daily spec: {spec} (misal: daily@09:00)")
        hh, mm = int(m.group(1)), int(m.group(2))
        if not (0 <= hh < 24 and 0 <= mm < 60):
            raise ValueError(f"Ghalat waqt: {spec}")
        nxt = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if nxt <= now:
            nxt += _dt.timedelta(days=1)
        return "daily", 24 * 3600, nxt
    m = _INTERVAL_RE.match(s)
    if not m or not any(m.groups()):
        raise ValueError(f"Ghalat spec: {spec} (misal: 30s, 10m, 1h, 1d, daily@09:00)")
    days, hours, mins, secs = (int(x or 0) for x in m.groups())
    total = days * 86400 + hours * 3600 + mins * 60 + secs
    if total < 10:
        raise ValueError("Interval kam az kam 10 seconds ho.")
    return "interval", total, now + _dt.timedelta(seconds=total)


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------

def _db_path(config: dict | None) -> str:
    p = get(config or {}, "scheduler.db_path", DEFAULT_DB)
    return os.path.expanduser(str(p))


def _connect(config: dict | None) -> sqlite3.Connection:
    path = _db_path(config)
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS jobs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            kind TEXT NOT NULL,
            spec TEXT NOT NULL,
            interval_s INTEGER NOT NULL,
            task TEXT NOT NULL,
            args TEXT NOT NULL DEFAULT '{}',
            enabled INTEGER NOT NULL DEFAULT 1,
            last_run TEXT,
            next_run TEXT NOT NULL,
            last_result TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        )
        """
    )
    return conn


# ---------------------------------------------------------------------------
# Scheduler
# ---------------------------------------------------------------------------

class Scheduler:
    def __init__(self, config: dict | None = None):
        self.config = config or {}
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    # -- CRUD ------------------------------------------------------------
    def schedule(self, name: str, spec: str, task: str, args: dict | None = None) -> str:
        if not str(name or "").strip():
            return "Job ka naam lazmi hai."
        if task not in TASK_REGISTRY:
            return (f"Task nahi mila: '{task}'. Available: "
                    f"{', '.join(sorted(TASK_REGISTRY)) or 'koi nahi'}")
        try:
            kind, interval_s, nxt = parse_spec(spec)
        except ValueError as exc:
            return str(exc)
        conn = _connect(self.config)
        try:
            cur = conn.execute(
                "INSERT INTO jobs (name, kind, spec, interval_s, task, args, next_run, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (name.strip(), kind, spec.strip(), interval_s, task,
                 json.dumps(args or {}, ensure_ascii=False),
                 nxt.isoformat(timespec="seconds"),
                 _dt.datetime.now().isoformat(timespec="seconds")),
            )
            conn.commit()
            jid = cur.lastrowid
        finally:
            conn.close()
        return (f"⏰ Job lag gaya: '{name.strip()}' (id {jid})\n"
                f"Task: {task} | Schedule: {spec.strip()} | Agli run: {nxt:%Y-%m-%d %H:%M}")

    def list_jobs(self) -> str:
        conn = _connect(self.config)
        try:
            rows = conn.execute(
                "SELECT id, name, spec, task, enabled, next_run, last_result"
                " FROM jobs ORDER BY id").fetchall()
        finally:
            conn.close()
        if not rows:
            return "Koi scheduled job nahi hai."
        lines = []
        for r in rows:
            state = "ON" if r["enabled"] else "OFF"
            last = (r["last_result"] or "")[:60]
            lines.append(f"{r['id']}. [{state}] {r['name']} — {r['task']} @ {r['spec']} "
                         f"(agli: {r['next_run']}) {last}")
        return f"{len(lines)} jobs:\n" + "\n".join(lines)

    def cancel_job(self, job_id: int) -> str:
        conn = _connect(self.config)
        try:
            cur = conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
            conn.commit()
        finally:
            conn.close()
        if cur.rowcount:
            return f"Job {job_id} cancel ho gaya."
        return f"Job nahi mila: {job_id}"

    # -- execution --------------------------------------------------------
    def _run_task(self, task_name: str, args: dict) -> str:
        fn = TASK_REGISTRY.get(task_name)
        if fn is None:
            return f"Task registry me nahi: {task_name}"
        try:
            return str(fn(self.config, args))
        except Exception:
            return "Task me ghalti:\n" + traceback.format_exc(limit=3)

    def run_due(self, now: _dt.datetime | None = None) -> list[str]:
        """Due jobs ek dafa chalao. Returns list of result strings."""
        now = now or _dt.datetime.now()
        results = []
        with self._lock:
            conn = _connect(self.config)
            try:
                rows = conn.execute(
                    "SELECT * FROM jobs WHERE enabled = 1 AND next_run <= ?",
                    (now.isoformat(timespec="seconds"),)).fetchall()
                for r in rows:
                    try:
                        args = json.loads(r["args"] or "{}")
                        if not isinstance(args, dict):
                            args = {}
                    except Exception:
                        args = {}
                    # One bad job must not block the rest of the pass.
                    try:
                        result = self._run_task(r["task"], args)
                    except Exception as exc:
                        result = f"Task me ghalti: {exc}"
                    kind = r["kind"]
                    if kind == "daily":
                        _, _, nxt = parse_spec(r["spec"], now)
                    else:
                        nxt = now + _dt.timedelta(seconds=r["interval_s"])
                    conn.execute(
                        "UPDATE jobs SET last_run = ?, next_run = ?, last_result = ? WHERE id = ?",
                        (now.isoformat(timespec="seconds"),
                         nxt.isoformat(timespec="seconds"),
                         result[:500], r["id"]))
                    conn.commit()
                    results.append(f"[{r['name']}] {result[:200]}")
            finally:
                conn.close()
        return results

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True,
                                        name="mba-jinn-scheduler")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)

    def _loop(self):
        while not self._stop.is_set():
            try:
                self.run_due()
            except Exception:
                pass
            self._stop.wait(TICK_S)


# ---------------------------------------------------------------------------
# Built-in tasks (lazy imports — import cycle se bachne ke liye)
# ---------------------------------------------------------------------------

def _task_marketing_send_due(config: dict, args: dict) -> str:
    from . import email_marketing as em
    due = em.due_campaigns(config)
    if not due:
        return "Koi due campaign nahi."
    outs = []
    for cid in due:
        outs.append(em.send_campaign(cid, config, confirmed=True,
                                    sleep_fn=lambda s: None))
    return " | ".join(o[:120] for o in outs)


def _task_inbox_daily_summary(config: dict, args: dict) -> str:
    from . import inbox as ib
    return ib.summarize_inbox(config, llm=None, n=int(args.get("n", 10)))


def _task_business_report(config: dict, args: dict) -> str:
    from . import business as biz
    q = str(args.get("question", "aaj ki sale kitni hui?"))
    return biz.answer_question(q, config)


def _briefing_cache_path(config: dict | None) -> str:
    return os.path.join(os.path.dirname(_db_path(config)), "latest_briefing.json")


def load_latest_briefing(config: dict | None = None) -> dict | None:
    path = _briefing_cache_path(config)
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def generate_daily_briefing(config: dict | None = None, args: dict | None = None) -> dict:
    """Build a crisp daily news + optional MBA SoftHub ERP digest and cache it locally."""
    from . import news_horizon as news_mod
    from . import mba_erp_tools as erp_mod

    args = dict(args or {})
    raw_domains = args.get("domains") or ["pakistan", "business", "ai-ml"]
    if isinstance(raw_domains, str):
        domains = [d.strip().lower() for d in raw_domains.split(",") if d.strip()]
    else:
        domains = [str(d).strip().lower() for d in raw_domains if str(d).strip()]
    if not domains:
        domains = ["pakistan", "business"]

    try:
        per_domain = max(1, min(int(args.get("per_domain") or 3), 6))
    except (TypeError, ValueError):
        per_domain = 3

    sections: list[str] = []
    headline_count = 0
    for dom in domains[:4]:
        try:
            res = news_mod.fetch_horizon_signals(domain=dom, limit=per_domain, timeout_s=4.5)
            items = res.get("items") or []
            if items:
                headline_count += len(items)
                lines = [f"[{dom.upper()}]"] + [f"• {it.get('title', '')} ({it.get('source', 'News')})" for it in items]
                sections.append("\n".join(lines))
        except Exception:
            continue

    include_erp = bool(args.get("include_erp", True))
    erp_lines: list[str] = []
    if include_erp:
        erp_products = args.get("erp_products") or ["school", "pharmigo"]
        if isinstance(erp_products, str):
            erp_products = [p.strip().lower() for p in erp_products.split(",") if p.strip()]
        for prod in list(erp_products)[:4]:
            try:
                eres = erp_mod.erp_get_summary(product=prod, config=config)
                if eres.get("ok") and eres.get("result"):
                    erp_lines.append(f"• {eres['result']}")
            except Exception:
                continue
        if erp_lines:
            sections.append("[MBA SOFTHUB ERP]\n" + "\n".join(erp_lines))

    now_iso = _dt.datetime.now().isoformat(timespec="seconds")
    text = (
        f"MBA Assistant Daily Briefing ({now_iso[:16].replace('T', ' ')}):\n\n"
        + ("\n\n".join(sections) if sections else "Koi fresh briefing data filhal available nahi.")
    )
    payload = {
        "ok": True,
        "generated_at": now_iso,
        "domains": domains,
        "headline_count": headline_count,
        "erp_count": len(erp_lines),
        "briefing": text,
    }
    try:
        cache_p = _briefing_cache_path(config)
        os.makedirs(os.path.dirname(cache_p), exist_ok=True)
        with open(cache_p, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
    except Exception:
        pass
    return payload


def _task_news_daily_briefing(config: dict, args: dict) -> str:
    res = generate_daily_briefing(config, args)
    try:
        from . import action_cards as cards_mod
        cards_mod.get_card_store().add_card(
            title="Daily News & ERP Briefing",
            summary=str(res.get("briefing") or "")[:320],
            category="briefing",
        )
    except Exception:
        pass
    return str(res.get("briefing") or "")


def _task_erp_daily_digest(config: dict, args: dict) -> str:
    from . import mba_erp_tools as erp_mod
    prods = args.get("products") or ["school", "pharmigo", "restaurant", "shopigo"]
    lines = []
    for p in prods:
        r = erp_mod.erp_get_summary(product=str(p), config=config)
        lines.append(f"- {p}: {r.get('result', '')}")
    return "\n".join(lines)


register_task("marketing.send_due", _task_marketing_send_due)
register_task("inbox.daily_summary", _task_inbox_daily_summary)
register_task("business.report", _task_business_report)
register_task("news.daily_briefing", _task_news_daily_briefing)
register_task("erp.daily_digest", _task_erp_daily_digest)


TOOL_NAMES = {"schedule_daily_briefing", "list_scheduled_jobs", "run_daily_briefing_now"}


def list_tools() -> list[dict]:
    return [
        {
            "name": "schedule_daily_briefing",
            "description": (
                "Schedule automatic daily news & MBA SoftHub ERP briefing (e.g. daily@08:30 or interval like 6h)."
            ),
            "args": {
                "spec": "schedule timing string e.g. 'daily@09:00', '12h', '30m' (default daily@08:30)",
                "domains": "optional comma-separated news categories: pakistan,business,world,urdu,ai-ml",
                "include_erp": "optional boolean to include School/Pharmigo summary (default true)",
                "name": "optional job name (default 'Morning Briefing')",
            },
        },
        {
            "name": "list_scheduled_jobs",
            "description": "List all active scheduled jobs and upcoming daily briefings.",
            "args": {},
        },
        {
            "name": "run_daily_briefing_now",
            "description": "Generate today's combined Pakistan/World/Business news + optional MBA SoftHub ERP briefing immediately.",
            "args": {
                "domains": "optional comma-separated news domains (default pakistan,business,ai-ml)",
                "include_erp": "optional boolean (default true)",
            },
        },
    ]


def dispatch(name: str, args: dict | None = None, config: dict | None = None) -> dict:
    args = dict(args or {})
    try:
        sched = Scheduler(config)
        if name == "schedule_daily_briefing":
            spec = str(args.get("spec") or "daily@08:30").strip()
            job_name = str(args.get("name") or "Morning Briefing").strip()
            domains = args.get("domains") or ["pakistan", "business", "ai-ml"]
            include_erp = bool(args.get("include_erp", True))
            msg = sched.schedule(
                job_name,
                spec,
                "news.daily_briefing",
                {"domains": domains, "include_erp": include_erp},
            )
            return {"ok": "Job lag gaya" in msg, "result": msg, "needs_confirmation": False}
        if name == "list_scheduled_jobs":
            return {"ok": True, "result": sched.list_jobs(), "needs_confirmation": False}
        if name == "run_daily_briefing_now":
            out = generate_daily_briefing(config, args)
            return {"ok": bool(out.get("ok")), "result": out.get("briefing", ""), "briefing": out, "needs_confirmation": False}
        return {"ok": False, "result": f"Unknown scheduler tool '{name}'.", "needs_confirmation": False}
    except Exception as exc:
        return {"ok": False, "result": f"Scheduler tool '{name}' failed: {exc}", "needs_confirmation": False}
