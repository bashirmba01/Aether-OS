# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source.
"""Real phone calling via Twilio Voice (calling add-on, v11).

WhatsApp Cloud API does NOT support voice calls — it only sends
messages. Real phone calls go through Twilio Voice instead: Twilio
dials a real phone number from a Twilio number, speaks with TTS, and
listens with speech recognition (Gather). The agent's voice on the
call is TTS, not a human.

Setup (see CALLING.md):
  1. Twilio account (https://www.twilio.com) -> buy a phone number.
  2. Set env vars ONLY (never commit them):
       TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_PHONE_NUMBER
     Optional: TWILIO_VOICE_WEBHOOK_URL (public URL of /twilio/voice,
     for the conversational Gather loop), TWILIO_LOG_TRANSCRIPTS=1.
  3. Point the Twilio number's Voice webhook at
     https://<your-public-host>/twilio/voice (ngrok / a small public
     relay on the PC, or any host that forwards to the agent server).

Safety (enforced here, not just in docs):
  - Emergency numbers (112 / 911 / 999 / 100 / 101 / 102 / 108 / ...)
    are BLOCKED — this agent never dials emergency services. Call them
    yourself from a phone.
  - Outbound calls ALWAYS need an approval card first (see
    ``core/hud_actions.request_phone_call`` + ``core/action_cards``
    actionType ``phone_call``). Nothing in this module dials on its own
    from a chat message; the skill only creates the card.
  - Inbound calls may be answered and talked to, but any action the
    caller asks for (send email, run a skill, dial someone else) goes
    through the same approval gate.
  - Call audio is never stored. Transcripts are stored ONLY when
    ``TWILIO_LOG_TRANSCRIPTS=1`` / ``twilio.log_transcripts`` is true;
    otherwise the log holds numbers, times, duration and outcome only.

For tests, pass a fake ``client`` (an object with
``.calls.create(...)``) — no network, no credentials, no real call.
The ``twilio`` package itself is lazy-imported (``twilio==9.13.1`` in
requirements.txt); without it, outbound dialling reports
NOT_CONFIGURED and inbound signature validation fails closed.
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any, Callable
from xml.sax.saxutils import escape as _xml_escape

# Emergency short codes, by country (a small, explicit list — anything
# this short that matches is refused, whatever the country prefix).
EMERGENCY_CODES = {
    "112",  # EU / international GSM emergency
    "911",  # US / Canada
    "999",  # UK
    "110",  # China / Japan police
    "100",  # India police / Pakistan police (15 is also used, see below)
    "101",  # India fire
    "102",  # India ambulance
    "108",  # India emergency
    "000",  # Australia
    "111",  # New Zealand
    "117",  # Philippines police
    "118",  # Indonesia ambulance
    "119",  # Japan / Korea emergency
    "120",  # China ambulance
    "122",  # Egypt / others
    "15",   # Pakistan police
    "16",   # Pakistan fire (1122 is the main rescue number)
    "1122",  # Pakistan Rescue 1122
}

# Country prefixes stripped before the emergency check, so +1-911,
# +92-15, 0911 etc. are all caught.
_COUNTRY_PREFIXES = ("92", "91", "1", "44", "971", "966", "61", "81", "86", "33", "49")

_END_WORDS = {"goodbye", "bye", "end call", "hang up", "khuda hafiz",
              "allah hafiz", "that's all", "that's it", "stop"}


def _digits(phone: str) -> str:
    return "".join(ch for ch in str(phone or "") if ch.isdigit())


def normalize_phone_e164(phone: str) -> str:
    """Normalise to E.164 (``+<digits>``).

    Pakistani 03xx numbers get the +92 prefix (same rule as
    ``core/whatsapp_cloud.normalize_phone``); numbers that already
    carry a country code keep it; anything else gets a leading ``+``.
    Returns ``""`` when no digits are present.
    """
    d = _digits(phone)
    if not d:
        return ""
    if d.startswith("0") and len(d) == 11:
        d = "92" + d[1:]
    return "+" + d


def is_emergency_number(phone: str) -> bool:
    """True when the number is an emergency short code (any prefix)."""
    d = _digits(phone)
    if not d:
        return False
    if d in EMERGENCY_CODES:
        return True
    core = d
    # Strip a leading 0 (trunk) and one country prefix, then re-check.
    if core.startswith("0"):
        core = core[1:]
    if core in EMERGENCY_CODES:
        return True
    for prefix in _COUNTRY_PREFIXES:
        if core.startswith(prefix) and len(core) > len(prefix):
            rest = core[len(prefix):]
            if rest in EMERGENCY_CODES:
                return True
    return False


def validate_call_target(phone: str) -> tuple[bool, str]:
    """Validate a dial target. Returns (ok, e164-or-error-message)."""
    if is_emergency_number(phone):
        return False, ("Emergency numbers are blocked: this agent never dials "
                       "emergency services (112 / 911 / 999 / 100 / 1122 ...). "
                       "Call them yourself from a phone.")
    e164 = normalize_phone_e164(phone)
    digits = _digits(e164)
    if len(digits) < 7 or len(digits) > 15:
        return False, ("Not a diallable phone number: give a full number with "
                       "country code, e.g. +923001234567 or 03001234567.")
    return True, e164


# ---------------------------------------------------------------------------
# Call log — local JSONL only, never uploaded
# ---------------------------------------------------------------------------
def _default_log_path() -> Path:
    return Path(os.path.expanduser("~")) / ".mba-jinn" / "calls" / "call_log.jsonl"


class CallLog:
    """Append-only local call log (JSON lines).

    Each entry: ts, direction (outbound/inbound), to, from, status,
    call_sid, duration_s, outcome. ``transcript`` is stored ONLY when
    ``log_transcripts`` is True — otherwise it is dropped at write
    time, so call audio content never lands on disk by accident.
    """

    def __init__(self, path: str | Path | None = None, *, log_transcripts: bool = False):
        self.path = Path(path) if path else _default_log_path()
        self.log_transcripts = bool(log_transcripts)

    def record(self, *, direction: str, to: str = "", from_: str = "",
               status: str = "", call_sid: str = "", duration_s: float | None = None,
               outcome: str = "", transcript: str = "") -> dict:
        entry = {
            "ts": int(time.time()),
            "direction": str(direction or ""),
            "to": str(to or ""),
            "from": str(from_ or ""),
            "status": str(status or ""),
            "call_sid": str(call_sid or ""),
            "duration_s": duration_s,
            "outcome": str(outcome or "")[:500],
        }
        if self.log_transcripts and (transcript or "").strip():
            entry["transcript"] = str(transcript)[:4000]
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError:
            pass  # logging must never break a call
        from core.event_bus import publish
        publish("twilio_call_status", call=entry)
        return entry

    def list_calls(self, limit: int = 20) -> list[dict]:
        try:
            lines = self.path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        out = []
        for line in reversed(lines[-max(1, limit * 2):]):
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
            if len(out) >= max(1, limit):
                break
        return out


# ---------------------------------------------------------------------------
# TwiML — built as plain XML so no twilio import is needed to answer a call
# ---------------------------------------------------------------------------
def _say(text: str, *, voice: str = "Polly.Joanna", language: str = "en-US") -> str:
    return (f'<Say voice="{_xml_escape(voice)}" language="{_xml_escape(language)}">'
            f"{_xml_escape(text)}</Say>")


def build_greeting_twiml(greeting: str, gather_url: str, *,
                         voice: str = "Polly.Joanna",
                         language: str = "en-US") -> str:
    """Inbound answer: say hello, then listen (Gather) if we have a
    webhook URL to send the speech to; otherwise say goodbye."""
    if gather_url:
        inner = (f'<Gather input="speech" action="{_xml_escape(gather_url)}" '
                 f'method="POST" speechTimeout="auto" timeout="10">'
                 f"{_say(greeting, voice=voice, language=language)}</Gather>"
                 f"{_say('I did not hear anything. Goodbye.', voice=voice, language=language)}")
    else:
        inner = _say(greeting, voice=voice, language=language)
    return f'<?xml version="1.0" encoding="UTF-8"?><Response>{inner}</Response>'


def build_reply_twiml(reply: str, gather_url: str, *, end: bool = False,
                      voice: str = "Polly.Joanna",
                      language: str = "en-US") -> str:
    """Reply to one Gather turn, then listen again — or end the call."""
    if end or not gather_url:
        inner = _say(reply, voice=voice, language=language) + "<Hangup/>"
    else:
        inner = (f'<Gather input="speech" action="{_xml_escape(gather_url)}" '
                 f'method="POST" speechTimeout="auto" timeout="10">'
                 f"{_say(reply, voice=voice, language=language)}</Gather>"
                 f"{_say('I did not hear anything. Goodbye.', voice=voice, language=language)}")
    return f'<?xml version="1.0" encoding="UTF-8"?><Response>{inner}</Response>'


def build_goodbye_twiml(text: str = "Goodbye. Thank you for calling MBA Jinn.",
                        *, voice: str = "Polly.Joanna",
                        language: str = "en-US") -> str:
    return (f'<?xml version="1.0" encoding="UTF-8"?><Response>'
            f"{_say(text, voice=voice, language=language)}<Hangup/></Response>")


def validate_twilio_signature(auth_token: str, url: str, params: dict,
                              signature: str, *, validator=None) -> bool:
    """Validate Twilio's X-Twilio-Signature for a webhook request.

    ``validator`` may be injected (tests). Otherwise the real
    ``twilio.request_validator.RequestValidator`` is used. Fails CLOSED:
    no twilio library installed, no token, or no signature -> False.
    """
    if not auth_token or not signature:
        return False
    if validator is not None:
        try:
            return bool(validator(url, params or {}, signature))
        except Exception:
            return False
    try:
        from twilio.request_validator import RequestValidator
    except ImportError:
        return False
    try:
        return bool(RequestValidator(str(auth_token)).validate(
            str(url), dict(params or {}), str(signature)))
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Twilio Voice client
# ---------------------------------------------------------------------------
class TwilioVoiceClient:
    """Outbound + inbound Twilio Voice. ``client`` may be injected (tests).

    Credentials come ONLY from env vars (or explicit constructor args /
    config placeholders) — never hardcoded, never committed.
    """

    def __init__(self, config: dict | None = None, client=None, log=None,
                 account_sid: str = "", auth_token: str = "",
                 from_number: str = "", voice_webhook_url: str = "",
                 log_transcripts: bool = False):
        cfg = config or {}
        tw = cfg.get("twilio", {}) if isinstance(cfg, dict) else {}
        self.account_sid = (
            account_sid or os.environ.get("TWILIO_ACCOUNT_SID", "")
            or str(tw.get("account_sid", "")))
        self.auth_token = (
            auth_token or os.environ.get("TWILIO_AUTH_TOKEN", "")
            or str(tw.get("auth_token", "")))
        self.from_number = (
            from_number or os.environ.get("TWILIO_PHONE_NUMBER", "")
            or str(tw.get("phone_number", "")))
        self.voice_webhook_url = (
            voice_webhook_url or os.environ.get("TWILIO_VOICE_WEBHOOK_URL", "")
            or str(tw.get("voice_webhook_url", "")))
        env_log = os.environ.get("TWILIO_LOG_TRANSCRIPTS", "").strip().lower()
        self.log_transcripts = bool(
            log_transcripts or env_log in ("1", "true", "yes")
            or bool(tw.get("log_transcripts")))
        self._client = client
        self.log = log or CallLog(log_transcripts=self.log_transcripts)

    def configured(self) -> bool:
        return bool(self.account_sid and self.auth_token and self.from_number)

    def _require_configured(self):
        if not self.configured():
            raise RuntimeError(
                "Twilio calling is not configured: set TWILIO_ACCOUNT_SID, "
                "TWILIO_AUTH_TOKEN and TWILIO_PHONE_NUMBER (see CALLING.md). "
                "No key is stored in this repo.")
        if self._client is None:
            try:
                from twilio.rest import Client as _TwilioClient
            except ImportError as exc:
                raise RuntimeError(
                    "Twilio calling needs the 'twilio' package: "
                    "pip install twilio==9.13.1") from exc
            self._client = _TwilioClient(self.account_sid, self.auth_token)

    def gather_url(self) -> str:
        """URL Twilio POSTs recognised speech to (/twilio/voice/gather)."""
        base = (self.voice_webhook_url or "").rstrip("/")
        if not base:
            return ""
        if base.endswith("/voice"):
            return base + "/gather"
        return base + "/voice/gather"

    def place_call(self, to: str, message: str = "", *,
                   status_callback_url: str | None = None) -> dict:
        """Dial ``to`` from the Twilio number. Only called AFTER an
        approval card was approved — never call this from a raw chat
        message. ``message`` is spoken first (TTS); when a webhook URL
        is configured the call then listens and the brain answers turn
        by turn (see ``handle_gather``). Returns ``{ok, call_sid, to}``.
        """
        ok, target_or_error = validate_call_target(to)
        if not ok:
            raise ValueError(target_or_error)
        to_e164 = target_or_error
        if not (message or "").strip() and not self.voice_webhook_url:
            raise ValueError(
                "Nothing to say on the call: give a message, or set "
                "TWILIO_VOICE_WEBHOOK_URL so the call can be answered "
                "conversationally.")
        self._require_configured()
        if self.voice_webhook_url:
            twiml = build_greeting_twiml(
                (message or "Hello, this is MBA Jinn, your AI assistant. "
                 "How can I help you?"), self.gather_url())
        else:
            twiml = (f'<?xml version="1.0" encoding="UTF-8"?><Response>'
                     f"{_say(message)}</Response>")
        kwargs: dict[str, Any] = {"to": to_e164, "from_": self.from_number,
                                   "twiml": twiml}
        if status_callback_url:
            kwargs["status_callback"] = status_callback_url
            kwargs["status_callback_event"] = ["initiated", "ringing",
                                               "answered", "completed"]
        call = self._client.calls.create(**kwargs)
        sid = str(getattr(call, "sid", "") or "")
        self.log.record(direction="outbound", to=to_e164,
                        from_=self.from_number, status="initiated",
                        call_sid=sid, outcome="Dialled (approved call).")
        return {"ok": True, "via": "twilio_voice", "to": to_e164,
                "from": self.from_number, "call_sid": sid,
                "message": (message or "")[:500]}

    def handle_inbound(self, greeting: str | None = None) -> str:
        """TwiML answering an inbound call to the Twilio number."""
        return build_greeting_twiml(
            greeting or ("Hello, this is MBA Jinn, your AI assistant. "
                         "How can I help you?"),
            self.gather_url())

    def handle_gather(self, speech: str, brain_fn: Callable[[str], str] | None = None,
                      *, from_number: str = "", call_sid: str = "") -> str:
        """One inbound/outbound Gather turn: speech -> brain -> TwiML.

        ``brain_fn`` is the agent's ask function (injected by the
        server). Ending phrases hang up. Anything the caller asks for
        that is an action (send / dial / run) must be handled by the
        brain behind its own approval gate — this method only talks.
        """
        heard = str(speech or "").strip()
        if not heard:
            return build_reply_twiml(
                "Sorry, I did not catch that. Could you say it again?",
                self.gather_url())
        lowered = heard.lower()
        if any(w in lowered for w in _END_WORDS):
            self.log.record(direction="inbound", to=self.from_number,
                            from_=from_number, status="completed",
                            call_sid=call_sid, outcome="Caller ended the call.",
                            transcript=heard)
            return build_goodbye_twiml()
        reply = str(brain_fn(heard) if brain_fn is not None else heard or "")
        reply = reply[:800] or "I am here. How can I help?"
        self.log.record(direction="inbound", to=self.from_number,
                        from_=from_number, status="in-progress",
                        call_sid=call_sid, outcome="Answered a Gather turn.",
                        transcript=heard)
        return build_reply_twiml(reply, self.gather_url())

    def handle_status_callback(self, params: dict) -> dict:
        """Record a Twilio status-callback POST (CallStatus etc.)."""
        entry = self.log.record(
            direction=str(params.get("Direction") or "outbound"),
            to=str(params.get("To") or ""),
            from_=str(params.get("From") or ""),
            status=str(params.get("CallStatus") or ""),
            call_sid=str(params.get("CallSid") or ""),
            duration_s=(float(params["CallDuration"])
                        if str(params.get("CallDuration") or "").replace(".", "", 1).isdigit()
                        else None),
            outcome=f"Twilio status: {params.get('CallStatus') or ''}")
        return {"ok": True, "entry": entry}

    def list_calls(self, limit: int = 20) -> list[dict]:
        return self.log.list_calls(limit=limit)


def twilio_configured(config: dict | None = None) -> bool:
    return TwilioVoiceClient(config).configured()
