# MBA JINN v4

**Your own AI assistant — free local defaults, optional cloud power, WhatsApp pairing.**

v1 was 100% offline (Ollama + local voice). **v2 adds pluggable providers**: keep the free local brain, or plug in fast free-tier cloud (Groq, Deepgram) — and when you sell MBA JINN to a customer, they add *their own* paid API keys (OpenAI / Anthropic / Gemini) for best performance. Plus a **WhatsApp bridge**: pair your phone once via QR and chat with MBA JINN from WhatsApp.

MBA JINN is a small, honest AI assistant: it remembers notes/tasks, can open apps, control volume/media, take screenshots, search the web, and run little **skill** plugins you drop into a folder. With default settings everything stays on your machine — nothing is sent to any cloud.

---

## English

### What you need (hardware)

- **Recommended:** 8 GB+ RAM, any modern Windows 10/11 PC. Model `qwen2.5:7b` (~4.7 GB download) runs comfortably.
- **Weak PC?** Use a smaller model instead: `qwen2.5:3b` (~2 GB) or `qwen2.5:1.5b` (~1 GB). Set it in `config.yaml` under `llm.model`. Smaller = faster but a bit less smart.
- **Voice mode** (`--voice`): any working microphone + speakers. CPU-only, no GPU needed.
- First model download is a few GB — download once, then it works fully offline.

### Install (Windows, one click)

1. Double-click **`setup_windows.bat`**. It checks Python, creates a virtual environment, and installs dependencies.
   - No Python? Install 3.10+ from https://www.python.org/downloads/ and tick **"Add python.exe to PATH"**, then re-run the bat file.
2. Install the free local AI brain: https://ollama.com/download/windows — then pull the model (one time):
   ```
   ollama pull qwen2.5:7b
   ```
3. Run it:
   ```
   venv\Scripts\activate
   python main.py --text
   ```

### Install (manual / Linux / macOS)

```
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
# optional, for voice mode:
pip install -r requirements-audio.txt
python main.py --text
```

### Run

| Command | What it does |
|---|---|
| `python main.py --text` | Chat in the terminal. Type `exit` to quit. |
| `python main.py --voice` | Hands-free: say the wake word, speak, hear the reply. Ctrl+C quits. |
| `python main.py --config my.yaml` | Use a different config file. |

Without Ollama running, MBA JINN still works in **simple keyword mode**: try `what time is it`, `tell me a joke`, `add task buy milk`, `note call supplier`, `remember my birthday as 5 May`, `search laptops`.

### Providers (v2): pick your brain and voice

Default = everything local and free. Change `config.yaml` when you want more power. **No keys are ever committed** — put them in `config.yaml` (git-ignored in real use) or as environment variables.

**LLM providers** (`llm.provider`):

| Provider | Cost | Key (env var) | Get a key | Notes |
|---|---|---|---|---|
| `ollama` (default) | Free, offline | none | — | Needs Ollama installed; private; slower on weak PCs |
| `groq` | Free tier | `GROQ_API_KEY` | https://console.groq.com/keys | Very fast; free tier has rate limits (req/min + tokens/day) |
| `gemini` | Free tier / pay | `GEMINI_API_KEY` | https://aistudio.google.com/app/apikey | AI Studio free tier available |
| `openai` | Paid (your key) | `OPENAI_API_KEY` | https://platform.openai.com/api-keys | Best quality; you pay OpenAI |
| `anthropic` | Paid (your key) | `ANTHROPIC_API_KEY` | https://console.anthropic.com/ | Best quality; you pay Anthropic |

```yaml
llm:
  provider: "groq"          # or openai / anthropic / gemini
  groq_model: "llama-3.3-70b-versatile"
  # api_key: "gsk_..."      # or: set GROQ_API_KEY env var (recommended)
```

If you pick a cloud provider but forget the key, MBA JINN tells you exactly where to get it and keeps running in simple keyword mode instead of crashing.

**Voice providers** — speech-to-text (`stt.provider`) and text-to-speech (`tts.provider`):

