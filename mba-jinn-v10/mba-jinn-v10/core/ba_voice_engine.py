"""BA Agent Emotional Voice Engine (modeled on engine_voice/tts_gemini.py & BA Dub voice_router.py).

Supports:
- Real emotional acting directions (`[warm, delighted]`, `[soft and slow]`, `[bright, excited]`, `[whispers]`, ...)
  mapped to Gemini 3.8 TTS `speechMetadata.style` and inline sound cues (`<laugh>`, `<sigh>`, `<chuckle>`, `<gasp>`, ...).
- Streaming SSE 24kHz PCM16 synthesis via `gemini-3.8-flash-lite-tts` / `gemini-3.8-flash-tts` (~0.95s first audio byte)
  across Pashto (پښتو & Roman), Urdu (اردو & Roman), and English.
- Clean fallback chain: Gemini 3.8 TTS -> SynVoice (when configured) -> Script-aware Edge Neural -> Windows SAPI5 WAV.
"""

from __future__ import annotations

import asyncio
import base64
import io
import json
import os
import re
import struct
import threading
import time
from typing import Any, Iterator

import requests

# ── Gemini 3.8 TTS Sound & Style Tag Engine (from engine_voice/stonic_voice/tts_gemini.py) ──

_BRACKET = re.compile(r"\[([^\[\]]*)\]")
SOUNDS = frozenset(
    "argh, breath, heavy breath, exhales, cackle, cheer, chuckle, cough, cry, gasp, giggle, groan, growl, "
    "grunt, grr, hiss, laugh, moan, pant, pff, phew, scream, shout, shriek, sigh, sneeze, snicker, snort, sob, "
    "throat-clearing, tsk, whimper, whispers, yawn, short pause, long pause".split(", ")
)
_DIRECTION = re.compile(r"[A-Za-z][A-Za-z ,'\-]{0,80}")
_BACK_TO_BASE = {"", "neutral", "normal"}
_PARAGRAPH_BREAK = re.compile(r"\n\s*\n")

# BA Dub Studio prosody fallback map when Edge-TTS handles fallback audio
EMOTION_PROSODY = {
    "angry":    {"rate": "+6%",  "pitch": "+4Hz",  "cue": "in a firm, heated emotional tone"},
    "excited":  {"rate": "+7%",  "pitch": "+5Hz",  "cue": "bright, warm and excited"},
    "delighted": {"rate": "+5%", "pitch": "+4Hz",  "cue": "warm, delighted"},
    "warm":     {"rate": "+0%",  "pitch": "+2Hz",  "cue": "warm, caring and conversational"},
    "soft":     {"rate": "-7%",  "pitch": "-2Hz",  "cue": "soft and slow, gentle"},
    "whisper":  {"rate": "-9%",  "pitch": "-4Hz",  "cue": "hushed, almost a whisper"},
    "sad":      {"rate": "-8%",  "pitch": "-4Hz",  "cue": "softly in a gentle, sympathetic voice"},
    "urgent":   {"rate": "+8%",  "pitch": "+3Hz",  "cue": "urgent, quick and clear"},
    "smiling":  {"rate": "+3%",  "pitch": "+2Hz",  "cue": "warm, smiling"},
    "neutral":  {"rate": "+0%",  "pitch": "+0Hz",  "cue": ""},
}

DEFAULT_FEMALE_GEMINI_VOICE = "Aoede"
DEFAULT_MALE_GEMINI_VOICE = "Charon"
DEFAULT_CORE_GEMINI_VOICE = "Kore"

GEMINI_TTS_FAST_MODEL = "gemini-3.8-flash-lite-tts"
GEMINI_TTS_PRO_MODEL = "gemini-3.8-flash-tts"
GEMINI_TTS_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"

# Per-model transient cooldowns on HTTP 429/401/403
_COOLDOWN_LOCK = threading.Lock()
_COOLDOWN_UNTIL: dict[str, float] = {}
_ORIG_BVE_POST = requests.post
_BVE_TLS = threading.local()


def _bve_post(url: str, **kwargs):
    """Use pooled keep-alive Session in production while honoring patched requests.post in tests."""
    if requests.post is not _ORIG_BVE_POST:
        return requests.post(url, **kwargs)
    sess = getattr(_BVE_TLS, "session", None)
    if sess is None:
        sess = requests.Session()
        _BVE_TLS.session = sess
    return sess.post(url, **kwargs)


