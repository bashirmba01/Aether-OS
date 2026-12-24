# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source.
"""Email marketing — khud chalne wali email campaigns.

MBA JINN v6 (Marketing Autopilot) ka pehla hissa: contacts ki list rakho,
template banao, campaign schedule karo — aur MBA JINN khud bhejta rahe.

Components:
  * Contacts — SQLite table (name, email, tags, opted_out) + CSV import.
  * Templates — ``email_templates/*.txt`` files, ``{{name}}`` / ``{{email}}``
    placeholders. Pehli line ``Subject: ...`` hoti hai, baqi body.
  * Campaigns — template + tag filter + schedule; send loop rate-limited
    (per-minute cap), har send SQLite ``send_log`` me.
  * Backends — ``smtp`` (stdlib smtplib; chhoti list ke liye Gmail
    app-password) ya ``sendgrid`` (bulk ke liye free tier).

SAFETY / COMPLIANCE (honest, by design):
  * Har template ke end me unsubscribe line auto-append hoti hai.
  * ``opted_out`` contacts ko kabhi email nahi jata (auto-skip).
  * ``send_campaign`` fail-closed confirmation mangta hai — pehli call sirf
    preview/confirmation request deti hai; ``confirmed=True`` ke baghair
    ek bhi email nahi jata.
  * Bulk email Gmail se NA bhejein (spam/block hoga) — README me anti-spam
    rules documented hain: sirf consent wali list, unsubscribe lazmi.

Koi secret code me nahi — SMTP password / SendGrid key config ya env se.
"""

from __future__ import annotations

import csv
import datetime as _dt
import os
import re
import smtplib
import sqlite3
import time
from email.message import EmailMessage

from .config import get

DEFAULT_DB = os.path.expanduser("~/.mba-jinn/marketing/marketing.db")
DEFAULT_TEMPLATES_DIR = "email_templates"

UNSUB_FOOTER = (
    "\n\n---\n"
    "Ye email aap ko {sender_name} ki taraf se aya hai. "
    "Agar emails nahi chahiye to reply me 'unsubscribe' likh dein."
)

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------

def _db_path(config: dict | None) -> str:
    p = get(config or {}, "email_marketing.db_path", DEFAULT_DB)
    return os.path.expanduser(str(p))


def _templates_dir(config: dict | None) -> str:
    d = get(config or {}, "email_marketing.templates_dir", DEFAULT_TEMPLATES_DIR)
    return os.path.expanduser(str(d))


