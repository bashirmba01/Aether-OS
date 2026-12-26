# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source.
"""Inbox guard — Gmail inbox parho, important emails ka khulasa, jawab bhejo.

MBA JINN v6 (Marketing Autopilot): user WhatsApp/voice par kahe
"important emails batao" to ye inbox parh kar Roman Urdu me summary de;
"us ko ye bhejo: <text>" kahe to named contact ko email bhej de.

Backend: Phase 2 (v11) default is the Gmail API with OAuth 2.0
(``core.gmail_oauth.GmailOAuthClient``) — see PHASE2-NOTES.md for the
Google Cloud setup. The stdlib ``imaplib``/``smtplib`` path below is kept
ONLY as legacy/deprecated (Gmail app-passwords): it still works, but new
setups should use OAuth, and it will be removed once OAuth is confirmed
on Qareeb's PC. ``InboxClient`` is the legacy IMAP client; ``summarize_inbox``
and ``send_email`` take ``backend="auto"`` (OAuth when configured, else
legacy) and accept ``backend="oauth"`` / ``backend="legacy"`` explicitly.

SAFETY:
  * ``send_email`` fail-closed hai — ``confirmed=True`` ke baghair nahi jata.
    Pehli call confirmation request deti hai; user ke "haan bhejo" par LLM
    dobara call karta hai.
  * WhatsApp/voice se bhejna sirf address-book (email_marketing contacts)
    me maujood contact ko — anjaan address par bhejne se inkar.
  * Sirf parhta hai — inbox se kuch delete/mark nahi karta.

Tests ke liye IMAP connection inject ki ja sakti hai (``imap_class``).
"""

from __future__ import annotations

import datetime as _dt
import email
import email.header
import email.utils
import imaplib
import os
import re
import smtplib

from .config import get

GMAIL_IMAP = "imap.gmail.com"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _decode_header(value) -> str:
    if not value:
        return ""
    parts = email.header.decode_header(value)
    out = []
    for chunk, enc in parts:
        if isinstance(chunk, bytes):
            try:
                out.append(chunk.decode(enc or "utf-8", errors="replace"))
            except Exception:
                out.append(chunk.decode("utf-8", errors="replace"))
        else:
            out.append(chunk)
    return "".join(out)


def _snippet(msg: email.message.Message, limit: int = 300) -> str:
    """Email ka text/plain snippet nikalo."""
    body = ""
    try:
        if msg.is_multipart():
            for part in msg.walk():
                if part.get_content_type() == "text/plain" and not part.get_filename():
                    payload = part.get_payload(decode=True)
                    if payload:
                        charset = part.get_content_charset() or "utf-8"
                        body = payload.decode(charset, errors="replace")
                        break
        else:
            payload = msg.get_payload(decode=True)
            if payload:
                charset = msg.get_content_charset() or "utf-8"
                body = payload.decode(charset, errors="replace")
    except Exception:
        body = ""
    body = re.sub(r"\s+", " ", body).strip()
    return body[:limit]


def _parse_email(raw: bytes, uid: str) -> dict:
    msg = email.message_from_bytes(raw)
    date = _decode_header(msg.get("Date", ""))
    try:
        dt = email.utils.parsedate_to_datetime(date)
        date_s = dt.strftime("%Y-%m-%d %H:%M")
    except Exception:
        date_s = date[:16]
    return {
        "uid": uid,
        "from": _decode_header(msg.get("From", "")),
        "subject": _decode_header(msg.get("Subject", "")) or "(no subject)",
        "date": date_s,
        "snippet": _snippet(msg),
    }


# ---------------------------------------------------------------------------
# IMAP client (injectable for tests)
# ---------------------------------------------------------------------------

