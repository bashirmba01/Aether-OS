# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Config loading and access for MBA JINN.

Loads a user-supplied YAML file (default: config.yaml) and deep-merges it
over the built-in DEFAULTS, so only the keys a user changes need to exist
in the file. A missing file simply yields a copy of DEFAULTS.
"""

from __future__ import annotations

import copy
import os

try:
    import yaml
except ImportError:  # pragma: no cover - base dependency
    yaml = None


# Single source of truth for per-provider default models. core/llm.py
# (_PROVIDERS) and switch_brain.py both read from here — do not duplicate
# these literals elsewhere, they drifted apart before (gemini was
# 2.0-flash here, 3.8-flash in llm.py, 3.5-flash-lite in switch_brain.py).
DEFAULT_LLM_MODELS = {
    "ollama": "qwen2.5:7b",
    # llama-3.3-70b-versatile RETIRED hai (404) — ye default verified hai.
    "groq": "openai/gpt-oss-20b",
    "openai": "gpt-4o-mini",
    "anthropic": "claude-3-5-sonnet-latest",
    "gemini": "gemini-3.8-flash",
    "deepseek": "deepseek-chat",
    "mistral": "mistral-large-latest",
    "xai": "grok-4.7",
    "openrouter": "openrouter/free",
}

DEFAULTS = {
    "assistant": {"name": "JINN", "language": "en"},
    "llm": {
        "provider": "ollama",
        "host": "http://localhost:11434",
        "model": DEFAULT_LLM_MODELS["ollama"],
        "groq_model": DEFAULT_LLM_MODELS["groq"],
        "openai_model": DEFAULT_LLM_MODELS["openai"],
        "anthropic_model": DEFAULT_LLM_MODELS["anthropic"],
        "gemini_model": DEFAULT_LLM_MODELS["gemini"],
        "deepseek_model": DEFAULT_LLM_MODELS["deepseek"],
        "mistral_model": DEFAULT_LLM_MODELS["mistral"],
        "xai_model": DEFAULT_LLM_MODELS["xai"],
        "openrouter_model": DEFAULT_LLM_MODELS["openrouter"],
        "api_key": "",
        # Which provider llm.api_key belongs to. make_llm() refuses to send
        # the generic key to a different provider (stale-key guard).
        "api_key_provider": "",
        "timeout": 120,
        "system_prompt": (
            "You are JINN, an intelligent bilingual AI assistant on the user's PC. "
            "Use tools deliberately: fetch_live_news/search_live_news for news, web_search/fetch_page for research, "
            "erp_get_summary/erp_search_records/erp_create_or_update_entry (always confirm=false preview first!) for MBA SoftHub SaaS, "
            "and pc_exec_session/desktop_action for local PC tasks. To call a tool, "
            'output ONLY a JSON object like {"action": "<tool_name>", "args": {"arg": "value"}}. '
            'If no tool is needed, output {"action": "chat", "reply": "your reply here"}. '
            "Never invent tool names."
        ),
    },
    "stt": {
        "provider": "local",
        "model": "tiny",
        "api_key": "",
        "deepgram_model": "nova-2",
        "groq_api_key": "",
        "groq_stt_model": "whisper-large-v3-turbo",
        "openai_api_key": "",
        "openai_stt_model": "whisper-1",
        "language": "en",
    },
    "tts": {
        "provider": "local",
        "voice": "en_US-lessac-medium",
        "api_key": "",
        "deepgram_voice": "aura-asteria-en",
        "groq_api_key": "",
        "groq_model": "canopylabs/orpheus-v1-english",
        "groq_voice": "troy",
        "openai_api_key": "",
        "openai_tts_model": "tts-1",
        "openai_tts_voice": "alloy",
        "edge_voice": "ur-PK-AsadNeural",
    },
    "whatsapp": {
        "enabled": False,
        "bridge_url": "http://127.0.0.1:8762",
        "webhook_port": 8763,
        "use_legacy_bridge": False,
    },
    "gmail": {
        "oauth": {
            "client_secrets_file": "",
            "token_file": "~/.mba-jinn/gmail_token.json",
            "scopes": [
                "https://www.googleapis.com/auth/gmail.readonly",
                "https://www.googleapis.com/auth/gmail.send",
                "https://www.googleapis.com/auth/gmail.labels",
            ],
        },
    },
    "whatsapp_cloud": {
        "phone_number_id": "",
        "token": "",
        "api_version": "v21.0",
        "approver_numbers": [],
    },
    "dataforseo": {"login": "", "password": ""},
    "browser_use": {"chrome_path": "", "allowed_domains": []},
    "emotion": {"default": "calm", "auto": True},
    "pc_context": {"enabled": False, "roots": [], "ignore": [], "max_files_per_root": 500, "max_depth": 3},
    "voice_pipeline": {"listen_seconds": 5.0, "wake_enabled": True},
    "mobile": {"enabled": False, "token_env": "MBA_JINN_MOBILE_TOKEN"},
    "twilio": {"account_sid": "", "auth_token": "", "phone_number": "", "voice_webhook_url": "", "log_transcripts": False},
    "audio": {
        "wake_word": "jinn",
        "wake_model_path": "",
        "stt_model": "tiny",
        "tts_voice": "en_US-lessac-medium",
        "microphone_index": None,
    },
    "license": {
        "server_url": "http://localhost:8761",
        "public_key": "REPLACE_WITH_YOUR_PUBLIC_KEY",
        "cache_file": "~/.stonic/license.json",
        "required": False,
    },
    "paths": {"data_dir": "~/.stonic", "skills_dir": "skills"},
    "video": {
        "ffmpeg_path": "",
        "working_dir": "~/.stonic/video",
        "output_dir": "~/.stonic/video/output",
        "font_path": "",
    },
    "agent": {"max_steps": 25, "step_timeout": 120, "confirm_plan": True},
    "research": {
        "timeout": 30,
        "max_bytes_mb": 10,
        "tavily_api_key": "",
        "serper_api_key": "",
        "gnews_api_key": "",
        "newsdata_api_key": "",
    },
    "erp": {
        "api_base": "https://api.mbasofthub.com",
        "tenant_domain": "",
        "admin_secret": "",
    },
    "media": {
        "pexels_key": "",
        "pixabay_key": "",
        "max_files": 15,
        "max_mb": 500,
    },
    "location": {"city": "Quetta"},
    "watcher": {
        "enabled": False,          # true karo to activity logging shuru
        "interval_sec": 10,        # kitne sec baad active window note kare
        "retain_days": 30,         # is se purana data auto-delete
        "db_path": "~/.stonic/mba-jinn.db",
        "exclude": ["bank", "easypaisa", "jazzcash", "password",
                    "1password", "bitwarden", "keepass"],
        "folders": [],             # file activity ke liye folders, misal ["~/Documents"]
    },
}


def _deep_merge(base: dict, override: dict) -> dict:
    """Recursively merge *override* into *base* (override wins), in place."""
    for key, value in override.items():
        if (
            key in base
            and isinstance(base[key], dict)
            and isinstance(value, dict)
        ):
            _deep_merge(base[key], value)
        else:
            base[key] = value
    return base


def load_config(path: str = "config.yaml") -> dict:
    """Return a config dict: DEFAULTS deep-merged with YAML at *path*.

    Missing file -> a fresh deep copy of DEFAULTS. Empty file -> same.
    """
    config = copy.deepcopy(DEFAULTS)
    if not path or not os.path.exists(os.path.expanduser(path)):
        return config
    if yaml is None:
        raise RuntimeError(
            "pyyaml is required to load config files (pip install pyyaml)"
        )
    with open(os.path.expanduser(path), "r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    if data:
        if not isinstance(data, dict):
            raise ValueError(f"Config file must contain a mapping: {path}")
        _deep_merge(config, data)
    return config


def get(config: dict, dotted_key: str, default=None):
    """Fetch a nested value, e.g. get(cfg, "llm.model")."""
    node = config
    for part in dotted_key.split("."):
        if not isinstance(node, dict) or part not in node:
            return default
        node = node[part]
    return node
