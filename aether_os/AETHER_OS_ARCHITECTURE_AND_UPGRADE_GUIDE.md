# Aether OS + MBA-Jinn — Complete Architecture, Known Issues & Next-Gen UI Prompt Guide

> **Last Verified:** 2026-12-03 | **Status:** Unified Dual-Repo Desktop AI Agent (Electron + WebGL2 + Gemini 3.8 Live Mouth + Python Agent Engine)

---

## 1. Exact Workspace Folder Paths

| Component | Exact Path on Disk | Role |
|---|---|---|
| **Frontend / Desktop Shell (`Aether OS`)** | `D:\school\ai agent\aether_os` | Electron app, WebGL2 hologram, Live Gemini 3.8 Urdu/Pashto/EN audio engine, Control Deck HUD, DPAPI key bridge |
| **Backend / AI Core (`MBA-Jinn`)** | `D:\school\ai agent\mba-jinn-v10\mba-jinn-v10` | Python HTTP API (`127.0.0.1:8765`), multi-provider LLM router, 89 skills (244 abilities), Hybrid FTS5 + semantic memory, policy guardrails, Gmail/Twilio/WhatsApp integrations |
| **Python Virtual Env** | `D:\school\ai agent\mba-jinn-v10\mba-jinn-v10\venv\Scripts\python.exe` | Pre-installed dependencies (`requests`, `pyyaml`, `twilio`, `google-api-python-client`, `google-auth-oauthlib`, etc.) |
| **Quick Launcher** | `D:\school\ai agent\aether_os\LAUNCH-AETHER-OS.bat` | Launches Electron + auto-starts backend server |
| **Electron Runtime Binary** | `D:\school\pharmigo_cloud_web\node_modules\electron\dist\electron.exe` | Referenced by `aether_os\package.json` and `LAUNCH-AETHER-OS.bat` |

---

## 2. Folder & File Structure

### A. Frontend (`D:\school\ai agent\aether_os`)
```text
D:\school\ai agent\aether_os\
├── LAUNCH-AETHER-OS.bat         # Windows launcher
├── package.json                 # Electron entry ("electron/main.js") & Node test script
├── AETHER_OS_ARCHITECTURE_AND_UPGRADE_GUIDE.md
├── electron\
│   ├── main.js                  # Window frame, 5s backend watchdog, /health probe, IPC bridge, LiveMouth wiring
│   ├── preload.js               # Exposes window.aetherAPI safely to renderer
│   ├── gemini-live.js           # LiveMouthClient + Gemini 3.8 Live WebSocket setup (Urdu/Pashto/EN Lahja)
│   └── key-bridge.js            # Windows DPAPI encrypted vault for Gemini/OpenRouter/Composio keys + 64-hex token
├── renderer\
│   ├── index.html               # Fullscreen HUD stage, orbital ring, reticle (#emotion-label), Control Deck tabs
│   ├── styles.css               # Obsidian sci-fi dark styling, glowing glass pills, animations
│   ├── app.js                   # State loop, Core Matrix HUD fibers, Orbital Ring LEDs, Agents/Twilio/Gmail UI
│   ├── hologram-engine.js       # WebGL2 parametric particle bust (MIRA/APEX/CORE) + aura themes (795 lines)
│   └── audio-engine.js          # WebAudio PCM streaming, playback rate, browser TTS fallback
└── tests\
    └── aether-os.test.js        # 5 Node assertions (contract keys, LiveMouth, watchdog, Twilio/Gmail wiring)
```

