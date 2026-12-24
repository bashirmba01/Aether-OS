# MBA JINN tests — v7 API Doctor (all offline, everything mocked).
import os
import sys
import unittest
from unittest import mock

from core import api_doctor
from core.api_doctor import (STATUS_FAILED, STATUS_NOT_CONFIGURED, STATUS_OK,
                             check_apis, format_report)


def _with_fake_modules():
    fake = mock.MagicMock()
    return mock.patch.dict(sys.modules,
                           {"faster_whisper": fake, "piper": fake,
                            "edge_tts": fake})


class TestCheckLlm(unittest.TestCase):
    def test_statuses(self):
        with mock.patch("core.llm.OllamaLLM.is_available",
                        return_value=True), \
             mock.patch("core.llm.OpenAICompatibleLLM.is_available",
                        return_value=False), \
             mock.patch.dict(os.environ, {"GROQ_API_KEY": "k"}, clear=True):
            results = api_doctor._check_llm({"llm": {}})
        by_name = {r["name"]: r for r in results}
        self.assertEqual(by_name["ollama (local)"]["status"], STATUS_OK)
        self.assertEqual(by_name["groq"]["status"], STATUS_FAILED)
        self.assertEqual(by_name["deepseek"]["status"], STATUS_NOT_CONFIGURED)
        self.assertEqual(by_name["mistral"]["status"], STATUS_NOT_CONFIGURED)
        self.assertEqual(by_name["xai"]["status"], STATUS_NOT_CONFIGURED)
        self.assertEqual(by_name["openrouter"]["status"], STATUS_NOT_CONFIGURED)
        self.assertIn("DEEPSEEK_API_KEY",
                      by_name["deepseek"]["detail"])


class TestCheckStt(unittest.TestCase):
    def test_statuses(self):
        from core.stt import DeepgramSTT, GroqSTT
        with _with_fake_modules(), \
             mock.patch.dict(os.environ,
                             {"GROQ_API_KEY": "k",
                              "DEEPGRAM_API_KEY": "d"}, clear=True), \
             mock.patch.object(GroqSTT, "transcribe",
                               return_value="salam") as groq_t, \
             mock.patch.object(DeepgramSTT, "transcribe",
                               side_effect=RuntimeError("bad key")):
            results = api_doctor._check_stt({"stt": {}})
        by_name = {r["name"]: r for r in results}
        self.assertEqual(by_name["stt/local (whisper)"]["status"], STATUS_OK)
        self.assertEqual(by_name["stt/groq"]["status"], STATUS_OK)
        groq_t.assert_called_once()
        self.assertEqual(by_name["stt/deepgram"]["status"], STATUS_FAILED)
        self.assertIn("bad key", by_name["stt/deepgram"]["detail"])
        self.assertEqual(by_name["stt/openai"]["status"], STATUS_NOT_CONFIGURED)


class TestCheckTts(unittest.TestCase):
    def test_statuses_and_terms_hint(self):
        from core.tts import GroqTTS, OpenAITTS
        with _with_fake_modules(), \
             mock.patch.dict(os.environ, {"GROQ_API_KEY": "k"}, clear=True), \
             mock.patch.object(GroqTTS, "synthesize",
                               side_effect=RuntimeError(
                                   "Groq TTS request failed (HTTP 400): "
                                   "terms not accepted")) as groq_s, \
             mock.patch.object(OpenAITTS, "synthesize",
                               return_value="/tmp/x.mp3"):
            results = api_doctor._check_tts({"tts": {}})
        by_name = {r["name"]: r for r in results}
        self.assertEqual(by_name["tts/local (piper)"]["status"], STATUS_OK)
        self.assertEqual(by_name["tts/edge (free, no key)"]["status"],
                         STATUS_OK)
        self.assertEqual(by_name["tts/groq"]["status"], STATUS_FAILED)
        self.assertIn("terms", by_name["tts/groq"]["detail"])
        self.assertIn("console.groq.com/playground",
                      by_name["tts/groq"]["detail"])
        self.assertEqual(by_name["tts/openai"]["status"], STATUS_NOT_CONFIGURED)
        self.assertEqual(by_name["tts/deepgram"]["status"], STATUS_NOT_CONFIGURED)
        groq_s.assert_called_once()


class TestCheckFreeTools(unittest.TestCase):
    def test_statuses(self):
        with mock.patch("core.free_apis.weather",
                        return_value="Quetta: 20°C, saaf aasmaan"), \
             mock.patch("core.free_apis.convert_currency",
                        return_value="1 USD = 278 PKR"), \
             mock.patch("core.free_apis.prayer_times",
                        side_effect=RuntimeError("down")):
            results = api_doctor._check_free_tools(
                {"location": {"city": "Quetta"}})
        by_name = {r["name"]: r for r in results}
        self.assertEqual(by_name["weather (open-meteo)"]["status"], STATUS_OK)
        self.assertIn("20°C", by_name["weather (open-meteo)"]["detail"])
        self.assertEqual(by_name["currency (frankfurter)"]["status"], STATUS_OK)
        self.assertEqual(by_name["prayer-times (aladhan)"]["status"],
                         STATUS_FAILED)


class TestFormatReport(unittest.TestCase):
    def test_symbols_and_summary(self):
        results = [
            {"name": "groq", "kind": "llm", "status": STATUS_OK,
             "detail": "model: openai/gpt-oss-20b"},
            {"name": "xai", "kind": "llm", "status": STATUS_FAILED,
             "detail": "401"},
            {"name": "deepseek", "kind": "llm", "status": STATUS_NOT_CONFIGURED,
             "detail": "no key"},
        ]
        report = format_report(results)
        self.assertIn("\u2705 groq", report)
        self.assertIn("\u274c xai", report)
        self.assertIn("\u26aa deepseek", report)
        self.assertIn("1 kaam kar rahe", report)
        self.assertIn("1 fail", report)
        self.assertIn("1 configure nahi", report)


class TestCheckApisSafetyNet(unittest.TestCase):
    def test_section_exception_does_not_raise(self):
        with mock.patch("core.api_doctor._check_llm",
                        side_effect=RuntimeError("boom")), \
             mock.patch("core.api_doctor._check_stt", return_value=[]), \
             mock.patch("core.api_doctor._check_tts", return_value=[]), \
             mock.patch("core.api_doctor._check_free_tools",
                        return_value=[]):
            results = check_apis({})
        self.assertTrue(any(r["status"] == STATUS_FAILED for r in results))


if __name__ == "__main__":
    unittest.main()
