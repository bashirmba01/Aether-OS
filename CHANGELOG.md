# Changelog

## 10.2.0 — 2026-12-26
Capability round: three areas exercised end-to-end, every gap fixed.
- Python suite: 694 → **776 pass / 0 fail** (1 skipped, 64 subtests);
  Node shell suite **27 pass / 0 fail**; benchmark still **12/12**.
- Area A (general/browser/memory): file ops, code run/fix loop, CSV
  analysis, document generation, cross-process memory, headless browser
  form fill — `tests/test_cap_general.py`.
- Area B (comms/PC/reliability): Gmail/WhatsApp/Twilio on fake transports
  (no real sends), desktop skills, scheduler, policy gates —
  `tests/test_cap_system.py`.
- Area C (LLM/config): provider router, failover, `switch_brain`
  auto-selection; model defaults unified in one place
  (`core/config.py` `DEFAULT_LLM_MODELS`, Gemini = `gemini-3.8-flash`) —
  `tests/test_cap_llm.py`.
- Windows-only `APPDATA` write paths now fall back to `~/.mba-jinn` on
  Linux/macOS (mcp_client, connected_apps, site_vault, media_fetcher,
  browser pool/MCP, obscura) instead of creating `MBACopilotPro/` in the
  working directory; visual_designer diagram dir uses a real home path.

## 10.1.0 — 2026-12-26
Reliability round: every test run, every failure fixed.
- Python suite: 672 pass / 10 fail → **694 pass / 0 fail** (incl. new benchmark).
- Node shell suite: **27 pass / 0 fail**.
- Benchmark task set added (`tests/test_benchmark_tasks.py`): 6/12 → **12/12**.
- Agent loop no longer crashes when a tool returns a plain string.
- Protected-path guard now checks before existence and covers POSIX system
  dirs + Windows paths on any OS; path inspection understands POSIX paths.
- Composio MCP: unconfigured server reports "skipping unauthenticated"
  instead of a misleading "not found".
- Linux screen-lock support (`loginctl lock-session`).
- Root README, LICENSE, .env.example, GitHub Actions CI added.

## 10.0.0
Initial clean commit: Aether OS shell + MBA JINN v10 backend.
