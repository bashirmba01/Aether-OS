# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Language layer — Roman Urdu / Urdu / Pashto / English.

``config.yaml`` me ``language.reply`` set karein: ``roman_urdu`` (default),
``urdu``, ``pashto`` ya ``english``. Ye module:

* STT ko language hint deta hai (``stt.language`` → Deepgram ``language``
  param; local faster-whisper auto-detect karta hai, hint ki zaroorat nahi).
* Roman Urdu, اردو aur پښتو me keyword sets rakhta hai taake voice/text
  commands teeno scripts me pehchane jayein (:func:`match_intent`).
* LLM ke system prompt ke liye language instruction snippet deta hai
  (:func:`language_system_hint`).

HONEST VOICE CAPABILITY MAP (verified 2026-09-27):
  * STT — faster-whisper Urdu/Pashto speech auto-detect karta hai; Deepgram
    STT ``language="ur"`` support karta hai (documented option), ``"ps"``
    best-effort pass hota hai.
  * TTS — Urdu/Pashto ke liye **koi verified offline Piper voice nahi hai**
    (rhasspy/piper-voices me ``ur/`` ya ``ps/`` folder hi nahi), aur
    Deepgram Aura TTS sirf en/es/de/fr/nl/it/ja support karta hai.
    Is liye spoken replies default voice se Roman Urdu parhi jati hain
    (English accent me phonetic). Native-script TTS future work hai
    (misal MMS-TTS wiring). :func:`apply_language` kabhi **jaali voice ka
    naam set nahi karta** — jo claim verify nahi, wo config me nahi jata.
"""

from __future__ import annotations

from .config import get

LANGUAGES = ("roman_urdu", "urdu", "pashto", "english")

_STT_HINTS = {
    "roman_urdu": "ur",
    "urdu": "ur",
    "pashto": "ps",
    "english": "en",
}

# intent -> script -> trigger phrases
KEYWORDS = {
    "start": {
        "roman_urdu": ["start", "shuru karo", "shuru", "chalu karo"],
        "urdu": ["شروع کرو", "شروع", "چالو کرو"],
        "pashto": ["پیل کړه", "پیل", "چالو کړه"],
    },
    "stop": {
        "roman_urdu": ["stop", "band karo", "ruk jao", "bas karo", "khatam karo"],
        "urdu": ["بند کرو", "رک جاؤ", "بس کرو", "ختم کرو"],
        "pashto": ["بند کړه", "ودرېږه", "بس کړه", "ختم کړه"],
    },
    "help": {
        "roman_urdu": ["help", "madad", "kya kar sakte ho", "commands"],
        "urdu": ["مدد", "کیا کر سکتے ہو"],
        "pashto": ["مرسته", "څه کولای شې"],
    },
    "sale": {
        "roman_urdu": ["sale", "aaj ki sale", "aaj sale", "kitni sale hui"],
        "urdu": ["سیل", "آج کی سیل", "کتنی سیل"],
        "pashto": ["خرڅ", "ننۍ خرڅ", "څومره خرڅ"],
    },
    "udhar": {
        "roman_urdu": ["udhar", "udhaar", "qarz", "lena dena", "hisab", "khata"],
        "urdu": ["ادھار", "قرض", "حساب", "کھاتہ"],
        "pashto": ["پور", "قرض", "حساب", "کھاتہ"],
    },
    "time": {
        "roman_urdu": ["time", "waqt", "kitne baje", "baje hain"],
        "urdu": ["وقت", "کتنے بجے", "ٹائم"],
        "pashto": ["وخت", "څو بجې", "ټایم"],
    },
    "joke": {
        "roman_urdu": ["joke", "latifa", "hansao", "mazak"],
        "urdu": ["لطیفہ", "ہنساؤ", "مذاق"],
        "pashto": ["ټوکه", "وخندوه", "مذاق"],
    },
}


def get_reply_language(cfg: dict) -> str:
    """Validated ``language.reply`` (falls back to ``roman_urdu``)."""
    lang = str(get(cfg, "language.reply", "roman_urdu") or "roman_urdu").lower()
    return lang if lang in LANGUAGES else "roman_urdu"


def apply_language(cfg: dict) -> dict:
    """Apply language settings to a loaded config dict (in place, returned too).

    Sets ``stt.language`` (Deepgram hint; local Whisper auto-detects anyway).
    Never invents a TTS voice name — unsupported languages keep the configured
    default voice and read Roman Urdu phonetically.
    """
    lang = get_reply_language(cfg)
    stt = cfg.setdefault("stt", {})
    stt["language"] = _STT_HINTS[lang]
    cfg.setdefault("language", {})["reply"] = lang
    return cfg


def match_intent(text: str):
    """Match *text* against the trilingual keyword sets.

    Returns the intent name (e.g. ``"sale"``) or ``None``.
    """
    t = (text or "").strip()
    if not t:
        return None
    t_low = t.lower()
    for intent, scripts in KEYWORDS.items():
        for script, triggers in scripts.items():
            for trig in triggers:
                trig = trig.strip()
                if not trig:
                    continue
                if script == "roman_urdu":
                    # whole-word match on the lowercased text
                    import re
                    if re.search(r"\b" + re.escape(trig.lower()) + r"\b", t_low):
                        return intent
                else:
                    if trig in t:  # native scripts: substring is fine
                        return intent
    return None


def language_system_hint(lang: str) -> str:
    """A system-prompt snippet telling the LLM which language to reply in."""
    hints = {
        "roman_urdu": (
            "Reply in Roman Urdu (Urdu written in Latin script, like 'aaj ki sale "
            "kitni hui?'). Keep it short and spoken-friendly."
        ),
        "urdu": (
            "اردو رسم الخط میں جواب دو۔ مختصر اور بول چال کے انداز میں۔ "
            "(Reply in Urdu script, short and spoken-friendly.)"
        ),
        "pashto": (
            "په پښتو رسم الخط کې ځواب ورکړه۔ لنډ او د خبرو اترو په انداز کې۔ "
            "(Reply in Pashto script, short and spoken-friendly.)"
        ),
        "english": "Reply in English. Keep it short and spoken-friendly.",
    }
    return hints.get(lang, hints["roman_urdu"])


def describe_voice_status() -> dict:
    """Honest per-language STT/TTS capability map (verified 2026-09-27)."""
    return {
        "roman_urdu": {
            "stt": "OK — faster-whisper auto-detect, Deepgram language='ur'.",
            "tts_offline": "default English Piper voice reads Roman Urdu phonetically.",
            "tts_cloud": "Deepgram Aura has no Urdu voice; same phonetic fallback.",
            "note": "Works end-to-end today; accent is English, not native.",
        },
        "urdu": {
            "stt": "OK — faster-whisper auto-detect, Deepgram language='ur' (documented).",
            "tts_offline": None,
            "tts_cloud": None,
            "note": "No verified Urdu Piper voice (no ur/ in piper-voices) and no Urdu "
                    "Deepgram Aura voice — spoken replies use the Roman Urdu fallback.",
        },
        "pashto": {
            "stt": "OK — faster-whisper auto-detect; Deepgram language='ps' best-effort.",
            "tts_offline": None,
            "tts_cloud": None,
            "note": "No verified Pashto Piper voice (no ps/ in piper-voices) and no "
                    "Pashto Deepgram Aura voice — spoken replies use the Roman Urdu fallback.",
        },
        "english": {
            "stt": "OK — faster-whisper auto-detect, Deepgram language='en'.",
            "tts_offline": "en_US-lessac-medium (default).",
            "tts_cloud": "Deepgram Aura English voices.",
            "note": "Fully supported.",
        },
    }
