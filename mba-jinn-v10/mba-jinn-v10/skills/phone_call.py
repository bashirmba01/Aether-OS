# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Calling add-on skill — agency-agents format (SKILL_FRONTMATTER + companion .md).

Real phone calls via Twilio Voice. WhatsApp Cloud API does NOT do voice
calls — Twilio is the call path (see CALLING.md).

This skill NEVER dials directly. Every call goes through the approval
card: ``_run(action=call)`` validates the number, checks Twilio is
configured, emits a ``phone_call`` approval card, and returns
APPROVAL_REQUIRED. The call is dialled only when the user approves that
card in the HUD, on mobile (POST /mobile/cards/approve), or by WhatsApp
YES — see ``core/action_cards.approve_and_execute_card``.
"""

from __future__ import annotations

SKILL_META = {
    "name": 'phone_call',
    "description": 'Real phone calls via Twilio Voice: dial a number (approval-gated), check call status, list call history.',
    "args": {'action': 'call | status | history | help', 'to': 'Phone number to call (E.164, e.g. +923001234567, or 03001234567)', 'message': 'First message spoken on the call (TTS)', 'limit': 'How many past calls to list (default 5)'},
}

_ACTIONS = ("call", "status", "history", "help")


def _run(args: dict) -> str:
    args = args or {}
    action = str(args.get("action") or "call").strip().lower()
    if action not in _ACTIONS:
        return "Unknown action. Use: call | status | history | help."
    if action == "help":
        return ("Phone calls (Twilio Voice — real calls, TTS voice, not a human):\n"
                "  call to=+923001234567 message='Hello, this is MBA Jinn'\n"
                "    -> APPROVAL_REQUIRED: creates an approval card; approve it in the HUD / mobile /\n"
                "       WhatsApp YES and the call is dialled. Nothing dials without approval.\n"
                "  status -> is Twilio configured (SID/token/number present)?\n"
                "  history limit=5 -> recent calls from the local log.\n"
                "Emergency numbers (112 / 911 / 999 / 100 / 1122 ...) are blocked — "
                "call them yourself from a phone. WhatsApp cannot make voice calls.")
    from core import twilio_calling as tw
    if action == "status":
        client = tw.TwilioVoiceClient()
        if not client.configured():
            return ("Twilio calling is NOT_CONFIGURED: set TWILIO_ACCOUNT_SID, "
                    "TWILIO_AUTH_TOKEN and TWILIO_PHONE_NUMBER (see CALLING.md). "
                    "No key is stored in this repo.")
        number = client.from_number or ""
        shown = ("..." + number[-4:]) if len(number) > 4 else number
        return (f"Twilio calling is configured. Calls go out from your Twilio "
                f"number ending {shown}; the agent speaks with TTS and listens "
                f"with speech recognition. Webhook: "
                f"{client.voice_webhook_url or 'not set (one-way spoken message only)'}")
    if action == "history":
        try:
            limit = int(args.get("limit") or 5)
        except (TypeError, ValueError):
            limit = 5
        calls = tw.CallLog().list_calls(limit=max(1, min(limit, 20)))
        if not calls:
            return "No calls in the local log yet."
        lines = ["Recent calls (local log — numbers, times, outcome only):"]
        for c in calls:
            lines.append(
                f"- {c.get('direction', '')} {c.get('to') or c.get('from') or ''} "
                f"[{c.get('status') or ''}] {c.get('outcome') or ''} "
                f"(SID {c.get('call_sid') or 'n/a'})")
        return "\n".join(lines)
    # action == "call"
    to = str(args.get("to") or "").strip()
    if not to:
        return "Give a number: call to=+923001234567 message='Hello, this is MBA Jinn'."
    ok, target_or_error = tw.validate_call_target(to)
    if not ok:
        return f"Call refused: {target_or_error}"
    client = tw.TwilioVoiceClient()
    if not client.configured():
        return ("Twilio calling is NOT_CONFIGURED: set TWILIO_ACCOUNT_SID, "
                "TWILIO_AUTH_TOKEN and TWILIO_PHONE_NUMBER (see CALLING.md). "
                "No key is stored in this repo.")
    message = str(args.get("message") or
                  "Hello, this is MBA Jinn, your AI assistant. How can I help you?").strip()
    from core import action_cards as cards_mod
    card = cards_mod.emit_phone_call_card(to=target_or_error, message=message)
    return (f"APPROVAL_REQUIRED: nothing has been dialled.\n"
            f"Approval card created to call {target_or_error} (first message: "
            f"'{message[:200]}').\n"
            f"Card ID: {card.get('id')}\n"
            "Approve it in the HUD, on mobile (POST /mobile/cards/approve), "
            "or by replying YES on WhatsApp — the call is dialled only then. "
            "Reject it and nothing is dialled.")


def register() -> dict:
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run,
    }


SKILL_FRONTMATTER = {
    'name': 'phone_call',
    'description': 'Real phone calls via Twilio Voice: dial a number (approval-gated), check call status, list call history.',
    'color': '#0EA5E9',
    'emoji': '📞',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'to', 'message', 'limit'],
}
