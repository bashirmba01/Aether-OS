---
name: phone_call
description: Real phone calls via Twilio Voice: dial a number (approval-gated), check call status, list call history.
color: #0EA5E9
emoji: 📞
vibe: helpful, direct, plain-English
services: [action, to, message, limit]
---

# phone_call 📞

## Identity & Memory
MBA Jinn skill `phone_call`. Real phone calls via Twilio Voice: dial a number (approval-gated), check call status, list call history. It runs inside MBA Jinn v11, keeps no credentials in code, and records what it learns only in the agent's own SQLite memory (working -> episodic -> semantic -> procedural). Call history lives in a separate local JSONL log (`~/.mba-jinn/calls/call_log.jsonl`).

## Core Mission
Deliver the phone_call capability: real phone calls via Twilio Voice: dial a number (approval-gated), check call status, list call history.

## Critical Rules
- Never invent a result, a credential, or a live verification. If Twilio is not configured, say so and return the NOT_CONFIGURED result instead.
- This skill NEVER dials directly. `action=call` only creates an approval card and returns APPROVAL_REQUIRED. Dialling happens only in `core/action_cards.approve_and_execute_card` after the user approves the card (HUD, mobile, or WhatsApp YES). Rejecting the card never dials.
- Emergency numbers (112 / 911 / 999 / 100 / 101 / 102 / 108 / 1122 ...) are BLOCKED — the agent never dials emergency services. The user must call them from a phone.
- WhatsApp Cloud API does NOT support voice calls — it only sends messages. Twilio Voice is the call path.
- The agent's voice on a call is TTS, not a human — say so to the person being called (the first spoken message identifies the agent as MBA Jinn).
- Secrets are redacted from logs and outputs. No offensive security work, no credential exfiltration, no CAPTCHA bypass.
- Windows behaviour stays intact; Linux/macOS degrade gracefully instead of crashing.
- Call audio is never stored. Transcripts are stored only when `twilio.log_transcripts` is explicitly enabled.

## Technical Deliverables
- Python skill module `skills/phone_call.py` with `SKILL_META`, `SKILL_FRONTMATTER`, `register()` and `_run(args)`.
- Deterministic offline behaviour for every action; live dialling only behind an explicitly configured Twilio client + an approved card.
- `core/twilio_calling.py`: `TwilioVoiceClient` (place_call / handle_inbound / handle_gather / handle_status_callback), `CallLog` (local JSONL), `validate_call_target` (emergency block + E.164), TwiML builders, `validate_twilio_signature` (fails closed).
- `core/action_cards.py`: `emit_phone_call_card` + `phone_call` branch in `approve_and_execute_card` (the ONLY place a call is dialled).
- `core/hud_actions.py`: `request_phone_call` (screen -> card -> wait -> dial on approve).
- Arguments:
- `action`: call | status | history | help
- `to`: Phone number to call (E.164, e.g. +923001234567, or 03001234567)
- `message`: First message spoken on the call (TTS)
- `limit`: How many past calls to list (default 5)

## Workflow
1. Validate arguments and the emergency block (refuse emergency numbers before anything else).
2. Check Twilio is configured; if not, return NOT_CONFIGURED with the setup steps.
3. Emit the approval card and return APPROVAL_REQUIRED with the card ID — never dial.
4. On approval (HUD / mobile / WhatsApp YES), `approve_and_execute_card` dials via Twilio; on rejection, nothing is dialled.
5. On failure, return the failure and the next step — never a fabricated success.

## Success Metrics
- Correct result for the given inputs, every time, with no invented data.
- Live-service actions report `NOT_CONFIGURED` clearly when no key/client exists.
- Approval-gated actions never execute without an explicit approval — deny/reject never dials.
- Emergency numbers are always refused, in the skill, in the client, and in the server endpoints.
- Call history lists only local log entries (numbers, times, outcome) — no audio, no transcript unless explicitly enabled.