### B. Backend (`D:\school\ai agent\mba-jinn-v10\mba-jinn-v10`)
```text
D:\school\ai agent\mba-jinn-v10\mba-jinn-v10\
├── agent_server.py              # _QueuedThreadingHTTPServer (127.0.0.1:8765, queue=64, daemon_threads=True, MBA_PORT override)
├── agent_api.py                 # ask_agent, run_autonomous_work_task, Gemini auto-routing, cross-session memory
├── main.py                      # Unified tool & skill registry builder (uncapped skills + MCP presets)
├── config.yaml                  # LLM providers, license public key, Gmail OAuth, WhatsApp Cloud, Twilio, Obscura, Emotion, Mobile
├── requirements.txt             # Python dependencies
├── CALLING.md / MOBILE_API.md   # Twilio calling + mobile API runbooks
├── core\                        # 73 Python modules:
│   ├── llm.py                   # BaseLLM, OllamaLLM, OpenAICompatibleLLM, AnthropicLLM, native chat_with_tools(), Gemini failover, _resolve_tool_name()
│   ├── agent.py                 # Multi-step tool execution loop + verification gates
│   ├── policy.py                # Safe shell allowlist, action screening, PilotTaskManager (threading.RLock)
│   ├── harness.py               # Thread JSONL logs, COMMAND_SCHEMAS, validate_command(), build_health_payload()
│   ├── security.py              # Injection/secret scanners, token checks
│   ├── memory.py                # FTS5 + tiered consolidation + jinn:// URIs + working turns
│   ├── action_cards.py          # Approval gate for external side effects (Gmail, WhatsApp, phone_call)
│   ├── gmail_oauth.py           # Official Google API OAuth 2.0 client (read/send/labels)
│   ├── twilio_calling.py        # Twilio Voice outbound/inbound + emergency-number hard block + TwiML Gather
│   ├── whatsapp.py              # WhatsApp Desktop call/send/read automation + legacy bridge client
│   ├── whatsapp_cloud.py        # Official Meta Graph API WhatsApp Cloud client
│   ├── munshi.py                # Intent-first Auto-Munshi shop responder
│   ├── emotion.py / pc_context.py / vision.py / voice_pipeline.py
│   ├── skills.py / skill_router.py / desktop_skills.py / agents_studio.py / obscura_browser.py
│   └── license_check.py         # RSA Ed25519 license validator (intact)
├── skills\                      # 89 Python skill wrappers + 89 matching Markdown skill briefs (.md)
├── whatsapp-bridge\             # Optional Node whatsapp-web.js QR bridge (legacy opt-in)
└── tests\                       # 50 Python test suites (606 tests)
```

---

## 3. UI Design Style Terminology (From Your Reference Video)

If you want **Warp AI** (or any AI coding/design agent) to recreate and evolve the exact aesthetic shown in your reference video, use these exact design & shader keywords:

1. **Overall Paradigm:** **Sci-Fi Diegetic FUI (Fantasy User Interface) & Jarvis-Style Holographic OS** on a deep obsidian void (`#040710`–`#080d1a`) with razor-thin `1px` neon strokes, corner crop-bracket reticles (`┌ ┐ └ ┘`), and tracked-out spaced monospace micro-labels (`01 MIRA`, `02 CAD VIEWER`, `ASSEMBLING... 93%`).
2. **Hero Centerpiece Mode 1 — Topographic Contour Hologram + Thermal Plasma Core:**
   - Stacked horizontal **3D contour-line wireframe rings/slices** sculpting a realistic human head, neck, collarbones, and shoulders.
   - **Dual-Temperature Shader Palette:** Crisp neon cyan/electric-blue **Fresnel rim glow** + dispersing orbital stardust particles around the silhouette, paired with a warm amber/solar-orange **internal volumetric plasma core** glowing from inside the face & chest solar plexus, connected by branching **luminous neural circuit veins** up the neck.
   - Dynamic assembly dissolve/materialize reveal effect (`ASSEMBLING... 0–100%`) driven by a GLSL noise/height threshold uniform.
3. **Hero Centerpiece Mode 2 — Concentric Audio-Reactive Reactor Core + Luminous Spline Filaments:**
   - Flowing **multi-strand Bezier light waves** sweeping across the background canvas.
   - Pulsing concentric circular reticle rings with **symmetrical live audio-FFT equalizer bars** inside the inner iris (`STANDBY`, `LISTENING`, `SPEAKING`), surrounded by compact **glassmorphic pill nodes** tethered radially.
4. **Tool Output Layer — Floating Holographic Canvas Cards & 3D CAD Viewport:**
   - Instead of hiding everything inside one right drawer, tool results appear as **neon-halo bordered floating glass workspaces** directly on stage (`DESIGN RESULT` with inline pill chips like *Remove BG*, *Enhance*, *Resize*, prompt bar, and `+ SAVE`), OR an interactive **3D Wireframe CAD / Blueprint Grid Viewport** for engineering/code/3D objects.

---

## 4. Known Issues, Caveats & Gaps Currently in the System

Below are real verified technical items to address or polish next:

1. **Stale Port `8765` Detection in Watchdog (`electron/main.js`):**
   - `probeBackendHealth()` currently falls back to `/remote/health` if `/health` fails. If an older pre-merge Python `agent_server.py` happens to be left running on `127.0.0.1:8765`, Electron treats `/remote/health` as healthy and stays attached to the old process (missing `/health`, `/gmail/status`, `/twilio/status`, `/commands`, and new skills).
   - **Fix needed:** Require `/health` (`ok === true && version === "v11"`) or inspect backend process/version mismatch and prompt or restart cleanly.
