"""Unified Interactive Action Cards, Pre-Flight Approvals & Generative UI Feed (KALMEX / Jarvis Hybrid).

Provides thread-safe tracking for:
  - Live AI Core Brain State (`idle | thinking | waiting_approval | executing | done | error`)
  - Editable Pre-Flight Approval Cards (`email_send`, `whatsapp_send`, `whatsapp_call`,
    `social_reply`, `calendar_event`, `campaign_send`, `pc_power`, `file_delete`)
  - Rich Result Cards (`image_result`, `data_table`, `pc_control`)
"""
from __future__ import annotations

import secrets
import threading
import time
from typing import Any
from core.event_bus import publish


def _field(key: str, label: str, value: str = "", *, multiline: bool = False, editable: bool = True) -> dict[str, Any]:
    return {
        "key": key,
        "label": label,
        "value": str(value or ""),
        "multiline": bool(multiline),
        "editable": bool(editable),
    }


class ActionCardStore:
    """In-memory ring buffer for live HUD feed cards and brain status."""

    def __init__(self, max_cards: int = 40) -> None:
        self._lock = threading.Lock()
        self._max = max_cards
        self._cards: list[dict[str, Any]] = []
        self._brain: dict[str, Any] = {
            "state": "idle",
            "label": "IDLE · READY",
            "updatedAt": int(time.time() * 1000),
        }

    def set_brain_state(self, state: str, label: str = "") -> dict[str, Any]:
        st = str(state or "idle").strip().lower() or "idle"
        lbl = str(label or st.upper()).strip()[:96]
        with self._lock:
            self._brain = {
                "state": st,
                "label": lbl,
                "updatedAt": int(time.time() * 1000),
            }
            publish("brain_state", brain=self._brain)
            return dict(self._brain)

    def get_brain_state(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._brain)

    def push_card(self, card: dict[str, Any]) -> dict[str, Any]:
        item = dict(card or {})
        item.setdefault("id", f"crd_{secrets.token_hex(5)}")
        item.setdefault("ts", int(time.time() * 1000))
        item.setdefault("kind", "notice")
        item.setdefault("status", "done")
        item.setdefault("title", "Agent Action")
        item.setdefault("subtitle", "")
        item.setdefault("badge", "")
        item.setdefault("fields", [])
        item.setdefault("columns", [])
        item.setdefault("rows", [])
        item.setdefault("mirrorTarget", "")
        item.setdefault("mirrorUrl", "")
        item.setdefault("actionType", "")
        item.setdefault("result", "")
        item.setdefault("meta", {})
        with self._lock:
            self._cards = [c for c in self._cards if c.get("id") != item["id"]]
            self._cards.insert(0, item)
            if len(self._cards) > self._max:
                self._cards = self._cards[:self._max]
            publish("card_created", card=item)
        return item

    def get_card(self, card_id: str) -> dict[str, Any] | None:
        with self._lock:
            for c in self._cards:
                if c.get("id") == card_id:
                    return dict(c)
        return None

    def update_card(self, card_id: str, **updates: Any) -> dict[str, Any] | None:
        with self._lock:
            for idx, c in enumerate(self._cards):
                if c.get("id") == card_id:
                    nxt = dict(c)
                    nxt.update(updates)
                    nxt["ts"] = int(time.time() * 1000)
                    self._cards[idx] = nxt
                    publish("card_updated", card=nxt)
                    return dict(nxt)
        return None

    def list_feed(self, limit: int = 20) -> dict[str, Any]:
        with self._lock:
            has_waiting = any(c.get("status") == "waiting_approval" for c in self._cards)
            brain = dict(self._brain)
            if has_waiting and brain.get("state") in ("idle", "done"):
                brain = {"state": "waiting_approval", "label": "WAITING FOR YOU", "updatedAt": brain.get("updatedAt")}
            return {
                "ok": True,
                "brain": brain,
                "cards": [dict(c) for c in self._cards[:max(1, limit)]],
            }


_STORE = ActionCardStore()


def get_card_store() -> ActionCardStore:
    return _STORE


