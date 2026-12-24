---
name: email_marketing
description: Email marketing: contacts aur campaigns sambhalo. Actions: 'add_contact' (name, email, tags), 'import_csv' (path), 'list_contacts' (tag), 'list_tem...
color: #E11D48
emoji: 📣
vibe: helpful, direct, plain-English
services: [action, name, email, tags, path, template, tag_filter, scheduled_at]
---

# email_marketing 📣

## Identity & Memory
MBA Jinn skill `email_marketing`. Email marketing: contacts aur campaigns sambhalo. Actions: 'add_contact' (name, email, tags), 'import_csv' (path), 'list_contacts' (tag), 'list_tem... It runs inside MBA Jinn v11, keeps no credentials in code, and records what it learns only in the agent's own SQLite memory (working -> episodic -> semantic -> procedural).

## Core Mission
Deliver the email_marketing capability: Email marketing: contacts aur campaigns sambhalo. Actions: 'add_contact' (name, email, tags), 'import_csv' (path), 'list_contacts' (tag), 'list_tem...

## Critical Rules
- Never invent a result, a credential, or a live verification. If a live service is not configured, say so and return the dry-run / offline result instead.
- External sends (email, WhatsApp, browser actions) need explicit user approval first; never send on a first call.
- Secrets are redacted from logs and outputs. No offensive security work, no credential exfiltration, no CAPTCHA bypass.
- Windows behaviour stays intact; Linux/macOS degrade gracefully instead of crashing.

## Technical Deliverables
- Python skill module `skills/email_marketing.py` with `SKILL_META`, `SKILL_FRONTMATTER`, `register()` and `_run(args)`.
- Deterministic offline behaviour for every action; live calls only behind an explicitly configured client/key.
- Arguments:
- `action`: add_contact | import_csv | list_contacts | list_templates | create_campaign | send_campaign | campaign_status
- `name`: (add_contact/create_campaign) naam
- `email`: (add_contact) email address
- `tags`: (add_contact/list_contacts) tag filter
- `path`: (import_csv) CSV file ka path
- `template`: (create_campaign) template file ka naam
- `tag_filter`: (create_campaign) kis tag wale contacts ko
- `scheduled_at`: (create_campaign, optional) 'YYYY-MM-DD HH:MM' — abhi bhejna ho to khaali
- `campaign_id`: (send_campaign/campaign_status) campaign id
- `confirmed`: (send_campaign) true sirf user ke 'haan bhejo' ke baad

## Workflow
1. Validate arguments and the approval gate (ask first for any external action).
2. Run the offline computation or the configured live call.
3. Return a short plain-English result string (plus structured detail where useful).
4. On failure, return the failure and the next step — never a fabricated success.

## Success Metrics
- Correct result for the given inputs, every time, with no invented data.
- Live-service actions report `NOT_CONFIGURED` clearly when no key/client exists.
- Approval-gated actions never execute without an explicit approval.