2. **External Electron Binary Coupling (`package.json` & `LAUNCH-AETHER-OS.bat`):**
   - `aether_os` currently launches Electron from `D:\school\pharmigo_cloud_web\node_modules\electron\dist\electron.exe` instead of a self-contained `D:\school\ai agent\aether_os\node_modules`. Moving/deleting `pharmigo_cloud_web` would break launching.
3. **Hologram Engine Visual Ceiling (`renderer/hologram-engine.js`):**
   - Current WebGL2 renderer draws a procedural dot lattice (`evalBustPoint`). It does **not yet have**:
     - Horizontal **topographic contour line slices + thermal amber inner core + neck neural veins + `ASSEMBLING... %` materialize animation**,
     - Interactive **3D CAD / GLTF / STL / Blueprint Wireframe Viewer**,
     - Smooth **real-time WebAudio `AnalyserNode` FFT bar ring** feeding both voice mic and Gemini playback amplitude into the center Reactor Core.
4. **Sidebar-Only Tool Output vs. Floating Stage Canvas Cards:**
   - Generated images, code diffs, email drafts, and design previews currently go into chat cards or the right-hand Control Deck drawer rather than **floating holographic canvas windows** on the main stage with quick-edit pills (`Remove BG`, `Enhance`, `Approve & Send`, `Save`).
5. **Polling Instead of Live SSE Push:**
   - `agent_server.py` exposes `GET /events` (SSE), while `renderer/app.js` still polls `/system/telemetry`, `/ui/feed`, `/work/tasks`, and `/twilio/status` on intervals rather than subscribing to live SSE state/emotion/progress events.
6. **Minor Hardcoded UI Text (`renderer/index.html`):**
   - Fallback text in the Skills orbital label & Control Deck tab (`lines 48, 200`) still says `208+ Skills` until backend hydration updates the orbital node (`244+ SKILLS`).
7. **Unconfigured External Channel Credentials (Expected User Setup):**
   - **Gmail OAuth 2.0:** Requires user's Google Cloud `credentials.json` (`GMAIL_OAUTH_CLIENT_SECRETS` / `config.yaml` `gmail.oauth.client_secrets_file`).
   - **Twilio Voice Calling:** Requires `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_PHONE_NUMBER` (+ `TWILIO_VOICE_WEBHOOK_URL` via `ngrok` for two-way live conversation).
   - **WhatsApp Cloud API:** Requires `WHATSAPP_CLOUD_PHONE_NUMBER_ID` & `WHATSAPP_CLOUD_TOKEN` for official API messaging (WhatsApp Desktop works out-of-the-box for calls/chat when Desktop app is open).
   - **Device Keys Route (`/v1/device-keys`):** Currently returns `"unavailable"` stub (`agent_server.py:1474`).

---

## 5. Advanced Upgrade Roadmap (Making It Even Stronger)

1. **Dual-Engine Three.js / Custom GLSL Hologram Stage:**
   - Add two selectable volumetric shaders on `#holo-canvas`:
     - **Thermal Contour Bust Shader:** Horizontal contour wireframe slices + cyan Fresnel rim + warm amber sub-surface plasma core + neck circuit veins + `ASSEMBLING... %` boot dissolve.
     - **Reactor Waveform Core + CAD Blueprint Mode:** Swirling Bezier light waves, radial FFT audio visualizer, and Three.js OrbitControls `.stl`/`.glb`/`.obj` or procedural 3D wireframe CAD inspection (`02 CAD VIEWER`).
2. **Floating Holographic Tool Canvases (Multi-Window FUI):**
   - Render generated images, email composes, code editors, call monitors, and CAD models in draggable neon-framed stage cards with contextual action chips (inspired by the `DESIGN RESULT` card) that call existing backend skills & approval cards (`/cards/approve`, `/commands`, `/work/task`).
3. **Full Real-Time Event Bus (`/events` SSE → Electron IPC → HUD):**
   - Stream backend `emotion`, `task_progress`, `tool_step`, `card_created`, and `twilio_call_status` events over `/events` directly to `app.js` instead of timer polling.
4. **Live Bi-Directional Mic ↔ Reactor Core FFT:**
   - Connect Electron WebAudio `AnalyserNode` (input mic + Gemini `LiveMouthClient` output PCM) directly into GLSL shader uniforms (`uBass`, `uMid`, `uSpeechEnergy`, `uEmotionColor`) for true zero-lag lip/energy/wave synchronization.
5. **Self-Contained Packaging:**
   - Install `electron` + `three` directly inside `D:\school\ai agent\aether_os\package.json` (`npm install`) so the app is completely portable.

