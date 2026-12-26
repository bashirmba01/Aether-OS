# Aether OS + MBA JINN v10

**Bashir's own AI agent** — a holographic Electron desktop shell (Aether OS)
on top of a full Python agent backend (MBA JINN v10) that plans, uses tools,
verifies its own work, and remembers. Urdu / Roman Urdu / Pashto / English.

## What it can do

- **Autonomous goal loop** (`core/agent.py`): plan → act → observe → verify,
  with repeat-call guard, step timeouts, error recovery and run logs.
- **89 loadable skills** (`skills/`, verified by test) + abilities registry
  (127 abilities without external context; more with desktop/MCP connected).
- **Multi-provider LLM router**: Ollama (offline default), Groq, Gemini,
  OpenAI, Anthropic, OpenRouter — your keys, never committed.
- **Memory**: FTS5 + semantic recall, persistent across restarts.
- **Safety first**: policy gates, approval action-cards, SSRF guard,
  protected-path guards, license check, kill switch.
- **Channels**: voice (Gemini Live), WhatsApp bridge, Gmail, Twilio calls,
  browser pool, MCP client, desktop pilot (Windows).
- **Aether OS shell**: WebGL hologram HUD, wake listener, DPAPI key vault.

## Layout

| Path | What |
|---|---|
| `aether_os/` | Electron shell (HUD, voice, key bridge) + Node tests |
| `mba-jinn-v10/mba-jinn-v10/` | Python agent backend (core, skills, tests) |

## Quick start (backend)

```bash
cd mba-jinn-v10/mba-jinn-v10
python -m venv venv && source venv/bin/activate   # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp config.safe.example.yaml config.yaml            # add your own keys, or use Ollama offline
python main.py --text
```

Windows one-click: `setup_windows.bat`, then `1-START-AGENT.bat`.
Shell: `cd aether_os && npm ci && npm start` (Windows recommended for DPAPI/desktop features).

## Tests & benchmark

```bash
cd mba-jinn-v10/mba-jinn-v10 && python -m pytest tests/ -q   # 694 tests
cd aether_os && npm test                                      # 27 tests
```

`tests/test_benchmark_tasks.py` is the task-completion benchmark
(12 representative tasks, mock LLM, no keys needed): file ops, multi-step
chains, error recovery, memory, skills loading, SSRF guard.

## Honest status

- Backend + shell logic: test-verified on Linux (2026-12-26).
- Electron GUI, DPAPI vault, WhatsApp-desktop UIA, desktop pilot and the
  computer-use runner (`engine_computer/`, not in this repo) are
  Windows-side and not verified on Linux.
- Live-LLM task quality depends on the provider/model you configure.

## License

MIT — see `LICENSE`. (c) 2026 Bashir (bashirmba01).
