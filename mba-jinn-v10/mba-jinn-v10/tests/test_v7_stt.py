# MBA JINN tests — v7 new STT providers (all offline, HTTP mocked).
import os
import tempfile
import unittest
from unittest import mock

from core.stt import GroqSTT, OpenAISTT, make_stt


class FakeResp:
    def __init__(self, status_code=200, json_data=None, text=""):
        self.status_code = status_code
        self._json = json_data or {}
        self.text = text

    def json(self):
        return self._json


def _wav():
    fd, path = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    with open(path, "wb") as fh:
        fh.write(b"RIFF" + b"\x00" * 100)
    return path


def _cfg(provider, **extra):
    stt = {"provider": provider, "language": "en"}
    stt.update(extra)
    return {"stt": stt}


class TestGroqSTT(unittest.TestCase):
    def test_make_stt_groq_defaults(self):
        with mock.patch.dict(os.environ, {"GROQ_API_KEY": "envkey"}, clear=True):
            s = make_stt(_cfg("groq"))
        self.assertIsInstance(s, GroqSTT)
        self.assertEqual(s.api_key, "envkey")
        self.assertEqual(s.model, "whisper-large-v3-turbo")
        self.assertEqual(s.TRANSCRIBE_URL,
                         "https://api.groq.com/openai/v1/audio/transcriptions")

    def test_transcribe_posts_multipart(self):
        s = GroqSTT(api_key="k123", model="whisper-large-v3-turbo",
                    language="ur")
        wav = _wav()
        try:
            fake = FakeResp(json_data={"text": "  salaam  "})
            with mock.patch("core.stt.requests.post",
                             return_value=fake) as post:
                text = s.transcribe(wav)
            self.assertEqual(text, "salaam")
            args, kwargs = post.call_args
            self.assertEqual(args[0], s.TRANSCRIBE_URL)
            self.assertEqual(kwargs["headers"]["Authorization"],
                             "Bearer k123")
            self.assertEqual(kwargs["data"]["model"],
                             "whisper-large-v3-turbo")
            self.assertEqual(kwargs["data"]["language"], "ur")
            self.assertIn("file", kwargs["files"])
        finally:
            os.remove(wav)

    def test_missing_key(self):
        s = GroqSTT(api_key="")
        with self.assertRaises(RuntimeError) as ctx:
            s.transcribe(_wav())
        self.assertIn("console.groq.com", str(ctx.exception))

    def test_http_error(self):
        s = GroqSTT(api_key="bad")
        wav = _wav()
        try:
            fake = FakeResp(status_code=401, text="invalid api key")
            with mock.patch("core.stt.requests.post", return_value=fake):
                with self.assertRaises(RuntimeError) as ctx:
                    s.transcribe(wav)
            self.assertIn("401", str(ctx.exception))
        finally:
            os.remove(wav)


class TestOpenAISTT(unittest.TestCase):
    def test_make_stt_openai_defaults(self):
        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "envkey"},
                             clear=True):
            s = make_stt(_cfg("openai"))
        self.assertIsInstance(s, OpenAISTT)
        self.assertEqual(s.api_key, "envkey")
        self.assertEqual(s.model, "whisper-1")
        self.assertEqual(s.TRANSCRIBE_URL,
                         "https://api.openai.com/v1/audio/transcriptions")

    def test_transcribe_ok(self):
        s = OpenAISTT(api_key="k123")
        wav = _wav()
        try:
            fake = FakeResp(json_data={"text": "hello"})
            with mock.patch("core.stt.requests.post", return_value=fake):
                self.assertEqual(s.transcribe(wav), "hello")
        finally:
            os.remove(wav)

    def test_missing_key(self):
        s = OpenAISTT(api_key="")
        with self.assertRaises(RuntimeError) as ctx:
            s.transcribe(_wav())
        self.assertIn("platform.openai.com", str(ctx.exception))


class TestMakeSttRouting(unittest.TestCase):
    def test_unknown_provider(self):
        with self.assertRaises(ValueError):
            make_stt(_cfg("nonexistent-stt"))


if __name__ == "__main__":
    unittest.main()