def _connect(config: dict | None) -> sqlite3.Connection:
    path = _db_path(config)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS contacts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL DEFAULT '',
            email TEXT NOT NULL UNIQUE,
            tags TEXT NOT NULL DEFAULT '',
            opted_out INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS campaigns (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            template TEXT NOT NULL,
            tag_filter TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'draft',
            scheduled_at TEXT,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS send_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            campaign_id INTEGER NOT NULL,
            contact_id INTEGER NOT NULL,
            status TEXT NOT NULL,
            error TEXT NOT NULL DEFAULT '',
            sent_at TEXT NOT NULL
        );
        """
    )
    return conn


# ---------------------------------------------------------------------------
# Contacts
# ---------------------------------------------------------------------------

def add_contact(name: str, email: str, tags: str = "", config: dict | None = None) -> str:
    """Ek contact add karo. Returns Roman Urdu result."""
    email = (email or "").strip().lower()
    if not _EMAIL_RE.match(email):
        return f"Ghalat email address hai: {email}"
    conn = _connect(config)
    try:
        conn.execute(
            "INSERT OR IGNORE INTO contacts (name, email, tags, opted_out, created_at)"
            " VALUES (?, ?, ?, 0, ?)",
            ((name or "").strip(), email, (tags or "").strip(),
             _dt.datetime.now().isoformat(timespec="seconds")),
        )
        conn.commit()
        row = conn.execute("SELECT id FROM contacts WHERE email = ?", (email,)).fetchone()
        return f"Contact add ho gaya: {(name or '').strip() or email} <{email}> (id {row['id']})"
    finally:
        conn.close()


def import_contacts_csv(csv_path: str, config: dict | None = None) -> str:
    """CSV se contacts import karo. Columns: name, email, tags (header lazmi)."""
    if not os.path.isfile(csv_path):
        return f"CSV file nahi mili: {csv_path}"
    added, skipped = 0, 0
    conn = _connect(config)
    try:
        with open(csv_path, newline="", encoding="utf-8-sig") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                email = (row.get("email") or "").strip().lower()
                if not _EMAIL_RE.match(email):
                    skipped += 1
                    continue
                cur = conn.execute(
                    "INSERT OR IGNORE INTO contacts (name, email, tags, opted_out, created_at)"
                    " VALUES (?, ?, ?, 0, ?)",
                    ((row.get("name") or "").strip(), email,
                     (row.get("tags") or "").strip(),
                     _dt.datetime.now().isoformat(timespec="seconds")),
                )
                if cur.rowcount:
                    added += 1
                else:
                    skipped += 1
        conn.commit()
    finally:
        conn.close()
    return f"Import complete: {added} naye contacts, {skipped} skip (duplicate/ghalat)."


def list_contacts(tag: str = "", include_opted_out: bool = False,
                  config: dict | None = None) -> str:
    """Contacts ki list (tag filter optional)."""
    conn = _connect(config)
    try:
        q = "SELECT id, name, email, tags, opted_out FROM contacts"
        conds, params = [], []
        if tag:
            conds.append("tags LIKE ?")
            params.append(f"%{tag}%")
        if not include_opted_out:
            conds.append("opted_out = 0")
        if conds:
            q += " WHERE " + " AND ".join(conds)
        q += " ORDER BY id LIMIT 200"
        rows = conn.execute(q, params).fetchall()
    finally:
        conn.close()
    if not rows:
        return "Koi contact nahi mila."
    lines = [f"{r['id']}. {r['name'] or '-'} <{r['email']}> [{r['tags'] or 'no-tag'}]"
             + (" (opted-out)" if r["opted_out"] else "") for r in rows]
    return f"{len(lines)} contacts:\n" + "\n".join(lines)


def opt_out(email: str, config: dict | None = None) -> str:
    """Contact ko unsubscribe karo (data delete nahi — sirf opted_out)."""
    email = (email or "").strip().lower()
    conn = _connect(config)
    try:
        cur = conn.execute("UPDATE contacts SET opted_out = 1 WHERE email = ?", (email,))
        conn.commit()
    finally:
        conn.close()
    if cur.rowcount:
        return f"{email} unsubscribe ho gaya — ab isay campaign email nahi jayegi."
    return f"Contact nahi mila: {email}"


# ---------------------------------------------------------------------------
# Templates
# ---------------------------------------------------------------------------

def _ensure_example_templates(templates_dir: str) -> None:
    os.makedirs(templates_dir, exist_ok=True)
    examples = {
        "welcome_en.txt": (
            "Subject: Welcome, {{name}}!\n"
            "\n"
            "Hi {{name}},\n"
            "\n"
            "Thanks for connecting with us. We will keep you posted with "
            "useful updates — no spam, ever.\n"
            "\n"
            "Best regards,\n"
            "MBA JINN Team\n"
        ),
        "offer_roman_urdu.txt": (
            "Subject: {{name}}, khaas offer sirf aap ke liye!\n"
            "\n"
            "Assalam-o-Alaikum {{name}}!\n"
            "\n"
            "Is hafte hamari dukaan par khaas discount chal raha hai. "
            "Jaldi tashreef layein — stock limited hai.\n"
            "\n"
            "Shukriya,\n"
            "Aap ki apni dukaan\n"
        ),
    }
    for fname, body in examples.items():
        path = os.path.join(templates_dir, fname)
        if not os.path.exists(path):
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(body)


def list_templates(config: dict | None = None) -> str:
    """Available templates ki list."""
    tdir = _templates_dir(config)
    _ensure_example_templates(tdir)
    files = sorted(f for f in os.listdir(tdir) if f.endswith(".txt"))
    if not files:
        return "Koi template nahi mila."
    return "Templates:\n" + "\n".join(f"- {f}" for f in files)


def render_template(template_name: str, contact: dict, config: dict | None = None,
                    sender_name: str = "MBA JINN") -> tuple[str, str]:
    """Template render karo -> (subject, body). Unsubscribe footer auto-append."""
    tdir = _templates_dir(config)
    _ensure_example_templates(tdir)
    path = os.path.join(tdir, template_name)
    if not os.path.isfile(path):
        raise FileNotFoundError(f"Template nahi mila: {template_name}")
    with open(path, encoding="utf-8") as fh:
        raw = fh.read()
    lines = raw.splitlines()
    subject = ""
    body_start = 0
    if lines and lines[0].lower().startswith("subject:"):
        subject = lines[0][len("subject:"):].strip()
        body_start = 1
        while body_start < len(lines) and not lines[body_start].strip():
            body_start += 1
    body = "\n".join(lines[body_start:])

    def _fill(text: str) -> str:
        text = text.replace("{{name}}", contact.get("name") or contact.get("email", ""))
        text = text.replace("{{email}}", contact.get("email", ""))
        return text

    subject = _fill(subject) or "(no subject)"
    body = _fill(body).rstrip() + UNSUB_FOOTER.format(sender_name=sender_name)
    return subject, body


# ---------------------------------------------------------------------------
# Backends
# ---------------------------------------------------------------------------

class SMTPBackend:
    """stdlib smtplib backend — chhoti lists ke liye (Gmail app-password)."""

    def __init__(self, host: str, port: int, username: str, password: str,
                 use_tls: bool = True, smtp_class=smtplib.SMTP):
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.use_tls = use_tls
        self._smtp_class = smtp_class

    def send(self, from_addr: str, to_addr: str, subject: str, body: str) -> None:
        msg = EmailMessage()
        msg["From"] = from_addr
        msg["To"] = to_addr
        msg["Subject"] = subject
        msg.set_content(body)
        server = self._smtp_class(self.host, self.port, timeout=30)
        try:
            if self.use_tls:
                server.starttls()
            if self.username:
                server.login(self.username, self.password)
            server.send_message(msg)
        finally:
            try:
                server.quit()
            except Exception:
                pass


class SendGridBackend:
    """SendGrid API backend — bulk ke liye (free tier). requests lazy import."""

    def __init__(self, api_key: str):
        self.api_key = api_key

    def send(self, from_addr: str, to_addr: str, subject: str, body: str) -> None:
        import requests  # lazy — sirf jab backend use ho
        resp = requests.post(
            "https://api.sendgrid.com/v3/mail/send",
            headers={"Authorization": f"Bearer {self.api_key}",
                     "Content-Type": "application/json"},
            json={
                "personalizations": [{"to": [{"email": to_addr}]}],
                "from": {"email": from_addr},
                "subject": subject,
                "content": [{"type": "text/plain", "value": body}],
            },
            timeout=30,
        )
        if resp.status_code not in (200, 202):
            raise RuntimeError(f"SendGrid error {resp.status_code}: {resp.text[:200]}")


def _make_backend(config: dict | None, smtp_class=smtplib.SMTP):
    cfg = config or {}
    which = str(get(cfg, "email_marketing.backend", "smtp")).lower()
    if which == "sendgrid":
        key = get(cfg, "email_marketing.sendgrid_api_key", "") or os.environ.get("SENDGRID_API_KEY", "")
        if not key or key.startswith("REPLACE"):
            raise RuntimeError("SendGrid API key config me nahi hai (email_marketing.sendgrid_api_key).")
        return SendGridBackend(key)
    # smtp default
    smtp_cfg = get(cfg, "email.smtp", {}) or {}
    host = smtp_cfg.get("host", "smtp.gmail.com")
    port = int(smtp_cfg.get("port", 587))
    username = smtp_cfg.get("username", "") or os.environ.get("SMTP_USER", "")
    password = smtp_cfg.get("app_password", "") or os.environ.get("SMTP_PASS", "")
    if not username or not password or str(password).startswith("REPLACE"):
        raise RuntimeError(
            "SMTP credentials config me nahi hain — config.yaml me email.smtp.username "
            "aur app_password set karein (Gmail app-password guide README me)."
        )
    return SMTPBackend(host, port, username, password,
                       use_tls=bool(smtp_cfg.get("tls", True)), smtp_class=smtp_class)


# ---------------------------------------------------------------------------
# Campaigns
# ---------------------------------------------------------------------------

def create_campaign(name: str, template: str, tag_filter: str = "",
                    scheduled_at: str = "", config: dict | None = None) -> str:
    """Campaign banao (draft/scheduled). scheduled_at: 'YYYY-MM-DD HH:MM' ya khaali."""
    tdir = _templates_dir(config)
    _ensure_example_templates(tdir)
    if not os.path.isfile(os.path.join(tdir, template)):
        return f"Template nahi mila: {template}. {list_templates(config)}"
    status = "scheduled" if scheduled_at else "draft"
    conn = _connect(config)
    try:
        cur = conn.execute(
            "INSERT INTO campaigns (name, template, tag_filter, status, scheduled_at, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (name.strip(), template, tag_filter.strip(), status,
             scheduled_at.strip() or None,
             _dt.datetime.now().isoformat(timespec="seconds")),
        )
        conn.commit()
        cid = cur.lastrowid
    finally:
        conn.close()
    when = f" (scheduled: {scheduled_at})" if scheduled_at else ""
    return f"Campaign '{name}' ban gayi (id {cid}, template {template}){when}. Bhejne ke liye send_campaign."


def campaign_status(campaign_id: int, config: dict | None = None) -> str:
    """Campaign ka haal: sent/failed/pending counts."""
    conn = _connect(config)
    try:
        camp = conn.execute("SELECT * FROM campaigns WHERE id = ?", (campaign_id,)).fetchone()
        if not camp:
            return f"Campaign nahi mili: id {campaign_id}"
        sent = conn.execute(
            "SELECT COUNT(*) c FROM send_log WHERE campaign_id = ? AND status = 'sent'",
            (campaign_id,)).fetchone()["c"]
        failed = conn.execute(
            "SELECT COUNT(*) c FROM send_log WHERE campaign_id = ? AND status = 'failed'",
            (campaign_id,)).fetchone()["c"]
    finally:
        conn.close()
    return (f"Campaign '{camp['name']}' (id {campaign_id}) — status: {camp['status']}\n"
            f"Template: {camp['template']} | Tag filter: {camp['tag_filter'] or 'sab'}\n"
            f"Sent: {sent} | Failed: {failed}")


def _audience(conn: sqlite3.Connection, tag_filter: str) -> list[sqlite3.Row]:
    q = ("SELECT id, name, email FROM contacts WHERE opted_out = 0")
    params: list = []
    if tag_filter:
        q += " AND tags LIKE ?"
        params.append(f"%{tag_filter}%")
    q += " ORDER BY id"
    return conn.execute(q, params).fetchall()


def send_campaign(campaign_id: int, config: dict | None = None, *,
                  confirmed: bool = False, smtp_class=smtplib.SMTP,
                  sleep_fn=time.sleep) -> str:
    """Campaign bhejo. FAIL-CLOSED: confirmed=True ke baghair kuch nahi jata.

    Pehli call (confirmed=False) audience preview + confirmation request deti
    hai. User ke 'haan bhejo' par LLM dobara confirmed=True ke saath call kare.
    """
    conn = _connect(config)
    try:
        camp = conn.execute("SELECT * FROM campaigns WHERE id = ?", (campaign_id,)).fetchone()
        if not camp:
            return f"Campaign nahi mili: id {campaign_id}"
        if camp["status"] == "sent":
            return f"Ye campaign pehle hi bheji ja chuki hai (id {campaign_id})."
        audience = _audience(conn, camp["tag_filter"])
    finally:
        conn.close()

    if not audience:
        return "Audience khaali hai — koi eligible contact nahi (opted_out auto-skip)."

    if not confirmed:
        preview = "\n".join(f"- {r['name'] or r['email']} <{r['email']}>" for r in audience[:5])
        more = f"\n... aur {len(audience) - 5} aur" if len(audience) > 5 else ""
        return (
            f"⚠️ CONFIRMATION chahiye:\n"
            f"Campaign '{camp['name']}' → {len(audience)} contacts ko jayegi.\n"
            f"Template: {camp['template']}\n{preview}{more}\n\n"
            f"Bhejun? User se 'haan bhejo' sun kar dobara call karo confirmed=true ke saath."
        )

    # confirmed — asal send loop
    cfg = config or {}
    sender_name = str(get(cfg, "email_marketing.sender_name", "MBA JINN"))
    from_addr = str(get(cfg, "email_marketing.from_email", ""))
    try:
        backend = _make_backend(cfg, smtp_class=smtp_class)
    except RuntimeError as exc:
        return f"Backend tayyar nahi: {exc}"
    if not from_addr or "@" not in from_addr:
        return "Config me email_marketing.from_email set karein (bhejne wala address)."

    rate = max(1, int(get(cfg, "email_marketing.rate_per_minute", 20)))
    gap = 60.0 / rate

    conn = _connect(config)
    sent_ok, sent_fail = 0, 0
    try:
        for row in audience:
            contact = {"id": row["id"], "name": row["name"], "email": row["email"]}
            try:
                subject, body = render_template(camp["template"], contact, cfg, sender_name)
                backend.send(from_addr, contact["email"], subject, body)
                conn.execute(
                    "INSERT INTO send_log (campaign_id, contact_id, status, sent_at)"
                    " VALUES (?, ?, 'sent', ?)",
                    (campaign_id, contact["id"],
                     _dt.datetime.now().isoformat(timespec="seconds")),
                )
                sent_ok += 1
            except Exception as exc:
                conn.execute(
                    "INSERT INTO send_log (campaign_id, contact_id, status, error, sent_at)"
                    " VALUES (?, ?, 'failed', ?, ?)",
                    (campaign_id, contact["id"], str(exc)[:300],
                     _dt.datetime.now().isoformat(timespec="seconds")),
                )
                sent_fail += 1
            conn.commit()
            sleep_fn(gap)
        conn.execute("UPDATE campaigns SET status = 'sent' WHERE id = ?", (campaign_id,))
        conn.commit()
    finally:
        conn.close()
    return (f"Campaign '{camp['name']}' bhej di gayi.\n"
            f"✅ Sent: {sent_ok} | ❌ Failed: {sent_fail} | Rate: {rate}/min")


def due_campaigns(config: dict | None = None, now: _dt.datetime | None = None) -> list[int]:
    """Scheduled campaigns jinka waqt aa gaya — scheduler ke liye."""
    now = now or _dt.datetime.now()
    conn = _connect(config)
    try:
        rows = conn.execute(
            "SELECT id, scheduled_at FROM campaigns WHERE status = 'scheduled'").fetchall()
    finally:
        conn.close()
    due = []
    for r in rows:
        try:
            if r["scheduled_at"] and _dt.datetime.fromisoformat(r["scheduled_at"]) <= now:
                due.append(r["id"])
        except ValueError:
            continue
    return due