def _sound_tag(name: str) -> str | None:
    low = name.strip().lower()
    stem = low.removesuffix("ing")
    for cand in (low, low.removesuffix("s"), stem, f"{stem}e", f"short {low}"):
        if cand in SOUNDS:
            return cand
    words = low.split()
    return _sound_tag(words[1]) if len(words) == 2 else None


def split_directions(text: str, style: str = "", base: str = "") -> tuple[list[tuple[str, str]], str]:
    """Split bracketed directions (`[warm, delighted]`, `[sigh]`) into Gemini `(style, spoken_line)` segments."""
    segments: list[tuple[str, str]] = []
    spoken = ""

    def flush() -> None:
        nonlocal spoken
        line = " ".join(spoken.replace("[", " ").replace("]", " ").split())
        spoken = ""
        if any(ch.isalnum() or "\u0600" <= ch <= "\u06ff" for ch in line):
            segments.append((style, line))

    pos = 0
    for m in _BRACKET.finditer(text or ""):
        spoken += text[pos:m.start()]
        pos = m.end()
        inner = m.group(1).strip()
        snd = _sound_tag(inner)
        if snd:
            spoken += f" <{snd}> "
        elif not inner or _DIRECTION.fullmatch(inner):
            flush()
            style = base if inner.lower() in _BACK_TO_BASE else inner
        else:
            spoken += f" {inner} "
    spoken += (text or "")[pos:]
    flush()
    return segments, style


def split_reply(text: str, style: str = "", base: str = "") -> tuple[list[tuple[str, str]], str]:
    """Split multi-paragraph text into ordered `(style, line_with_sound_tags)` requests without breaking flow unnecessarily."""
    cleaned = re.sub(r"[`*_#>•◆✓⏱▶]+", " ", str(text or ""))
    cleaned = re.sub(r"[\U00010000-\U0010ffff\u2600-\u27bf]", "", cleaned)
    segments: list[tuple[str, str]] = []
    for para in _PARAGRAPH_BREAK.split(cleaned):
        parts, style = split_directions(para, style, base)
        for p_style, p_text in parts:
            if segments and segments[-1][0] == p_style:
                segments[-1] = (p_style, f"{segments[-1][1]} {p_text}")
            else:
                segments.append((p_style, p_text))
    return segments, style


def strip_stage_tags(text: str) -> str:
    """Strip `[warm, ...]` or `[sigh]` stage brackets & markdown artifacts for clean UI display or flat TTS."""
    t = re.sub(r"\[[^\]]{1,60}\]\s*", " ", str(text or ""))
    t = re.sub(r"<[a-z\- ]{2,20}>\s*", " ", t)
    t = re.sub(r"[`*_#>•◆✓⏱▶]+", " ", t)
    t = re.sub(r"[\U00010000-\U0010ffff\u2600-\u27bf]", "", t)
    return " ".join(t.split()).strip()


def infer_emotion_from_tags(text: str) -> dict[str, str]:
    """Infer UI emotion (`calm|happy|curious|excited|thinking|proud|careful`) and TTS prosody key from stage tags."""
    raw = str(text or "")
    tags = [m.group(1).strip().lower() for m in _BRACKET.finditer(raw) if m.group(1).strip()]
    joined = " ".join(tags)

    if any(k in joined for k in ("excited", "cheer", "bright", "hurray")):
        return {"ui_emotion": "excited", "tts_emotion": "excited", "tag": tags[0] if tags else "excited"}
    if any(k in joined for k in ("delighted", "warm", "laugh", "chuckle", "smiling", "giggle")):
        return {"ui_emotion": "happy", "tts_emotion": "delighted", "tag": tags[0] if tags else "warm"}
    if any(k in joined for k in ("sad", "sigh", "soft", "whisper", "hushed", "gentle")):
        return {"ui_emotion": "careful", "tts_emotion": "soft", "tag": tags[0] if tags else "soft"}
    if any(k in joined for k in ("urgent", "warning", "alert", "angry", "firm")):
        return {"ui_emotion": "careful", "tts_emotion": "urgent", "tag": tags[0] if tags else "urgent"}
    if any(k in joined for k in ("proud", "success", "complete")):
        return {"ui_emotion": "proud", "tts_emotion": "warm", "tag": tags[0] if tags else "warm"}
    if any(k in joined for k in ("curious", "wonder", "question")):
        return {"ui_emotion": "curious", "tts_emotion": "warm", "tag": tags[0] if tags else "curious"}

    low = strip_stage_tags(raw).lower()
    if any(w in low for w in ("error", "failed", "warning", "confirm", "caution", "careful")):
        return {"ui_emotion": "careful", "tts_emotion": "soft", "tag": ""}
    if any(w in low for w in ("congratulations", "mubarak", "great news", "completed", "kamyab")):
        return {"ui_emotion": "happy", "tts_emotion": "delighted", "tag": ""}
    return {"ui_emotion": "calm", "tts_emotion": "neutral", "tag": ""}


