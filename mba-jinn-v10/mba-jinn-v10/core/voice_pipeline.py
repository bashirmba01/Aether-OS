# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
r"""Voice pipeline (Phase 3 backend, v11): wake word -> STT -> brain -> TTS
as ONE pipeline, with explicit states.

    idle -> listening -> thinking -> speaking -> idle
                    \-> error -> idle

No new cloud dependency: it wires the existing pieces —
``core/wake.py`` (WakeWord), ``core/stt.py`` (make_stt / SpeechToText),
``core/tts.py`` (make_tts / TextToSpeech) — and the brain is any
callable ``text -> reply`` (normally ``agent_api.ask_agent``). Every
component is injectable, so tests use fakes and no microphone, model
download, or network is needed.

Voice notes via WhatsApp (see ``core/hud_actions.handle_whatsapp_voice_note``):
download the voice note via the Cloud API media endpoint, transcribe it
with the same STT used here, run the brain, and reply as a voice note
where the API allows — that path lives in ``core/whatsapp_cloud.py``
(``download_media`` / ``send_audio``) with injectable HTTP, no live
credentials. WhatsApp audio upload is a Cloud API media-upload call;
if Meta rejects the format, the pipeline falls back to a text reply
and says so instead of failing silently.
"""

from __future__ import annotations

import time
from typing import Any, Callable

from core.config import get
from core.emotion import EmotionState

PIPELINE_STATES = ("idle", "listening", "thinking", "speaking", "error")


class VoicePipeline:
    """One voice turn: wake -> listen -> think -> speak.

    ``wake``: object with ``wait(timeout) -> bool`` (core.wake.WakeWord).
    ``stt``: object with ``listen(seconds) -> str`` or ``transcribe(path) -> str``.
    ``tts``: object with ``speak(text, out_path=None) -> str``.
    ``brain``: callable ``(text) -> reply str``.
    Any of them may be None (that stage is skipped / raises a clear error
    only when actually used). ``on_state`` is called on every transition
    with ``(state, detail)`` — the server forwards these to the SSE stream
    (and to the emotion machine).
    """

    def __init__(self, config: dict | None = None, *,
                 wake=None, stt=None, tts=None, brain: Callable[[str], str] | None = None,
                 on_state: Callable[[str, str], None] | None = None,
                 emotion: EmotionState | None = None):
        cfg = config or {}
        self.config = cfg
        self.wake = wake
        self.stt = stt
        self.tts = tts
        self.brain = brain
        self.on_state = on_state
        self.emotion = emotion
        self.state = "idle"
        self.listen_seconds = float(get(cfg, "voice_pipeline.listen_seconds", 5.0) or 5.0)
        self.last_transcript = ""
        self.last_reply = ""
        self.last_error = ""
        self.history: list[dict[str, Any]] = []

    # -- state --------------------------------------------------------------
    def _set_state(self, state: str, detail: str = "") -> None:
        self.state = state
        self.history.append({"state": state, "detail": detail, "ts": time.time()})
        self.history = self.history[-100:]
        if self.emotion is not None:
            voice_state = state if state in ("listening", "speaking") else ""
            task_state = {"thinking": "thinking", "error": "error"}.get(state, "")
            try:
                self.emotion.derive(task_state=task_state, voice_state=voice_state)
            except Exception:
                pass
        if self.on_state is not None:
            try:
                self.on_state(state, detail)
            except Exception:
                pass

    # -- stages ---------------------------------------------------------------
    def wait_for_wake(self, timeout: float | None = None) -> bool:
        """Block until the wake word is heard (or timeout). No wake
        component configured -> returns True immediately (push-to-talk
        / HUD-button mode: the user already asked to listen)."""
        if self.wake is None:
            return True
        return bool(self.wake.wait(timeout=timeout))

    def listen_once(self, seconds: float | None = None) -> str:
        """Record + transcribe one utterance. Raises RuntimeError with a
        clear message when no STT is configured."""
        if self.stt is None:
            raise RuntimeError(
                "No STT configured for the voice pipeline — set stt.provider "
                "in config.yaml (local faster-whisper needs requirements-audio.txt).")
        self._set_state("listening")
        try:
            if hasattr(self.stt, "listen"):
                text = str(self.stt.listen(seconds if seconds is not None else self.listen_seconds) or "")
            else:
                raise RuntimeError("STT object has no listen() method.")
        except Exception:
            self._set_state("error", "stt failed")
            raise
        self.last_transcript = text.strip()
        return self.last_transcript

    def think(self, text: str) -> str:
        """Run the brain on *text*. No brain -> echoes a clear message."""
        self._set_state("thinking")
        if self.brain is None:
            raise RuntimeError("No brain wired into the voice pipeline.")
        reply = str(self.brain(text) or "")
        self.last_reply = reply
        return reply

    def speak(self, text: str, out_path: str | None = None) -> str:
        """Speak *text* via TTS; returns the audio path (or '')."""
        if self.tts is None:
            raise RuntimeError(
                "No TTS configured for the voice pipeline — set tts.provider "
                "in config.yaml (local Piper needs requirements-audio.txt).")
        self._set_state("speaking")
        try:
            if out_path is not None:
                return str(self.tts.speak(text, out_path) or "")
            return str(self.tts.speak(text) or "")
        except Exception:
            self._set_state("error", "tts failed")
            raise

    # -- one full turn ---------------------------------------------------------
    def run_turn(self, *, text: str | None = None, speak_reply: bool = True,
                 out_path: str | None = None) -> dict[str, Any]:
        """One complete voice turn. Pass ``text`` to skip listening
        (typed / WhatsApp-voice-note path); otherwise listen from the mic.
        Returns ``{ok, transcript, reply, audio_path, state}``."""
        try:
            transcript = text.strip() if text else self.listen_once()
            if not transcript:
                self._set_state("idle", "empty transcript")
                return {"ok": True, "transcript": "", "reply": "",
                        "audio_path": "", "state": "idle", "note": "Nothing heard."}
            reply = self.think(transcript)
            audio_path = ""
            if speak_reply and reply:
                audio_path = self.speak(reply, out_path=out_path)
            self._set_state("idle", "turn complete")
            return {"ok": True, "transcript": transcript, "reply": reply,
                    "audio_path": audio_path, "state": "idle"}
        except Exception as exc:
            self.last_error = str(exc)
            self._set_state("error", str(exc)[:200])
            return {"ok": False, "transcript": self.last_transcript,
                    "reply": self.last_reply, "audio_path": "",
                    "state": "error", "error": str(exc)}

    def run_listening_loop(self, *, max_turns: int = 1,
                           wake_timeout: float | None = 30.0) -> list[dict[str, Any]]:
        """Wait for the wake word, then run up to ``max_turns`` turns.
        Returns one result dict per turn (empty list if no wake word)."""
        results: list[dict[str, Any]] = []
        for _ in range(max(1, int(max_turns))):
            if not self.wait_for_wake(timeout=wake_timeout):
                break
            results.append(self.run_turn())
        self._set_state("idle", "listening loop ended")
        return results


