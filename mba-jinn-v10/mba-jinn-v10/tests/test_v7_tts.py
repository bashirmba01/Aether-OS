# MBA JINN tests — v7 new TTS providers (all offline, HTTP mocked).
import os
import sys
import tempfile
import unittest
from unittest import mock

from core.tts import EdgeTTS, OpenAITTS, make_tts


class FakeResp:
    def __init__(self, status_code=200, content=b"ID3fake", text=""):
        self.status_code = status_code
        self.content = content
        self.text = text


def _cfg(provider, **extra):
    tts = {"provider": provider}
    tts.update(extra)
    return {"tts": tts}


class TestOpenAITTS(unittest.TestCase):
    def test_make_tts_openai_defaults(self):
        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "envkey"},
                             clear=True):
            t = make_tts(_cfg("openai"))
        self.assertIsInstance(t, OpenAITTS)
        self.assertEqual(t.api_key, "envkey")
        self.assertEqual(t.model, "tts-1")
        self.assertEqual(t.voice, "alloy")
        self.assertEqual(t.SPEAK_URL,
                         "https://api.openai.com/v1/audio/speech")

    def test_synthesize_posts_correct_payload(self):
        t = OpenAITTS(api_key="k123", model="tts-1", voice="nova")
        fd, out = tempfile.mkstemp(suffix=".mp3")
        os.close(fd)
        try:
            fake = FakeResp(content=b"ID3fakedata")
            with mock.patch("core.tts.requests.post",
                             return_value=fake) as post:
                result = t.synthesize("salaam", out)
            self.assertEqual(result, out)
            args, kwargs = post.call_args
            self.assertEqual(args[0], t.SPEAK_URL)
            self.assertEqual(kwargs["headers"]["Authorization"],
                             "Bearer k123")
            self.assertEqual(kwargs["json"],
                             {"model": "tts-1", "input": "salaam",
                              "voice": "nova", "response_format": "mp3"})
            with open(out, "rb") as fh:
                self.assertEqual(fh.read(), b"ID3fakedata")
        finally:
            os.remove(out)

    def test_missing_key(self):
        t = OpenAITTS(api_key="")
        fd, out = tempfile.mkstemp(suffix=".mp3")
        os.close(fd)
        try:
            with self.assertRaises(RuntimeError) as ctx:
                t.synthesize("hi", out)
            self.assertIn("platform.openai.com", str(ctx.exception))
        finally:
            os.remove(out)

    def test_http_error(self):
        t = OpenAITTS(api_key="bad")
        fd, out = tempfile.mkstemp(suffix=".mp3")
        os.close(fd)
        try:
            fake = FakeResp(status_code=401, text="invalid key")
            with mock.patch("core.tts.requests.post", return_value=fake):
                with self.assertRaises(RuntimeError) as ctx:
                    t.synthesize("hi", out)
            self.assertIn("401", str(ctx.exception))
        finally:
            os.remove(out)


class FakeCommunicate:
    """Fake edge_tts.Communicate — writes bytes, no network."""
    last = {}

    def __init__(self, text, voice):
        FakeCommunicate.last = {"text": text, "voice": voice}

    async def save(self, path):
        with open(path, "wb") as fh:
            fh.write(b"EDGE" + FakeCommunicate.last["text"].encode("utf-8"))


class TestEdgeTTS(unittest.TestCase):
    def _with_fake_edge_tts(self):
        fake_mod = mock.MagicMock()
        fake_mod.Communicate = FakeCommunicate
        return mock.patch.dict(sys.modules, {"edge_tts": fake_mod})

    def test_make_tts_edge_defaults(self):
        t = make_tts(_cfg("edge"))
        self.assertIsInstance(t, EdgeTTS)
        self.assertEqual(t.voice, "ur-PK-AsadNeural")

    def test_make_tts_edge_config_override(self):
        t = make_tts(_cfg("edge", edge_voice="en-US-ChristopherNeural"))
        self.assertEqual(t.voice, "en-US-ChristopherNeural")

    def test_synthesize_uses_voice(self):
        t = EdgeTTS(voice="ur-PK-AsimNeural")
        fd, out = tempfile.mkstemp(suffix=".mp3")
        os.close(fd)
        try:
            with self._with_fake_edge_tts():
                result = t.synthesize("salaam dosto", out)
            self.assertEqual(result, out)
            self.assertEqual(FakeCommunicate.last["voice"],
                             "ur-PK-AsimNeural")
            self.assertEqual(FakeCommunicate.last["text"], "salaam dosto")
            with open(out, "rb") as fh:
                self.assertTrue(fh.read().startswith(b"EDGE"))
        finally:
            os.remove(out)

    def test_missing_package(self):
        t = EdgeTTS()
        with mock.patch.dict(sys.modules, {"edge_tts": None}):
            # None entry forces an ImportError on `import edge_tts`.
            with self.assertRaises(RuntimeError) as ctx:
                t.synthesize("hi", "/tmp/x.mp3")
        self.assertIn("pip install edge-tts", str(ctx.exception))

    def test_unknown_provider(self):
        with self.assertRaises(ValueError):
            make_tts(_cfg("nonexistent-tts"))


if __name__ == "__main__":
    unittest.main()
