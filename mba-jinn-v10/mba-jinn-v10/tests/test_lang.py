"""Offline tests for the language layer (core/lang.py)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.lang import (  # noqa: E402
    LANGUAGES,
    apply_language,
    describe_voice_status,
    get_reply_language,
    language_system_hint,
    match_intent,
)


class ReplyLanguageTests(unittest.TestCase):
    def test_default_is_roman_urdu(self):
        self.assertEqual(get_reply_language({}), "roman_urdu")

    def test_valid_languages(self):
        for lang in LANGUAGES:
            self.assertEqual(get_reply_language({"language": {"reply": lang}}), lang)

    def test_invalid_falls_back(self):
        self.assertEqual(get_reply_language({"language": {"reply": "french"}}), "roman_urdu")

    def test_apply_language_sets_stt_hint(self):
        cfg = apply_language({"language": {"reply": "pashto"}})
        self.assertEqual(cfg["stt"]["language"], "ps")
        cfg = apply_language({"language": {"reply": "urdu"}})
        self.assertEqual(cfg["stt"]["language"], "ur")
        cfg = apply_language({})
        self.assertEqual(cfg["stt"]["language"], "ur")  # roman_urdu default
        cfg = apply_language({"language": {"reply": "english"}})
        self.assertEqual(cfg["stt"]["language"], "en")

    def test_apply_language_never_invents_tts_voice(self):
        # No fake "ur_PK-*" / "ps-*" voice names — honesty over claims.
        cfg = apply_language({"language": {"reply": "urdu"}})
        self.assertNotIn("voice", cfg.get("tts", {}))
        cfg = apply_language({"language": {"reply": "pashto"}})
        self.assertNotIn("voice", cfg.get("tts", {}))


class KeywordTests(unittest.TestCase):
    def test_roman_urdu(self):
        self.assertEqual(match_intent("shuru karo"), "start")
        self.assertEqual(match_intent("aaj ki sale kitni hui?"), "sale")
        self.assertEqual(match_intent("mera udhar kitna hai"), "udhar")

    def test_urdu_script(self):
        self.assertEqual(match_intent("شروع کرو"), "start")
        self.assertEqual(match_intent("آج کی سیل کتنی ہوئی؟"), "sale")
        self.assertEqual(match_intent("رک جاؤ"), "stop")

    def test_pashto_script(self):
        self.assertEqual(match_intent("پیل کړه"), "start")
        self.assertEqual(match_intent("ننۍ خرڅ څومره وو؟"), "sale")
        self.assertEqual(match_intent("ودرېږه"), "stop")

    def test_no_false_positive_inside_words(self):
        self.assertIsNone(match_intent("starter motor"))  # "start" must be whole-word

    def test_empty_and_unknown(self):
        self.assertIsNone(match_intent(""))
        self.assertIsNone(match_intent("xyz qwerty"))


class VoiceStatusHonestyTests(unittest.TestCase):
    def test_urdu_pashto_tts_not_claimed(self):
        status = describe_voice_status()
        # Verified 2026-09-27: no Urdu/Pashto Piper voice exists and Deepgram
        # Aura has no Urdu/Pashto — we must not claim otherwise.
        self.assertIsNone(status["urdu"]["tts_offline"])
        self.assertIsNone(status["urdu"]["tts_cloud"])
        self.assertIsNone(status["pashto"]["tts_offline"])
        self.assertIsNone(status["pashto"]["tts_cloud"])
        self.assertIn("stt", status["urdu"])
        self.assertIn("stt", status["pashto"])

    def test_system_hint_per_language(self):
        self.assertIn("Roman Urdu", language_system_hint("roman_urdu"))
        self.assertIn("اردو", language_system_hint("urdu"))
        self.assertIn("پښتو", language_system_hint("pashto"))
        self.assertIn("English", language_system_hint("english"))


if __name__ == "__main__":
    unittest.main()
