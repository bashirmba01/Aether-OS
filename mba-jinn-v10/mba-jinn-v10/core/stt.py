# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Speech-to-text providers for MBA JINN.

- ``local`` (default): fully offline via faster-whisper (CPU int8).
- ``deepgram``: cloud, free tier (https://console.deepgram.com).
- ``groq``: cloud Whisper, free tier, very fast (same GROQ_API_KEY as the LLM).
- ``openai``: cloud Whisper, paid (https://platform.openai.com/api-keys).

Backend for local: faster-whisper (CPU int8 by default — runs fine on a
mid-range Windows laptop; no GPU, no API keys, no network).

Install on Windows::
    pip install -r requirements-audio.txt

requirements-audio.txt is expected to contain (minimum):
    faster-whisper>=1.0
    sounddevice>=0.4
    numpy>=1.24

Models: faster-whisper auto-downloads the requested Whisper model
("tiny", "base", "small", ...) from Hugging Face on first use and caches
it locally afterwards. If you want a fully offline box, pre-download once
on a connected machine and copy the HF cache over (or set
HF_HUB_OFFLINE=1 afterwards).

These paths are Windows-tested, but the code itself is cross-platform:
nothing here is Windows-only. Module imports must be lazy so that
`import core.stt` succeeds even with zero audio deps installed — heavy
imports happen only inside the method that needs them.
"""

import os
import tempfile
import wave

import requests

from core.config import get


class SpeechToText:
    """Offline speech recognition via faster-whisper.

    Args:
        model: Whisper model size tag ("tiny", "base", "small", "medium",
            "large-v3", ...). "tiny" is fastest on CPU.
        device: "cpu" (default) or "cuda" if a GPU is available.
        compute_type: quantization, e.g. "int8" (fast on CPU) or
            "float16" on GPU.
    """

    def __init__(self, model: str = "tiny", device: str = "cpu",
                 compute_type: str = "int8"):
        self.model_name = model
        self.device = device
        self.compute_type = compute_type
        self._model = None  # loaded lazily on first transcribe()

    def _load(self):
        if self._model is None:
            try:
                from faster_whisper import WhisperModel
            except ImportError:
                raise RuntimeError(
                    "faster-whisper is not installed.\n"
                    "Run: pip install -r requirements-audio.txt"
                )
            self._model = WhisperModel(
                self.model_name,
                device=self.device,
                compute_type=self.compute_type,
            )
        return self._model

    def transcribe(self, wav_path: str) -> str:
        """Transcribe a WAV file (any WAV ffmpeg can read; 16 kHz mono is
        ideal) and return the text.

        Raises:
            RuntimeError: if faster-whisper is not installed.
        """
        model = self._load()
        segments, _info = model.transcribe(wav_path)
        return " ".join(seg.text for seg in segments).strip()

    def listen(self, seconds: float = 5.0, sample_rate: int = 16000,
               device_index=None) -> str:
        """Record ``seconds`` from the microphone and transcribe.

        Recording is done with sounddevice + numpy (both lazy imports),
        written to a temp WAV via the stdlib ``wave`` module, then passed
        to :meth:`transcribe`. The temp file is removed afterwards.

        Raises:
            RuntimeError: if sounddevice/numpy or faster-whisper is missing.
        """
        try:
            import numpy as np
            import sounddevice as sd
        except ImportError:
            raise RuntimeError(
                "sounddevice/numpy are not installed.\n"
                "Run: pip install -r requirements-audio.txt"
            )

        frames = sd.rec(
            int(seconds * sample_rate),
            samplerate=sample_rate,
            channels=1,
            dtype="int16",
            device=device_index,
        )
        sd.wait()
        audio: "np.ndarray" = np.asarray(frames).astype(np.int16)

        fd, tmp_path = tempfile.mkstemp(suffix=".wav")
        os.close(fd)
        try:
            with wave.open(tmp_path, "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)  # int16
                wf.setframerate(sample_rate)
                wf.writeframes(audio.tobytes())
            return self.transcribe(tmp_path)
        finally:
            try:
                os.remove(tmp_path)
            except OSError:
                pass


class DeepgramSTT:
    """Cloud speech-to-text via the Deepgram listen API.

    Requires a Deepgram API key (free tier available at
    https://console.deepgram.com). Needs network access; the local
    :class:`SpeechToText` class is the offline alternative.

    Args:
        api_key: Deepgram API key.
        model: Deepgram model tag, e.g. "nova-2" (default), "nova-3",
            "whisper".
        language: BCP-47 language tag, e.g. "en" (default), "ur".
        timeout: HTTP timeout in seconds.
    """

    LISTEN_URL = "https://api.deepgram.com/v1/listen"
    MISSING_KEY_MSG = (
        "Deepgram API key missing. Get a free key at "
        "https://console.deepgram.com and set DEEPGRAM_API_KEY or "
        "stt.api_key in config.yaml."
    )

    _CONTENT_TYPES = {
        ".wav": "audio/wav",
        ".mp3": "audio/mpeg",
        ".ogg": "audio/ogg",
        ".oga": "audio/ogg",
        ".flac": "audio/flac",
        ".m4a": "audio/mp4",
    }

    def __init__(self, api_key: str = "", model: str = "nova-2",
                 language: str = "en", timeout: int = 60):
        self.api_key = api_key
        self.model = model
        self.language = language
        self.timeout = timeout

    def _require_key(self):
        if not self.api_key:
            raise RuntimeError(self.MISSING_KEY_MSG)

    def transcribe(self, wav_path: str) -> str:
        """Send an audio file to Deepgram and return the transcript text.

        Raises:
            RuntimeError: if the API key is missing or the HTTP request
                fails (message includes the status code and the first
                200 chars of the response body).
        """
        self._require_key()
        ext = os.path.splitext(wav_path)[1].lower()
        content_type = self._CONTENT_TYPES.get(ext, "audio/wav")

        url = f"{self.LISTEN_URL}?model={self.model}&language={self.language}"
        with open(wav_path, "rb") as fh:
            body = fh.read()
        resp = requests.post(
            url,
            headers={
                "Authorization": f"Token {self.api_key}",
                "Content-Type": content_type,
            },
            data=body,
            timeout=self.timeout,
        )
        if resp.status_code >= 400:
            raise RuntimeError(
                f"Deepgram STT request failed (HTTP {resp.status_code}): "
                f"{resp.text[:200]}"
            )
        data = resp.json()
        try:
            return data["results"]["channels"][0]["alternatives"][0][
                "transcript"
            ]
        except (KeyError, IndexError, TypeError) as exc:
            raise RuntimeError(
                f"Deepgram STT returned an unexpected response: "
                f"{str(data)[:200]}"
            ) from exc

    def listen(self, seconds: float = 5.0, sample_rate: int = 16000,
               device_index=None) -> str:
        """Record ``seconds`` from the microphone and transcribe via
        Deepgram. Recording uses the same sounddevice + numpy block as
        :meth:`SpeechToText.listen`; the temp WAV is removed afterwards.

        Raises:
            RuntimeError: if sounddevice/numpy is missing, the API key is
                missing, or the request fails.
        """
        try:
            import numpy as np
            import sounddevice as sd
        except ImportError:
            raise RuntimeError(
                "sounddevice/numpy are not installed.\n"
                "Run: pip install -r requirements-audio.txt"
            )

        frames = sd.rec(
            int(seconds * sample_rate),
            samplerate=sample_rate,
            channels=1,
            dtype="int16",
            device=device_index,
        )
        sd.wait()
        audio: "np.ndarray" = np.asarray(frames).astype(np.int16)

        fd, tmp_path = tempfile.mkstemp(suffix=".wav")
        os.close(fd)
        try:
            with wave.open(tmp_path, "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)  # int16
                wf.setframerate(sample_rate)
                wf.writeframes(audio.tobytes())
            return self.transcribe(tmp_path)
        finally:
            try:
                os.remove(tmp_path)
            except OSError:
                pass


class _MicListenMixin:
    """Shared microphone recording for cloud STT classes.

    Records ``seconds`` via sounddevice + numpy into a temp WAV, then
    calls ``self.transcribe``. The temp file is removed afterwards.
    """

    def listen(self, seconds: float = 5.0, sample_rate: int = 16000,
               device_index=None) -> str:
        try:
            import numpy as np
            import sounddevice as sd
        except ImportError:
            raise RuntimeError(
                "sounddevice/numpy are not installed.\n"
                "Run: pip install -r requirements-audio.txt"
            )

        frames = sd.rec(
            int(seconds * sample_rate),
            samplerate=sample_rate,
            channels=1,
            dtype="int16",
            device=device_index,
        )
        sd.wait()
        audio: "np.ndarray" = np.asarray(frames).astype(np.int16)

        fd, tmp_path = tempfile.mkstemp(suffix=".wav")
        os.close(fd)
        try:
            with wave.open(tmp_path, "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)  # int16
                wf.setframerate(sample_rate)
                wf.writeframes(audio.tobytes())
            return self.transcribe(tmp_path)
        finally:
            try:
                os.remove(tmp_path)
            except OSError:
                pass


class _OpenAITranscriptionsSTT(_MicListenMixin):
    """Base for OpenAI-compatible /audio/transcriptions endpoints.

    Sends multipart/form-data (file + model + language); the response
    is JSON ``{"text": "..."}``. Subclasses only set the URL, the auth
    header scheme and the missing-key message.
    """

    TRANSCRIBE_URL = ""  # set by subclass
    MISSING_KEY_MSG = "API key missing."

    def __init__(self, api_key: str = "", model: str = "",
                 language: str = "en", timeout: int = 60):
        self.api_key = api_key
        self.model = model
        self.language = language
        self.timeout = timeout

    def _require_key(self):
        if not self.api_key:
            raise RuntimeError(self.MISSING_KEY_MSG)

    def _auth_header(self) -> dict:
        return {"Authorization": f"Bearer {self.api_key}"}

    def transcribe(self, wav_path: str) -> str:
        """Send an audio file and return the transcript text.

        Raises:
            RuntimeError: if the API key is missing or the HTTP request
                fails (message includes the status code and the first
                200 chars of the response body).
        """
        self._require_key()
        with open(wav_path, "rb") as fh:
            files = {"file": (os.path.basename(wav_path), fh, "audio/wav")}
            data = {"model": self.model}
            if self.language:
                data["language"] = self.language
            resp = requests.post(
                self.TRANSCRIBE_URL,
                headers=self._auth_header(),
                files=files,
                data=data,
                timeout=self.timeout,
            )
        if resp.status_code >= 400:
            raise RuntimeError(
                f"STT request failed (HTTP {resp.status_code}): "
                f"{resp.text[:200]}"
            )
        try:
            return resp.json()["text"].strip()
        except (KeyError, TypeError, ValueError) as exc:
            raise RuntimeError(
                "STT returned an unexpected response shape."
            ) from exc


class GroqSTT(_OpenAITranscriptionsSTT):
    """Cloud speech-to-text via Groq's Whisper endpoint (free tier).

    Fast and free: ``whisper-large-v3-turbo`` on Groq's LPUs. Uses the
    same ``GROQ_API_KEY`` as the Groq LLM provider.

    Args:
        api_key: Groq API key.
        model: Groq STT model, e.g. "whisper-large-v3-turbo" (default),
            "whisper-large-v3".
        language: language tag, e.g. "en" (default), "ur", "ps".
        timeout: HTTP timeout in seconds.
    """

    TRANSCRIBE_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
    MISSING_KEY_MSG = (
        "Groq API key missing. Get a free key at "
        "https://console.groq.com/keys and set GROQ_API_KEY or "
        "stt.groq_api_key in config.yaml."
    )


class OpenAISTT(_OpenAITranscriptionsSTT):
    """Cloud speech-to-text via OpenAI's Whisper API (paid).

    Args:
        api_key: OpenAI API key.
        model: OpenAI STT model, default "whisper-1".
        language: language tag, e.g. "en" (default), "ur".
        timeout: HTTP timeout in seconds.
    """

    TRANSCRIBE_URL = "https://api.openai.com/v1/audio/transcriptions"
    MISSING_KEY_MSG = (
        "OpenAI API key missing. Get a key at "
        "https://platform.openai.com/api-keys and set OPENAI_API_KEY or "
        "stt.openai_api_key in config.yaml."
    )


def make_stt(cfg):
    """Create an STT provider from config.

    Config keys read (via ``core.config.get``):
        stt.provider        -- "local" (default), "deepgram", "groq", "openai"
        stt.model           -- faster-whisper model tag (local provider)
        audio.stt_model     -- fallback whisper model tag (local provider)
        stt.api_key         -- Deepgram API key (deepgram provider; falls
                               back to the DEEPGRAM_API_KEY env var)
        stt.deepgram_model  -- Deepgram model tag, default "nova-2"
        stt.groq_api_key    -- Groq API key (groq provider; falls back to
                               GROQ_API_KEY — same key as the Groq LLM)
        stt.groq_stt_model  -- Groq STT model, default "whisper-large-v3-turbo"
        stt.openai_api_key  -- OpenAI API key (openai provider; falls back
                               to OPENAI_API_KEY)
        stt.openai_stt_model -- OpenAI STT model, default "whisper-1"
        stt.language        -- language tag, default "en"

    Raises:
        ValueError: on an unknown provider name.
    """
    provider = get(cfg, "stt.provider", "local")
    if provider == "local":
        return SpeechToText(
            model=get(cfg, "stt.model")
            or get(cfg, "audio.stt_model", "tiny")
        )
    if provider == "deepgram":
        return DeepgramSTT(
            api_key=get(cfg, "stt.api_key", "")
            or os.environ.get("DEEPGRAM_API_KEY", ""),
            model=get(cfg, "stt.deepgram_model", "nova-2"),
            language=get(cfg, "stt.language", "en"),
        )
    if provider == "groq":
        return GroqSTT(
            api_key=get(cfg, "stt.groq_api_key", "")
            or os.environ.get("GROQ_API_KEY", ""),
            model=get(cfg, "stt.groq_stt_model", "whisper-large-v3-turbo"),
            language=get(cfg, "stt.language", "en"),
        )
    if provider == "openai":
        return OpenAISTT(
            api_key=get(cfg, "stt.openai_api_key", "")
            or os.environ.get("OPENAI_API_KEY", ""),
            model=get(cfg, "stt.openai_stt_model", "whisper-1"),
            language=get(cfg, "stt.language", "en"),
        )
    raise ValueError(f"Unknown stt.provider: {provider!r}")