class InboxClient:
    """LEGACY (deprecated) Gmail IMAP wrapper. ``imap_class`` test me fake de sakte hain.

    Phase 2: prefer OAuth (``core.gmail_oauth.GmailOAuthClient``). This class
    is kept so existing setups/tests keep working; new setups must use OAuth.
    """

    def __init__(self, config: dict | None = None, imap_class=imaplib.IMAP4_SSL):
        cfg = config or {}
        imap_cfg = get(cfg, "email.imap", {}) or {}
        self.host = imap_cfg.get("host", GMAIL_IMAP)
        self.username = imap_cfg.get("username", "") or os.environ.get("SMTP_USER", "")
        self.password = (imap_cfg.get("app_password", "")
                         or get(cfg, "email.smtp.app_password", "")
                         or os.environ.get("SMTP_PASS", ""))
        if not self.username or not self.password or str(self.password).startswith("REPLACE"):
            raise RuntimeError(
                "Inbox credentials config me nahi hain — config.yaml me "
                "email.imap.username + app_password (ya email.smtp) set karein. "
                "Guide README me."
            )
        self._imap_class = imap_class
        self._conn = None

    def _open(self):
        if self._conn is None:
            conn = self._imap_class(self.host)
            conn.login(self.username, self.password)
            conn.select("INBOX")
            self._conn = conn
        return self._conn

    def close(self):
        try:
            if self._conn is not None:
                self._conn.close()
                self._conn.logout()
        except Exception:
            pass
        self._conn = None

    def _fetch(self, uids: list[bytes]) -> list[dict]:
        conn = self._open()
        out = []
        for uid in uids:
            uid_s = uid.decode() if isinstance(uid, bytes) else str(uid)
            typ, data = conn.uid("fetch", uid_s, "(RFC822)")
            if typ != "OK" or not data or not data[0]:
                continue
            raw = data[0][1]
            if raw:
                out.append(_parse_email(raw, uid_s))
        return out

    def unread_important(self, n: int = 10) -> list[dict]:
        """Unread emails (nayi se purani)."""
        conn = self._open()
        typ, data = conn.uid("search", None, "UNSEEN")
        if typ != "OK" or not data or not data[0]:
            return []
        uids = data[0].split()
        uids = uids[-n:][::-1]  # latest first
        return self._fetch(uids)

    def search_inbox(self, query: str, n: int = 10) -> list[dict]:
        """Gmail search jaisa: subject/from/body me lafz dhoondo."""
        conn = self._open()
        safe_q = str(query or "").replace("\\", "").replace('"', "")
        typ, data = conn.uid("search", None, "TEXT", f'"{safe_q}"')
        if typ != "OK" or not data or not data[0]:
            return []
        uids = data[0].split()
        uids = uids[-n:][::-1]
        return self._fetch(uids)

    def read_email(self, uid: str) -> dict | None:
        """Ek email poori parho (uid se)."""
        res = self._fetch([uid.encode() if isinstance(uid, str) else uid])
        return res[0] if res else None


# ---------------------------------------------------------------------------
# High-level: summary + send
# ---------------------------------------------------------------------------

def _format_list(emails: list[dict]) -> str:
    if not emails:
        return "Inbox khaali hai — koi unread email nahi."
    lines = []
    for i, e in enumerate(emails, 1):
        lines.append(f"{i}. [{e['date']}] {e['from']}\n   Subject: {e['subject']}\n   {e['snippet']}")
    return f"{len(emails)} unread emails:\n\n" + "\n\n".join(lines)


def summarize_inbox(config: dict | None = None, llm=None, n: int = 10,
                    imap_class=imaplib.IMAP4_SSL, backend: str = "auto",
                    gmail_service=None) -> str:
    """Important emails ka Roman Urdu khulasa. LLM na ho to plain list.

    ``backend``: ``"auto"`` (OAuth when configured, else legacy IMAP),
    ``"oauth"`` (Gmail API only), ``"legacy"`` (IMAP only).
    ``gmail_service`` injects a fake Gmail API service (tests).
    """
    if backend in ("auto", "oauth"):
        from . import gmail_oauth as gmail_mod
        if gmail_service is not None or backend == "oauth" or gmail_mod.oauth_configured(config):
            try:
                client = gmail_mod.GmailOAuthClient(config, service=gmail_service)
                emails = client.unread_important(n)
            except Exception as exc:
                if backend == "oauth":
                    return f"Inbox tayyar nahi: {exc}"
                emails = None
            if emails is not None:
                if not emails:
                    return "Koi unread email nahi — inbox khaali hai. ✅"
                plain = _format_list(emails)
                if llm is None:
                    return plain
                try:
                    if not llm.is_available():
                        return plain
                    prompt = (
                        "Neeche Gmail inbox ki unread emails hain. In ka mukhtasar khulasa "
                        "Roman Urdu me do: sab se important/zaroori emails pehle, har ek "
                        "ek line me (bhejne wala + mozua + kyun important). End me batao "
                        "kin ka foran jawab dena chahiye.\n\n" + plain
                    )
                    return llm.chat([{"role": "user", "content": prompt}])
                except Exception:
                    return plain
    try:
        client = InboxClient(config, imap_class=imap_class)
    except RuntimeError as exc:
        return f"Inbox tayyar nahi: {exc}"
    try:
        emails = client.unread_important(n)
    finally:
        client.close()
    if not emails:
        return "Koi unread email nahi — inbox khaali hai. ✅"
    plain = _format_list(emails)
    if llm is None:
        return plain
    try:
        if not llm.is_available():
            return plain
        prompt = (
            "Neeche Gmail inbox ki unread emails hain. In ka mukhtasar khulasa "
            "Roman Urdu me do: sab se important/zaroori emails pehle, har ek "
            "ek line me (bhejne wala + mozua + kyun important). End me batao "
            "kin ka foran jawab dena chahiye.\n\n" + plain
        )
        return llm.chat([{"role": "user", "content": prompt}])
    except Exception:
        return plain


