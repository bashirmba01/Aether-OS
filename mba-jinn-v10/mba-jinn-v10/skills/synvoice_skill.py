"""SynVoice AI Voice Studio Skill for Autonomous AI Agent
Provides full voice generation, catalog search across 46,000+ voices,
voice switching (Jarvis, Munshi, Soulmate, Cloned), and speech clip generation.
"""

from typing import Dict, Any
from core.synvoice_client import synvoice, PRESET_VOICES


def _run(args: Dict[str, Any]) -> str:
    action = (args.get("action") or "info").lower().strip()
    text = args.get("text", "").strip()
    voice_id = args.get("voice_id")
    character = args.get("character")
    query = args.get("query") or args.get("search")

    # 1. INFO & CREDITS
    if action in ("info", "status", "credits", "account"):
        res = synvoice.get_user_info()
        user = res.get("user", {})
        if res.get("status") == "success":
            return (
                f"=== SynVoice Account Status ===\n"
                f"User: {user.get('name')} ({user.get('email')})\n"
                f"Plan: {user.get('plan_name')} ({user.get('validity_label')})\n"
                f"Available Credits: {user.get('credits_balance'):,}\n"
                f"API Access: Active (Verified)\n"
                f"Preset Characters: Jarvis (#52828), Munshi Urdu (#111023), Soulmate (#52813), Pashto Cloned (#109983)"
            )
        return f"SynVoice Info: {res}"

    # 2. SEARCH VOICES
    elif action in ("search", "list", "voices"):
        q = query or text or "Urdu"
        voices = synvoice.list_voices(search=q, limit=10)
        if not voices:
            return f"No voices found matching '{q}' in SynVoice catalog."

        lines = [f"=== SynVoice Catalog Search for '{q}' ==="]
        for v in voices:
            vid = v.get("id") or v.get("voice_id")
            name = v.get("name")
            model = v.get("model")
            lang = v.get("language") or v.get("language_code")
            gender = v.get("gender")
            lines.append(f"• ID: {vid} | {name} ({gender}, {lang}) [{model}]")
        return "\n".join(lines)

    # 3. GENERATE SPEECH / VOICE CLIP
    elif action in ("speak", "generate", "tts", "synthesize"):
        if not text:
            return "Error: 'text' parameter is required to generate speech."
        
        target_char = character or "jarvis"
        res = synvoice.synthesize(text, voice_id=voice_id, character=target_char)
        if res.get("status") == "ok":
            v_name = res.get("voice_name")
            size_kb = len(res.get("audio_bytes", b"")) / 1024
            cached = " (Instant Cache Hit)" if res.get("cached") else ""
            return (
                f"✅ Speech generated successfully via SynVoice{cached}!\n"
                f"Voice: {v_name} (ID: {res.get('voice_id')})\n"
                f"Audio Size: {size_kb:.1f} KB\n"
                f"Format: audio/mp3\n"
                f"Text: \"{text}\""
            )
        return f"SynVoice Generation Failed: {res.get('error')}"

    # 4. PRESETS
    elif action in ("presets", "characters"):
        lines = ["=== Available SynVoice Character Presets ==="]
        for k, v in PRESET_VOICES.items():
            lines.append(f"• {k.upper()}: {v['name']} (ID: {v['id']}, Lang: {v['lang']}) - {v['desc']}")
        return "\n".join(lines)

    return (
        f"Unknown action '{action}'. Available actions:\n"
        "- 'info': Check credits and account status\n"
        "- 'search': Search voices in 46,000+ catalog (e.g. query='Urdu' or 'British')\n"
        "- 'generate': Generate speech audio for given text\n"
        "- 'presets': View character voice presets"
    )


def register() -> Dict[str, Any]:
    return {
        "name": "synvoice",
        "description": "SynVoice AI Voice Studio (synvoice.io): Generates ultra-realistic human voices in Urdu, English, Pashto, and 50+ languages, searches 46,000+ voice catalog, switches character voices (Jarvis, Munshi, Soulmate, Cloned), and manages voice generation credits.",
        "args": {
            "action": "Action to perform: 'info', 'search', 'generate', 'presets'",
            "text": "Text to synthesize into speech or search query",
            "query": "Search query for voice catalog (e.g. 'Urdu', 'Hindi', 'British', 'Narrator')",
            "character": "Preset character: 'jarvis', 'munshi', 'soulmate', 'pashto_clone'",
            "voice_id": "Specific SynVoice voice ID (optional number)"
        },
        "run": _run,
    }


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'synvoice_skill',
    'description': 'SynVoice AI Voice Studio (synvoice.io): Generates ultra-realistic human voices in Urdu, English, Pashto, and 50+ languages, searches 46,000+ voice...',
    'color': '#DB2777',
    'emoji': '🎙️',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'text', 'query', 'character', 'voice_id'],
}
