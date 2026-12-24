# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Local, fully offline wake-word detection for MBA JINN.

Backend: openWakeWord (https://github.com/dscripka/openWakeWord) — runs
on CPU, no API keys, no network.

Install on Windows::
    pip install -r requirements-audio.txt

requirements-audio.txt is expected to contain (minimum):
    openwakeword>=0.5
    sounddevice>=0.4
    numpy>=1.24

Model story — read this carefully:
  * openWakeWord ships with BUILT-IN models for a handful of English
    wake words only ("hey jarvis", "alexa", "hey mycroft", "computer",
    ...). These work out of the box: set ``wake_word="hey jarvis"``.
  * There is NO bundled model for "jinn". A custom wake word needs a
    custom trained model: train one with the openWakeWord training
    notebook (needs ~50+ clips of the word), export the .onnx, then point
    ``model_path=`` at it (or set ``wake_model_path`` in config.yaml).
  * Honest default behaviour: ``WakeWord("jinn")`` with no model will
    raise a RuntimeError explaining the above instead of silently
    failing to ever trigger.

These paths are Windows-tested, but the code itself is cross-platform.
Module imports must be lazy so that `import core.wake` succeeds even
with zero audio deps installed.
"""

import os

# openWakeWord prediction chunk: 16 kHz, 1280 samples = 80 ms per frame.
_SAMPLE_RATE = 16000
_CHUNK = 1280


class WakeWord:
    """Offline wake-word listener via openWakeWord.

    Args:
        wake_word: the phrase to listen for, e.g. "jinn" or
            "hey jarvis". Only words with an available model will work
            (see module docstring).
        model_path: explicit path to a custom .onnx wake-word model.
            Takes precedence over the bundled-model lookup.
        threshold: detection score in [0, 1]; 0.5 is a reasonable
            default, lower it if detection is too strict.
    """

    def __init__(self, wake_word: str = "jinn", model_path: str = "",
                 threshold: float = 0.5):
        self.wake_word = wake_word
        self.model_path = model_path
        self.threshold = threshold
        self._model = None
        self._stream = None

    # -- model resolution -------------------------------------------------
    def _resolve_model(self) -> str:
        """Return the .onnx file to load, or raise a helpful RuntimeError."""
        if self.model_path and os.path.exists(self.model_path):
            return self.model_path

        try:
            import openwakeword  # noqa: F401
        except ImportError:
            raise RuntimeError(
                "openwakeword is not installed.\n"
                "Run: pip install -r requirements-audio.txt"
            )

        # Try the bundled models directory.
        import openwakeword.model as _m
        bundled = os.path.join(os.path.dirname(_m.__file__), "resources",
                               "models")
        slug = self.wake_word.lower().replace(" ", "_")
        if os.path.isdir(bundled):
            for fname in os.listdir(bundled):
                if fname.endswith(".onnx") and slug in fname.lower():
                    return os.path.join(bundled, fname)

        raise RuntimeError(
            f"No wake-word model found for '{self.wake_word}'.\n"
            f"openWakeWord only bundles models for a few English phrases "
            f"(e.g. 'hey jarvis', 'alexa', 'hey mycroft'). A custom word "
            f"like '{self.wake_word}' needs a custom trained model:\n"
            f"  1. Train one with the openWakeWord training notebook "
            f"(~50+ voice clips of the word).\n"
            f"  2. Export the .onnx model.\n"
            f"  3. Point at it with WakeWord(wake_word='{self.wake_word}', "
            f"model_path=r'<path to your .onnx>') or set 'wake_model_path' "
            f"in config.yaml.\n"
            f"To use it out of the box today, set wake_word='hey jarvis' "
            f"(or another bundled phrase) instead."
        )

    def _ensure(self):
        if self._model is None:
            from openwakeword.model import Model
            self._model = Model(
                wakeword_models=[self._resolve_model()],
                inference_framework="onnx",
            )

    # -- main loop ----------------------------------------------------------
    def wait(self, timeout: "float | None" = None) -> bool:
        """Listen on the default microphone until the wake word is heard.

        Blocks until the detection score reaches ``threshold`` (returns
        True) or ``timeout`` seconds elapse (returns False). ``timeout=None``
        listens forever. Ctrl+C raises KeyboardInterrupt as usual.

        Audio comes from a 16 kHz mono sounddevice stream (lazy import).

        Raises:
            RuntimeError: if openwakeword/sounddevice are not installed,
                or no model exists for the configured wake word.
        """
        try:
            import numpy as np
            import sounddevice as sd
        except ImportError:
            raise RuntimeError(
                "sounddevice/numpy are not installed.\n"
                "Run: pip install -r requirements-audio.txt"
            )

        self._ensure()

        import time
        start = time.monotonic()
        try:
            stream = sd.InputStream(
                samplerate=_SAMPLE_RATE, channels=1, dtype="int16",
                blocksize=_CHUNK,
            )
            self._stream = stream
            with stream:
                while True:
                    data, _overflowed = stream.read(_CHUNK)
                    frame = np.asarray(data, dtype=np.int16)
                    scores = self._model.predict(frame)
                    # openWakeWord returns {model_name: score}; any key works.
                    if any(s >= self.threshold for s in scores.values()):
                        return True
                    if timeout is not None and \
                            (time.monotonic() - start) >= timeout:
                        return False
        finally:
            self._stream = None

    def close(self):
        """Release resources. Safe to call even if wait() never ran."""
        self._model = None
        self._stream = None
