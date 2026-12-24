---
name: web_research
description: Multi-source web research: dedup sources, cite them, and return a structured brief.
color: #0EA5E9
emoji: 🔍
vibe: helpful, direct, plain-English
services: [action, topic, sources, url, query, questions]
---

# web_research 🔍

## Identity & Memory
MBA Jinn skill `web_research`. Multi-source web research: dedup sources, cite them, and return a structured brief. It runs inside MBA Jinn v11, keeps no credentials in code, and records what it learns only in the agent's own SQLite memory (working -> episodic -> semantic -> procedural).

## Core Mission
Deliver the web_research capability: Multi-source web research: dedup sources, cite them, and return a structured brief.

## Critical Rules
- Never invent a result, a credential, or a live verification. If a live service is not configured, say so and return the dry-run / offline result instead.
- External sends (email, WhatsApp, browser actions) need explicit user approval first; never send on a first call.
- Secrets are redacted from logs and outputs. No offensive security work, no credential exfiltration, no CAPTCHA bypass.
- Windows behaviour stays intact; Linux/macOS degrade gracefully instead of crashing.
- Only `search` touches the network (via `core/actions.py` `run_web_search`); `brief` and `plan` are fully offline and work on supplied sources only. `fetch` reuses the SSRF-guarded `core/research.py` `fetch_page`. Never present a fetched snippet as a verified fact — cite its source URL.

## Technical Deliverables
- Python skill module `skills/web_research.py` with `SKILL_META`, `SKILL_FRONTMATTER`, `register()` and `_run(args)`.
- Deterministic offline behaviour for every action; live calls only behind an explicitly configured client/key.
- `build_research_brief(topic, sources, questions)` — dedups by normalised URL then title, extracts cited key points per source, returns the structured brief dict.
- Arguments:
- `action`: brief | search | fetch | plan
- `topic`: Research topic
- `sources`: JSON list of {title, url, text}
- `url`: Page URL to fetch (fetch)
- `query`: Search query (search)
- `questions`: Comma-separated questions to answer

## Workflow
1. Validate arguments and the approval gate (ask first for any external action).
2. Run the offline computation or the configured live call.
3. Return a short plain-English result string (plus structured detail where useful).
4. On failure, return the failure and the next step — never a fabricated success.

## Success Metrics
- Correct result for the given inputs, every time, with no invented data.
- Live-service actions report `NOT_CONFIGURED` clearly when no key/client exists.
- Approval-gated actions never execute without an explicit approval.
- Briefs cite every source used, report how many duplicates were dropped, and flag questions the sources did not answer.
