# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""HUD send actions (Phase 2, v11): Gmail send + WhatsApp send from the HUD.

Both paths go through the SAME approval flow the HUD already uses:
  1. Policy screen (``core.policy.screen_action``) — external sends are
     ``ask`` unless already confirmed; secret/injection scan runs first.
  2. An approval card is emitted (``core.action_cards`` — email_send /
     whatsapp_send, Allow/Deny) and a pilot task is created.
  3. ``PilotTaskManager.request_approval`` waits for the user to tap
     Allow/Deny on the HUD (or times out / reports NO_HUD).
  4. Only on APPROVED does the sender run — Gmail via OAuth
     (``core.gmail_oauth``) when configured, else the legacy SMTP path;
     WhatsApp via the official Cloud API (``core.whatsapp_cloud``)
     when configured, else the opt-in legacy bridge (with its ban warning).

Live send is NOT required to prove this: no credentials exist in this
sandbox. Tests inject fake senders and simulate the HUD answering the
approval card, proving the code path end to end.
"""

from __future__ import annotations

import threading
from typing import Any, Callable

from . import action_cards as cards_mod
from . import policy as policy_mod
from . import security as security_mod


def _screen_or_refuse(tool: str, args: dict) -> dict | None:
    """Return an error dict if policy/security refuses, else None."""
    body = str(args.get("body") or args.get("message") or "")
    if security_mod.scan_secrets(body)["found"]:
        return {"ok": False, "status": "refused",
                "error": "Message contains a secret-looking value; refused (redact it first)."}
    if security_mod.detect_prompt_injection(body)["suspicious"]:
        return {"ok": False, "status": "refused",
                "error": "Message looks like a prompt-injection attempt; refused."}
    verdict = policy_mod.screen_action(tool, args)
    if verdict.get("level") == "never":
        return {"ok": False, "status": "refused", "error": verdict.get("reason", "blocked by policy")}
    return None


def request_send(*, kind: str, tool: str, args: dict, card: dict,
                 execute: Callable[[], Any],
                 manager=None, timeout_s: float = 120.0) -> dict:
    """Generic HUD-approved send: screen -> card -> wait -> execute on approve."""
    refused = _screen_or_refuse(tool, args)
    if refused:
        return refused
    mgr = manager or policy_mod.get_pilot_manager()
    try:
        task = mgr.create_task(f"HUD send: {kind}")
    except RuntimeError as exc:
        return {"ok": False, "status": "busy", "error": str(exc)}
    approved, status = mgr.request_approval(
        task.id, tool, f"HUD approval: send {kind}", str(args)[:500], timeout_s=timeout_s)
    if not approved:
        mgr.finish_task(task.id, status="cancelled", report=f"{kind} send not approved ({status}).",
                        verified=False)
        return {"ok": False, "status": status.lower(), "card_id": card.get("id"),
                "task_id": task.id, "error": f"Not sent — approval {status}."}
    try:
        result = execute()
    except Exception as exc:
        result = {"ok": False, "error": str(exc)}
    ok = bool(result.get("ok")) if isinstance(result, dict) else bool(result)
    mgr.finish_task(task.id, status="completed" if ok else "failed",
                    report=str(result)[:500], verified=ok)
    out = {"ok": ok, "status": "sent" if ok else "failed",
           "card_id": card.get("id"), "task_id": task.id}
    if isinstance(result, dict):
        out["result"] = result
    return out


def request_gmail_send(*, to: str, subject: str, body: str, config: dict | None = None,
                       sender: Callable[..., Any] | None = None,
                       manager=None, timeout_s: float = 120.0) -> dict:
    """Gmail send from the HUD with an Allow/Deny card.

    ``sender`` (tests) is a callable ``(to, subject, body) -> dict``.
    Without it, the Gmail OAuth client is used when configured, else the
    legacy SMTP ``core.inbox.send_email`` path (confirmed=True, after the
    card was approved).
    """
    card = cards_mod.emit_email_card(to_addr=to, subject=subject, body=body)
    args = {"to": to, "subject": subject, "body": body, "confirmed": False}

    def _execute():
        if sender is not None:
            return sender(to, subject, body)
        from . import gmail_oauth as gmail_mod
        if gmail_mod.oauth_configured(config):
            return gmail_mod.GmailOAuthClient(config).send(to, subject, body)
        from . import inbox as inbox_mod
        text = inbox_mod.send_email(to, subject, body, config, confirmed=True)
        return {"ok": text.startswith("✅"), "result": text}

    return request_send(kind="email", tool="send_email", args=args, card=card,
                        execute=_execute, manager=manager, timeout_s=timeout_s)


def request_whatsapp_send(*, to: str, message: str, config: dict | None = None,
                          sender: Callable[..., Any] | None = None,
                          manager=None, timeout_s: float = 120.0) -> dict:
    """WhatsApp send from the HUD with an Allow/Deny card.

    ``sender`` (tests) is a callable ``(to, message) -> dict``.
    Without it, the official Cloud API is used when configured; otherwise
    the opt-in legacy bridge (ban warning applies — see whatsapp_cloud.py).
    """
    card = cards_mod.emit_whatsapp_card(contact=to, message=message)
    args = {"to": to, "message": message, "confirmed": False}

    def _execute():
        if sender is not None:
            return sender(to, message)
        from . import whatsapp_cloud as cloud_mod
        if cloud_mod.cloud_configured(config):
            return cloud_mod.WhatsAppCloudClient(config).send_text(to, message)
        from . import whatsapp as wa_mod
        return wa_mod.whatsapp_desktop_send(to, message)

    return request_send(kind="whatsapp", tool="send_whatsapp", args=args, card=card,
                        execute=_execute, manager=manager, timeout_s=timeout_s)


def request_phone_call(*, to: str, message: str = "", config: dict | None = None,
                       caller: Callable[..., Any] | None = None,
                       manager=None, timeout_s: float = 120.0) -> dict:
    """Real phone call from the HUD with an Allow/Deny card.

    Same flow as the other HUD sends: screen -> card -> wait for the
    user to tap Allow/Deny -> dial ONLY on approve. ``caller`` (tests)
    is a callable ``(to, message) -> dict``; without it the Twilio
    client dials (and raises a clear NOT_CONFIGURED error when Twilio
    is not set up). Emergency numbers are refused before any card.
    """
    from . import twilio_calling as _tw
    ok_target, target_or_error = _tw.validate_call_target(to)
    if not ok_target:
        return {"ok": False, "status": "refused", "error": target_or_error}
    card = cards_mod.emit_phone_call_card(to=target_or_error, message=message)
    args = {"to": target_or_error, "message": message, "confirmed": False}

    def _execute():
        if caller is not None:
            return caller(target_or_error, message)
        return _tw.TwilioVoiceClient(config).place_call(target_or_error, message)

    return request_send(kind="phone call", tool="phone_call", args=args,
                        card=card, execute=_execute, manager=manager,
                        timeout_s=timeout_s)


# ---------------------------------------------------------------------------
# Phase 3: WhatsApp inbound — YES/NO approval replies + voice notes
# ---------------------------------------------------------------------------
_YES_WORDS = {"yes", "y", "yeah", "yep", "allow", "approve", "approved",
              "ok", "haan", "han", "ji"}
# NOTE: "send" is deliberately NOT a yes-word — "send whatsapp to ..."
# is a send-request command, not an approval answer.
_NO_WORDS = {"no", "n", "nope", "deny", "denied", "reject", "cancel",
             "stop", "nahi", "naheen", "nahin", "nope"}


def parse_whatsapp_approval_reply(text: str) -> bool | None:
    """Parse a WhatsApp reply as an approval answer.

    YES / allow / approve / haan -> True; NO / deny / reject / nahi ->
    False; anything else -> None (not an approval answer). Matching is
    on the first word only, so "yes please send it" still counts.
    """
    first = (str(text or "").strip().lower().split() or [""])[0].strip(".,! ")
    if first in _YES_WORDS:
        return True
    if first in _NO_WORDS:
        return False
    return None


def find_pending_approval_card(store=None) -> dict | None:
    """Most recent card still waiting for approval, or None."""
    store = store or cards_mod.get_card_store()
    feed = store.list_feed(limit=40)
    for card in feed.get("cards") or []:
        if card.get("kind") == "approval_action" and card.get("status") == "waiting_approval":
            return card
    return None


def _send_via(sender, to: str, text: str) -> dict:
    """Send a WhatsApp reply via a sender (callable or client object)."""
    if sender is None:
        return {"ok": False, "error": "No WhatsApp sender wired."}
    if callable(sender):
        return sender(to, text) or {"ok": True}
    for method in ("send_text", "send_message"):
        fn = getattr(sender, method, None)
        if callable(fn):
            return fn(to, text) or {"ok": True}
    return {"ok": False, "error": "Sender has no send method."}


def handle_whatsapp_incoming(from_number: str, body: str, *,
                             config: dict | None = None, store=None,
                             sender=None, turn_fn=None,
                             approvers: set | None = None) -> dict:
    """Handle one incoming WhatsApp text message (official Cloud API
    webhook, or the legacy bridge — same logic either way).

    1. YES/NO reply + a pending approval card -> approve (EXECUTES the
       card's action via ``approve_and_execute_card``) or deny (the card
       is rejected and NEVER executes). This is how the user approves a
       send from their phone.
    2. ``send whatsapp to <number>: <message>`` -> creates an approval
       card for that send (nothing is sent yet) and tells the user to
       reply YES/NO.
    3. Anything else -> ``turn_fn(body)`` when wired, else a short
       help reply. The reply text is returned as ``reply_text`` AND sent
       via ``sender`` when one is wired (the caller chooses one path;
       tests use the return value, the webhook uses the sender).

    Never sends anything without an approval card first.
    """
    import re as _re
    text = str(body or "").strip()
    from_number = str(from_number or "").strip()
    answer = parse_whatsapp_approval_reply(text)
    if answer is not None:
        # Approver allowlist (enforced by the webhook server, not by
        # default in-process): when ``approvers`` is given, only those
        # numbers may approve/deny. An empty set allows nobody.
        if approvers is not None:
            from core.whatsapp_cloud import normalize_phone
            allowed = {normalize_phone(a) for a in approvers}
            if normalize_phone(from_number) not in allowed:
                return {"ok": False, "status": "not_authorized_approver",
                        "reply_text": "This number is not allowed to approve actions."}
        card = find_pending_approval_card(store)
        if card is None:
            reply = "No approval is waiting right now — nothing to approve or cancel."
            return {"ok": False, "status": "no_pending_approval", "reply_text": reply}
        if answer:
            result = cards_mod.approve_and_execute_card(card["id"])
            reply = ("Approved — done." if result.get("ok")
                     else f"Approved, but execution failed: {result.get('result') or result.get('error')}")
            out = {"ok": bool(result.get("ok")), "status": "approved",
                   "card_id": card["id"], "result": result, "reply_text": reply}
        else:
            result = cards_mod.reject_card(card["id"], "Denied by WhatsApp reply (NO).")
            reply = "Cancelled — nothing was sent."
            out = {"ok": True, "status": "denied", "card_id": card["id"],
                   "result": result, "reply_text": reply}
        if sender is not None:
            _send_via(sender, from_number, reply)
        return out

    m = _re.match(r"(?i)send\s+whatsapp\s+to\s+(\S+)\s*:\s*(.+)$", text, _re.S)
    if m:
        contact, message = m.group(1), m.group(2).strip()
        card = cards_mod.emit_whatsapp_card(contact=contact, message=message)
        reply = (f"Approval card created to send a WhatsApp message to {contact}. "
                 "Reply YES to send it, or NO to cancel. Nothing has been sent yet.")
        if sender is not None:
            _send_via(sender, from_number, reply)
        return {"ok": True, "status": "waiting_approval", "card_id": card.get("id"),
                "reply_text": reply}
    if turn_fn is not None:
        reply = str(turn_fn(text) or "")
        if sender is not None and reply:
            _send_via(sender, from_number, reply)
        return {"ok": True, "status": "answered", "reply_text": reply}
    reply = ("Hi — I can run tasks for you, or approve a pending action: "
             "reply YES to approve it, NO to cancel it.")
    if sender is not None:
        _send_via(sender, from_number, reply)
    return {"ok": True, "status": "help", "reply_text": reply}


def handle_whatsapp_voice_note(from_number: str, media_id: str, *,
                               config: dict | None = None, client=None,
                               stt=None, brain=None, tts=None,
                               sender=None) -> dict:
    """Handle an incoming WhatsApp voice note end to end.

    Download via the Cloud API media endpoint (``client`` injectable;
    default ``WhatsAppCloudClient(config)``) -> transcribe with STT ->
    brain reply -> try to reply as a voice note (TTS audio uploaded via
    ``send_audio``); if voice reply is unavailable (no TTS, Meta rejects
    the format, no media upload), fall back to a plain text reply and
    say so. No live credentials are needed to test this — every external
    piece is injectable. Returns ``{ok, transcript, reply, via}`` where
    ``via`` is ``"voice"`` or ``"text_fallback"``.
    """
    import os as _os
    import tempfile as _tf
    from_number = str(from_number or "").strip()
    if client is None:
        from . import whatsapp_cloud as _cloud
        client = _cloud.WhatsAppCloudClient(config)
    # 1. Download.
    try:
        audio_bytes = client.download_media(media_id)
    except Exception as exc:
        return {"ok": False, "transcript": "", "reply": "",
                "via": "text_fallback", "error": f"Voice-note download failed: {exc}"}
    # 2. Transcribe (temp file; STT takes a path).
    transcript = ""
    tmp_path = None
    try:
        fd, tmp_path = _tf.mkstemp(suffix=".ogg")
        _os.close(fd)
        with open(tmp_path, "wb") as fh:
            fh.write(audio_bytes)
        if stt is None:
            from .stt import make_stt
            stt = make_stt(config or {})
        transcript = str(stt.transcribe(tmp_path) or "").strip()
    except Exception as exc:
        return {"ok": False, "transcript": "", "reply": "",
                "via": "text_fallback", "error": f"Voice-note transcription failed: {exc}"}
    finally:
        if tmp_path:
            try:
                _os.remove(tmp_path)
            except OSError:
                pass
    if not transcript:
        reply = "I heard your voice note but could not make out any words — could you send it as text?"
        if sender is not None:
            _send_via(sender, from_number, reply)
        return {"ok": True, "transcript": "", "reply": reply, "via": "text_fallback"}
    # 3. Brain.
    reply = str(brain(transcript) if brain is not None else transcript or "")
    # 4. Voice reply if possible, else text.
    if tts is not None and reply:
        try:
            fd, out_path = _tf.mkstemp(suffix=".wav")
            _os.close(fd)
            try:
                audio_path = str(tts.speak(reply, out_path) or out_path)
                with open(audio_path, "rb") as fh:
                    reply_audio = fh.read()
                result = client.send_audio(from_number, reply_audio)
                if result.get("ok"):
                    return {"ok": True, "transcript": transcript, "reply": reply,
                            "via": "voice", "result": result}
            finally:
                try:
                    _os.remove(out_path)
                except OSError:
                    pass
        except Exception:
            pass  # fall through to the text reply below
    if sender is not None:
        _send_via(sender, from_number, reply)
    return {"ok": True, "transcript": transcript, "reply": reply,
            "via": "text_fallback",
            "note": "Voice reply unavailable — answered as text."}


def answer_approval_in_background(manager, task_id: str, approval_id: str, approved: bool, delay_s: float = 0.2):
    """Test helper: answer a pending approval from another thread after a delay."""
    def _go():
        import time
        time.sleep(delay_s)
        manager.answer_approval(task_id, approval_id, approved)
    threading.Thread(target=_go, daemon=True).start()