---

## 6. Copy-Paste Master Prompt for Warp AI

> **How to use:** Open Warp AI in `D:\school\ai agent\aether_os` (and grant access to `D:\school\ai agent\mba-jinn-v10\mba-jinn-v10`), attach `AETHER_OS_ARCHITECTURE_AND_UPGRADE_GUIDE.md`, and paste this exact prompt:

```text
You are upgrading an existing Windows Desktop AI Agent Workstation across two connected directories:
1. Frontend (Electron + WebGL2 + Gemini 3.8 Live Audio): D:\school\ai agent\aether_os
2. Backend (Python HTTP Server on 127.0.0.1:8765, 89 skills / 244 abilities): D:\school\ai agent\mba-jinn-v10\mba-jinn-v10

Read D:\school\ai agent\aether_os\AETHER_OS_ARCHITECTURE_AND_UPGRADE_GUIDE.md first to understand every existing endpoint, IPC channel, and test suite.

DO NOT break existing core functionality:
- Keep Gemini 3.8 LiveMouthClient (Urdu/Pashto/English regional accents + electron/gemini-live.js).
- Keep DPAPI encrypted key storage (electron/key-bridge.js) and RSA license checks (core/license_check.py).
- Keep all existing backend endpoints (/health, /events, /ask, /work/task, /commands, /gmail/status, /gmail/oauth/connect, /twilio/status, /twilio/call, /whatsapp/*, /agents/*, /abilities) and keep all 606 Python tests + 5 Node tests passing.

UPGRADE GOALS (Sci-Fi Diegetic FUI + Volumetric Thermal Contour Hologram + Floating Workspaces):

1. Next-Gen Volumetric Hologram Engine (renderer/hologram-engine.js):
   - Upgrade from basic dot lattice to a high-precision Three.js / WebGL2 custom GLSL shader supporting 3 selectable stage modes cleanly:
     a) "Thermal Contour Bust": Anatomical human bust (head, ears, jawline, neck, collarbones, shoulders) rendered with horizontal topographic contour wireframe slices, electric cyan Fresnel edge rim particles + dispersing stardust, a warm amber/gold internal sub-surface thermal core in the face and chest center, glowing branching neural veins along the neck, and an "ASSEMBLING... XX%" boot reveal animation. Keep MIRA (Female), APEX (Male), CORE 0, and custom portrait photo upload working seamlessly.
     b) "Reactor Core HUD": Concentric neon radar/reactor rings, flowing luminous Bezier background spline waves, and a real-time symmetrical radial FFT audio waveform inside the center iris driven by mic input and LiveMouth PCM output (STANDBY / LISTENING / SPEAKING / THINKING).
     c) "02 CAD / Blueprint Viewer": Corner-bracketed dark blueprint grid viewport capable of inspecting interactive 3D wireframe objects / procedural CAD / previewing spatial geometry when design or engineering tools run.

2. Floating Holographic Workspace Cards (renderer/index.html, styles.css, app.js):
   - Keep the Control Deck drawer for full settings, but when the assistant generates an image, visual design, code snippet, email draft, or call card, render a draggable, neon-bordered floating holographic canvas card directly on the stage (similar to a "DESIGN RESULT" studio overlay) with quick-action chips (e.g., Enhance / Remove BG / Edit / Approve / Send / Save) and an inline prompt refinement box wired to /work/task and /cards/approve.

3. Live Architecture Fixes & Polish:
   - Fix electron/main.js watchdog probeBackendHealth() so it validates GET /health (and detects if a stale pre-v11 Python process is holding port 8765) instead of silently accepting legacy /remote/health.
   - Replace polling in renderer/app.js with an EventSource/IPC stream backed by agent_server.py GET /events SSE for instant emotion (#emotion-label), task progress, and call/email status updates, while keeping telemetry polling as lightweight fallback.
   - Update hardcoded "208+ Skills" labels in renderer/index.html to dynamically bind total abilities (244+).
   - Install electron (and three if used) locally in D:\school\ai agent\aether_os or keep LAUNCH-AETHER-OS.bat fallback-safe so there is no brittle external dependency on another folder.

4. Verification Requirement:
   - After every edit, run:
     - node --test tests/aether-os.test.js (and node --check on all JS files)
     - python -m unittest discover -s tests (in D:\school\ai agent\mba-jinn-v10\mba-jinn-v10\venv\Scripts\python.exe)
     - Headless Chromium / Playwright screenshot & zero-console-error verification at 1440x900 across MIRA bust, Reactor Core, Floating Canvas Card, CAD Viewer, and Control Deck views.
```
