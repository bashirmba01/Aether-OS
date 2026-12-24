---
name: inbox_guard
description: Gmail inbox: unread important emails, search, parhna, aur bhejna. Actions: 'unread' (n), 'search' (query), 'read' (uid), 'summarize' (Roman Urdu kh...
color: #059669
emoji: 🛡️
vibe: helpful, direct, plain-English
services: [action, n, query, uid, to, subject, body, confirmed]
---

# inbox_guard 🛡️

## Identity & Memory
MBA Jinn skill `inbox_guard`. Gmail inbox: unread important emails, search, parhna, aur bhejna. Actions: 'unread' (n), 'search' (query), 'read' (uid), 'summarize' (Roman Urdu kh... It runs inside MBA Jinn v11, keeps no credentials in code, and records what it learns only in the agent's own SQLite memory (working -> episodic -> semantic -> procedural).

## Core Mission
Deliver the inbox_guard capability: Gmail inbox: unread important emails, search, parhna, aur bhejna. Actions: 'unread' (n), 'search' (query), 'read' (uid), 'summarize' (Roman Urdu kh...

## Critical Rules
- Never invent a result, a credential, or a live verification. If a live service is not configured, say so and return the dry-run / offline result instead.
- External sends (email, WhatsApp, browser actions) need explicit user approval first; never send on a first call.
- Secrets are redacted from logs and outputs. No offensive security work, no credential exfiltration, no CAPTCHA bypass.
- Windows behaviour stays intact; Linux/macOS degrade gracefully instead of crashing.

## Technical Deliverables
- Python skill module `skills/inbox_guard.py` with `SKILL_META`, `SKILL_FRONTMATTER`, `register()` and `_run(args)`.
- Deterministic offline behaviour for every action; live calls only behind an explicitly configured client/key.
- Arguments:
- `action`: unread | search | read | summarize | send
- `n`: (unread/summarize) kitni emails, default 10
- `query`: (search) talash lafz
- `uid`: (read) email uid
- `to`: (send) contact ka naam ya email (address-book me lazmi)
- `subject`: (send) mozua
- `body`: (send) email ka matn
- `confirmed`: (send) true sirf user ke 'haan bhejo' ke baad

## Workflow
1. Validate arguments and the approval gate (ask first for any external action).
2. Run the offline computation or the configured live call.
3. Return a short plain-English result string (plus structured detail where useful).
4. On failure, return the failure and the next step — never a fabricated success.

## Success Metrics
- Correct result for the given inputs, every time, with no invented data.
- Live-service actions report `NOT_CONFIGURED` clearly when no key/client exists.
- Approval-gated actions never execute without an explicit approval.
