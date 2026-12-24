# MBA JINN skill — text_translator
"""Translate text between English, Urdu, Hindi, Arabic using free translators."""

import urllib.request
import urllib.parse
import json

SKILL_META = {
    "name": "text_translator",
    "description": (
        "Translate text between English, Urdu, Hindi, Arabic, Chinese without paid API keys. "
        "Misal: 'translate this to Urdu', 'English tarjuma karo'. "
        "Args: text (sentence to translate), target_lang ('ur', 'en', 'ar', 'hi', 'zh', default 'ur')."
    ),
    "args": {
        "text": "Text content to translate.",
        "target_lang": "Target language code ('ur' for Urdu, 'en' for English, 'ar' for Arabic, etc.)."
    }
}

def _run(args=None):
    args = args or {}
    text = (args.get("text") or "").strip()
    target = (args.get("target_lang") or "ur").strip().lower()
    
    if not text:
        return "Tarjuma karne ke liye text batayein."
        
    # Free Google translate endpoint via public translate web API
    try:
        url = "https://translate.googleapis.com/translate_a/single"
        params = {
            "client": "gtx",
            "sl": "auto",
            "tl": target,
            "dt": "t",
            "q": text
        }
        encoded = urllib.parse.urlencode(params)
        full_url = f"{url}?{encoded}"
        
        req = urllib.request.Request(
            full_url,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            
        translated_parts = [part[0] for part in data[0] if part and part[0]]
        translated = "".join(translated_parts)
        src_lang = data[2] if len(data) > 2 else "auto"
        
        return (
            f"🌐 [Translation ({src_lang} ➔ {target})]:\n"
            f"{translated}"
        )
    except Exception as e:
        return f"Translation service unavailable ({e}). Original text: {text}"

def register():
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run
    }


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'text_translator',
    'description': "Translate text between English, Urdu, Hindi, Arabic, Chinese without paid API keys. Misal: 'translate this to Urdu', 'English tarjuma karo'. Args:...",
    'color': '#6366F1',
    'emoji': '🎛️',
    'vibe': 'helpful, direct, plain-English',
    "services": ['text', 'target_lang'],
}
