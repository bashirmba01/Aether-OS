# MBA Jinn v11 — Real Phone Calling (Twilio Voice)

**Date:** 2026-12-02. **Status:** code complete, tested with a mocked
Twilio client. **No real call has been made** — a real call needs
Qareeb's Twilio account (below). **Tests (Linux sandbox, 2026-12-02):**
`tests/test_calling.py` **32/32 pass**; full Python suite 619 tests,
**613 pass / 6 fail** (the 6 are the pre-existing Windows-only /
network set, unchanged); Node 11/11. Live server smoke test:
`/mobile/calls` without token → 401, with token → history;
`POST /mobile/calls` → `waiting_approval` + card (nothing dialled);
`/twilio/voice` without a signature → 403.

## Why Twilio, and what WhatsApp cannot do

WhatsApp Cloud API does **NOT** support voice calls — it only sends
messages (text / audio notes). Real phone calls need a telephony
provider. The standard, documented choice is **Twilio Voice**:
Twilio dials a real phone number from a Twilio number, speaks with
TTS, and listens with speech recognition (Gather). The agent's voice
on the call is TTS, not a human — the first spoken message says so
("Hello, this is MBA Jinn, your AI assistant").

## Setup (Qareeb)

1. **Twilio account** — https://www.twilio.com → sign up.
   A **trial account can only call numbers you verify** in the Twilio
   console; to call any number you need a paid (upgraded) account.
   Check the current rules on Twilio's own pages before buying.
2. **Buy a phone number** — Twilio Console → Phone Numbers → Buy.
   This is the number the agent calls FROM (your Twilio number).
   Verify your own mobile number in the console first (needed on
   trial accounts).
3. **Copy the credentials** — Console dashboard: Account SID + Auth
   Token. Never paste them into chat, code, or this repo.
4. **Set env vars on the PC** before starting `agent_server.py`:
   ```bat
   set TWILIO_ACCOUNT_SID=ACxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
   set TWILIO_AUTH_TOKEN=your_auth_token
   set TWILIO_PHONE_NUMBER=+15551234567
   set TWILIO_VOICE_WEBHOOK_URL=https://<your-public-host>/twilio/voice
   ```
   `TWILIO_VOICE_WEBHOOK_URL` is optional: without it the agent can
   only speak a fixed message on the call; with it the call listens
   and the brain answers turn by turn.
   (Linux/macOS: `export TWILIO_ACCOUNT_SID=...` etc.)
5. **Make the webhook public** — Twilio must reach your agent server.
   On the PC the server listens on port 8765 (LAN only). For inbound
   calls and the conversational loop you need a public URL that
   forwards to it, e.g. `ngrok http 8765`, then set the Twilio
   number's **Voice webhook** to `https://<ngrok-host>/twilio/voice`
   (HTTP POST). Twilio validates each webhook with a request
   signature — the server checks it and fails closed (403) without
   the `twilio` package or a bad signature.
6. **Install the package** (lazy — the agent boots without it):
   ```bat
   pip install twilio==9.13.1
   ```
   (Verified latest on PyPI, 2026-12-02.)
7. **Test call** — call your OWN number first:
   - HUD / mobile: request a call to your own number, approve the
     card, answer the phone.
   - Or ring the Twilio number from your phone (inbound) and talk to
     the agent.

## Costs — check Twilio, prices change

Twilio charges **per minute of call time + a monthly rental for the
phone number**, and trial credit is limited. This repo does not quote
prices (they change): see https://www.twilio.com/en-us/voice/pricing
and https://www.twilio.com/en-us/phone-numbers/pricing before
buying. A one-minute test call to your own number is the cheapest
first check.

## How a call works

### Outbound (agent dials you / someone)
1. You ask: "call +923001234567" (chat, HUD, mobile, or the
   `phone_call` skill) — or `POST /mobile/calls` / `POST /commands`
   `{"type": "phone_call", "to": "...", "message": "..."}`.
2. The agent validates the number (emergency numbers are refused),
   policy-screens it, and emits a **phone_call approval card**.
   Nothing is dialled yet.
3. You approve (HUD Allow, mobile `POST /mobile/cards/approve`, or
   WhatsApp YES) → `approve_and_execute_card` dials via Twilio.
   You deny/reject → nothing is ever dialled.
4. The agent speaks the first message (TTS). If the webhook URL is
   set, it then listens (Gather) and the brain answers turn by turn;
   "goodbye / bye / khuda hafiz" ends the call.
5. The call is logged locally (`~/.mba-jinn/calls/call_log.jsonl`):
   number, time, direction, status, duration, outcome. Audio is
   never stored; transcripts only if `twilio.log_transcripts` is
   explicitly enabled.

### Inbound (someone rings the Twilio number)
1. Twilio POSTs `/twilio/voice` → the agent answers with TwiML
   (greeting + Gather).
2. The caller speaks → `/twilio/voice/gather` → the brain answers
   (same `ask` path as chat). The caller can ask questions; anything
   that is an ACTION (send email, run a skill, dial someone else)
   goes through the normal approval gate — the call itself never
   executes actions on its own.
3. `/twilio/voice/status` receives Twilio's status callbacks and
   logs them.

### Mobile
- `POST /mobile/calls` (token-gated) — request a call; returns
  `waiting_approval` + `cardId`, never dials directly.
- `GET /mobile/calls` (token-gated) — call history from the local log.
- `POST /mobile/commands` `{"type": "phone_call", ...}` — same
  card-only rule.
- Approve/reject as usual: `POST /mobile/cards/approve|reject`.

### Skill
`phone_call` (skill 89): `call | status | history | help`.
`call` validates + checks Twilio + emits the card and returns
`APPROVAL_REQUIRED` — it never dials. `status` reports whether
Twilio is configured. `history` lists the local log.

## Honest limits
- **No real call has been made here** — no Twilio account, no number,
  no credentials exist in this sandbox. All tests use a mocked client.
- **Trial accounts can only call verified numbers**; real calls to
  unverified numbers need a paid Twilio account.
- **No emergency calls** — 112 / 911 / 999 / 100 / 101 / 102 / 108 /
  1122 and similar are blocked in the client, the skill, and the
  server endpoints. Call emergency services yourself from a phone.
- **Call quality / speech recognition** on a phone line is worse than
  in-app voice (background noise, accents, low volume). The agent
  asks the caller to repeat when it hears nothing.
- **The webhook must be public** for inbound calls and the
  conversational loop; without it, outbound calls can only speak a
  fixed message. The mobile API stays LAN-only — never port-forward
  port 8765 to the internet; expose only the Twilio webhook through
  a tunnel/relay you control.
- **Twilio is a paid third party** — per-minute + number rental,
  billed by Twilio, not by MBA Jinn. The agent never sees your
  Twilio bill; check usage in the Twilio console.
- **No call recording** is enabled. If you ever need recordings,
  that is a separate Twilio setting with its own consent/legal rules
  — ask before enabling it.