| Provider | Cost | Key | Notes |
|---|---|---|---|
| `local` (default) | Free, offline | none | faster-whisper + Piper; good, private |
| `deepgram` | Free starter credit, then pay-as-you-go | `DEEPGRAM_API_KEY` (https://console.deepgram.com) | More accurate STT (tolerates Roman Urdu-accented English well), natural TTS voices |
| `groq` | Free tier, fast | `GROQ_API_KEY` (https://console.groq.com — same key as the Groq LLM provider) | Cloud TTS via `api.groq.com/openai/v1/audio/speech`; models `canopylabs/orpheus-v1-english` and `canopylabs/orpheus-arabic-saudi` |

```yaml
stt:
  provider: "deepgram"
  # api_key: "..."   # or: set DEEPGRAM_API_KEY env var
tts:
  provider: "groq"
  # groq_api_key: "..."   # or: set GROQ_API_KEY env var (same key as Groq LLM)
  groq_model: "canopylabs/orpheus-v1-english"
  groq_voice: "troy"
```

**Groq TTS note:** officially Groq TTS supports **English** (`orpheus-v1-english`)
and **Arabic, Saudi dialect** (`orpheus-arabic-saudi`) only. You may *try*
Urdu/Pashto text (Arabic script) on the Arabic model to see how it sounds,
but that is **not officially supported** — results are experimental, so test
it yourself before relying on it. `python main.py --text` still uses Roman
Urdu text replies; Groq TTS simply reads whatever text you give it.

### WhatsApp bridge (v2): chat with MBA JINN from your phone

1. Install Node.js 18+ from https://nodejs.org
2. `cd whatsapp-bridge && npm install`
3. `node bridge.js` — a QR code prints in the terminal (also saved as `qr.png`)
4. On your phone: WhatsApp → **Settings → Linked devices → Link a device** → scan the QR
5. In another terminal: `python main.py --whatsapp-listen` (set `whatsapp.enabled: true` in `config.yaml`)
6. Send your PC's MBA JINN a WhatsApp message — it replies like in `--text` mode.

Pairing is one-time (session saved in `.wwebjs_auth/`). Honest notes: the bridge uses WhatsApp Web automation (unofficial — same style as the original MBA JINN AI app; don't spam or the number can be flagged), and your phone must stay online.

### Video editing (v3): ffmpeg video tools

MBA JINN v4 ships a real ffmpeg video engine — no cloud, no API key. On boot it prints `Video tools: 12 loaded (ffmpeg: found)`.

**Install ffmpeg (one time):**
- Windows: `winget install Gyan.FFmpeg` (or download from https://www.gyan.dev/ffmpeg/builds/ and add it to PATH)
- Linux: `sudo apt install ffmpeg`
- macOS: `brew install ffmpeg`

**Talk to it (text or voice):**
- "JINN, clips jor do" — join clips end-to-end
- "khamoshi kaat do" — cut silent parts out of a video
- "is par voiceover lagao" — lay a voiceover MP3 over the video (background music ducks itself under the voice)
- "vertical banao" — convert to 1080x1920 for Shorts/Reels
- "awaz barabar karo" — normalize the loudness

Rendering ops ask for confirmation first — reply **"haan banao"** to render (works on WhatsApp too). `probe`, `thumbnail` and `audio nikalo` run without confirmation. Drop input files in `~/.stonic/video` (changeable via `video.working_dir` in `config.yaml`); finished renders land in `~/.stonic/video/output`.

**One-command documentary Short:** the `video_documentary_short` tool (trigger words: "documentary banao", "short banao") — drop AI clips in a folder, hand it the voiceover MP3, and get back a finished, loudness-normalized 1080x1920 Short: clips are concatenated, fitted to the voiceover length (trimmed or looped), the voiceover is mixed in, loudness is normalized, and the result is converted to vertical.

**Honest limits:** render speed depends on your PC (a weak laptop is slow at 1080x1920); on Windows, `video_add_text` captions need a font file — set `video.font_path` in `config.yaml` (e.g. `C:/Windows/Fonts/arial.ttf`); a local 7B model is weaker than cloud AI at planning complex multi-step edits, so give short, direct commands for tricky jobs.

### Selling MBA JINN to a customer

The license system (Ed25519 + hardware ID) is already built in. For the AI brain: **the customer brings their own API key** — you never pay for their usage. Ship `config.yaml` with `llm.provider: "groq"` (free tier) as the sensible default and document where they paste their own key if they want OpenAI/Anthropic/Gemini quality. Your costs stay zero.

### Add a skill (2 minutes)

A skill is one Python file with a `register()` function. Drop it in the `skills/` folder — no other code changes needed.

```python
# skills/weather_tip.py
def _run(args):
    return "Tip: carry an umbrella, it looks cloudy."

def register():
    return {
        "name": "weather_tip",
        "description": "Give a weather tip.",
        "args": {},
        "run": _run,
    }
```

Restart MBA JINN and the AI can call your `weather_tip` tool. Broken skill files are skipped with a warning — they never crash the app.

### License activation

MBA JINN runs in **community mode** out of the box (chat + read-only tools). A license unlocks everything else (open apps, volume, power actions, skills, memory writes).

1. The developer pastes the real Ed25519 public key into `config.yaml` → `license.public_key` (replacing `REPLACE_WITH_YOUR_PUBLIC_KEY`).
2. The user activates their `STN1-…` key (needs the license server reachable once):
   ```
   python -c "from core.config import load_config; from core import license_check; cfg = load_config(); print(license_check.activate_license('STN1-XXXX-XXXX', cfg)['message'])"
   ```
3. The verified license is cached locally; if the server is unreachable later, a **7-day offline grace** keeps full features working.

Until a real public key is configured, the placeholder keeps the app in community mode — honest and safe by default.

### Audio setup (voice mode)

1. `pip install -r requirements-audio.txt`
2. **Speech-to-text:** faster-whisper downloads its model automatically on first use.
3. **Text-to-speech:** download a Piper voice (`.onnx` + `.onnx.json`) from https://huggingface.co/rhasspy/piper-voices and put both files in `~/.stonic/voices/` (or set `models_dir`). Urdu voice available there too (e.g. `ur_PK-asad-medium`).
4. **Wake word:** openWakeWord only bundles models for a few English phrases (`hey jarvis`, `alexa`, …). There is **no bundled model for "jinn"** — a custom word needs a custom trained `.onnx` (see `core/wake.py`, or train via the openWakeWord notebook), then set `wake_model_path` in `config.yaml`. Until then, either use a bundled phrase or just run `--text`.

### Honest limitations

- A local 7B model is **weaker than cloud AI** (ChatGPT/Claude) at reasoning, long instructions, and rare knowledge. It is private, free, and yours — that is the trade.
- The first `ollama pull` downloads gigabytes; after that everything is offline.
- PC-control actions (open apps, volume keys, shutdown) are **Windows-tested**; on Linux/macOS they degrade gracefully instead of crashing.
- This README documents Windows paths; Linux/macOS work the same via the manual install.

---

## Roman Urdu

### Ye kya hai?

**MBA JINN aap ka apna AI assistant hai — muft, offline, aur baghair kisi API key ke.** Ye aap ke apne computer par chalta hai (Ollama ke zariye), notes/tasks yaad rakhta hai, apps khol sakta hai, volume/media control kar sakta hai, screenshot le sakta hai, web par search kar sakta hai, aur chhote **skill** plugins chala sakta hai. Aap ka data aap ke PC se bahar **nahi** jata.

### Kya chahiye (computer)

- **Behtar:** 8 GB+ RAM, Windows 10/11. `qwen2.5:7b` model (~4.7 GB download) araam se chalta hai.
- **Kamzor PC?** Chhota model use karo: `qwen2.5:3b` (~2 GB) ya `qwen2.5:1.5b` (~1 GB). `config.yaml` me `llm.model` badal do. Chhota = tez, lekin thoda kam smart.
- **Voice mode** (`--voice`): mic + speaker chahiye. GPU ki zaroorat nahi.
- Pehli dafa model download chand GB ka hai — ek dafa download, phir mukammal offline.

### Install (Windows, ek click)

1. **`setup_windows.bat`** par double-click karo. Ye Python check karega, virtual environment banayega, dependencies install karega.
   - Python nahi hai? https://www.python.org/downloads/ se 3.10+ install karo, **"Add python.exe to PATH"** zaroor tick karo, phir bat file dobara chalao.
2. Muft local AI brain install karo: https://ollama.com/download/windows — phir model pull karo (ek dafa):
   ```
   ollama pull qwen2.5:7b
   ```
3. Chalao:
   ```
   venv\Scripts\activate
   python main.py --text
   ```

### Chalana

| Command | Kaam |
|---|---|
| `python main.py --text` | Terminal me chat. `exit` likh kar band karo. |
| `python main.py --voice` | Bina haath lagaye: wake word bolo, bolo, jawab suno. Ctrl+C se band. |

Ollama na chal raha ho to bhi MBA JINN **simple mode** me kaam karta hai: `what time is it`, `tell me a joke`, `add task doodh lena`, `note supplier ko call karni hai`, `remember meri birthday as 5 May`, `search laptops` try karo.

### Providers (v2): dimagh aur awaz khud chuno

Default me sab kuch local aur muft hai. Zyada power chahiye to `config.yaml` badlo. **Key kabhi code me nahi likhni** — `config.yaml` me dalo ya environment variable me.

**LLM providers** (`llm.provider`):

| Provider | Qeemat | Key | Kahan se milegi |
|---|---|---|---|
| `ollama` (default) | Muft, offline | koi nahi | — |
| `groq` | Free tier | `GROQ_API_KEY` | https://console.groq.com/keys — bohat tez; free tier me rate limits hain |
| `gemini` | Free tier | `GEMINI_API_KEY` | https://aistudio.google.com/app/apikey |
| `openai` | Paid (apni key) | `OPENAI_API_KEY` | https://platform.openai.com/api-keys |
| `anthropic` | Paid (apni key) | `ANTHROPIC_API_KEY` | https://console.anthropic.com/ |

Key bhool gaye to MBA JINN exact link batayega ke kahan se leni hai, aur crash honay ke bajaye simple mode me chalta rahega.

**Voice providers** — sunna (`stt.provider`) aur bolna (`tts.provider`):

| Provider | Qeemat | Note |
|---|---|---|
| `local` (default) | Muft, offline | faster-whisper + Piper |
| `deepgram` | Shuru me free credit, phir pay-as-you-go | Zyada accurate — Roman Urdu accent wali English bhi achhi samajhta hai; natural awazein. Key: https://console.deepgram.com |
| `groq` | Free tier, tez | Cloud TTS (Groq). Models: `canopylabs/orpheus-v1-english` (English) aur `canopylabs/orpheus-arabic-saudi` (Arabic). Key: `GROQ_API_KEY` (https://console.groq.com — wohi key jo Groq LLM ke liye use hoti hai) |

**Groq TTS note:** officially sirf **English** aur **Arabic (Saudi)** supported
hain. Arabic model par Urdu/Pashto text (Arabic script me) *try* kar sakte ho —
lekin ye officially supported nahi, result experimental hoga, khud test karo.

### WhatsApp bridge (v2): phone se MBA JINN se baat karo

1. Node.js 18+ install karo: https://nodejs.org
2. `cd whatsapp-bridge && npm install`
3. `node bridge.js` — terminal me QR code aayega
4. Phone par: WhatsApp → **Settings → Linked devices → Link a device** → QR scan karo
5. Doosri terminal me: `python main.py --whatsapp-listen`
6. Apne phone se message bhejo — MBA JINN jawab dega.

Pairing ek dafa hoti hai. Seedhi baat: ye WhatsApp Web automation hai (official API nahi — original MBA JINN AI app bhi yehi style use karti thi; spam mat karna warna number flag ho sakta hai), aur phone online rehna chahiye.

### Video editing (v3): ffmpeg video tools

MBA JINN v4 me asal ffmpeg video engine hai — baghair cloud, baghair API key ke. Boot par `Video tools: 12 loaded (ffmpeg: found)` likha aata hai.

**ffmpeg install karo (ek dafa):**
- Windows: `winget install Gyan.FFmpeg` (ya https://www.gyan.dev/ffmpeg/builds/ se download kar ke PATH me add karo)
- Linux: `sudo apt install ffmpeg`
- macOS: `brew install ffmpeg`

**Baat karo (text ya voice):**
- "JINN, clips jor do" — clips ko jor kar ek video banao
- "khamoshi kaat do" — video se khamosh hisse kaat do
- "is par voiceover lagao" — video par voiceover MP3 lagao (background music khud halki ho jayegi)
- "vertical banao" — 1080x1920 Shorts/Reels format banao
- "awaz barabar karo" — awaz ka level barabar karo

Render karne se pehle MBA JINN confirm karega — **"haan banao"** likho (WhatsApp par bhi yehi jawab chalta hai). `probe`, `thumbnail` aur `audio nikalo` baghair confirm ke chalte hain. Input files `~/.stonic/video` me rakho (`config.yaml` me `video.working_dir` se badal sakte ho); tayyar videos `~/.stonic/video/output` me milengi.

**Ek command me documentary Short:** `video_documentary_short` tool ("documentary banao", "short banao") — AI clips ek folder me rakho, voiceover MP3 do, aur tayyar loudness-normalized 1080x1920 Short le lo: clips jur jayenge, voiceover ki lambai ke mutabiq fit honge (kaat kar ya loop kar ke), voiceover mix hogi, awaz barabar hogi, aur vertical ban jayega.

**Seedhi limits:** render ki speed aap ke PC par depend karti hai (kamzor laptop 1080x1920 par slow hoga); Windows par `video_add_text` captions ke liye font file chahiye — `config.yaml` me `video.font_path` set karo (masalan `C:/Windows/Fonts/arial.ttf`); local 7B model cloud AI jitna smart nahi, is liye mushkil kaam ke liye chhoti seedhi commands do.

### Customer ko bechna ho to

License system (hardware ID wala) pehle se andar hai. AI ke liye: **customer apni API key khud dalega** — tumhara kharcha zero. `config.yaml` me default `groq` (free tier) rakho, aur bata do ke behtar quality ke liye apni OpenAI/Anthropic key kahan paste karni hai.

### Skill banana (2 minute)

Ek Python file banao jis me `register()` function ho, `skills/` folder me daal do — bas!

```python
# skills/meri_skill.py
def _run(args):
    return "Assalam o Alaikum! Main aap ki nayi skill hun."

def register():
    return {"name": "meri_skill",
            "description": "Salaam karti hai.",
            "args": {},
            "run": _run}
```

MBA JINN restart karo — AI tumhari skill khud call kar lega. Kharab skill file app ko crash nahi karti, warning de kar skip ho jati hai.

### License activate karna

Baghair license ke MBA JINN **community mode** me chalta hai (chat + read-only tools). License se sab kuch unlock hota hai.

1. Developer asal public key `config.yaml` me `license.public_key` me dalta hai.
2. User apni `STN1-…` key activate karta hai (pehli dafa license server reachable hona chahiye) — upar English section me command di gayi hai.
3. License locally save ho jati hai; server na mile to **7 din ki offline grace** me full features chalte rehte hain.

### Audio setup (voice mode)

1. `pip install -r requirements-audio.txt`
2. **Bolna → text:** faster-whisper model pehli dafa khud download kar lega.
3. **Text → awaz:** https://huggingface.co/rhasspy/piper-voices se Piper voice (`.onnx` + `.onnx.json`) download kar ke `~/.stonic/voices/` me rakho. Urdu voice bhi wahan hai (masalan `ur_PK-asad-medium`).
4. **Wake word:** openWakeWord me sirf chand English words ke built-in model hain (`hey jarvis`, `alexa`…). **"jinn" ka built-in model nahi hai** — custom word ke liye custom trained `.onnx` chahiye hoga (tafseel `core/wake.py` me), phir `config.yaml` me `wake_model_path` set karo. Tab tak bundled word use karo ya `--text` chalao.

### Seedhi limitations (honest)

- Local 7B model cloud AI (ChatGPT/Claude) jitna smart **nahi** — lekin private, muft, aur tumhara apna hai.
- Pehli `ollama pull` me GBs download honge; us ke baad sab offline.
- PC-control actions Windows par tested hain; Linux/macOS par nuksan pahunchaye baghair gracefully skip ho jate hain.

### Autonomous video workflow (v4 agent example) / Khud-kaam video workflow (v4)

MBA JINN v4 can run a whole documentary Short **by itself** with one goal command (needs free Pexels/Pixabay keys in `config.yaml` under `media:` — or env `PEXELS_API_KEY` / `PIXABAY_API_KEY`):

```
python main.py --goal "is script ki video banao: [paste your script]"
```

What the agent does, step by step:

1. **Script → scenes** — the LLM splits your script into scenes, each with a narration line and a stock-footage search query.
2. **Collect** — `collect_media` downloads free stock clips/images from Pexels (first) / Pixabay (fallback), recording source + author + license in `run_dir/media/credits.json`.
3. **Voiceover** — local Piper TTS (offline, free) reads the narration.
4. **Assemble** — `make_video_from_script` trims clips to the voiceover, concats them, mixes the voice, loudness-normalizes, and exports a **vertical 1080x1920 MP4**.
5. Everything is logged in `~/.stonic/runs/<stamp>/log.md` so you can see each step.

Free API keys (no credit card): Pexels https://www.pexels.com/api/ · Pixabay https://pixabay.com/api/docs/ · Groq https://console.groq.com/keys · Deepgram https://console.deepgram.com/

**Honest limits:** render speed depends on your PC (a weak laptop is slow at 1080x1920); free tiers have daily caps (Pexels/Pixabay/Groq all rate-limit); the agent **assembles and edits — it does NOT generate AI footage** (no Veo/Sora-style generation; clips come from stock libraries you collect).

---

### Khud-kaam video workflow (Roman Urdu)

MBA JINN v4 **ek goal command** se poora documentary Short khud bana sakta hai (Pexels/Pixabay ki muft keys `config.yaml` me `media:` ke neeche dalo — ya env `PEXELS_API_KEY` / `PIXABAY_API_KEY`):

```
python main.py --goal "is script ki video banao: [apna script paste karo]"
```

Agent qadam ba qadam ye karega:

1. **Script → scenes** — LLM script ko scenes me tor deta hai; har scene ke liye narration line + stock footage search query.
2. **Collect** — `collect_media` Pexels (pehle) / Pixabay (backup) se muft stock clips/images download karta hai; source + author + license `run_dir/media/credits.json` me save hota hai.
3. **Voiceover** — local Piper TTS (offline, muft) narration parh deta hai.
4. **Assemble** — `make_video_from_script` clips ko voiceover ke mutabiq kaat-ta hai, jorta hai, awaz mix karta hai, loudness barabar karta hai, aur **vertical 1080x1920 MP4** tayyar karta hai.
5. Har qadam `~/.stonic/runs/<stamp>/log.md` me likha jata hai — poora hisab dekh sakte ho.

Muft API keys (card nahi chahiye): Pexels https://www.pexels.com/api/ · Pixabay https://pixabay.com/api/docs/ · Groq https://console.groq.com/keys · Deepgram https://console.deepgram.com/

**Seedhi limits:** render ki speed aap ke PC par hai (kamzor laptop 1080x1920 par slow hoga); muft tiers me daily limits hain (Pexels/Pixabay/Groq sab rate-limit karte hain); agent sirf **jor-ta aur edit karta hai — AI footage generate NAHI karta** (Veo/Sora jaisi generation nahi; clips stock library se aate hain jo wo khud collect karta hai).

---

## Project layout

```
stonic-core/
├── main.py                 # entry point: --text / --voice / --whatsapp-listen
├── config.yaml             # edit me: providers, audio, whatsapp, license, paths
├── requirements.txt        # base deps (pinned)
├── requirements-audio.txt  # voice-mode deps (pinned)
├── setup_windows.bat       # one-click Windows setup
├── whatsapp-bridge/        # Node.js WhatsApp bridge (QR pairing + HTTP API)
│   ├── bridge.js
│   ├── package.json
│   └── README.md
├── core/
│   ├── config.py           # YAML config + defaults
│   ├── llm.py              # pluggable LLM: ollama | groq | openai | anthropic | gemini
│   ├── memory.py           # SQLite: notes, tasks, kv, chat log
│   ├── actions.py          # PC actions + dispatcher (no shell/RCE)
│   ├── skills.py           # skill plugin loader
│   ├── license_check.py    # license verify/activate/grace
│   ├── stt.py / tts.py     # pluggable voice: local | deepgram | groq
│   ├── wake.py             # offline wake-word detection
│   ├── whatsapp.py         # WhatsApp bridge HTTP client
│   ├── whatsapp_receiver.py# webhook receiver: WhatsApp msg -> reply
│   ├── video.py            # v3 ffmpeg engine: probe/concat/trim/silence/mix/text/vertical/loudnorm
│   ├── video_presets.py    # v3 one-command pipelines: documentary_short, voiceover_merge
│   ├── video_tools.py      # v3 LLM tool bridge: 12 tools, sandboxing, confirmation flow
│   └── _license_sdk.py     # vendored Ed25519 verifier
├── skills/                 # drop your skill .py files here
│   ├── hello.py
│   └── calculator.py
└── tests/                  # stdlib unittest suite (offline, mocked network)
```

*MBA JINN — (c) 2026 Bashir — MIT License.*

## v5 — Dukaan Brain, WhatsApp Auto-Munshi, Urdu/Pashto language

### Dukaan Brain (apni dukaan ka hisab, read-only)

MBA JINN aap ke shop data (SQLite ya CSV) par Roman Urdu me sawalon ka jawab
de sakta hai — **sirf parhta hai, likhta kabhi nahi**:

- `config.yaml` me `[business.sources]` me apni DB/CSV ka path likhein.
  SQLite file `mode=ro` me khulti hai — SQLite khud write refuse karta hai.
- `[business.queries]` me named queries banayein: `triggers` (sawal ke lafz),
  `sql` (**sirf SELECT/WITH** — INSERT/UPDATE/DELETE/DROP waghera reject),
  `summary` (Roman Urdu jawab ka template), `empty` (koi record na mile to).
- Template vars: `{today}` `{yesterday}` `{month}` `{year}`.
- Safety: ek statement per call, 10-second timeout, 100-row cap.

**Schema mapping (zaroori):** har dukaan ka schema alag hota hai, is liye pehle
apni tables dekhein:

```
business_schema()
```

ye sources, tables aur columns list karta hai. Phir apni table/column names se
queries likhein. Generic khata/POS example `config.yaml` me commented hai
(`sales(sale_date,total)`, `customers(name,udhar)`, `products(name,qty)`).

LLM tools (skills): `business_query(question=...)` — sawal ya apna SELECT;
`business_schema()` — schema dekho. Dono `skills/` me hain, `main.py` unhein
khud load karta hai.

### WhatsApp Auto-Munshi (dukaan ka WhatsApp khud sambhalo)

`munshi.enabled: true` karein aur `owner_number` me apna WhatsApp number likhein
(misal `"923001234567"`), phir:

```
python -m core.munshi
```

- **greeting / rate / stock** → `munshi_faq.yaml` se jawab (file edit karein,
  code change nahi).
- **order / malik se baat** → owner ko WhatsApp par forward + customer ko tasalli.
- **working hours** ke bahar → "dukaan band hai" (owner hamesha guzar jata hai).
- **Owner controls** (sirf owner_number se): `munshi band karo` / `munshi chalu karo`.
- **Privacy:** sale/udhar ke asal numbers sirf owner ko — customers ko kabhi nahi.
- Owner ka unknown sawal full MBA JINN assistant ko fall-through hota hai.

### Language — Roman Urdu / اردو / پښتو / English

`config.yaml` me `language.reply`: `roman_urdu` (default), `urdu`, `pashto`, `english`.

- **STT:** faster-whisper Urdu/Pashto auto-detect karta hai; Deepgram ko
  `language="ur"` hint jata hai (`"ps"` best-effort).
- **Keywords:** `core/lang.py` me Roman Urdu + اردو + پښتو trigger sets —
  `match_intent("پیل کړه")` → `start`, `match_intent("آج کی سیل")` → `sale`.
- **Honest TTS note (verified 2026-09-27):** Urdu/Pashto ke liye koi verified
  offline Piper voice nahi hai (`rhasspy/piper-voices` me `ur/`/`ps/` folder hi
  nahi) aur Deepgram Aura TTS me bhi Urdu/Pashto nahi hai. Is liye spoken
  replies default voice se **Roman Urdu** me parhi jati hain (English accent).
  `apply_language()` kabhi jaali voice ka naam set nahi karta.
- Apne LLM ke `system_prompt` me `language_system_hint(lang)` ka text add
  karke reply language control karein.

### v5 tests

```
python -m unittest tests.test_business tests.test_munshi tests.test_lang
```

50 tests: SELECT-only guard + injection attempts, read-only (SQLite `mode=ro`),
row cap, timeout, CSV source, named queries, munshi intents/working-hours/
owner-controls/privacy, FAQ loading, trilingual keywords, language config.

---

## v6 — Marketing Autopilot (Email + Inbox + YouTube + Facebook + Scheduler)

MBA JINN ab marketing ka kaam khud karta hai: email campaigns, inbox ka
khulasa, YouTube SEO, Facebook posts, aur repeat wale kaam schedule.

### Voice/text triggers (Roman Urdu)

- "mere customers ko offer wali email bhejo" → email_marketing skill
- "campaign banao / campaign ka status batao"
- "important emails batao" → inbox_guard summarize
- "us ko ye bhejo: kal meeting hai" → inbox_guard send (address-book lazmi)
- "meri last video ka SEO karo" → youtube_seo (diff dikhayega, "haan update karo" par live)
- "channel kaisa chal raha hai" → youtube_seo stats
- "Facebook par kya naya hai" / "Facebook par ye post karo" → facebook skill
- "roz subah 9 baje inbox summary ka kaam lagao" → scheduler skill

**Confirmation rule (fail-closed):** email bhejna, campaign send, aur YouTube
SEO update — teeno pehle preview/confirmation mangte hain. User ke "haan
bhejo" / "haan update karo" ke baghair kuch live nahi hota.

### Setup guides (ek dafa ka kaam)

**1. Gmail App Password (email bhejna + inbox parhna):**
1. Google Account → Security → 2-Step Verification ON karein.
2. "App passwords" → naya app password banayein (Mail → Windows Computer).
3. `config.yaml` me `email.smtp.username` (apna Gmail) aur `app_password`
   me 16-huroof wala password dalen. Normal Gmail password KAM NAHI karega.
4. IMAP khaali ho to SMTP wali credentials use hoti hain.

**2. SendGrid (bulk email, free tier):**
1. sendgrid.com → free account (100 emails/day free).
2. API key banayein → `config.yaml` me `email_marketing.sendgrid_api_key`
   ya `SENDGRID_API_KEY` env var. `backend: "sendgrid"` karein.
3. Sender address verify karna lazmi hai (SendGrid dashboard → Sender Authentication).

**3. YouTube Data API (SEO + upload):**
1. console.cloud.google.com → naya project → "YouTube Data API v3" enable.
2. Credentials → OAuth client ID (Desktop app) → `client_secrets.json` download.
3. `~/.mba-jinn/youtube/client_secrets.json` me rakhein.
4. Pehli run par browser me Google sign-in hoga; token phir save rehta hai.
5. `pip install google-api-python-client google-auth-oauthlib` (optional deps).

**4. Facebook (page posts):**
1. developers.facebook.com → naya app → "Facebook Login" + "Pages" product.
2. Graph API Explorer se long-lived User/Page token lein
   (60 din valid — expiry par dobara lena parega).
3. `config.yaml` me `facebook.access_token` me dalen.
4. Sirf apne page par post karein; spam se account flag ho sakta hai.

### Scheduler examples

- `schedule` action: name="subah inbox summary", spec="daily@09:00",
  task="inbox.daily_summary", args_json='{"n": 10}'
- name="due campaigns", spec="1h", task="marketing.send_due"
- name="roz sale report", spec="daily@21:00", task="business.report",
  args_json='{"question": "aaj ki sale kitni hui?"}'

### Honest limits (zaroor parhein)

- **Spam qanoon:** sirf un contacts ko email bhejein jinhon ne ijazat di ho.
  Har template me unsubscribe line auto-append hoti hai; `opted_out`
  contacts auto-skip hote hain. Kharidi hui lists se account block ho sakta hai.
- **Gmail limits:** Gmail SMTP se roz ~500 emails max; bulk ke liye SendGrid.
- **YouTube quota:** rozana 10,000 units (update ~50 units) — aam use kaafi.
- **Facebook token:** ~60 din me expire; Page token behtar rehta hai.
- **Scheduler:** MBA JINN chalta rahe tab hi jobs chalte hain (Windows par
  startup me auto-start guide alag se). Jobs SQLite me save rehte hain.
- **Confirmation:** teenon dangerous actions (send email, send campaign,
  YouTube update) me "haan" ke baghair kuch nahi hota — ye feature hai, bug nahi.

### v6 tests

```
python -m unittest tests.test_v6_email tests.test_v6_inbox tests.test_v6_youtube tests.test_v6_social tests.test_v6_scheduler
```

38 tests: contacts/CSV, template render + unsubscribe, campaign confirmation
gate, opted-out skip, due campaigns, fake IMAP parsing (encoded headers),
inbox confirmation + address-book gate, YouTube SEO diff/confirmation/fallback,
fake upload, Facebook digest/post/errors, scheduler spec parsing, job
persistence, run_due + reschedule.

---

## MBA JINN v7 — "Sab APIs" pack

Har major free/paid API ek jaga. Koi key set nahi to clean "not configured"
message — crash nahi. Jis cheez ke liye jo API chahiye, config me provider
badlo, bas.

### LLM providers (9)

| Provider | Key kahan se (free?) | Default model | Kis ke liye best |
|---|---|---|---|
| `ollama` | koi key nahi — local | `qwen2.5:7b` | private, offline, zero cost |
| `groq` | free — console.groq.com/keys | `openai/gpt-oss-20b` ✅ | sab se tez free LLM |
| `gemini` | free — aistudio.google.com/app/apikey | `gemini-2.0-flash` | free, lamba context |
| `deepseek` | sasti — platform.deepseek.com/api_keys | `deepseek-chat` | sasta + smart |
| `mistral` | console.mistral.ai/api-keys | `mistral-large-latest` | European option |
| `openrouter` | openrouter.ai/keys (`:free` models free) | `...:free` | ek key se 100+ models |
| `openai` | paid — platform.openai.com/api-keys | `gpt-4o-mini` | sab se reliable |
| `anthropic` | paid — console.anthropic.com | `claude-3-5-sonnet-latest` | lambi reasoning |
| `xai` | paid — console.x.ai | `grok-4.7` | Grok |

> **Groq note (verified 2026-09-27):** `llama-3.3-70b-versatile` **retired**
> hai (404 aata hai). Default ab `openai/gpt-oss-20b` hai — free tier par
> chal raha hai. Fallback: `qwen/qwen3-32b`.

```yaml
llm:
  provider: "groq"   # ya deepseek / mistral / xai / openrouter / ...
```
Key `llm.api_key` me ya env var me (`GROQ_API_KEY`, `DEEPSEEK_API_KEY`,
`MISTRAL_API_KEY`, `XAI_API_KEY`, `OPENROUTER_API_KEY`).

### STT providers (4)

| Provider | Key | Model | Note |
|---|---|---|---|
| `local` | nahi | faster-whisper `tiny` | offline, private |
| `groq` | `GROQ_API_KEY` (free) | `whisper-large-v3-turbo` | tez + free |
| `openai` | `OPENAI_API_KEY` (paid) | `whisper-1` | — |
| `deepgram` | `DEEPGRAM_API_KEY` (free tier) | `nova-2` | `ur` language support |

```yaml
stt:
  provider: "groq"
  language: "ur"   # en / ur / ps
```

### TTS providers (5)

| Provider | Key | Voice | Note |
|---|---|---|---|
| `local` | nahi | Piper `en_US-lessac-medium` | offline |
| `edge` | **nahi — FREE** | `ur-PK-AsadNeural` | **Urdu (Pakistan) male voice — free!** |
| `groq` | `GROQ_API_KEY` | `troy` | English/Arabic |
| `deepgram` | `DEEPGRAM_API_KEY` | `aura-asteria-en` | English |
| `openai` | `OPENAI_API_KEY` (paid) | `alloy` | `tts-1` |

```yaml
tts:
  provider: "edge"          # FREE, koi key nahi — pip install edge-tts
  edge_voice: "ur-PK-AsadNeural"   # ya ur-PK-AsimNeural / en-US-ChristopherNeural
```

> **Edge-TTS honest note:** ye Microsoft ka unofficial endpoint hai
> (Edge browser wali voices). Aaj kaam karta hai aur Urdu ke liye
> behtareen free option hai, lekin Microsoft ise kabhi bhi badal/band kar
> sakta hai — production ke liye paid provider behtar.

> **Groq TTS terms:** Groq ke TTS models pehli dafa
> [console.groq.com/playground](https://console.groq.com/playground) me
> terms accept karne ke baad chalte hain (model select karein → accept).

### Free no-key tools (koi signup nahi)

| Skill | Trigger misal | Source |
|---|---|---|
| `weather` | "Quetta ka mausam batao" | Open-Meteo |
| `convert_currency` | "100 dollar kitne rupees?" | Frankfurter |
| `prayer_times` | "namaz ke auqat batao" | Aladhan (Karachi method) |

Default sheher `location.city` me hai (default `Quetta`).

### API Doctor — "sab working me hai?"

```bash
python main.py --check-apis
# ya chat/WhatsApp me: "apis check karo"
```

Har configured key ka live smoke test:
- ✅ working — key set + provider jawab de raha
- ❌ failed — key hai lekin call fail (wajah likhi hogi)
- ⚪ not configured — key hi nahi set (koi error nahi)

### v7 tests

```
python -m unittest tests.test_v7_llm tests.test_v7_stt tests.test_v7_tts tests.test_v7_free_apis tests.test_v7_doctor
```

45 tests: naye providers registered (base_url/default model/env var),
Groq retired-model regression, OpenAI-compatible chat payload,
Groq/OpenAI STT multipart + missing-key, OpenAI TTS payload,
Edge-TTS fake-module synthesize + missing-package error,
weather/currency/prayer mocked HTTP + Roman Urdu output,
doctor statuses + ✅❌⚪ report + safety net.

## v8 — Computer Memory (activity watcher + routine learning + teach mode)

JINN tumhari computer activity **local** note karta hai, routine seekhta hai,
aur phir wahi kaam khud kar sakta hai.

### Kya log hota hai / kya NAHI

| Log hota hai ✅ | Kabhi log NAHI hota ❌ |
|---|---|
| Active window ka title + app name (har 10s) | `exclude` list wali windows (bank, easypaisa, jazzcash, password, 1password, bitwarden, keepass) |
| Chosen folders me nayi/changed files (optional, default OFF) | Pause ke dauran kuch bhi ("nazar band karo") |
| Timestamps | Koi cloud upload — sab `~/.stonic/mba-jinn.db` me, sirf tumhare PC par |

- **Default OFF** — `watcher.enabled: true` karo tabhi chalega.
- **"nazar band karo"** → pause (restart par bhi band rahega). **"nazar chalu karo"** → resume.
- **Auto-purge** — `retain_days` (default 30) se purana data khud delete.

### Triggers (Roman Urdu)

- `"watcher status batao"` / `"nazar band karo"` / `"nazar chalu karo"`
- `"meri routine batao"` — repeated app-chains (≥3 din, same time)
- `"routine banao"` — detect hui routine ko scheduler par lagao
- `"dekho main kya karta hun: <naam>"` — teach mode start
- `"sikhana band karo"` — khulasa + save
- `"wahi kaam kar do: <naam>"` — replay (sirf safe app/file opens)
- `"wo file kholo jo kal edit ki thi"` / `"excel kholo"` — inventory

### Teach mode example

1. Bolo: *"dekho main kya karta hun: subah ka hisab"*
2. Apna kaam karo (Chrome → Excel → WhatsApp)
3. Bolo: *"sikhana band karo"* → khulasa milega
4. Phir kabhi bolo: *"wahi kaam kar do: subah ka hisab"* → apps dobara khul jayenge

### Honest limits (zaroor parhein)

- **Watcher Windows-only** hai (ctypes capture). Linux/Mac par clean message, crash nahi.
- **Replay clicks nahi karta** — sirf apps/files dobara kholta hai (mouse automation nahi).
- Routines sirf **safe actions** chalati hain; destructive steps confirm ke baghair skip (fail-closed).
- File activity ke liye `watcher.folders` me folders likhne parnge (default khaali = OFF).

### v8 tests

`tests/test_v8_watcher.py` (12), `test_v8_inventory.py` (7), `test_v8_routines.py` (10),
`test_v8_teach.py` (6) — sab mocked/offline; Windows-only paths non-Windows par gracefully skip.

---

## MBA JINN v9 — Haath (GUI automation: mouse + keyboard)

Ab JINN ke **haath** hain — mouse hilana, click, type, aur seekha hua kaam click-by-click dohrana.

### Install

```bash
pip install -r requirements-gui.txt   # pyautogui + pynput (+ opencv recommended)
```

Phir `config.yaml` me:

```yaml
hands:
  enabled: true   # default OFF — ye taqatwar hai, soch kar on karo
```

### Safety model — 4 gates (sab fail-closed)

1. **Opt-in:** `hands.enabled: false` (default) → koi action nahi hota.
2. **Confirm:** replay sirf interactive mode me aur tumhare **"haan chalao"** ke baad. WhatsApp/remote par replay **mana** hai.
3. **Blocklist:** bank / easypaisa / jazzcash / password wali window samne ho to **koi** action nahi (`HandsBlockedError`).
4. **Emergency stop:** beech me **"ruko"** kaho → replay foran ruk jayega.

### Kaise use karo

**Teach (GUI):**
1. Bolo: *"dekho main kya karta hun: bill banana"*
2. Apna kaam mouse/keyboard se karo — har click ki **tasveer** bhi save hogi
3. Bolo: *"sikhana band karo"* → khulasa + save
4. Pehle bolo: *"dry run dikhao: bill banana"* → batayega kya karega (karega kuch nahi)
5. Phir bolo: *"wahi kaam kar do: bill banana"* → preview + **"haan chalao"** par replay

**Seedhe actions** (skill `hands_gui`): click, double_click, right_click, move, scroll, click_image (button ki tasveer pehchan kar — andha click kabhi nahi), type, key, hotkey, screenshot.

### Triggers (Roman Urdu)

- *"dekho main kya karta hun: <naam>"* / *"sikhana band karo"* / *"seekhe hue kaam batao"*
- *"dry run dikhao: <naam>"* / *"wahi kaam kar do: <naam>"* → *"haan chalao"*
- *"ruko"* — emergency stop

### Honest limits (zaroor parhein)

- **Brittleness:** window ki jaga/resolution badle to saade coordinates ghalat lag sakte hain — is liye teach mode har click ka **template** save karta hai aur replay **tasveer pehchan kar** click karta hai. Template na mile to click **nahi** hota (fail-closed), andha click kabhi nahi.
- **Windows primary** hai; doosre OS par clean error, crash nahi.
- **Banking/password apps me sakhti se band** — ye by design hai, bypass nahi hota.
- **Ye taqatwar hai** — isi liye default OFF hai. Sirf apne PC par, apne samne use karo.
- Build env me asal mouse nahi tha — **apne PC par khud test karo** (pehle dry-run).

### v9 tests

`tests/test_v9_hands.py` (13), `tests/test_v9_teach_gui.py` (8) — pyautogui/pynput `sys.modules` stubs se mocked; **asal mouse kabhi nahi hilta** (test me assert hai). Safety gates sab assert: disabled → refuse, blocklist → refuse, non-interactive replay → refuse, stop_flag → beech me stop, template na mile → no click.

---

## MBA JINN v10 — Vision + Backup Guard + Receipt Scanner

### 1. JINN Vision ("aankhein") — screen dekh kar samajhna

`core/vision.py` — v9 ke screenshot par vision layer.

| Provider | Model (default) | Key |
|---|---|---|
| `openai` | `gpt-4o-mini` (sasta) | `OPENAI_API_KEY` |
| `gemini` | `gemini-2.0-flash` (free tier) | `GEMINI_API_KEY` |
| `ollama` | `moondream` (local, private) | koi nahi (`ollama pull moondream`) |
| `openrouter` | `qwen/qwen2.5-vl-72b-instruct:free` | `OPENROUTER_API_KEY` |

```yaml
vision:
  provider: gemini
```

Triggers: **"screen dekho"** / **"ye kya hai"** → `describe_screen()` Roman Urdu me batayega.
**"Save wala button dabao"** → `smart_click()`: pehle position dhoond kar preview dikhata hai,
tumhare **"haan dabao"** ke baad hi click (v9 hands ke safety gates ke saath).

**Honest limits:** `locate()` ke coordinates APPROX hote hain (0-1000 scale, model ka andaza) —
is liye confirmation gate lazmi hai. Dekhna mehfooz hai; click karna gated hai.

### 2. Backup Guard ("muhafiz") — versioned auto-backup

`core/backup.py` — tumhare zaroori folders ki hifazat.

```yaml
backup:
  folders: ["~/Documents", "~/Desktop"]   # APNE folders likho
  destination: "~/MBA-JINN-Backups"       # external drive ka path bhi chalega
  compress: true
  keep_versions: 7
  schedule: true                          # roz raat 2 baje (v6 scheduler)
```

Triggers: **"backup lo"** → `backup_now()`; **"backup ka haal batao"** → `backup_status()`;
**"backup wapas lao"** → `restore()` — sirf **"haan wapas lao"** par.

**Guarantees:** SOURCE ko kabhi haath nahi lagta — sirf copies banti/mit-ti hain.
Purani copies auto-prune (default 7). `node_modules`, `.git`, `__pycache__` default excluded.
**Honest limit:** backup sirf tab chalta hai jab PC on aur MBA JINN chal raha ho.

### 3. Receipt Scanner ("munshi ka register") — kharchon ka hisaab

`core/receipts.py` — receipt ki photo → kharcha darj.

Triggers: **"receipt scan karo"** (photo ka path do) → vision se vendor/date/amount nikal kar
`expenses` table me save. **"kharcha likho 500 General Store doodh"** → manual entry.
**"kharcha batao"** / **"aaj kitna kharcha hua"** → din/hafta/maheena report (Roman Urdu).
**CSV export** → `export_expenses_csv()` — Formal Accounts me import ke liye
(format: `date,vendor,amount,currency,items,note,source`).

**Honest limit:** scan ka quality vision model par depend hai — raqam na mile to manual entry ka mashwara dega.

### Roman Urdu triggers (v10)

| Kaho | Hota hai |
|---|---|
| "screen dekho" / "ye kya hai" | Screen ka Roman Urdu khulasa |
| "<X> wala button dabao" | Dhoond kar (confirm par) click |
| "backup lo" | Abhi backup |
| "backup ka haal batao" | Aakhri backup, copies, size |
| "backup wapas lao" | Confirm par restore |
| "receipt scan karo" | Photo se kharcha darj |
| "kharcha likho" | Manual kharcha entry |
| "kharcha batao" | Din/hafta/maheena report |

### v10 tests

`tests/test_v10_vision.py` (14), `tests/test_v10_backup.py` (10), `tests/test_v10_receipts.py` (11) —
vision fake responses se mocked; backup real temp dirs par (sirf `/tmp`, source untouched assert);
receipts fake vision JSON se; restore confirmation gate assert.
