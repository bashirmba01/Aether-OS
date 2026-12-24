# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source.
"""API Doctor for MBA JINN — "sab working me hai?" ka ek jawab.

:func:`check_apis` har configured provider/key ka live smoke test karta
hai (1 chhota call) aur report deta hai:

- ``ok``            ✅  — key set hai aur provider jawab de raha hai
- ``failed``        ❌  — key set hai lekin call fail hui (wajah ke saath)
- ``not_configured`` ⚪ — key/app hi set nahi (koi error nahi, bas khaali)

Network chahiye; har check apne try/except me hai — ek ka fail hona
doosron ko nahi rokta. Tests me sab mocked hai (koi real network nahi).
"""

from __future__ import annotations

import os
import tempfile
import wave

from core.config import get

STATUS_OK = "ok"
STATUS_FAILED = "failed"
STATUS_NOT_CONFIGURED = "not_configured"

_SYMBOL = {
    STATUS_OK: "\u2705",
    STATUS_FAILED: "\u274c",
    STATUS_NOT_CONFIGURED: "\u26aa",
}


def _result(name: str, kind: str, status: str, detail: str = "") -> dict:
    return {"name": name, "kind": kind, "status": status, "detail": detail}


def _silent_wav(path: str, seconds: float = 1.0,
                sample_rate: int = 16000) -> str:
    """1s khamosh WAV banao — STT smoke test ke liye kaafi hai."""
    frames = b"\x00\x00" * int(seconds * sample_rate)
    with wave.open(path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(frames)
    return path


# ---------------------------------------------------------------------------
# LLM checks
# ---------------------------------------------------------------------------

def _check_llm(cfg: dict) -> list:
    from core import llm as llm_mod

    out = []
    # Ollama: no key needed — bas server chahiye.
    try:
        ok = llm_mod.OllamaLLM(
            host=get(cfg, "llm.host", "http://localhost:11434")).is_available()
        out.append(_result(
            "ollama (local)", "llm",
            STATUS_OK if ok else STATUS_FAILED,
            "local server jawab de raha hai" if ok
            else "Ollama nahi chal raha — https://ollama.com se install karein",
        ))
    except Exception as exc:
        out.append(_result("ollama (local)", "llm", STATUS_FAILED, str(exc)[:150]))

    active_provider = str(get(cfg, "llm.provider", "") or "").strip().lower()
    for provider, info in sorted(llm_mod._PROVIDERS.items()):
        key = (
            get(cfg, f"llm.{provider}_api_key", "")
            or (get(cfg, "llm.api_key", "") if provider == active_provider else "")
            or os.environ.get(info["env_var"], "")
        )
        if not key:
            out.append(_result(
                provider, "llm", STATUS_NOT_CONFIGURED,
                f"key nahi mili ({info['env_var']}); free key: {info['key_url']}",
            ))
            continue
        probe = dict(cfg)
        probe["llm"] = dict(cfg.get("llm") or {})
        probe["llm"]["provider"] = provider
        try:
            client = llm_mod.make_llm(probe)
            ok = client.is_available()
            out.append(_result(
                provider, "llm",
                STATUS_OK if ok else STATUS_FAILED,
                f"model: {client.model}" if ok
                else "key maujood hai lekin provider ne mana kar diya (key ghalat/expired?)",
            ))
        except Exception as exc:
            out.append(_result(provider, "llm", STATUS_FAILED, str(exc)[:150]))
    return out


# ---------------------------------------------------------------------------
# STT / TTS checks
# ---------------------------------------------------------------------------

def _check_stt(cfg: dict) -> list:
    from core import stt as stt_mod

    out = []
    # local: sirf package maujood hona check karte hain (model download
    # me waqt lag sakta hai, is liye poora load nahi karte).
    try:
        import faster_whisper  # noqa: F401
        out.append(_result("stt/local (whisper)", "stt", STATUS_OK,
                           "faster-whisper installed"))
    except ImportError:
        out.append(_result("stt/local (whisper)", "stt", STATUS_NOT_CONFIGURED,
                           "pip install -r requirements-audio.txt"))

    fd, wav = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    try:
        _silent_wav(wav)
        for provider, cls, env_var, key_url in [
            ("stt/groq", stt_mod.GroqSTT, "GROQ_API_KEY",
             "https://console.groq.com/keys"),
            ("stt/openai", stt_mod.OpenAISTT, "OPENAI_API_KEY",
             "https://platform.openai.com/api-keys"),
        ]:
            key = os.environ.get(env_var, "") or get(
                cfg, f"stt.{provider.split('/')[1]}_api_key", "")
            if not key:
                out.append(_result(provider, "stt", STATUS_NOT_CONFIGURED,
                                   f"key nahi mili ({env_var}); {key_url}"))
                continue
            try:
                text = cls(api_key=key).transcribe(wav)
                out.append(_result(provider, "stt", STATUS_OK,
                                   f"transcribe OK (khaali audio -> {text!r})"))
            except Exception as exc:
                out.append(_result(provider, "stt", STATUS_FAILED,
                                   str(exc)[:150]))
        # deepgram
        key = get(cfg, "stt.api_key", "") or os.environ.get("DEEPGRAM_API_KEY", "")
        if not key:
            out.append(_result("stt/deepgram", "stt", STATUS_NOT_CONFIGURED,
                               "key nahi mili (DEEPGRAM_API_KEY); "
                               "https://console.deepgram.com"))
        else:
            try:
                text = stt_mod.DeepgramSTT(api_key=key).transcribe(wav)
                out.append(_result("stt/deepgram", "stt", STATUS_OK,
                                   f"transcribe OK ({text!r})"))
            except Exception as exc:
                out.append(_result("stt/deepgram", "stt", STATUS_FAILED,
                                   str(exc)[:150]))
    finally:
        try:
            os.remove(wav)
        except OSError:
            pass
    return out


def _check_tts(cfg: dict) -> list:
    from core import tts as tts_mod

    out = []
    try:
        import piper  # noqa: F401
        out.append(_result("tts/local (piper)", "tts", STATUS_OK,
                           "piper-tts installed"))
    except ImportError:
        out.append(_result("tts/local (piper)", "tts", STATUS_NOT_CONFIGURED,
                           "pip install -r requirements-audio.txt"))

    try:
        import edge_tts  # noqa: F401
        out.append(_result("tts/edge (free, no key)", "tts", STATUS_OK,
                           "edge-tts installed — ur-PK voices tayyar"))
    except ImportError:
        out.append(_result("tts/edge (free, no key)", "tts", STATUS_NOT_CONFIGURED,
                           "pip install edge-tts"))

    fd, tmp = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    try:
        for name, cls, env_var, key_url, kwargs in [
            ("tts/deepgram", tts_mod.DeepgramTTS, "DEEPGRAM_API_KEY",
             "https://console.deepgram.com", {}),
            ("tts/groq", tts_mod.GroqTTS, "GROQ_API_KEY",
             "https://console.groq.com/keys", {}),
            ("tts/openai", tts_mod.OpenAITTS, "OPENAI_API_KEY",
             "https://platform.openai.com/api-keys", {}),
        ]:
            key = os.environ.get(env_var, "")
            if not key:
                out.append(_result(name, "tts", STATUS_NOT_CONFIGURED,
                                   f"key nahi mili ({env_var}); {key_url}"))
                continue
            try:
                cls(api_key=key, **kwargs).synthesize("test", tmp)
                out.append(_result(name, "tts", STATUS_OK,
                                   "1-lafz ka test OK"))
            except Exception as exc:
                detail = str(exc)[:150]
                if "groq" in name and "400" in detail:
                    detail += (" — Groq TTS models ke liye pehle "
                               "console.groq.com/playground me terms accept karein")
                out.append(_result(name, "tts", STATUS_FAILED, detail))
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
    return out


# ---------------------------------------------------------------------------
# Free no-key tools
# ---------------------------------------------------------------------------

def _check_free_tools(cfg: dict) -> list:
    from core import free_apis

    out = []
    city = get(cfg, "location.city", "Quetta") or "Quetta"
    checks = [
        ("weather (open-meteo)", lambda: free_apis.weather(city, cfg)),
        ("currency (frankfurter)",
         lambda: free_apis.convert_currency(1, "USD", "PKR")),
        ("prayer-times (aladhan)", lambda: free_apis.prayer_times(city, cfg)),
    ]
    for name, fn in checks:
        try:
            detail = fn()
            out.append(_result(name, "tool", STATUS_OK, detail[:120]))
        except Exception as exc:
            out.append(_result(name, "tool", STATUS_FAILED, str(exc)[:150]))
    return out


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def check_apis(cfg: dict) -> list:
    """Run every smoke check; return a list of result dicts.

    Never raises — har check apne try/except me lipta hai.
    """
    results = []
    for section in (_check_llm, _check_stt, _check_tts, _check_free_tools):
        try:
            results.extend(section(cfg))
        except Exception as exc:  # section-level safety net
            results.append(_result(getattr(section, "__name__", "section"),
                                   "tool", STATUS_FAILED, str(exc)[:150]))
    return results


def format_report(results: list) -> str:
    """Results ko parhne-layak report banao (✅/❌/⚪)."""
    lines = ["MBA JINN — API Doctor report", ""]
    counts = {STATUS_OK: 0, STATUS_FAILED: 0, STATUS_NOT_CONFIGURED: 0}
    for r in results:
        status = r.get("status", STATUS_FAILED)
        counts[status] = counts.get(status, 0) + 1
        sym = _SYMBOL.get(status, "?")
        line = f"{sym} {r.get('name', '?')}"
        if r.get("detail"):
            line += f" — {r['detail']}"
        lines.append(line)
    lines.append("")
    lines.append(
        f"Khulasa: {counts[STATUS_OK]} kaam kar rahe, "
        f"{counts[STATUS_FAILED]} fail, "
        f"{counts[STATUS_NOT_CONFIGURED]} configure nahi."
    )
    return "\n".join(lines)