def _clean_email_val(v: str) -> str:
    s = str(v or "").strip()
    low = s.lower()
    if low in ("unavailable", "llm unavailable", "none", "null", "n/a") or low.startswith(("llm error:", "the configured llm provider is not usable")):
        return ""
    return s


def emit_email_card(
    *,
    to_addr: str = "",
    from_addr: str = "",
    subject: str = "",
    body: str = "",
    title: str = "",
    status: str = "waiting_approval",
    badge: str = "",
    result: str = "",
    auto_send: bool = False,
) -> dict[str, Any]:
    to_addr = _clean_email_val(to_addr)
    subject = _clean_email_val(subject)
    body = _clean_email_val(body)
    if not body and not result:
        result = "Message text khali hai — card mein Message likhein ya 'Refine ->' dabayein."
    fields = []
    if from_addr:
        fields.append(_field("from", "From", from_addr, editable=True))
    fields.append(_field("to", "To", to_addr, editable=True))
    fields.append(_field("subject", "Subject", subject, editable=True))
    fields.append(_field("body", "Message", body, multiline=True, editable=True))
    card = _STORE.push_card({
        "kind": "approval_action",
        "actionType": "email_send",
        "title": title or (f"Send email to {to_addr}" if to_addr else "Compose Email Draft"),
        "subtitle": "Gmail Pre-Flight Card · Review or edit before sending",
        "status": status,
        "badge": badge or ("Waiting for you" if status == "waiting_approval" else ("Sent" if status == "sent" else "Draft Open")),
        "fields": fields,
        "mirrorTarget": "gmail",
        "mirrorUrl": "https://mail.google.com/mail/u/0/#inbox",
        "result": result,
        "meta": {"auto_send": bool(auto_send)},
    })
    if status == "waiting_approval":
        _STORE.set_brain_state("waiting_approval", "WAITING FOR YOU · GMAIL")
    return card


def emit_whatsapp_card(
    *,
    contact: str = "",
    message: str = "",
    call_type: str = "",
    status: str = "waiting_approval",
    result: str = "",
) -> dict[str, Any]:
    is_call = bool(call_type)
    act_type = "whatsapp_call" if is_call else "whatsapp_send"
    fields = [_field("contact", "Contact", contact, editable=True)]
    if is_call:
        fields.append(_field("call_type", "Call Type", call_type, editable=False))
    else:
        fields.append(_field("message", "Message", message, multiline=True, editable=True))
    card = _STORE.push_card({
        "kind": "approval_action",
        "actionType": act_type,
        "title": (f"WhatsApp {call_type.title()} Call -> {contact}" if is_call else f"WhatsApp Message -> {contact or 'Contact'}"),
        "subtitle": "WhatsApp Bridge & Mirror Controller",
        "status": status,
        "badge": "Waiting for you" if status == "waiting_approval" else ("Connected" if is_call and status == "sent" else status.title()),
        "fields": fields,
        "mirrorTarget": "whatsapp",
        "mirrorUrl": "https://web.whatsapp.com/",
        "result": result,
    })
    if status == "waiting_approval":
        _STORE.set_brain_state("waiting_approval", "WAITING FOR YOU · WHATSAPP")
    return card


def emit_phone_call_card(
    *,
    to: str = "",
    message: str = "",
    status: str = "waiting_approval",
    result: str = "",
) -> dict[str, Any]:
    """Real phone call approval card (Twilio Voice add-on)."""
    card = _STORE.push_card({
        "kind": "approval_action",
        "actionType": "phone_call",
        "title": f"Phone Call -> {to or 'number'}",
        "subtitle": "Twilio Voice · approval required before dialling · TTS voice, not a human",
        "status": status,
        "badge": "Waiting for you" if status == "waiting_approval" else status.title(),
        "fields": [
            _field("to", "Call", to, editable=True),
            _field("message", "First message (spoken)", message, multiline=True, editable=True),
        ],
        "mirrorTarget": "phone",
        "result": result,
    })
    if status == "waiting_approval":
        _STORE.set_brain_state("waiting_approval", "WAITING FOR YOU · PHONE CALL")
    return card