def detect_speech_language(text: str) -> str:
    """Detect whether text is Pashto, Urdu Arabic script, Roman Urdu/Hinglish, or English."""
    s = str(text or "").strip()
    if not s:
        return "english"
    # Pashto unique Arabic letters: ٹ پ چ خ ڈ ڑ ژ گ ڼ ې ۍ ځ څ ږ ښ
    if re.search(r"[\u067c\u0681\u0685\u0689\u0693\u0696\u069a\u06ab\u06bc\u06cd\u06d0]", s):
        return "pashto"
    if re.search(r"[\u0600-\u06ff]", s):
        if any(w in s for w in ("زه ", "ته ", "تاسو", "ستاسو", "څنګه", "مرسته", "پښتو", "په خیر", "مننه")):
            return "pashto"
        return "urdu_script"
    low = f" {s.lower()} "
    if any(w in low for w in (" sanga ye", " tsanga ", " zama ", " staso ", " pukhto", " pashto", " dera manana", " pa khair", " kawalay ")):
        return "pashto"
    if any(w in low for w in (
        " salam", " assalam", " kya ", " hai ", " hain ", " hoon ", " hu ", " karo ", " kar ",
        " ap ", " aap ", " tum ", " main ", " acha ", " theek ", " batao ", " kholo ", " band ",
    )):
        return "roman_urdu"
    return "english"


def sanitize_edge_text(text: str, lang: str = "english") -> str:
    """Clean punctuation quirks (Arabic '?' U+061F, Urdu full stop U+06D4) that cause Edge-TTS 500s."""
    t = strip_stage_tags(text)
    t = t.replace("\u061f", "?").replace("؟", "?").replace("\u06d4", ".").replace("۔", ".")
    t = re.sub(r"([!?.,])\s*\.{2,}", r"\1", t)
    t = re.sub(r"\.{3,}", ",", t).strip()
    if lang in ("pashto", "urdu_script") and t and t[-1] not in ".!?,":
        t += "."
    return t


def resolve_gemini_voice(persona: str = "mira", voice_hint: str = "") -> str:
    vh = str(voice_hint or "").strip()
    if vh in ("Aoede", "Charon", "Kore", "Fenrir", "Puck", "Zephyr", "Leda", "Orus"):
        return vh
    p = str(persona or "mira").strip().lower()
    if p in ("apex", "jarvis", "male") or "andrew" in vh.lower() or "asad" in vh.lower() or "ryan" in vh.lower() or "guy" in vh.lower():
        return DEFAULT_MALE_GEMINI_VOICE
    if p in ("core", "core0", "aria"):
        return DEFAULT_CORE_GEMINI_VOICE
    return DEFAULT_FEMALE_GEMINI_VOICE


def resolve_default_style(persona: str = "mira", emotion_hint: str = "") -> str:
    eh = str(emotion_hint or "").strip()
    if eh:
        prof = EMOTION_PROSODY.get(eh.lower())
        return prof["cue"] if prof else eh
    p = str(persona or "mira").strip().lower()
    if p in ("apex", "jarvis", "male"):
        return "calm, composed, confident and conversational"
    if p in ("core", "core0"):
        return "clear, crisp and responsive"
    return "warm, natural and gently expressive"


