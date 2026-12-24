"""Offline tests for pluggable STT/TTS providers (Deepgram alongside local).

All network access is mocked via unittest.mock on ``requests.post``.
These tests must pass with zero audio packages installed.
"""

import inspect
import os
import sys
import tempfile
import unittest
from unittest import mock

# tests/ may be run from the repo root or from inside tests/
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.stt import DeepgramSTT, SpeechToText, make_stt  # noqa: E402
from core.tts import DeepgramTTS, TextToSpeech, make_tts  # noqa: E402

REALISTIC_LISTEN_JSON = {
    "metadata": {"request_id": "test-req", "model_info": {"nova-2": {}}},
    "results": {
        "channels": [
            {
                "alternatives": [
                    {
                        "transcript": "hello world this is a test",
                        "confidence": 0.998,
                    }
                ]
            }
        ]
    },
}

FAKE_WAV_BYTES = b"RIFF\x24\x00\x00\x00WAVEfmt FAKEAUDIOBYTES"


def _response(status=200, json_data=None, content=b"", text=""):
    resp = mock.Mock()
    resp.status_code = status
    resp.json.return_value = json_data
    resp.content = content
    resp.text = text or ("" if status < 400 else "error body")
    return resp


class MakeSttFactoryTests(unittest.TestCase):
    def test_default_is_local(self):
        stt = make_stt({})
        self.assertIsInstance(stt, SpeechToText)

    def test_deepgram_provider(self):
        stt = make_stt({"stt": {"provider": "deepgram", "api_key": "k1"}})
        self.assertIsInstance(stt, DeepgramSTT)
        self.assertEqual(stt.api_key, "k1")
        self.assertEqual(stt.model, "nova-2")
        self.assertEqual(stt.language, "en")

    def test_deepgram_env_var_picked_up(self):
        with mock.patch.dict(os.environ, {"DEEPGRAM_API_KEY": "env-key"}):
            stt = make_stt({"stt": {"provider": "deepgram"}})
        self.assertEqual(stt.api_key, "env-key")

    def test_config_key_wins_over_env(self):
        with mock.patch.dict(os.environ, {"DEEPGRAM_API_KEY": "env-key"}):
            stt = make_stt({"stt": {"provider": "deepgram", "api_key": "cfg-key"}})
        self.assertEqual(stt.api_key, "cfg-key")

    def test_deepgram_model_and_language_from_config(self):
        stt = make_stt(
            {
                "stt": {
                    "provider": "deepgram",
                    "api_key": "k",
                    "deepgram_model": "nova-3",
                    "language": "ur",
                }
            }
        )
        self.assertEqual(stt.model, "nova-3")
        self.assertEqual(stt.language, "ur")

    def test_local_model_from_config(self):
        stt = make_stt({"stt": {"model": "base"}})
        self.assertEqual(stt.model_name, "base")

    def test_local_model_falls_back_to_audio_stt_model(self):
        stt = make_stt({"audio": {"stt_model": "small"}})
        self.assertEqual(stt.model_name, "small")

    def test_unknown_provider_raises(self):
        with self.assertRaises(ValueError):
            make_stt({"stt": {"provider": "watson"}})


class MakeTtsFactoryTests(unittest.TestCase):
    def test_default_is_local(self):
        tts = make_tts({})
        self.assertIsInstance(tts, TextToSpeech)

    def test_deepgram_provider(self):
        tts = make_tts({"tts": {"provider": "deepgram", "api_key": "k1"}})
        self.assertIsInstance(tts, DeepgramTTS)
        self.assertEqual(tts.api_key, "k1")
        self.assertEqual(tts.voice, "aura-asteria-en")

    def test_deepgram_env_var_picked_up(self):
        with mock.patch.dict(os.environ, {"DEEPGRAM_API_KEY": "env-key"}):
            tts = make_tts({"tts": {"provider": "deepgram"}})
        self.assertEqual(tts.api_key, "env-key")

    def test_config_key_wins_over_env(self):
        with mock.patch.dict(os.environ, {"DEEPGRAM_API_KEY": "env-key"}):
            tts = make_tts({"tts": {"provider": "deepgram", "api_key": "cfg-key"}})
        self.assertEqual(tts.api_key, "cfg-key")

    def test_deepgram_voice_from_config(self):
        tts = make_tts(
            {
                "tts": {
                    "provider": "deepgram",
                    "api_key": "k",
                    "deepgram_voice": "aura-luna-en",
                }
            }
        )
        self.assertEqual(tts.voice, "aura-luna-en")

    def test_local_voice_from_config(self):
        tts = make_tts({"tts": {"voice": "ur_PK-asad-medium"}})
        self.assertEqual(tts.voice, "ur_PK-asad-medium")

    def test_local_voice_falls_back_to_audio_tts_voice(self):
        tts = make_tts({"audio": {"tts_voice": "en_US-lessac-medium"}})
        self.assertEqual(tts.voice, "en_US-lessac-medium")

    def test_unknown_provider_raises(self):
        with self.assertRaises(ValueError):
            make_tts({"tts": {"provider": "watson"}})