def make_voice_pipeline(config: dict | None = None, **overrides) -> VoicePipeline:
    """Build a pipeline from config (lazy: wake/STT/TTS objects are only
    created when their providers are configured and importable).

    Config: ``voice_pipeline.listen_seconds``; wake word from
    ``audio.wake_word`` / ``audio.wake_model_path``; STT/TTS via the
    existing ``core.stt.make_stt`` / ``core.tts.make_tts`` factories.
    Anything that fails to construct is left as None with the reason
    recorded on the pipeline (``pipeline.construction_errors``) — the
    pipeline still imports and the error surfaces only when that stage
    is actually used.
    """
    cfg = config or {}
    errors: dict[str, str] = {}
    wake = overrides.get("wake")
    stt = overrides.get("stt")
    tts = overrides.get("tts")
    if wake is None and get(cfg, "voice_pipeline.wake_enabled", True):
        try:
            from core.wake import WakeWord
            wake = WakeWord(wake_word=str(get(cfg, "audio.wake_word", "jinn") or "jinn"),
                            model_path=str(get(cfg, "audio.wake_model_path", "") or ""))
        except Exception as exc:  # e.g. openwakeword not installed / no model
            errors["wake"] = str(exc)
            wake = None
    if stt is None:
        try:
            from core.stt import make_stt
            stt = make_stt(cfg)
        except Exception as exc:
            errors["stt"] = str(exc)
            stt = None
    if tts is None:
        try:
            from core.tts import make_tts
            tts = make_tts(cfg)
        except Exception as exc:
            errors["tts"] = str(exc)
            tts = None
    pipe = VoicePipeline(cfg, wake=wake, stt=stt, tts=tts,
                         brain=overrides.get("brain"),
                         on_state=overrides.get("on_state"),
                         emotion=overrides.get("emotion"))
    pipe.construction_errors = errors  # type: ignore[attr-defined]
    return pipe