def _resolve_gemini_keys(explicit_key: str = "") -> list[str]:
    out: list[str] = []
    for k in (explicit_key, os.environ.get("GEMINI_API_KEY", ""), os.environ.get("GOOGLE_API_KEY", "")):
        ks = str(k or "").strip()
        if ks and ks not in out:
            out.append(ks)
    try:
        from core.llm import _PROVIDERS  # noqa: F401
        from core.config import load_config, get
        cfg = load_config()
        ck = str(get(cfg, "llm.gemini_api_key", "") or "").strip()
        if ck and ck not in out:
            out.append(ck)
    except Exception:
        pass
    try:
        appdata = os.environ.get("APPDATA", "")
        for p in (
            os.path.join(appdata, "MBACopilotPro", "gemini_key.json"),
            os.path.join(appdata, "AetherOS", "gemini_key.json"),
        ):
            if os.path.isfile(p):
                data = json.loads(open(p, encoding="utf-8").read() or "{}")
                kval = str(data.get("key") or data.get("apiKey") or "").strip()
                if kval and kval not in out and not kval.startswith("dpapi:"):
                    out.append(kval)
    except Exception:
        pass
    now = time.monotonic()
    with _COOLDOWN_LOCK:
        active = [k for k in out if _COOLDOWN_UNTIL.get(k, 0.0) <= now]
    return active or out


def _pcm16_to_wav(pcm_bytes: bytes, sample_rate: int = 24000, channels: int = 1) -> bytes:
    """Wrap raw 16-bit PCM mono audio into a valid RIFF WAV container."""
    buf = io.BytesIO()
    data_size = len(pcm_bytes)
    byte_rate = sample_rate * channels * 2
    block_align = channels * 2
    buf.write(b"RIFF")
    buf.write(struct.pack("<I", 36 + data_size))
    buf.write(b"WAVE")
    buf.write(b"fmt ")
    buf.write(struct.pack("<IHHIIHH", 16, 1, channels, sample_rate, byte_rate, block_align, 16))
    buf.write(b"data")
    buf.write(struct.pack("<I", data_size))
    buf.write(pcm_bytes)
    return buf.getvalue()


def _wav_to_pcm16(audio_bytes: bytes) -> bytes:
    """Extract raw PCM16 payload if already WAV (`RIFF`), otherwise return bytes as raw PCM."""
    if len(audio_bytes) > 44 and audio_bytes[:4] == b"RIFF" and audio_bytes[8:12] == b"WAVE":
        pos = audio_bytes.find(b"data")
        if pos != -1 and pos + 8 <= len(audio_bytes):
            sz = struct.unpack("<I", audio_bytes[pos + 4:pos + 8])[0]
            return audio_bytes[pos + 8:pos + 8 + sz]
    return audio_bytes


def _split_first_fast_sentence(segments: list[tuple[str, str]], max_chars: int = 140) -> list[tuple[str, str]]:
    """Balanced multi-segment chunker: fast opening segment + bounded subsequent segments to avoid multi-second gaps."""
    return _chunk_tts_segments(segments, first_max=max_chars, chunk_max=180)


def _chunk_tts_segments(
    segments: list[tuple[str, str]],
    *,
    first_max: int = 150,
    chunk_max: int = 180,
) -> list[tuple[str, str]]:
    """Split text into fast balanced segments (4-6s each) so synthesis stays ahead of playback."""
    if not segments:
        return segments
    out: list[tuple[str, str]] = []
    for idx, (st, raw_tx) in enumerate(segments):
        tx = " ".join(str(raw_tx or "").split()).strip()
        if not tx:
            continue
        limit = first_max if idx == 0 else chunk_max
        if len(tx) <= limit:
            out.append((st, tx))
            continue
        sents = [s.strip() for s in re.split(r"(?<=[.!?۔])\s+", tx) if s.strip()]
        if not sents:
            sents = [tx]
        # Avoid tiny 1.5s orphan opening chunk when merging first 2 short sentences fits within first_max
        cur = ""
        cur_limit = first_max if not out else chunk_max
        for sent in sents:
            if len(sent) > max(cur_limit + 40, 220):
                if cur:
                    out.append((st, cur))
                    cur = ""
                    cur_limit = chunk_max
                # Break oversized single sentence at comma/clause boundaries
                parts = re.split(r"(?<=[,;،])\s+", sent)
                sub = ""
                for pt in parts:
                    cand_sub = f"{sub} {pt}".strip() if sub else pt
                    if sub and len(cand_sub) > cur_limit:
                        out.append((st, sub))
                        sub = pt
                        cur_limit = chunk_max
                    else:
                        sub = cand_sub
                if sub:
                    cur = sub
                continue
            cand = f"{cur} {sent}".strip() if cur else sent
            if cur and len(cand) > cur_limit:
                out.append((st, cur))
                cur = sent
                cur_limit = chunk_max
            else:
                cur = cand
        if cur:
            out.append((st, cur))
    return out or list(segments)


