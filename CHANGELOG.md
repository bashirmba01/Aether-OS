# Changelog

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