def emit_social_card(
    *,
    platform: str = "Facebook",
    target: str = "",
    content: str = "",
    status: str = "waiting_approval",
    result: str = "",
) -> dict[str, Any]:
    card = _STORE.push_card({
        "kind": "approval_action",
        "actionType": "social_reply",
        "title": f"{platform} Reply / Post" + (f" · {target}" if target else ""),
        "subtitle": f"{platform} Mirror & Pre-Flight Approval",
        "status": status,
        "badge": "Waiting for you" if status == "waiting_approval" else status.title(),
        "fields": [
            _field("platform", "Platform", platform, editable=False),
            _field("target", "Page / Post", target, editable=True),
            _field("content", "Post / Reply Text", content, multiline=True, editable=True),
        ],
        "mirrorTarget": platform.lower(),
        "mirrorUrl": "https://www.facebook.com/",
        "result": result,
    })
    if status == "waiting_approval":
        _STORE.set_brain_state("waiting_approval", f"WAITING FOR YOU · {platform.upper()}")
    return card


def emit_calendar_card(
    *,
    summary: str = "",
    start: str = "",
    end: str = "",
    description: str = "",
    status: str = "waiting_approval",
) -> dict[str, Any]:
    card = _STORE.push_card({
        "kind": "approval_action",
        "actionType": "calendar_event",
        "title": f"Schedule Event: {summary or 'Meeting'}",
        "subtitle": "Google Calendar Pre-Flight Card",
        "status": status,
        "badge": "Waiting for you" if status == "waiting_approval" else "Scheduled",
        "fields": [
            _field("summary", "Event Title", summary, editable=True),
            _field("start", "Start (ISO/Text)", start, editable=True),
            _field("end", "End (optional)", end, editable=True),
            _field("description", "Notes", description, multiline=True, editable=True),
        ],
        "mirrorTarget": "calendar",
        "mirrorUrl": "https://calendar.google.com/",
    })
    if status == "waiting_approval":
        _STORE.set_brain_state("waiting_approval", "WAITING FOR YOU · CALENDAR")
    return card


def emit_power_card(*, power_action: str, reason: str = "") -> dict[str, Any]:
    act = str(power_action or "sleep").strip().lower()
    card = _STORE.push_card({
        "kind": "approval_action",
        "actionType": "pc_power",
        "title": f"System Power: {act.upper()} PC",
        "subtitle": reason or f"Confirm before executing Windows {act}",
        "status": "waiting_approval",
        "badge": "Waiting for you",
        "fields": [
            _field("power_action", "Power Action", act, editable=False),
            _field("reason", "Impact", "Unsaved windows may close or suspend.", editable=False),
        ],
        "mirrorTarget": "desktop",
    })
    _STORE.set_brain_state("waiting_approval", f"CONFIRM PC {act.upper()}")
    return card


def emit_image_card(
    *,
    path: str,
    prompt: str,
    provider: str = "free",
    width: int = 1024,
    height: int = 1024,
    bytes_len: int = 0,
) -> dict[str, Any]:
    return _STORE.push_card({
        "kind": "image_result",
        "actionType": "image_result",
        "title": "IMAGE RESULT",
        "subtitle": f"{provider} · {width}×{height}",
        "status": "done",
        "badge": "Generated",
        "imagePath": str(path),
        "prompt": str(prompt),
        "provider": str(provider),
        "meta": {"width": width, "height": height, "bytes": bytes_len},
        "result": f"Saved to {path}",
    })