def send_email(to: str, subject: str, body: str, config: dict | None = None, *,
               confirmed: bool = False, smtp_class=smtplib.SMTP,
               backend: str = "auto", gmail_service=None) -> str:
    """Email bhejo. FAIL-CLOSED: confirmed=True ke baghair nahi jata.

    WhatsApp/voice se: ``to`` address-book (email_marketing contacts) me
    hona chahiye, warna inkar — anjaan address par bhejna mana hai.

    ``backend``: ``"auto"`` (OAuth when configured, else legacy SMTP),
    ``"oauth"`` (Gmail API only), ``"legacy"`` (SMTP only).
    """
    to = str(to or "").strip()
    cfg = config or {}
    from .policy import is_confirmed as _is_conf
    confirmed = _is_conf(confirmed)

    # 1) address-book check — naam ya email se dhoondo
    from . import email_marketing as em
    conn = em._connect(cfg)
    try:
        row = conn.execute(
            "SELECT name, email FROM contacts WHERE opted_out = 0 AND (email = ? OR name LIKE ?)",
            (to.lower(), f"%{to}%")).fetchone()
    finally:
        conn.close()
    if not row:
        return (f"Inkar: '{to}' address-book me nahi hai. Pehle add_contact se "
                f"contact banao, phir bhejun ga. (Anjaan address par bhejna mana hai.)")
    real_to = row["email"]
    real_name = row["name"] or real_to

    # 2) confirmation gate
    if not confirmed:
        return (
            f"⚠️ CONFIRMATION chahiye:\n"
            f"To: {real_name} <{real_to}>\n"
            f"Subject: {subject}\n"
            f"Body: {(body or '')[:200]}\n\n"
            f"Bhejun? User se 'haan bhejo' sun kar dobara call karo confirmed=true ke saath."
        )

    # 3) asal send — Phase 2: OAuth (Gmail API) when configured, else legacy SMTP
    if backend in ("auto", "oauth"):
        from . import gmail_oauth as gmail_mod
        if gmail_service is not None or backend == "oauth" or gmail_mod.oauth_configured(cfg):
            try:
                oauth = gmail_mod.GmailOAuthClient(cfg, service=gmail_service)
                res = oauth.send(real_to, subject, body,
                                 from_addr=str(get(cfg, "email_marketing.from_email", "")))
            except Exception as exc:
                if backend == "oauth":
                    return f"Backend tayyar nahi / bhejne me ghalti: {exc}"
                # auto backend: fall through to legacy SMTP below
            else:
                return f"✅ Email bhej di gayi (Gmail OAuth): {real_name} <{real_to}>"

    try:
        backend_obj = em._make_backend(cfg, smtp_class=smtp_class)
    except RuntimeError as exc:
        return f"Backend tayyar nahi: {exc}"
    from_addr = str(get(cfg, "email_marketing.from_email", ""))
    if not from_addr or "@" not in from_addr:
        return "Config me email_marketing.from_email set karein."
    try:
        backend_obj.send(from_addr, real_to, subject, body)
    except Exception as exc:
        return f"Bhejne me ghalti: {exc}"
    return f"✅ Email bhej di gayi: {real_name} <{real_to}>"