class DeepgramSttTests(unittest.TestCase):
    def _wav(self):
        fd, path = tempfile.mkstemp(suffix=".wav")
        os.write(fd, FAKE_WAV_BYTES)
        os.close(fd)
        return path

    def test_transcribe_parses_transcript(self):
        stt = DeepgramSTT(api_key="k")
        wav = self._wav()
        try:
            with mock.patch("requests.post") as post:
                post.return_value = _response(
                    200, json_data=REALISTIC_LISTEN_JSON
                )
                text = stt.transcribe(wav)
        finally:
            os.remove(wav)
        self.assertEqual(text, "hello world this is a test")

    def test_transcribe_request_shape(self):
        stt = DeepgramSTT(api_key="secret-key", model="nova-2", language="ur")
        wav = self._wav()
        try:
            with mock.patch("requests.post") as post:
                post.return_value = _response(
                    200, json_data=REALISTIC_LISTEN_JSON
                )
                stt.transcribe(wav)
        finally:
            os.remove(wav)
        args, kwargs = post.call_args
        url = args[0]
        self.assertIn("/v1/listen", url)
        self.assertIn("model=nova-2", url)
        self.assertIn("language=ur", url)
        self.assertEqual(
            kwargs["headers"]["Authorization"], "Token secret-key"
        )
        self.assertEqual(kwargs["headers"]["Content-Type"], "audio/wav")
        self.assertEqual(kwargs["data"], FAKE_WAV_BYTES)

    def test_transcribe_mp3_content_type(self):
        stt = DeepgramSTT(api_key="k")
        fd, path = tempfile.mkstemp(suffix=".mp3")
        os.write(fd, b"ID3fake")
        os.close(fd)
        try:
            with mock.patch("requests.post") as post:
                post.return_value = _response(
                    200, json_data=REALISTIC_LISTEN_JSON
                )
                stt.transcribe(path)
        finally:
            os.remove(path)
        _, kwargs = post.call_args
        self.assertEqual(kwargs["headers"]["Content-Type"], "audio/mpeg")

    def test_http_401_raises_runtime_error(self):
        stt = DeepgramSTT(api_key="bad")
        wav = self._wav()
        try:
            with mock.patch("requests.post") as post:
                post.return_value = _response(
                    401, text='{"err_code":"InvalidCredentials"}'
                )
                with self.assertRaises(RuntimeError) as ctx:
                    stt.transcribe(wav)
        finally:
            os.remove(wav)
        self.assertIn("401", str(ctx.exception))

    def test_missing_key_raises_runtime_error(self):
        stt = DeepgramSTT(api_key="")
        wav = self._wav()
        try:
            with self.assertRaises(RuntimeError) as ctx:
                stt.transcribe(wav)
        finally:
            os.remove(wav)
        self.assertIn("console.deepgram.com", str(ctx.exception))