def _cooldown_seconds_for_error(status_code: int, body_text: str) -> float:
    if status_code in (401, 403):
        return 900.0
    low = (body_text or "").lower()
    if any(k in low for k in ("per_day", "daily", "quota_limit_value\": \"0", "limit: 0")):
        return 1800.0
    m = re.search(r"retry\s+in\s+(\d+(?:\.\d+)?)s", low)
    if m:
        try:
            return max(10.0, min(90.0, float(m.group(1)) + 1.5))
        except ValueError:
            pass
    if "exceeded your current quota" in low or "quota" in low:
        return 300.0
    return 25.0


def _stream_single_tts_segment(
    seg_style: str,
    seg_text: str,
    *,
    keys: list[str],
    models: tuple[str, ...],
    gem_voice: str,
    r_val: float,
    timeout_s: float,
) -> Iterator[dict[str, Any]]:
    eff_style = seg_style
    if eff_style and r_val >= 1.08:
        eff_style = f"{eff_style}, brisk fluent pace"
    elif eff_style and r_val <= 0.90:
        eff_style = f"{eff_style}, calm measured pace"
    part: dict[str, Any] = {"text": seg_text}
    if eff_style:
        part["speechMetadata"] = {"style": eff_style}
    body = {
        "contents": [{"role": "user", "parts": [part]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {
                "voiceConfig": {
                    "prebuiltVoiceConfig": {"voiceName": gem_voice}
                }
            },
        },
    }
    for k in keys:
        for idx_m, mdl in enumerate(models):
            ckey = f"{k[:10]}:{mdl}"
            if _bve_post is _ORIG_BVE_POST or requests.post is _ORIG_BVE_POST:
                with _COOLDOWN_LOCK:
                    if _COOLDOWN_UNTIL.get(ckey, 0.0) > time.monotonic():
                        continue
            url = f"{GEMINI_TTS_BASE_URL}/{mdl}:streamGenerateContent?alt=sse"
            per_to = min(timeout_s, 10.0) if idx_m == 0 and len(models) > 1 else timeout_s
            try:
                resp = _bve_post(
                    url,
                    json=body,
                    headers={"x-goog-api-key": k, "Content-Type": "application/json"},
                    stream=True,
                    timeout=per_to,
                )
            except Exception:
                if requests.post is _ORIG_BVE_POST:
                    with _COOLDOWN_LOCK:
                        _COOLDOWN_UNTIL[ckey] = time.monotonic() + 45.0
                continue
            if resp.status_code in (401, 403, 429):
                err_txt = ""
                try:
                    err_txt = resp.text[:400]
                    resp.close()
                except Exception:
                    pass
                with _COOLDOWN_LOCK:
                    _COOLDOWN_UNTIL[ckey] = time.monotonic() + _cooldown_seconds_for_error(resp.status_code, err_txt)
                continue
            if resp.status_code != 200:
                try:
                    resp.close()
                except Exception:
                    pass
                continue
            emitted = False
            try:
                for raw_line in resp.iter_lines(decode_unicode=True):
                    if not raw_line or not raw_line.startswith("data:"):
                        continue
                    obj = json.loads(raw_line[5:].strip())
                    cands = obj.get("candidates") or []
                    parts = (cands[0].get("content") or {}).get("parts") or [] if cands else []
                    for p in parts:
                        ind = p.get("inlineData") or {}
                        b64 = ind.get("data")
                        if b64:
                            raw = base64.b64decode(b64)
                            pcm = _wav_to_pcm16(raw)
                            if pcm:
                                emitted = True
                                yield {
                                    "pcm_b64": base64.b64encode(pcm).decode("ascii"),
                                    "pcm_bytes": pcm,
                                    "model": mdl,
                                    "voice": gem_voice,
                                    "style": seg_style,
                                }
            except Exception:
                if not emitted and requests.post is _ORIG_BVE_POST:
                    with _COOLDOWN_LOCK:
                        _COOLDOWN_UNTIL[ckey] = time.monotonic() + 45.0
            finally:
                try:
                    resp.close()
                except Exception:
                    pass
            if emitted:
                return


def iter_gemini_tts_stream_events(
    text: str,
    *,
    persona: str = "mira",
    voice: str = "",
    emotion: str = "",
    api_key: str = "",
    fast_mode: bool = True,
    rate: float = 1.0,
    timeout_s: float = 14.0,
) -> Iterator[dict[str, Any]]:
    """Yield live 24kHz PCM16 chunks with balanced segmenting and explicit mid-stream failure events."""
    from concurrent.futures import ThreadPoolExecutor

    keys = _resolve_gemini_keys(api_key)
    if not keys:
        return

    base_style = resolve_default_style(persona, emotion)
    segments, _ = split_reply(text, style=base_style, base=base_style)
    if not segments:
        segments = [(base_style, strip_stage_tags(text) or "Ready.")]
    segments = _chunk_tts_segments(segments)
    try:
        r_val = float(rate or 1.0)
    except (TypeError, ValueError):
        r_val = 1.0

    gem_voice = resolve_gemini_voice(persona, voice)
    models = (GEMINI_TTS_FAST_MODEL, GEMINI_TTS_PRO_MODEL) if fast_mode else (GEMINI_TTS_PRO_MODEL, GEMINI_TTS_FAST_MODEL)

    # Stream segment 0 immediately without competing concurrent POST at t=0 (avoids burst 429s)
    seg0_emitted = False
    seg_pool = ThreadPoolExecutor(max_workers=1) if len(segments) > 1 else None
    next_fut = None
    try:
        def _collect(seg_pair: tuple[str, str]) -> list[dict[str, Any]]:
            return list(_stream_single_tts_segment(
                seg_pair[0], seg_pair[1],
                keys=keys, models=models, gem_voice=gem_voice, r_val=r_val, timeout_s=timeout_s,
            ))

        for ch in _stream_single_tts_segment(
            segments[0][0], segments[0][1],
            keys=keys, models=models, gem_voice=gem_voice, r_val=r_val, timeout_s=timeout_s,
        ):
            seg0_emitted = True
            # Start background prefetch of segment 1 ONLY after segment 0 yields audio safely
            if seg_pool is not None and next_fut is None:
                next_fut = seg_pool.submit(_collect, segments[1])
            yield {"type": "chunk", **ch}

        if not seg0_emitted:
            yield {
                "type": "segment_failed",
                "failed_index": 0,
                "remaining_text": " ".join(s[1] for s in segments if s[1]),
            }
            return

        for idx in range(1, len(segments)):
            cur_fut = next_fut
            next_fut = seg_pool.submit(_collect, segments[idx + 1]) if (seg_pool is not None and idx + 1 < len(segments)) else None
            try:
                chunks = cur_fut.result(timeout=timeout_s + 4.0) if cur_fut is not None else _collect(segments[idx])
            except Exception:
                chunks = []
            if not chunks:
                yield {
                    "type": "segment_failed",
                    "failed_index": idx,
                    "remaining_text": " ".join(s[1] for s in segments[idx:] if s[1]),
                }
                return
            for ch in chunks:
                yield {"type": "chunk", **ch}
    finally:
        if seg_pool is not None:
            seg_pool.shutdown(wait=False)


def iter_gemini_tts_pcm_chunks(
    text: str,
    *,
    persona: str = "mira",
    voice: str = "",
    emotion: str = "",
    api_key: str = "",
    fast_mode: bool = True,
    rate: float = 1.0,
    timeout_s: float = 14.0,
) -> Iterator[dict[str, Any]]:
    """Yield live 24kHz PCM16 audio chunks via Gemini 3.8 TTS SSE (backward-compatible iterator)."""
    for ev in iter_gemini_tts_stream_events(
        text,
        persona=persona,
        voice=voice,
        emotion=emotion,
        api_key=api_key,
        fast_mode=fast_mode,
        rate=rate,
        timeout_s=timeout_s,
    ):
        if ev.get("type") == "chunk":
            yield {k: v for k, v in ev.items() if k != "type"}


def synthesize_gemini_tts_wav(
    text: str,
    *,
    persona: str = "mira",
    voice: str = "",
    emotion: str = "",
    api_key: str = "",
    fast_mode: bool = True,
    rate: float = 1.0,
) -> dict[str, Any] | None:
    """Collect streamed Gemini 3.8 TTS segments into a single clean WAV payload."""
    pcm_all = bytearray()
    used_model = ""
    used_voice = ""
    for chunk in iter_gemini_tts_pcm_chunks(
        text, persona=persona, voice=voice, emotion=emotion, api_key=api_key, fast_mode=fast_mode, rate=rate
    ):
        pcm_all.extend(chunk["pcm_bytes"])
        used_model = chunk["model"]
        used_voice = chunk["voice"]
    if len(pcm_all) < 400:
        return None
    wav_bytes = _pcm16_to_wav(bytes(pcm_all), sample_rate=24000, channels=1)
    return {
        "ok": True,
        "status": "ok",
        "provider": "gemini-tts",
        "engine": used_model or GEMINI_TTS_FAST_MODEL,
        "voice": used_voice or resolve_gemini_voice(persona, voice),
        "audio": base64.b64encode(wav_bytes).decode("ascii"),
        "format": "audio/wav",
        "length": len(wav_bytes),
    }


def _extract_edge_style(text: str, emotion: str = "", rate: float = 1.0) -> tuple[str, str]:
    base_rate = "+0%"
    base_pitch = "+0Hz"
    emo = str(emotion or "").strip().lower()
    if emo in EMOTION_PROSODY:
        p = EMOTION_PROSODY[emo]
        base_rate, base_pitch = p["rate"], p["pitch"]
    else:
        m = _BRACKET.search(text or "")
        if m:
            low = m.group(1).lower()
            for k, prof in EMOTION_PROSODY.items():
                if k in low:
                    base_rate, base_pitch = prof["rate"], prof["pitch"]
                    break
    try:
        r_mult = float(rate or 1.0)
    except (TypeError, ValueError):
        r_mult = 1.0
    if abs(r_mult - 1.0) >= 0.02:
        try:
            emo_pct = int(base_rate.rstrip("%") or "0")
        except ValueError:
            emo_pct = 0
        total_pct = max(-25, min(45, emo_pct + round((r_mult - 1.0) * 100)))
        base_rate = f"{total_pct:+d}%"
    return base_rate, base_pitch


def synthesize_edge_tts_mp3(
    text: str,
    *,
    persona: str = "mira",
    voice: str = "",
    emotion: str = "",
    rate: float = 1.0,
) -> dict[str, Any] | None:
    """Language-aware Edge Neural fallback with Arabic-punctuation fix (works cleanly when Gemini is unavailable)."""
    import edge_tts

    lang = detect_speech_language(text)
    clean = sanitize_edge_text(text, lang=lang)
    if not clean:
        clean = "Ready."

    is_female = str(persona or "mira").strip().lower() in ("soulmate", "mira", "female", "core", "core0")
    candidates: list[str] = []
    if voice and not str(voice).isdigit() and voice not in ("Aoede", "Charon", "Kore", "Fenrir", "Puck"):
        if not (lang in ("english", "roman_urdu") and "ur-PK-UzmaNeural" in voice):
            candidates.append(voice)

    if lang == "urdu_script":
        candidates.extend(
            ["ur-PK-UzmaNeural", "ur-IN-GulNeural", "en-US-AvaMultilingualNeural"]
            if is_female
            else ["ur-PK-AsadNeural", "ur-IN-SalmanNeural", "en-US-AndrewMultilingualNeural"]
        )
    else:
        candidates.extend(
            ["en-US-AvaMultilingualNeural", "en-US-JennyNeural", "en-US-AriaNeural"]
            if is_female
            else ["en-US-AndrewMultilingualNeural", "en-GB-RyanNeural", "en-US-GuyNeural"]
        )

    seen: set[str] = set()
    voice_chain = [v for v in candidates if v and not (v in seen or seen.add(v))]
    rate_str, pitch = _extract_edge_style(text, emotion, rate=rate)

    async def _try_all():
        for vc in voice_chain:
            # First try with gentle prosody only when non-default on Multilingual voices; otherwise plain reliable call
            attempts = [(rate_str, pitch), (None, None)] if (rate_str != "+0%" or pitch != "+0Hz") else [(None, None)]
            for r_arg, p_arg in attempts:
                try:
                    kwargs = {}
                    if r_arg and r_arg != "+0%":
                        kwargs["rate"] = r_arg
                    if p_arg and p_arg != "+0Hz":
                        kwargs["pitch"] = p_arg
                    comm = edge_tts.Communicate(clean, vc, **kwargs)
                    buf = bytearray()
                    async for ch in comm.stream():
                        if ch["type"] == "audio":
                            buf.extend(ch["data"])
                    if len(buf) > 100:
                        return vc, bytes(buf)
                except Exception:
                    continue
        return "", b""

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        used_voice, mp3_bytes = loop.run_until_complete(_try_all())
    finally:
        loop.close()

    if not mp3_bytes:
        return None
    return {
        "ok": True,
        "status": "ok",
        "provider": "edge-tts",
        "engine": "edge-tts",
        "voice": used_voice,
        "audio": base64.b64encode(mp3_bytes).decode("ascii"),
        "format": "audio/mp3",
        "length": len(mp3_bytes),
    }


def synthesize_speech_payload(
    text: str,
    *,
    persona: str = "mira",
    provider: str = "auto",
    voice: str = "",
    emotion: str = "",
    api_key: str = "",
    rate: float = 1.0,
) -> dict[str, Any]:
    """Unified BA Voice Engine entrypoint: Gemini 3.8 Expressive TTS -> SynVoice -> Edge-TTS -> SAPI5 WAV."""
    raw_text = str(text or "").strip() or "Ready."
    prov = str(provider or "auto").strip().lower()
    p_norm = str(persona or "soulmate").strip().lower()
    is_female = p_norm in ("soulmate", "mira", "female")

    # 1. Explicit SynVoice request
    if prov == "synvoice":
        try:
            from core.synvoice_client import synvoice
            syn_res = synvoice.synthesize(strip_stage_tags(raw_text), voice_id=voice or None, character=p_norm)
            if syn_res.get("status") == "ok" and syn_res.get("audio_bytes"):
                ab = syn_res["audio_bytes"]
                return {
                    "ok": True,
                    "status": "ok",
                    "provider": "synvoice",
                    "engine": "synvoice",
                    "voice": syn_res.get("voice_name") or str(syn_res.get("voice_id") or ""),
                    "audio": base64.b64encode(ab).decode("ascii"),
                    "format": "audio/mp3",
                    "length": len(ab),
                }
        except Exception:
            pass

    # 2. Primary BA Agent Expressive Voice: Gemini 3.8 TTS (unless explicitly forced to edge-tts only)
    if prov in ("auto", "ba", "ba-gemini", "gemini", "gemini-tts", "expressive"):
        gem_res = synthesize_gemini_tts_wav(
            raw_text,
            persona=p_norm,
            voice=voice,
            emotion=emotion,
            api_key=api_key,
            fast_mode=(prov != "expressive"),
            rate=rate,
        )
        if gem_res and gem_res.get("audio"):
            return gem_res

    # 3. Language-aware Edge Neural fallback (with prosody + punctuation sanitization)
    try:
        edge_res = synthesize_edge_tts_mp3(raw_text, persona=p_norm, voice=voice, emotion=emotion, rate=rate)
        if edge_res and edge_res.get("audio"):
            return edge_res
    except Exception:
        pass

    # 4. Offline Windows SAPI5 WAV fallback
    if os.name == "nt":
        try:
            from core import desktop_skills
            clean_sapi = strip_stage_tags(raw_text)[:600] or "Ready."
            want_gender = "Female" if is_female else "Male"
            ps_txt = desktop_skills._ps_quote(clean_sapi)
            ps_sapi = (
                "Add-Type -AssemblyName System.Speech; "
                "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                "try { "
                "$v = $s.GetInstalledVoices() | Where-Object { $_.Enabled -and $_.VoiceInfo.Gender -eq '" + want_gender + "' } | Select-Object -First 1; "
                "if ($v) { $s.SelectVoice($v.VoiceInfo.Name) } "
                "} catch {}; "
                "$ms = New-Object System.IO.MemoryStream; "
                "$s.SetOutputToWaveStream($ms); "
                "$s.Speak(" + ps_txt + "); "
                "[Convert]::ToBase64String($ms.ToArray())"
            )
            rc_s, out_s, _ = desktop_skills._run_ps(ps_sapi, timeout_s=12.0)
            b64_wav = (out_s or "").strip().splitlines()[-1].strip() if rc_s == 0 and (out_s or "").strip() else ""
            if len(b64_wav) > 200:
                return {
                    "ok": True,
                    "status": "ok",
                    "provider": "windows-sapi",
                    "engine": "windows-sapi",
                    "voice": want_gender,
                    "audio": b64_wav,
                    "format": "audio/wav",
                    "length": len(b64_wav),
                }
        except Exception:
            pass

    return {"ok": False, "status": "error", "error": "TTS synthesis unavailable across Gemini, Edge, and SAPI5."}
