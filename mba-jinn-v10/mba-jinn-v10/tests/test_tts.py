# MBA JINN tests — TTS providers (all offline, HTTP mocked).
import os
import tempfile
import unittest
from unittest import mock

from core.config import DEFAULTS
from core.tts import DeepgramTTS, GroqTTS, TextToSpeech, make_tts


class FakeResp:
    def __init__(self, status_code=200, content=b"RIFFfakewav",
                 text=""):
        self.status_code = status_code
        self.content = content
        self.text = text


class TestGroqTTS(unittest.TestCase):
    def _cfg(self, provider="groq", **extra):
        tts = dict(DEFAULTS["tts"])
        tts["provider"] = provider
        tts.update(extra)
        return {"tts": tts}

    def test_make_tts_groq_defaults(self):
        env = {k: v for k, v in os.environ.items()
               if k != "GROQ_API_KEY"}
        with mock.patch.dict(os.environ, env, clear=True):
            t = make_tts(self._cfg(groq_api_key="k123"))
        self.assertIsInstance(t, GroqTTS)
        self.assertEqual(t.api_key, "k123")
        self.assertEqual(t.model, "canopylabs/orpheus-v1-english")
        self.assertEqual(t.voice, "troy")

    def test_make_tts_groq_env_key(self):
        with mock.patch.dict(os.environ, {"GROQ_API_KEY": "envkey"}):
            t = make_tts(self._cfg())
        self.assertIsInstance(t, GroqTTS)
        self.assertEqual(t.api_key, "envkey")

    def test_make_tts_groq_config_overrides(self):
        with mock.patch.dict(os.environ, {"GROQ_API_KEY": "envkey"}):
            t = make_tts(self._cfg(
                groq_model="canopylabs/orpheus-arabic-saudi",
                groq_voice="somevoice"))
        self.assertEqual(t.model, "canopylabs/orpheus-arabic-saudi")
        self.assertEqual(t.voice, "somevoice")

    def test_synthesize_posts_correct_payload(self):
        t = GroqTTS(api_key="k123", model="canopylabs/orpheus-v1-english",
                    voice="troy")
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "out.wav")
            with mock.patch("core.tts.requests.post") as fake_post:
                fake_post.return_value = FakeResp()
                ret = t.synthesize("Assalam o Alaikum", out)
            self.assertEqual(ret, out)
            self.assertTrue(os.path.exists(out))
            with open(out, "rb") as fh:
                self.assertEqual(fh.read(), b"RIFFfakewav")
            fake_post.assert_called_once()
            args, kwargs = fake_post.call_args
            self.assertEqual(
                args[0], "https://api.groq.com/openai/v1/audio/speech")
            self.assertEqual(kwargs["headers"]["Authorization"],
                             "Bearer k123")
            payload = kwargs["json"]
            self.assertEqual(
                payload["model"], "canopylabs/orpheus-v1-english")
            self.assertEqual(payload["input"], "Assalam o Alaikum")
            self.assertEqual(payload["voice"], "troy")
            self.assertEqual(payload["response_format"], "wav")

    def test_missing_key_clean_error(self):
        env = {k: v for k, v in os.environ.items()
               if k != "GROQ_API_KEY"}
        with mock.patch.dict(os.environ, env, clear=True):
            t = GroqTTS(api_key="")
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "out.wav")
            with self.assertRaises(RuntimeError) as ctx:
                t.synthesize("hi", out)
        self.assertIn("GROQ_API_KEY", str(ctx.exception))
        self.assertIn("console.groq.com", str(ctx.exception))

    def test_http_error_raises(self):
        t = GroqTTS(api_key="k123")
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "out.wav")
            with mock.patch("core.tts.requests.post") as fake_post:
                fake_post.return_value = FakeResp(
                    status_code=401, text="invalid key")
                with self.assertRaises(RuntimeError) as ctx:
                    t.synthesize("hi", out)
        self.assertIn("401", str(ctx.exception))

    def test_speak_with_out_path(self):
        t = GroqTTS(api_key="k123")
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "s.wav")
            with mock.patch("core.tts.requests.post") as fake_post:
                fake_post.return_value = FakeResp()
                ret = t.speak("hello", out)
            self.assertEqual(ret, out)
            self.assertTrue(os.path.exists(out))

    def test_unknown_provider_still_rejected(self):
        with self.assertRaises(ValueError):
            make_tts({"tts": {"provider": "bogus"}})

    def test_other_providers_unaffected(self):
        self.assertIsInstance(make_tts(self._cfg("local")), TextToSpeech)
        self.assertIsInstance(
            make_tts(self._cfg("deepgram", api_key="d1")), DeepgramTTS)

    def test_config_defaults_have_groq_keys(self):
        self.assertIn("groq_model", DEFAULTS["tts"])
        self.assertIn("groq_voice", DEFAULTS["tts"])


if __name__ == "__main__":
    unittest.main()