class DeepgramTtsTests(unittest.TestCase):
    def test_synthesize_writes_bytes(self):
        tts = DeepgramTTS(api_key="k")
        fd, path = tempfile.mkstemp(suffix=".wav")
        os.close(fd)
        try:
            with mock.patch("requests.post") as post:
                post.return_value = _response(200, content=FAKE_WAV_BYTES)
                result = tts.synthesize("hello there", path)
            with open(path, "rb") as fh:
                written = fh.read()
        finally:
            os.remove(path)
        self.assertEqual(result, path)
        self.assertEqual(written, FAKE_WAV_BYTES)

    def test_synthesize_request_shape(self):
        tts = DeepgramTTS(api_key="secret-key", voice="aura-asteria-en")
        fd, path = tempfile.mkstemp(suffix=".wav")
        os.close(fd)
        try:
            with mock.patch("requests.post") as post:
                post.return_value = _response(200, content=FAKE_WAV_BYTES)
                tts.synthesize("speak this", path)
        finally:
            os.remove(path)
        args, kwargs = post.call_args
        url = args[0]
        self.assertIn("/v1/speak", url)
        self.assertIn("model=aura-asteria-en", url)
        self.assertIn("encoding=linear16", url)
        self.assertIn("sample_rate=16000", url)
        self.assertIn("container=wav", url)
        self.assertEqual(
            kwargs["headers"]["Authorization"], "Token secret-key"
        )
        self.assertEqual(kwargs["headers"]["Content-Type"], "application/json")
        self.assertEqual(kwargs["json"], {"text": "speak this"})

    def test_http_error_raises_runtime_error(self):
        tts = DeepgramTTS(api_key="bad")
        fd, path = tempfile.mkstemp(suffix=".wav")
        os.close(fd)
        try:
            with mock.patch("requests.post") as post:
                post.return_value = _response(
                    401, text='{"err_code":"InvalidCredentials"}'
                )
                with self.assertRaises(RuntimeError) as ctx:
                    tts.synthesize("hi", path)
        finally:
            os.remove(path)
        self.assertIn("401", str(ctx.exception))

    def test_missing_key_raises_runtime_error(self):
        tts = DeepgramTTS(api_key="")
        with self.assertRaises(RuntimeError) as ctx:
            tts.synthesize("hi", "/tmp/never.wav")
        self.assertIn("console.deepgram.com", str(ctx.exception))

    def test_speak_with_out_path_writes_and_returns_path(self):
        tts = DeepgramTTS(api_key="k")
        fd, path = tempfile.mkstemp(suffix=".wav")
        os.close(fd)
        try:
            with mock.patch("requests.post") as post:
                post.return_value = _response(200, content=FAKE_WAV_BYTES)
                result = tts.speak("hi", path)
            with open(path, "rb") as fh:
                self.assertEqual(fh.read(), FAKE_WAV_BYTES)
        finally:
            os.remove(path)
        self.assertEqual(result, path)

    def test_speak_without_playback_deps_prints_path(self):
        # sounddevice/soundfile are not installed in this env, so speak()
        # without out_path should synthesize to a temp wav and print it.
        tts = DeepgramTTS(api_key="k")
        with mock.patch("requests.post") as post:
            post.return_value = _response(200, content=FAKE_WAV_BYTES)
            with mock.patch("builtins.print") as printed:
                path = tts.speak("hi")
        self.assertTrue(path.endswith(".wav"))
        self.assertTrue(os.path.exists(path))
        os.remove(path)
        printed.assert_called_once()
        self.assertIn("saved speech to", printed.call_args[0][0])


class LocalClassesNoAudioDepsTests(unittest.TestCase):
    def test_local_classes_importable_and_instantiable(self):
        # This module already imported core.stt/core.tts at the top of
        # this file; the assertion is that this succeeded at all with
        # zero audio packages installed, and that instantiation is lazy.
        stt = SpeechToText()
        self.assertEqual(stt.model_name, "tiny")
        tts = TextToSpeech()
        self.assertEqual(tts.voice, "en_US-lessac-medium")

    def test_speak_accepts_single_arg(self):
        # Old call style: speak("hi") must keep working.
        sig = inspect.signature(TextToSpeech.speak)
        params = list(sig.parameters)
        self.assertEqual(params[:2], ["self", "text"])
        self.assertIsNone(sig.parameters["out_path"].default)
        sig2 = inspect.signature(DeepgramTTS.speak)
        self.assertIsNone(sig2.parameters["out_path"].default)

    def test_local_listen_raises_without_sounddevice(self):
        # sounddevice is not installed here -> helpful RuntimeError, not
        # an ImportError.
        stt = SpeechToText()
        with self.assertRaises(RuntimeError):
            stt.listen(seconds=0.01)

    def test_local_transcribe_raises_without_faster_whisper(self):
        stt = SpeechToText()
        with self.assertRaises(RuntimeError):
            stt.transcribe("/tmp/nonexistent.wav")

    def test_local_speak_raises_on_missing_voice_model(self):
        tts = TextToSpeech()
        with self.assertRaises(RuntimeError):
            tts.speak("hi")


if __name__ == "__main__":
    unittest.main()
