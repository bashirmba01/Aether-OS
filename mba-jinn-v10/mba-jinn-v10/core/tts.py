# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Text-to-speech providers for MBA JINN.

- ``local`` (default): fully offline via Piper
  (https://github.com/OHF-Noise/piper) — fast, no GPU, no keys.
- ``deepgram``: cloud Aura voices, free tier (https://console.deepgram.com).
- ``groq``: cloud, fast (same GROQ_API_KEY as the LLM).
- ``openai``: cloud ``tts-1``, paid (https://platform.openai.com/api-keys).
- ``edge``: FREE, no API key — Microsoft's online voices via the
  ``edge-tts`` package (``pip install edge-tts``). Unofficial endpoint:
  it works today, but Microsoft can change it any time. Includes
  ``ur-PK-AsadNeural`` / ``ur-PK-AsimNeural`` (Urdu, Pakistan) — the
  best free Urdu voice option we have found.

Install on Windows::
    pip install -r requirements-audio.txt

requirements-audio.txt is expected to contain (minimum):
    piper-tts>=1.2
    sounddevice>=0.4
    numpy>=1.24

Voice models (.onnx + .onnx.json) are NOT pip packages — download them
from https://huggingface.co/rhasspy/piper-voices and place them in
``~/.stonic/voices/`` (or any folder, and pass it as ``models_dir``).
Examples:
    en_US-lessac-medium.onnx + en_US-lessac-medium.onnx.json
    ur_PK-asad-medium.onnx     + ur_PK-asad-medium.onnx.json   (Urdu voice)

These paths are Windows-tested, but the code itself is cross-platform.
Module imports must be lazy so that `import core.tts` succeeds even with
zero audio deps installed.
"""

import os
import tempfile

import requests

from core.config import get


class TextToSpeech:
    """Offline TTS via Piper.

    Args:
        voice: voice model name without extension, e.g.
            "en_US-lessac-medium". A matching ``<voice>.onnx`` and
            ``<voice>.onnx.json`` must exist in the voices directory.
        models_dir: folder containing voice .onnx files. Defaults to
            ``~/.stonic/voices/``.
        speaker: speaker id for multi-speaker voices (0 = default).
    """

    VOICES_HINT = "https://huggingface.co/rhasspy/piper-voices"

    def __init__(self, voice: str = "en_US-lessac-medium",
                 models_dir: "str | None" = None, speaker: int = 0):
        self.voice = voice
        self.models_dir = os.path.expanduser(models_dir) if models_dir else \
            os.path.join(os.path.expanduser("~"), ".stonic", "voices")
        self.speaker = speaker

    def _voice_paths(self):
        onnx = os.path.join(self.models_dir, self.voice + ".onnx")
        config = onnx + ".json"
        return onnx, config

    def speak(self, text: str, out_path: "str | None" = None) -> str:
        """Synthesize ``text`` to a WAV file and play it.

        Args:
            text: text to speak.
            out_path: where to write the WAV. Defaults to the previous
                default temp path (``_mbajinn_last_speak.wav`` next to the
                voice model).

        Plays through the default speaker only when ``out_path`` is None
        (existing behavior). Always returns the WAV path.

        Raises:
            RuntimeError: if the voice model files are missing, or the
                piper Python package is not installed.
        """
        onnx_path, _config_path = self._voice_paths()
        if not os.path.exists(onnx_path):
            raise RuntimeError(
                f"Piper voice model not found: {onnx_path}\n"
                f"Download '{self.voice}.onnx' and '{self.voice}.onnx.json' "
                f"from {self.VOICES_HINT}\n"
                f"and place both files in: {self.models_dir}"
            )

        try:
            from piper import PiperVoice
        except ImportError:
            raise RuntimeError(
                "piper-tts is not installed.\n"
                "Run: pip install -r requirements-audio.txt"
            )

        voice = PiperVoice.load(onnx_path)
        out_wav = out_path or os.path.join(self.models_dir,
                                           "_mbajinn_last_speak.wav")

        with open(out_wav, "wb") as wf:
            # PiperVoice.synthesize_wav writes a full WAV stream.
            voice.synthesize_wav(text, wf, speaker_id=self.speaker)

        if out_path is not None:
            return out_wav

        try:
            import sounddevice as sd
        except ImportError:
            print(f"[mbajinn] saved speech to: {out_wav}")
            return out_wav

        try:
            import soundfile as sf
        except ImportError:
            print(f"[mbajinn] saved speech to: {out_wav}")
            return out_wav

        audio, sr = sf.read(out_wav, dtype="int16")
        sd.play(audio, sr)
        sd.wait()
        return out_wav


class DeepgramTTS:
    """Cloud text-to-speech via the Deepgram speak API.

    Requires a Deepgram API key (free tier available at
    https://console.deepgram.com). Needs network access; the local
    :class:`TextToSpeech` class is the offline alternative.

    Args:
        api_key: Deepgram API key.
        voice: Deepgram voice model tag, e.g. "aura-asteria-en" (default).
        timeout: HTTP timeout in seconds.
    """

    SPEAK_URL = "https://api.deepgram.com/v1/speak"
    MISSING_KEY_MSG = (
        "Deepgram API key missing. Get a free key at "
        "https://console.deepgram.com and set DEEPGRAM_API_KEY or "
        "tts.api_key in config.yaml."
    )

    def __init__(self, api_key: str = "", voice: str = "aura-asteria-en",
                 timeout: int = 60):
        self.api_key = api_key
        self.voice = voice
        self.timeout = timeout

    def _require_key(self):
        if not self.api_key:
            raise RuntimeError(self.MISSING_KEY_MSG)

    def synthesize(self, text: str, out_path: str) -> str:
        """Send ``text`` to Deepgram and write the WAV audio to
        ``out_path``. Returns ``out_path``.

        Raises:
            RuntimeError: if the API key is missing or the HTTP request
                fails.
        """
        self._require_key()
        url = (
            f"{self.SPEAK_URL}?model={self.voice}"
            "&encoding=linear16&sample_rate=16000&container=wav"
        )
        resp = requests.post(
            url,
            headers={
                "Authorization": f"Token {self.api_key}",
                "Content-Type": "application/json",
            },
            json={"text": text},
            timeout=self.timeout,
        )
        if resp.status_code >= 400:
            raise RuntimeError(
                f"Deepgram TTS request failed (HTTP {resp.status_code}): "
                f"{resp.text[:200]}"
            )
        with open(out_path, "wb") as fh:
            fh.write(resp.content)
        return out_path

    def speak(self, text: str, out_path: "str | None" = None) -> str:
        """Synthesize ``text``; plays through the speakers when
        ``out_path`` is None, otherwise just saves the file. Always
        returns the WAV path.

        If sounddevice/soundfile are unavailable, the saved path is
        printed instead of played. Nothing is cleaned up: the temp file
        path is returned/printed so the caller owns it.
        """
        target = out_path
        if target is None:
            fd, target = tempfile.mkstemp(suffix=".wav")
            os.close(fd)
        self.synthesize(text, target)
        if out_path is not None:
            return target

        try:
            import sounddevice as sd
            import soundfile as sf
        except ImportError:
            print(f"[mbajinn] saved speech to: {target}")
            return target

        audio, sr = sf.read(target, dtype="int16")
        sd.play(audio, sr)
        sd.wait()
        return target


class GroqTTS:
    """Cloud text-to-speech via the Groq TTS API (OpenAI-compatible).

    Endpoint: https://api.groq.com/openai/v1/audio/speech

    Official models (docs: console.groq.com/docs/text-to-speech):
        - "canopylabs/orpheus-v1-english" (English)
        - "canopylabs/orpheus-arabic-saudi" (Arabic, Saudi dialect)

    Needs network access; the local :class:`TextToSpeech` class is the
    offline alternative. Same interface as :class:`DeepgramTTS`.

    Args:
        api_key: Groq API key — the same key used for the Groq LLM
            provider (``GROQ_API_KEY`` env var).
        model: Groq TTS model tag.
        voice: voice name, e.g. "troy" (default).
        timeout: HTTP timeout in seconds.
    """

    SPEAK_URL = "https://api.groq.com/openai/v1/audio/speech"
    MISSING_KEY_MSG = (
        "Groq API key missing. Get a key at https://console.groq.com "
        "and set GROQ_API_KEY or tts.groq_api_key in config.yaml."
    )

    def __init__(self, api_key: str = "",
                 model: str = "canopylabs/orpheus-v1-english",
                 voice: str = "troy", timeout: int = 60):
        self.api_key = api_key
        self.model = model
        self.voice = voice
        self.timeout = timeout

    def _require_key(self):
        if not self.api_key:
            raise RuntimeError(self.MISSING_KEY_MSG)

    def synthesize(self, text: str, out_path: str) -> str:
        """Send ``text`` to Groq and write the WAV audio to
        ``out_path``. Returns ``out_path``.

        Raises:
            RuntimeError: if the API key is missing or the HTTP request
                fails.
        """
        self._require_key()
        resp = requests.post(
            self.SPEAK_URL,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": self.model,
                "input": text,
                "voice": self.voice,
                "response_format": "wav",
            },
            timeout=self.timeout,
        )
        if resp.status_code >= 400:
            raise RuntimeError(
                f"Groq TTS request failed (HTTP {resp.status_code}): "
                f"{resp.text[:200]}"
            )
        with open(out_path, "wb") as fh:
            fh.write(resp.content)
        return out_path

    def speak(self, text: str, out_path: "str | None" = None) -> str:
        """Synthesize ``text``; plays through the speakers when
        ``out_path`` is None, otherwise just saves the file. Always
        returns the WAV path.

        If sounddevice/soundfile are unavailable, the saved path is
        printed instead of played. Nothing is cleaned up: the temp file
        path is returned/printed so the caller owns it.
        """
        target = out_path
        if target is None:
            fd, target = tempfile.mkstemp(suffix=".wav")
            os.close(fd)
        self.synthesize(text, target)
        if out_path is not None:
            return target

        try:
            import sounddevice as sd
            import soundfile as sf
        except ImportError:
            print(f"[mbajinn] saved speech to: {target}")
            return target

        audio, sr = sf.read(target, dtype="int16")
        sd.play(audio, sr)
        sd.wait()
        return target


class OpenAITTS:
    """Cloud text-to-speech via OpenAI's TTS API (paid).

    Endpoint: https://api.openai.com/v1/audio/speech
    Same interface as :class:`DeepgramTTS`.

    Args:
        api_key: OpenAI API key.
        model: OpenAI TTS model, default "tts-1" ("tts-1-hd" is slower,
            higher quality).
        voice: voice name, e.g. "alloy" (default), "echo", "fable",
            "onyx", "nova", "shimmer".
        timeout: HTTP timeout in seconds.
    """

    SPEAK_URL = "https://api.openai.com/v1/audio/speech"
    MISSING_KEY_MSG = (
        "OpenAI API key missing. Get a key at "
        "https://platform.openai.com/api-keys and set OPENAI_API_KEY or "
        "tts.openai_api_key in config.yaml."
    )

    def __init__(self, api_key: str = "", model: str = "tts-1",
                 voice: str = "alloy", timeout: int = 60):
        self.api_key = api_key
        self.model = model
        self.voice = voice
        self.timeout = timeout

    def _require_key(self):
        if not self.api_key:
            raise RuntimeError(self.MISSING_KEY_MSG)

    def synthesize(self, text: str, out_path: str) -> str:
        """Send ``text`` to OpenAI and write the MP3 audio to
        ``out_path``. Returns ``out_path``.

        Raises:
            RuntimeError: if the API key is missing or the HTTP request
                fails.
        """
        self._require_key()
        resp = requests.post(
            self.SPEAK_URL,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": self.model,
                "input": text,
                "voice": self.voice,
                "response_format": "mp3",
            },
            timeout=self.timeout,
        )
        if resp.status_code >= 400:
            raise RuntimeError(
                f"OpenAI TTS request failed (HTTP {resp.status_code}): "
                f"{resp.text[:200]}"
            )
        with open(out_path, "wb") as fh:
            fh.write(resp.content)
        return out_path

    def speak(self, text: str, out_path: "str | None" = None) -> str:
        """Synthesize ``text``; plays through the speakers when
        ``out_path`` is None, otherwise just saves the file. Always
        returns the audio path.

        Playback of MP3 needs sounddevice + soundfile with MP3 support;
        if playback fails the saved path is printed instead. Nothing is
        cleaned up: the caller owns the file.
        """
        target = out_path
        if target is None:
            fd, target = tempfile.mkstemp(suffix=".mp3")
            os.close(fd)
        self.synthesize(text, target)
        if out_path is not None:
            return target

        try:
            import sounddevice as sd
            import soundfile as sf
            audio, sr = sf.read(target, dtype="int16")
            sd.play(audio, sr)
            sd.wait()
        except Exception:
            print(f"[mbajinn] saved speech to: {target}")
        return target


class EdgeTTS:
    """FREE text-to-speech via Microsoft's online voices — no API key.

    Uses the ``edge-tts`` package (``pip install edge-tts``), which talks
    to the same voices as Microsoft Edge's read-aloud feature. Same
    interface as :class:`DeepgramTTS`.

    HONEST NOTE: this is an unofficial endpoint — Microsoft never
    published it as an API. It works today and is the best FREE way to
    get Urdu (Pakistan) voices (``ur-PK-AsadNeural`` male,
    ``ur-PK-AsimNeural`` male, ``ur-IN-GulNeural`` / ``ur-IN-SalmanNeural``
    for Urdu India), but Microsoft can change or block it at any time.
    For production use, prefer a provider with a real API contract.

    Args:
        voice: voice id, default "ur-PK-AsadNeural" (Urdu male, Pakistan).
            English fallback example: "en-US-ChristopherNeural".
        timeout: reserved for interface parity (edge-tts manages its own).
    """

    DEFAULT_VOICE = "ur-PK-AsadNeural"

    def __init__(self, voice: str = DEFAULT_VOICE, timeout: int = 60):
        self.voice = voice or self.DEFAULT_VOICE
        self.timeout = timeout

    def _communicate(self, text: str, out_path: str):
        try:
            import asyncio
            import edge_tts
        except ImportError:
            raise RuntimeError(
                "edge-tts is not installed.\n"
                "Run: pip install edge-tts"
            )
        communicate = edge_tts.Communicate(text, self.voice)
        asyncio.run(communicate.save(out_path))

    def synthesize(self, text: str, out_path: str) -> str:
        """Synthesize ``text`` to an MP3 file at ``out_path``.
        Returns ``out_path``.

        Raises:
            RuntimeError: if edge-tts is not installed or the request
                fails.
        """
        try:
            self._communicate(text, out_path)
        except RuntimeError:
            raise
        except Exception as exc:
            raise RuntimeError(f"Edge TTS request failed: {exc}") from exc
        return out_path

    def speak(self, text: str, out_path: "str | None" = None) -> str:
        """Synthesize ``text``; plays through the speakers when
        ``out_path`` is None, otherwise just saves the file. Always
        returns the audio path.
        """
        target = out_path
        if target is None:
            fd, target = tempfile.mkstemp(suffix=".mp3")
            os.close(fd)
        self.synthesize(text, target)
        if out_path is not None:
            return target

        try:
            import sounddevice as sd
            import soundfile as sf
            audio, sr = sf.read(target, dtype="int16")
            sd.play(audio, sr)
            sd.wait()
        except Exception:
            print(f"[mbajinn] saved speech to: {target}")
        return target


def make_tts(cfg):
    """Create a TTS provider from config.

    Config keys read (via ``core.config.get``):
        tts.provider       -- "local" (default), "deepgram", "groq",
                              "openai" or "edge"
        tts.voice          -- Piper voice name (local provider)
        audio.tts_voice    -- fallback Piper voice name (local provider)
        tts.api_key        -- Deepgram API key (deepgram provider; falls
                              back to the DEEPGRAM_API_KEY env var)
        tts.deepgram_voice -- Deepgram voice model tag,
                              default "aura-asteria-en"
        tts.groq_api_key   -- Groq API key (groq provider; falls back to
                              the GROQ_API_KEY env var — same key as the
                              Groq LLM provider)
        tts.groq_model     -- Groq TTS model, default
                              "canopylabs/orpheus-v1-english"
        tts.groq_voice     -- Groq TTS voice, default "troy"
        tts.openai_api_key -- OpenAI API key (openai provider; falls back
                              to the OPENAI_API_KEY env var)
        tts.openai_tts_model -- OpenAI TTS model, default "tts-1"
        tts.openai_tts_voice -- OpenAI TTS voice, default "alloy"
        tts.edge_voice     -- Edge TTS voice id, default
                              "ur-PK-AsadNeural" (Urdu, Pakistan)

    Raises:
        ValueError: on an unknown provider name.
    """
    provider = get(cfg, "tts.provider", "local")
    if provider == "local":
        return TextToSpeech(
            voice=get(cfg, "tts.voice")
            or get(cfg, "audio.tts_voice", "en_US-lessac-medium")
        )
    if provider == "deepgram":
        return DeepgramTTS(
            api_key=get(cfg, "tts.api_key", "")
            or os.environ.get("DEEPGRAM_API_KEY", ""),
            voice=get(cfg, "tts.deepgram_voice", "aura-asteria-en"),
        )
    if provider == "groq":
        return GroqTTS(
            api_key=get(cfg, "tts.groq_api_key", "")
            or os.environ.get("GROQ_API_KEY", ""),
            model=get(cfg, "tts.groq_model",
                      "canopylabs/orpheus-v1-english"),
            voice=get(cfg, "tts.groq_voice", "troy"),
        )
    if provider == "openai":
        return OpenAITTS(
            api_key=get(cfg, "tts.openai_api_key", "")
            or os.environ.get("OPENAI_API_KEY", ""),
            model=get(cfg, "tts.openai_tts_model", "tts-1"),
            voice=get(cfg, "tts.openai_tts_voice", "alloy"),
        )
    if provider == "edge":
        return EdgeTTS(
            voice=get(cfg, "tts.edge_voice", EdgeTTS.DEFAULT_VOICE),
        )
    raise ValueError(f"Unknown tts.provider: {provider!r}")

