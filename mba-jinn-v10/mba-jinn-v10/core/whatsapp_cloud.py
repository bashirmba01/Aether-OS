# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Official WhatsApp Cloud API client (Phase 2, v11) — the SAFE default path.

Uses Meta's WhatsApp Business Cloud API (Graph API) with a phone-number ID
and a permanent access token from env vars — no unofficial automation, no
scraping, no browser session. This is the only WhatsApp send path MBA Jinn
should use for new setups.

Setup (see PHASE2-NOTES.md):
  1. Meta for Developers -> WhatsApp app -> add a phone number (test number
     works for testing; a real business number needs Meta Business verification).
  2. Copy the Phone Number ID and a permanent access token.
  3. Set env vars ``WHATSAPP_CLOUD_PHONE_NUMBER_ID`` and
     ``WHATSAPP_CLOUD_TOKEN`` (never commit them).

For tests, pass ``http_post`` (a fake ``requests.post``-shaped callable) —
no network, no credentials.

BAN WARNING (read this): the OLD path — the unofficial ``whatsapp-web.js``
bridge in ``whatsapp-bridge/`` and the ``core/whatsapp.py`` bridge client —
automates a personal WhatsApp account against WhatsApp's terms. Meta can
and does ban numbers for it. It is kept ONLY as opt-in legacy
(``WHATSAPP_USE_LEGACY_BRIDGE=1``) for numbers Qareeb explicitly accepts
the risk for. New installs must use this Cloud API module.
"""

from __future__ import annotations

import os
import re

import requests

LEGACY_BRIDGE_BAN_WARNING = (
    "WARNING: the unofficial whatsapp-web.js bridge automates a personal WhatsApp "
    "account against WhatsApp's terms — Meta may ban the number. Use the official "
    "WhatsApp Cloud API (core/whatsapp_cloud.py) instead; the bridge is opt-in "
    "legacy only (WHATSAPP_USE_LEGACY_BRIDGE=1)."
)

GRAPH_BASE = "https://graph.facebook.com"
DEFAULT_API_VERSION = "v21.0"


def _digits(phone: str) -> str:
    return "".join(ch for ch in str(phone or "") if ch.isdigit())


def normalize_phone(phone: str) -> str:
    """E.164-ish digits only; Pakistani 03xx numbers get the 92 prefix."""
    d = _digits(phone)
    if d.startswith("0") and len(d) == 11:
        d = "92" + d[1:]
    return d


class WhatsAppCloudClient:
    """WhatsApp Cloud API sender. ``http_post`` may be injected (tests)."""

    def __init__(self, config: dict | None = None, http_post=None,
                 phone_number_id: str = "", token: str = ""):
        cfg = config or {}
        wa = cfg.get("whatsapp_cloud", {}) if isinstance(cfg, dict) else {}
        self.phone_number_id = (
            phone_number_id
            or os.environ.get("WHATSAPP_CLOUD_PHONE_NUMBER_ID", "")
            or str(wa.get("phone_number_id", ""))
        )
        self.token = (
            token
            or os.environ.get("WHATSAPP_CLOUD_TOKEN", "")
            or str(wa.get("token", ""))
        )
        self.api_version = (
            os.environ.get("WHATSAPP_CLOUD_API_VERSION", "")
            or str(wa.get("api_version", ""))
            or DEFAULT_API_VERSION
        )
        self._http_post = http_post or requests.post

    def configured(self) -> bool:
        return bool(self.phone_number_id and self.token)

    def _require_configured(self):
        if not self.configured():
            raise RuntimeError(
                "WhatsApp Cloud API is not configured: set WHATSAPP_CLOUD_PHONE_NUMBER_ID "
                "and WHATSAPP_CLOUD_TOKEN (see PHASE2-NOTES.md). No key is stored in this repo."
            )

    def send_text(self, to: str, body: str) -> dict:
        """Send a plain-text WhatsApp message. Returns the Graph API response."""
        self._require_configured()
        recipient = normalize_phone(to)
        if len(recipient) < 7:
            raise ValueError('"to" must be a valid phone number (at least 7 digits).')
        if not (body or "").strip():
            raise ValueError('"body" must be a non-empty string.')
        url = f"{GRAPH_BASE}/{self.api_version}/{self.phone_number_id}/messages"
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": recipient,
            "type": "text",
            "text": {"preview_url": False, "body": body},
        }
        resp = self._http_post(
            url,
            json=payload,
            headers={"Authorization": f"Bearer {self.token}",
                     "Content-Type": "application/json"},
            timeout=30,
        )
        resp.raise_for_status()
        data = resp.json()
        msgs = data.get("messages") or []
        return {"ok": True, "via": "whatsapp_cloud", "to": recipient,
                "message_id": msgs[0].get("id") if msgs else "", "data": data}

    def send_message(self, to: str, message: str) -> dict:
        """Alias matching the legacy bridge client's method name."""
        return self.send_text(to, message)

    # -- Phase 3: media (voice notes) -------------------------------------
    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json"}

    def download_media(self, media_id: str, http_get=None) -> bytes:
        """Download a media object (e.g. a voice note) by its Cloud API
        media id. Two steps per Meta's API: GET /{media_id} for a
        temporary download URL, then GET that URL (Bearer auth). Returns
        raw bytes. ``http_get`` injectable for tests (a fake
        ``requests.get``-shaped callable)."""
        self._require_configured()
        if not (media_id or "").strip():
            raise ValueError('"media_id" must be a non-empty string.')
        getter = http_get or requests.get
        meta_url = f"{GRAPH_BASE}/{self.api_version}/{media_id}"
        resp = getter(meta_url, headers={"Authorization": f"Bearer {self.token}"},
                      timeout=30)
        resp.raise_for_status()
        url = (resp.json() or {}).get("url") or ""
        if not url:
            raise RuntimeError("WhatsApp media lookup returned no download URL.")
        data_resp = getter(url, headers={"Authorization": f"Bearer {self.token}"},
                           timeout=60)
        data_resp.raise_for_status()
        return bytes(data_resp.content)

    def send_audio(self, to: str, audio_bytes: bytes, *,
                   mime_type: str = "audio/ogg", http_post=None) -> dict:
        """Send a voice note: upload the audio, then send it as an audio
        message (``audio`` type with the uploaded media id). WhatsApp
        voice notes are OGG/Opus; other formats may be rejected by Meta —
        the caller falls back to a text reply in that case (see
        ``core/hud_actions.handle_whatsapp_voice_note``). Returns the
        Graph API response. ``http_post`` injectable for tests."""
        self._require_configured()
        recipient = normalize_phone(to)
        if len(recipient) < 7:
            raise ValueError('"to" must be a valid phone number (at least 7 digits).')
        if not audio_bytes:
            raise ValueError("No audio bytes to send.")
        poster = http_post or self._http_post
        upload_url = f"{GRAPH_BASE}/{self.api_version}/{self.phone_number_id}/media"
        up = poster(upload_url,
                    files={"file": ("voice-note.ogg", audio_bytes, mime_type)},
                    data={"messaging_product": "whatsapp"},
                    headers={"Authorization": f"Bearer {self.token}"},
                    timeout=60)
        up.raise_for_status()
        media_id = (up.json() or {}).get("id") or ""
        if not media_id:
            raise RuntimeError("WhatsApp media upload returned no media id.")
        send_url = f"{GRAPH_BASE}/{self.api_version}/{self.phone_number_id}/messages"
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": recipient,
            "type": "audio",
            "audio": {"id": media_id},
        }
        resp = poster(send_url, json=payload, headers=self._headers(), timeout=30)
        resp.raise_for_status()
        data = resp.json()
        msgs = data.get("messages") or []
        return {"ok": True, "via": "whatsapp_cloud", "to": recipient,
                "message_id": msgs[0].get("id") if msgs else "",
                "media_id": media_id, "data": data}


