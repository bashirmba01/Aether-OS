# MBA Jinn v11 — Mobile API (Phase 3 backend)

The agent server (`mba-jinn/agent_server.py`, port 8765) exposes a small
mobile API on top of the same harness as the desktop HUD. It is for
Qareeb's own phone / a simple mobile app on his own LAN. It is NOT a
public API and there is no cloud relay.

## Auth — disabled by default

Set a token on the PC before starting the server:

```bat
set MBA_JINN_MOBILE_TOKEN=<a-long-random-token>
python agent_server.py
```

- Every `/mobile/*` request must carry it as header
  `x-mba-mobile-token: <token>` or query `?token=<token>`.
- **Empty / unset token = remote disabled** (all `/mobile/*` return 401).
- This token is separate from the desktop voice token
  (`MBA_VOICE_TOKEN`). Rotate it by restarting the server with a new one.
- Use plain HTTP only on a trusted LAN / VPN. Do not port-forward 8765
  to the internet — the token is a shared secret, not a login system.

## Endpoints

| Method | Path | What it does |
|---|---|---|
| GET | `/mobile/health` | Same payload as `GET /health` (provider, skills, LLM, uptime). |
| GET | `/mobile/events` | SSE stream: `connected`, then an `emotion` event, then a `heartbeat` every 15s. Same single-stream pattern as `GET /events`. |
| GET | `/mobile/cards` | HUD feed: brain state + approval cards (`waiting_approval` etc.). |
| GET | `/mobile/emotion` | Current emotion state + palette. |
| POST | `/mobile/calls` | Request a real phone call (Twilio Voice). **Card only** — returns `waiting_approval` + `cardId`; approve to dial, reject to cancel. Body: `{"to": "+923001234567", "message": "..."}`. |
| GET | `/mobile/calls` | Call history from the local log (numbers, times, outcome only). |
| POST | `/mobile/commands` | Typed commands (subset — see below). |
| POST | `/mobile/cards/approve` | `{"cardId": "..."}` — executes the card's action. |
| POST | `/mobile/cards/reject` | `{"cardId": "...", "reason": "..."}` — cancels; never executes. |

## POST /mobile/commands — typed commands

Body is JSON: `{"type": "...", ...fields}`. Validated the same way as
`POST /commands` (`core/harness.validate_command`).

| type | Fields | Behaviour |
|---|---|---|
| `ask` | `text` | Ask the brain; returns `{"reply": ...}`. |
| `health` | — | Health payload. |
| `send_email` | `to`, `subject`, `body` | **Card only** — returns `waiting_approval` + `cardId`. Nothing is sent until the card is approved. |
| `send_whatsapp` | `to`, `message` | **Card only** — same rule. |
| `set_emotion` | `emotion` | Sets the HUD presentation emotion (happy / calm / alert / thinking / listening / speaking / error). |
| `camera_capture` | `question?` | Takes ONE camera frame and describes it. Explicit request only — the camera never runs in the background. |
| `pc_context` | — | Local PC-context summary (only if `pc_context` is configured; off by default). |

| `phone_call` | `to`, `message?` | **Card only** — returns `waiting_approval` + `cardId`. Approve to dial (Twilio Voice); nothing is dialled until approved. Emergency numbers refused. |

`work_task`, `stop`, `restart` are NOT on the mobile API — use the
desktop HUD / `POST /commands` for those.

## Real phone calls (Twilio Voice — calling add-on)

WhatsApp cannot make voice calls — real calls go through Twilio Voice
(see `CALLING.md`). From the phone you can request a call
(`POST /mobile/calls`), approve it (`POST /mobile/cards/approve`),
and see history (`GET /mobile/calls`). The agent speaks with TTS on
the call, not as a human, and emergency numbers are blocked.

## WhatsApp approval by reply (separate from the mobile API)

An incoming WhatsApp message can approve a pending card:

- The user replies **YES** (or allow / approve / haan) → the pending card
  is approved and executes. **NO** (deny / reject / nahi) → the card is
  rejected and never executes.
- `send whatsapp to <number>: <message>` in a WhatsApp message creates an
  approval card (nothing sent yet) and asks for YES/NO.
- Voice notes: the voice note is downloaded via the Cloud API, transcribed
  with STT, answered by the brain, and replied to as a voice note where the
  API allows — otherwise as text (see `core/hud_actions.py`).
- Safety: YES/NO approval only works from numbers listed in
  `WHATSAPP_APPROVER_NUMBERS` (comma-separated env var). Empty = nobody
  may approve via WhatsApp. Meta webhook: `POST /whatsapp/webhook`
  (verify with `WHATSAPP_WEBHOOK_VERIFY_TOKEN` on GET).

## Example (curl, on the LAN)

```bash
TOKEN="<your-mobile-token>"
curl -H "x-mba-mobile-token: $TOKEN" http://192.168.1.10:8765/mobile/health
curl -H "x-mba-mobile-token: $TOKEN" -H "Content-Type: application/json" \
  -d '{"type":"ask","text":"what time is it"}' \
  http://192.168.1.10:8765/mobile/commands
```

## Limits (honest)

- No live WhatsApp/Gmail send was tested here — no credentials exist in
  this sandbox. The code paths are covered by tests with injected fakes.
- The camera path needs OpenCV on the PC and was not live-tested here.
- Windows-only behaviour (foreground-window detection, etc.) is not
  proven on Linux; Windows CI is the real gate.