def emit_table_card(
    *,
    title: str,
    columns: list[str],
    rows: list[list[str]],
    subtitle: str = "",
    badge: str = "Read-only",
    mirror_target: str = "",
    meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return _STORE.push_card({
        "kind": "data_table",
        "actionType": "data_table",
        "title": title,
        "subtitle": subtitle,
        "status": "done",
        "badge": badge,
        "columns": [str(c) for c in (columns or [])],
        "rows": [[str(cell) for cell in r] for r in (rows or [])[:25]],
        "mirrorTarget": mirror_target,
        "meta": meta or {},
    })


def _fields_dict(card: dict[str, Any], overrides: dict[str, Any] | None = None) -> dict[str, str]:
    out: dict[str, str] = {}
    for f in card.get("fields") or []:
        k = str(f.get("key") or "")
        if k:
            out[k] = str(f.get("value") or "")
    if isinstance(overrides, dict):
        for k, v in overrides.items():
            if v is not None:
                out[str(k)] = str(v)
    return out


def approve_and_execute_card(card_id: str, edited_fields: dict[str, Any] | None = None) -> dict[str, Any]:
    card = _STORE.get_card(card_id)
    if not card:
        return {"ok": False, "error": "Card not found"}
    if card.get("kind") != "approval_action":
        return {"ok": False, "error": "Card does not require approval"}

    vals = _fields_dict(card, edited_fields)
    updated_fields = []
    for f in card.get("fields") or []:
        nf = dict(f)
        k = nf.get("key")
        if k in vals:
            nf["value"] = vals[k]
        updated_fields.append(nf)

    act_type = str(card.get("actionType") or "")
    _STORE.set_brain_state("executing", f"EXECUTING · {act_type.upper()}")
    ok = False
    msg = ""
    final_status = "sent"
    final_badge = "Sent"

    try:
        if act_type == "email_send":
            to_a = _clean_email_val(vals.get("to", ""))
            subj = _clean_email_val(vals.get("subject", "")) or "Message"
            body = _clean_email_val(vals.get("body", ""))
            if not to_a:
                ok = False
                msg = "Recipient email ('To') required hai."
            elif not body:
                ok = False
                msg = "Message body khali ya invalid ('UNAVAILABLE') hai — send se pehle Message likhein ya 'Refine ->' dabayein."
            else:
                from core import connected_apps, jarvis_workspace, gmail_oauth, desktop_skills
                cat = connected_apps.get_catalog()
                gmail_conn = next((c for c in (cat.get("connected") or []) if c.get("slug") == "gmail"), None)
                attempt_errors: list[str] = []
                if gmail_oauth.oauth_configured():
                    try:
                        o_res = gmail_oauth.GmailOAuthClient().send(to_a, subj, body)
                        ok = bool(o_res.get("ok"))
                        msg = f"Gmail OAuth se '{to_a}' ko email send ho gayi!" if ok else str(o_res)
                    except Exception as exc:
                        attempt_errors.append(f"OAuth: {exc}")
                if not ok and gmail_conn:
                    s_res = connected_apps.execute_app_action(
                        "send_email",
                        {"recipient_email": to_a, "subject": subj, "body": body, "confirmed": True},
                    )
                    ok = bool(s_res.get("ok"))
                    if ok:
                        msg = f"Connected Gmail se '{to_a}' ko email send ho gayi!"
                    else:
                        attempt_errors.append(f"Composio: {s_res.get('error') or s_res.get('result') or 'failed'}")
                if not ok and jarvis_workspace.is_active():
                    jb = jarvis_workspace.gmail_compose_and_send(to_a, subj, body, auto_send=True)
                    ok = bool(jb.get("ok"))
                    msg = str(jb.get("result") or "")
                    if ok and not jb.get("verified"):
                        final_status = "opened_draft"
                        final_badge = "Draft Open"
                    elif not ok:
                        attempt_errors.append(f"JarvisBrowser: {msg}")
                if not ok:
                    d_res = desktop_skills.gmail_desktop_compose_send(to_a, subj, body, auto_send=True)
                    ok = bool(d_res.get("ok"))
                    msg = str(d_res.get("result") or "")
                    if ok and not d_res.get("verified"):
                        final_status = "opened_draft"
                        final_badge = "Draft Open"
                    elif not ok and attempt_errors:
                        msg = f"Gmail send failed ({' | '.join(attempt_errors)} | Desktop: {msg})"

        elif act_type == "whatsapp_send":
            contact_v = vals.get("contact", "")
            msg_v = vals.get("message", "")
            _cloud = None
            try:
                from core import whatsapp_cloud as _cloud
                if _cloud.cloud_configured():
                    _res = _cloud.WhatsAppCloudClient().send_text(contact_v, msg_v)
                    ok = bool(_res.get("ok"))
                    msg = f"WhatsApp Cloud API se '{contact_v}' ko message bhej diya."
                else:
                    raise RuntimeError("cloud not configured")
            except Exception:
                try:
                    from core import whatsapp as _wa
                    _res = _wa.whatsapp_desktop_send(contact_v, msg_v)
                    ok = bool(_res.get("ok"))
                    msg = str(_res.get("result") or _res)
                except Exception as exc:
                    ok = False
                    msg = f"WhatsApp send failed: {exc}"

        elif act_type == "phone_call":
            from core import twilio_calling as _tw
            to_v = vals.get("to", "")
            msg_v = vals.get("message", "")
            try:
                _res = _tw.TwilioVoiceClient().place_call(to_v, msg_v)
                ok = bool(_res.get("ok"))
                msg = (f"Calling {to_v} from your Twilio number (call SID {_res.get('call_sid') or 'n/a'}). "
                       "The agent speaks with TTS.")
            except Exception as exc:
                ok = False
                msg = f"Phone call failed: {exc}"
            final_badge = "Dialing" if ok else "Failed"

        elif act_type == "whatsapp_call":
            from core import whatsapp as _wa
            is_vid = str(vals.get("call_type", "voice")).strip().lower() == "video"
            _res = _wa.whatsapp_desktop_call(vals.get("contact", ""), video=is_vid)
            ok = bool(_res.get("ok"))
            msg = str(_res.get("result") or _res)
            final_badge = "Dialing" if ok else "Failed"

        elif act_type == "social_reply":
            from core import jarvis_workspace
            jb = jarvis_workspace.open_url("https://www.facebook.com/")
            ok = bool(jb.get("ok"))
            final_status = "opened_draft" if ok else "failed"
            final_badge = "Live Mirror Ready" if ok else "Failed"
            msg = "Live Mirror mein Facebook page open kar diya hai — post/reply verify karke send karein."

        elif act_type == "calendar_event":
            from core import connected_apps
            c_res = connected_apps.execute_app_action(
                "create_calendar_event",
                {
                    "summary": vals.get("summary", "Meeting"),
                    "start_datetime": vals.get("start", ""),
                    "end_datetime": vals.get("end", ""),
                    "description": vals.get("description", ""),
                    "confirmed": True,
                },
            )
            ok = bool(c_res.get("ok"))
            msg = str(c_res.get("result") or c_res.get("error") or ("Calendar event created." if ok else "Connect Google Calendar in Connected Apps."))
            final_badge = "Scheduled" if ok else "Failed"

        elif act_type == "campaign_send":
            from skills import email_marketing
            cid = int(vals.get("campaign_id") or 0)
            out = str(email_marketing._run({"action": "send_campaign", "campaign_id": cid, "confirmed": True}))
            ok = "sent" in out.lower() or "completed" in out.lower()
            msg = out

        elif act_type == "pc_power":
            from core import desktop_skills
            p_res = desktop_skills.pc_power_action(vals.get("power_action", "lock"), confirmed=True)
            ok = bool(p_res.get("ok"))
            msg = str(p_res.get("result") or "")
            final_badge = "Executed" if ok else "Failed"

        else:
            msg = f"Unsupported card actionType: {act_type}"
            ok = False

    except Exception as exc:
        ok = False
        msg = f"Execution error: {exc}"

    if not ok:
        final_status = "failed"
        final_badge = "Failed"

    updated = _STORE.update_card(
        card_id,
        fields=updated_fields,
        status=final_status,
        badge=final_badge,
        result=msg,
    )
    _STORE.set_brain_state("done" if ok else "error", f"{final_badge.upper()} · {act_type.upper()}")
    return {"ok": ok, "card": updated, "result": msg}


def reject_card(card_id: str, reason: str = "") -> dict[str, Any]:
    card = _STORE.get_card(card_id)
    if not card:
        return {"ok": False, "error": "Card not found"}
    updated = _STORE.update_card(
        card_id,
        status="rejected",
        badge="Rejected",
        result=reason or "Cancelled by user before execution.",
    )
    _STORE.set_brain_state("idle", "CANCELLED · READY")
    return {"ok": True, "card": updated}
