# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Gmail via Google API OAuth 2.0 (Phase 2, v11) — replaces IMAP app-passwords.

Setup (no credentials in code, ever):
  1. Google Cloud Console -> new project -> enable the Gmail API.
  2. OAuth consent screen -> External -> add your Google account as a test user.
  3. Credentials -> Create OAuth client ID (Desktop app) -> download JSON.
  4. Put the path in ``GMAIL_OAUTH_CLIENT_SECRETS`` (or config ``gmail.oauth.client_secrets_file``)
     and run the one-time consent flow; the token is stored at
     ``GMAIL_OAUTH_TOKEN_FILE`` (default ``~/.mba-jinn/gmail_token.json``).
  5. Scopes (read-only + send, least privilege):
     ``https://www.googleapis.com/auth/gmail.readonly``,
     ``https://www.googleapis.com/auth/gmail.send``,
     ``https://www.googleapis.com/auth/gmail.labels`` (only if labelling).

Requires ``google-api-python-client`` and ``google-auth-oauthlib``
(pinned in requirements.txt). Both are lazy-imported: importing this
module without them installed is fine; constructing a live client raises
a clear ``RuntimeError`` with the setup steps instead.

For tests, pass a fake ``service`` object with the Gmail ``users().messages()``
shape — no network, no credentials.
"""

from __future__ import annotations

import base64
import os
from email.message import EmailMessage
from typing import Any

from .config import get

GMAIL_SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/gmail.labels",
]

SETUP_HINT = (
    "Gmail OAuth is not configured. Setup: Google Cloud project -> enable Gmail API -> "
    "OAuth client ID (Desktop app) -> set GMAIL_OAUTH_CLIENT_SECRETS to the downloaded JSON, "
    "then run the one-time consent flow (see PHASE2-NOTES.md). No key is stored in this repo."
)


def _env_or_cfg(cfg: dict, env_name: str, cfg_path: str, default: str = "") -> str:
    val = os.environ.get(env_name, "")
    if val:
        return val
    return str(get(cfg or {}, cfg_path, default) or default or "")


def oauth_configured(cfg: dict | None = None) -> bool:
    """True when a token file or client-secrets path is present (not proof it works)."""
    cfg = cfg or {}
    token = _env_or_cfg(cfg, "GMAIL_OAUTH_TOKEN_FILE", "gmail.oauth.token_file",
                        os.path.expanduser("~/.mba-jinn/gmail_token.json"))
    secrets = _env_or_cfg(cfg, "GMAIL_OAUTH_CLIENT_SECRETS", "gmail.oauth.client_secrets_file", "")
    return bool(os.path.isfile(os.path.expanduser(token)) or (secrets and os.path.isfile(os.path.expanduser(secrets))))


class GmailOAuthClient:
    """Gmail API client. ``service`` may be injected (tests); otherwise built live."""

    def __init__(self, config: dict | None = None, service: Any = None):
        self.cfg = config or {}
        self.token_file = _env_or_cfg(self.cfg, "GMAIL_OAUTH_TOKEN_FILE", "gmail.oauth.token_file",
                                      os.path.expanduser("~/.mba-jinn/gmail_token.json"))
        self.secrets_file = _env_or_cfg(self.cfg, "GMAIL_OAUTH_CLIENT_SECRETS", "gmail.oauth.client_secrets_file", "")
        self._service = service
        if service is None:
            self._service = self._build_service()

    def _build_service(self):
        try:
            from google.auth.transport.requests import Request
            from google.oauth2.credentials import Credentials
            from google_auth_oauthlib.flow import InstalledAppFlow
            from googleapiclient.discovery import build
        except ImportError as exc:
            raise RuntimeError(
                "Gmail OAuth libraries are not installed: pip install "
                "google-api-python-client google-auth-oauthlib. " + SETUP_HINT
            ) from exc
        creds = None
        token_path = os.path.expanduser(self.token_file)
        if os.path.isfile(token_path):
            creds = Credentials.from_authorized_user_file(token_path, GMAIL_SCOPES)
        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            else:
                if not self.secrets_file or not os.path.isfile(os.path.expanduser(self.secrets_file)):
                    raise RuntimeError(SETUP_HINT)
                flow = InstalledAppFlow.from_client_secrets_file(
                    os.path.expanduser(self.secrets_file), GMAIL_SCOPES)
                creds = flow.run_local_server(port=0)
            os.makedirs(os.path.dirname(token_path) or ".", exist_ok=True)
            with open(token_path, "w", encoding="utf-8") as fh:
                fh.write(creds.to_json())
        return build("gmail", "v1", credentials=creds)

    # -- low-level ------------------------------------------------------
    def _messages(self):
        return self._service.users().messages()

    @staticmethod
    def _parse_message(raw: dict) -> dict:
        headers = {h.get("name", "").lower(): h.get("value", "")
                   for h in (raw.get("payload") or {}).get("headers", [])}
        snippet = raw.get("snippet", "")
        return {
            "uid": raw.get("id", ""),
            "from": headers.get("from", ""),
            "subject": headers.get("subject", "") or "(no subject)",
            "date": headers.get("date", "")[:16],
            "snippet": snippet[:300],
            "labels": raw.get("labelIds", []),
        }

    # -- API ------------------------------------------------------------
    def list_messages(self, query: str = "", n: int = 10) -> list[dict]:
        resp = self._messages().list(userId="me", q=query or "", maxResults=int(n)).execute()
        out = []
        for m in resp.get("messages", [])[: int(n)]:
            raw = self._messages().get(userId="me", id=m["id"], format="metadata").execute()
            out.append(self._parse_message(raw))
        return out

    def unread_important(self, n: int = 10) -> list[dict]:
        return self.list_messages("is:unread", n)

    def search_inbox(self, query: str, n: int = 10) -> list[dict]:
        return self.list_messages(query, n)

    def read_message(self, message_id: str) -> dict | None:
        raw = self._messages().get(userId="me", id=message_id, format="full").execute()
        return self._parse_message(raw) if raw else None

    def send(self, to: str, subject: str, body: str, *, from_addr: str = "") -> dict:
        msg = EmailMessage()
        msg["To"] = to
        msg["Subject"] = subject or "(no subject)"
        if from_addr:
            msg["From"] = from_addr
        msg.set_content(body or "")
        raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
        resp = self._messages().send(userId="me", body={"raw": raw}).execute()
        return {"ok": True, "id": resp.get("id", ""), "to": to}

    def create_draft(self, to: str, subject: str, body: str) -> dict:
        msg = EmailMessage()
        msg["To"] = to
        msg["Subject"] = subject or "(no subject)"
        msg.set_content(body or "")
        raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
        resp = self._service.users().drafts().create(
            userId="me", body={"message": {"raw": raw}}).execute()
        return {"ok": True, "id": resp.get("id", ""), "to": to}

    def add_label(self, message_id: str, label: str) -> dict:
        resp = self._messages().modify(
            userId="me", id=message_id, body={"addLabelIds": [label]}).execute()
        return {"ok": True, "id": message_id, "labels": resp.get("labelIds", [])}