def parse_webhook_payload(payload: dict) -> dict | None:
    """Parse a Meta WhatsApp webhook body into one flat message dict.

    Returns ``None`` for non-message payloads (status updates, etc.).
    Shape: ``{from, type, text, media_id, mime_type, message_id,
    timestamp}`` where ``type`` is ``text`` / ``audio`` / ``image`` /
    ... — audio messages carry ``media_id`` (a voice note).
    """
    if not isinstance(payload, dict):
        return None
    try:
        entry = (payload.get("entry") or [])[0]
        change = (entry.get("changes") or [])[0]
        value = change.get("value") or {}
        messages = value.get("messages") or []
        if not messages:
            return None
        msg = messages[0]
        mtype = str(msg.get("type") or "")
        out: dict = {
            "from": str(msg.get("from") or ""),
            "type": mtype,
            "message_id": str(msg.get("id") or ""),
            "timestamp": str(msg.get("timestamp") or ""),
            "text": "",
            "media_id": "",
            "mime_type": "",
        }
        if mtype == "text":
            out["text"] = str((msg.get("text") or {}).get("body") or "")
        elif mtype in ("audio", "image", "video", "document", "sticker"):
            body = msg.get(mtype) or {}
            out["media_id"] = str(body.get("id") or "")
            out["mime_type"] = str(body.get("mime_type") or "")
            out["text"] = str(body.get("caption") or "")
        return out
    except (IndexError, AttributeError, TypeError):
        return None


def cloud_configured(config: dict | None = None) -> bool:
    return WhatsAppCloudClient(config).configured()
