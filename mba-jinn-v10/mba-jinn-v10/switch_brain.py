import json
import os
import sys
import yaml
from pathlib import Path
from typing import Any

CONFIG_PATH = Path(__file__).resolve().parent / "config.yaml"

try:  # single source of truth for default models (core/config.py)
    from core.config import DEFAULTS as _CONFIG_DEFAULTS
    from core.config import DEFAULT_LLM_MODELS as _DEFAULT_MODELS
except Exception:  # pragma: no cover - standalone copy without core/
    _CONFIG_DEFAULTS = {}
    _DEFAULT_MODELS = {
        "ollama": "qwen2.5:7b", "groq": "openai/gpt-oss-20b",
        "openai": "gpt-4o-mini", "anthropic": "claude-3-5-sonnet-latest",
        "gemini": "gemini-3.8-flash", "deepseek": "deepseek-chat",
        "mistral": "mistral-large-latest", "xai": "grok-4.7",
        "openrouter": "openrouter/free",
    }

VALID_PROVIDERS = ("ollama", "groq", "gemini", "anthropic", "xai",
                   "openai", "deepseek", "mistral", "openrouter")


def _validate_provider(provider: str) -> str:
    provider = str(provider or "").strip().lower()
    if provider not in VALID_PROVIDERS:
        raise ValueError(
            f"Unknown LLM provider {provider!r}. "
            f"Valid options: {', '.join(VALID_PROVIDERS)}."
        )
    return provider

_LLM_ENV_VARS = {
    "groq": "GROQ_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "xai": "XAI_API_KEY",
    "openai": "OPENAI_API_KEY",
    "deepseek": "DEEPSEEK_API_KEY",
    "mistral": "MISTRAL_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
}


def _mask_secret(value: Any) -> str:
    s = str(value or "").strip()
    if not s:
        return ""
    if len(s) <= 6:
        return "***"
    return f"...{s[-4:]}"


def _is_masked_or_empty(value: Any) -> bool:
    if value is None:
        return True
    s = str(value).strip()
    return not s or s.startswith("...") or set(s) == {"*"}


def _format_yaml_scalar(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    return json.dumps(str(value or ""))


def _upsert_yaml_fields(section: str, updates: dict[str, Any], cfg_path: Path | None = None) -> bool:
    """Safely update or insert keys under a top-level YAML mapping section without stripping comments.

    Creates the file (from defaults) when missing instead of silently
    doing nothing. Raises on empty updates or a failed write — callers
    must never report success for a write that did not happen.
    Returns True once the file is written.
    """
    target = cfg_path or CONFIG_PATH
    clean_updates = {k: v for k, v in updates.items() if v is not None}
    if not clean_updates:
        raise ValueError(f"No fields to write for section {section!r}.")
    if not target.exists():
        _create_default_config(target)

    with open(target, "r", encoding="utf-8") as f:
        lines = f.readlines()

    remaining = dict(clean_updates)
    new_lines: list[str] = []
    in_sec = False
    sec_found = False
    sec_indent = "  "

    for line in lines:
        stripped = line.strip()
        is_top_level = bool(stripped) and not line.startswith(" ") and not line.startswith("\t") and not stripped.startswith("#")
        if is_top_level and stripped == f"{section}:":
            in_sec = True
            sec_found = True
            new_lines.append(line)
            continue

        if in_sec and is_top_level:
            for k, v in list(remaining.items()):
                new_lines.append(f"{sec_indent}{k}: {_format_yaml_scalar(v)}\n")
                remaining.pop(k, None)
            in_sec = False

        if in_sec and stripped and not stripped.startswith("#") and ":" in stripped:
            # Only match direct children (2-space indented, not nested grandchild blocks)
            lead = len(line) - len(line.lstrip(" "))
            if lead == 2:
                key_name = stripped.split(":", 1)[0].strip()
                if key_name in remaining:
                    val = remaining.pop(key_name)
                    new_lines.append(f"  {key_name}: {_format_yaml_scalar(val)}\n")
                    continue

        new_lines.append(line)

    if in_sec and remaining:
        for k, v in list(remaining.items()):
            new_lines.append(f"{sec_indent}{k}: {_format_yaml_scalar(v)}\n")
            remaining.pop(k, None)

    if not sec_found and remaining:
        if new_lines and not new_lines[-1].endswith("\n"):
            new_lines[-1] += "\n"
        new_lines.append(f"\n{section}:\n")
        for k, v in remaining.items():
            new_lines.append(f"{sec_indent}{k}: {_format_yaml_scalar(v)}\n")

    with open(target, "w", encoding="utf-8") as f:
        f.writelines(new_lines)
    if not target.exists() or target.stat().st_size == 0:
        raise OSError(f"Failed to write config file: {target}")
    return True


def _create_default_config(target: Path) -> None:
    """Create config.yaml from built-in defaults (first-run friendly)."""
    import copy

    defaults = copy.deepcopy(_CONFIG_DEFAULTS) or {
        "assistant": {"name": "JINN", "language": "en"},
        "llm": {"provider": "ollama", "model": _DEFAULT_MODELS["ollama"],
                "api_key": "", "api_key_provider": ""},
    }
    target.parent.mkdir(parents=True, exist_ok=True)
    with open(target, "w", encoding="utf-8") as f:
        f.write("# MBA JINN config — created from defaults by switch_brain.py\n")
        yaml.safe_dump(defaults, f, sort_keys=False, allow_unicode=True)


def load_cfg():
    """Return (config_dict, raw_yaml_text); creates config.yaml from
    defaults when missing instead of exiting."""
    if not CONFIG_PATH.exists():
        _create_default_config(CONFIG_PATH)
        print(f"[INFO] config.yaml created from defaults at {CONFIG_PATH}")
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        raw = f.read()
    return yaml.safe_load(raw) or {}, raw


def _resolve_provider_secret(llm: dict, provider: str, active: str) -> str:
    env_name = _LLM_ENV_VARS.get(provider, "")
    return str(
        llm.get(f"{provider}_api_key")
        or (llm.get("api_key") if active == provider else "")
        or (os.environ.get(env_name) if env_name else "")
        or ""
    ).strip()


def get_all_brain_settings():
    cfg, _ = load_cfg()
    llm = cfg.get("llm") or {}
    gem_env = str(os.environ.get("GEMINI_API_KEY") or "").strip()
    raw_active = str(llm.get("provider", "ollama") or "ollama").strip().lower()
    active = "gemini" if (raw_active in ("openrouter", "ollama", "") and gem_env and not os.environ.get("MBA_FORCE_OPENROUTER")) else raw_active

    specs = [
        ("ollama", "Local Offline Brain (Ollama / LLaMA)", "model", _DEFAULT_MODELS["ollama"], False, "", "100% Free, Private, works without internet on your PC."),
        ("groq", "Groq (Ultra-Fast Cloud)", "groq_model", _DEFAULT_MODELS["groq"], True, "https://console.groq.com/keys", "Ultra-fast response speeds. Free tier API keys available."),
        ("gemini", "Google Gemini (Flash)", "gemini_model", _DEFAULT_MODELS["gemini"], True, "https://aistudio.google.com/app/apikey", "Fastest multilingual Urdu / Pashto / English reasoning & tool brain."),
        ("anthropic", "Anthropic Claude (Sonnet / Opus)", "anthropic_model", _DEFAULT_MODELS["anthropic"], True, "https://console.anthropic.com/", "Deep reasoning & coding intelligence from Anthropic."),
        ("xai", "xAI Grok (Grok AI)", "xai_model", _DEFAULT_MODELS["xai"], True, "https://console.x.ai/", "State-of-the-art Grok AI from xAI."),
        ("openai", "OpenAI (GPT-4o / GPT-4o-mini)", "openai_model", _DEFAULT_MODELS["openai"], True, "https://platform.openai.com/api-keys", "Industry benchmark intelligence."),
        ("deepseek", "DeepSeek (V3 / R1 Reasoning)", "deepseek_model", _DEFAULT_MODELS["deepseek"], True, "https://platform.deepseek.com/api_keys", "High intelligence, very cost effective."),
        ("mistral", "Mistral AI (Mistral Large)", "mistral_model", _DEFAULT_MODELS["mistral"], True, "https://console.mistral.ai/api-keys", "Fast European multilingual LLM."),
        ("openrouter", "OpenRouter (100+ Free & Paid Models)", "openrouter_model", _DEFAULT_MODELS["openrouter"], True, "https://openrouter.ai/keys", "One API key for 100+ AI models including free models."),
    ]

    provider_meta = {}
    for pid, name, mkey, default_m, req_key, url, desc in specs:
        secret = _resolve_provider_secret(llm, pid, raw_active) if req_key else ""
        model_val = llm.get(mkey) or default_m
        if pid == "gemini" and model_val == "gemini-1.5-flash":
            model_val = _DEFAULT_MODELS["gemini"]
        provider_meta[pid] = {
            "name": name,
            "model": model_val,
            "api_key": "",  # Never return raw secrets over GET; see masked_key & configured
            "masked_key": _mask_secret(secret) if req_key else "",
            "configured": (True if not req_key else bool(secret)),
            "requires_key": req_key,
            "key_url": url,
            "description": desc,
        }

    return {
        "active_provider": active,
        "providers": provider_meta,
    }


def save_cfg_provider(provider, api_key=None, model=None):
    provider = _validate_provider(provider or "ollama")
    target_prov_model = f"{provider}_model" if provider != "ollama" else "model"
    updates: dict[str, Any] = {"provider": provider}
    if not _is_masked_or_empty(api_key):
        clean_key = str(api_key).strip()
        updates[f"{provider}_api_key"] = clean_key
        updates["api_key"] = clean_key
        # Tag the generic mirror so make_llm() never sends it to another
        # provider after a later switch.
        updates["api_key_provider"] = provider
        env_var = _LLM_ENV_VARS.get(provider)
        if env_var:
            os.environ[env_var] = clean_key
    elif provider != "ollama":
        # Reuse existing provider-specific key as generic fallback if already saved
        cfg, _ = load_cfg()
        existing = str(((cfg.get("llm") or {}).get(f"{provider}_api_key")) or "").strip()
        if existing:
            updates["api_key"] = existing
            updates["api_key_provider"] = provider
        else:
            # No key for the new provider: clear the stale generic mirror
            # instead of leaving the previous provider's key in place.
            updates["api_key"] = ""
            updates["api_key_provider"] = ""
    if model is not None and str(model).strip():
        updates[target_prov_model] = str(model).strip()
    _upsert_yaml_fields("llm", updates)  # raises if the write did not happen
    print(f"\n[OK] AI Brain successfully switched to: {provider.upper()}")


def save_provider_key(provider, api_key):
    """Save a single provider's API key in config.yaml without switching active provider.

    Raises ValueError for an unknown provider or an empty/masked key —
    never a silent no-op that looks like success. Creates config.yaml
    from defaults when missing.
    """
    provider = _validate_provider(provider)
    if provider == "ollama":
        raise ValueError("Ollama is local and needs no API key.")
    if _is_masked_or_empty(api_key):
        raise ValueError(f"No API key given for provider {provider!r}.")
    clean_key = str(api_key).strip()
    cfg, _ = load_cfg()
    active = str((cfg.get("llm") or {}).get("provider", "ollama") or "ollama").strip().lower()
    updates: dict[str, Any] = {f"{provider}_api_key": clean_key}
    if active == provider:
        updates["api_key"] = clean_key
        updates["api_key_provider"] = provider
    _upsert_yaml_fields("llm", updates)
    env_var = _LLM_ENV_VARS.get(provider)
    if env_var:
        os.environ[env_var] = clean_key


def get_assistant_api_settings() -> dict[str, Any]:
    """Return full user-configurable API key status (masked) and non-secret assistant settings."""
    cfg, _ = load_cfg()
    brain = get_all_brain_settings()
    res_cfg = cfg.get("research") or {}
    media_cfg = cfg.get("media") or {}
    erp_cfg = cfg.get("erp") or {}
    stt_cfg = cfg.get("stt") or {}
    tts_cfg = cfg.get("tts") or {}
    asst_cfg = cfg.get("assistant") or {}

    def _entry(val: str, env_var: str = "", label: str = "", portal: str = "", required_for: str = "") -> dict[str, Any]:
        eff = str(val or os.environ.get(env_var, "") or "").strip()
        return {
            "label": label,
            "configured": bool(eff),
            "masked_key": _mask_secret(eff),
            "portal_url": portal,
            "required_for": required_for,
        }

    return {
        "ok": True,
        "assistant": {
            "name": str(asst_cfg.get("name") or "JINN"),
            "language": str(asst_cfg.get("language") or "en"),
        },
        "brain": brain,
        "integrations": {
            "tavily_api_key": _entry(
                res_cfg.get("tavily_api_key", ""), "TAVILY_API_KEY",
                "Tavily Deep Web Search", "https://app.tavily.com/", "Optional deep web search (free DuckDuckGo always active)",
            ),
            "serper_api_key": _entry(
                res_cfg.get("serper_api_key", ""), "SERPER_API_KEY",
                "Serper Google Search", "https://serper.dev/", "Optional Google Search results boost",
            ),
            "gnews_api_key": _entry(
                res_cfg.get("gnews_api_key", ""), "GNEWS_API_KEY",
                "GNews Live API", "https://gnews.io/", "Optional extra live news quota (Google News & Dawn RSS built-in)",
            ),
            "newsdata_api_key": _entry(
                res_cfg.get("newsdata_api_key", ""), "NEWSDATA_API_KEY",
                "NewsData.io API", "https://newsdata.io/", "Optional international & Urdu news API",
            ),
            "pexels_key": _entry(
                media_cfg.get("pexels_key", ""), "PEXELS_API_KEY",
                "Pexels Stock Media", "https://www.pexels.com/api/", "Stock images/videos for content creation",
            ),
            "pixabay_key": _entry(
                media_cfg.get("pixabay_key", ""), "PIXABAY_API_KEY",
                "Pixabay Stock Media", "https://pixabay.com/api/docs/", "Free stock images/videos for reels & videos",
            ),
            "stt_groq_api_key": _entry(
                stt_cfg.get("groq_api_key", ""), "GROQ_API_KEY",
                "Voice STT (Groq Whisper)", "https://console.groq.com/keys", "Fast cloud voice transcription",
            ),
            "tts_openai_api_key": _entry(
                tts_cfg.get("openai_api_key", ""), "OPENAI_API_KEY",
                "Voice TTS (OpenAI Audio)", "https://platform.openai.com/api-keys", "Optional studio neural voice output",
            ),
            "erp_admin_secret": _entry(
                erp_cfg.get("admin_secret", ""), "MBA_ADMIN_SECRET",
                "MBA SoftHub Admin Secret", "https://api.mbasofthub.com/admin", "Required only for /admin master command center overview",
            ),
        },
        "erp": {
            "api_base": str(erp_cfg.get("api_base") or "https://api.mbasofthub.com"),
            "tenant_domain": str(erp_cfg.get("tenant_domain") or ""),
            "admin_secret_configured": bool(str(erp_cfg.get("admin_secret") or os.environ.get("MBA_ADMIN_SECRET", "")).strip()),
            "admin_secret_masked": _mask_secret(erp_cfg.get("admin_secret") or os.environ.get("MBA_ADMIN_SECRET", "")),
        },
    }


def save_assistant_api_settings(payload: dict[str, Any]) -> dict[str, Any]:
    """Persist user-supplied assistant API keys and ERP settings cleanly without clobbering untouched masked keys."""
    if not isinstance(payload, dict):
        return get_assistant_api_settings()

    # 1. Active Brain / LLM provider keys & models
    active_prov = payload.get("active_provider") or payload.get("provider")
    active_key = payload.get("apiKey") if "apiKey" in payload else payload.get("api_key")
    active_model = payload.get("model")
    if active_prov:
        save_cfg_provider(active_prov, api_key=active_key, model=active_model)

    llm_providers = payload.get("providers") or {}
    if isinstance(llm_providers, dict):
        llm_updates: dict[str, Any] = {}
        for pid, pinfo in llm_providers.items():
            p_clean = str(pid or "").strip().lower()
            if not isinstance(pinfo, dict) or p_clean not in VALID_PROVIDERS:
                continue  # never write bogus <provider>_api_key fields
            pkey = pinfo.get("api_key") if "api_key" in pinfo else pinfo.get("apiKey")
            pmodel = pinfo.get("model")
            if not _is_masked_or_empty(pkey):
                clean_val = str(pkey).strip()
                llm_updates[f"{p_clean}_api_key"] = clean_val
                env_var = _LLM_ENV_VARS.get(p_clean)
                if env_var:
                    os.environ[env_var] = clean_val
            if pmodel is not None and str(pmodel).strip():
                mfield = "model" if p_clean == "ollama" else f"{p_clean}_model"
                llm_updates[mfield] = str(pmodel).strip()
        if llm_updates:
            _upsert_yaml_fields("llm", llm_updates)

    # 2. Research, Media, STT/TTS keys
    integ = payload.get("integrations") if isinstance(payload.get("integrations"), dict) else payload
    res_updates: dict[str, Any] = {}
    media_updates: dict[str, Any] = {}
    stt_updates: dict[str, Any] = {}
    tts_updates: dict[str, Any] = {}
    erp_updates: dict[str, Any] = {}

    def _raw_val(k: str) -> Any:
        v = integ.get(k)
        if isinstance(v, dict):
            return v.get("api_key") if "api_key" in v else v.get("value")
        return v

    for rk, env_k in (
        ("tavily_api_key", "TAVILY_API_KEY"),
        ("serper_api_key", "SERPER_API_KEY"),
        ("gnews_api_key", "GNEWS_API_KEY"),
        ("newsdata_api_key", "NEWSDATA_API_KEY"),
    ):
        val = _raw_val(rk)
        if not _is_masked_or_empty(val):
            s = str(val).strip()
            res_updates[rk] = s
            os.environ[env_k] = s

    for mk, env_k in (("pexels_key", "PEXELS_API_KEY"), ("pixabay_key", "PIXABAY_API_KEY")):
        val = _raw_val(mk)
        if not _is_masked_or_empty(val):
            s = str(val).strip()
            media_updates[mk] = s
            os.environ[env_k] = s

    stt_g = _raw_val("stt_groq_api_key")
    if not _is_masked_or_empty(stt_g):
        stt_updates["groq_api_key"] = str(stt_g).strip()

    tts_o = _raw_val("tts_openai_api_key")
    if not _is_masked_or_empty(tts_o):
        tts_updates["openai_api_key"] = str(tts_o).strip()

    # 3. MBA SoftHub ERP settings
    erp_in = payload.get("erp") if isinstance(payload.get("erp"), dict) else {}
    api_base = erp_in.get("api_base") if "api_base" in erp_in else payload.get("erp_api_base")
    tenant_dom = erp_in.get("tenant_domain") if "tenant_domain" in erp_in else payload.get("erp_tenant_domain")
    admin_sec = erp_in.get("admin_secret") if "admin_secret" in erp_in else _raw_val("erp_admin_secret")
    if api_base is not None and str(api_base).strip():
        erp_updates["api_base"] = str(api_base).strip().rstrip("/")
    if tenant_dom is not None:
        erp_updates["tenant_domain"] = str(tenant_dom).strip().lower()
    if not _is_masked_or_empty(admin_sec):
        s = str(admin_sec).strip()
        erp_updates["admin_secret"] = s
        os.environ["MBA_ADMIN_SECRET"] = s

    if res_updates:
        _upsert_yaml_fields("research", res_updates)
    if media_updates:
        _upsert_yaml_fields("media", media_updates)
    if stt_updates:
        _upsert_yaml_fields("stt", stt_updates)
    if tts_updates:
        _upsert_yaml_fields("tts", tts_updates)
    if erp_updates:
        _upsert_yaml_fields("erp", erp_updates)

    # 4. Assistant Identity
    asst_in = payload.get("assistant") if isinstance(payload.get("assistant"), dict) else {}
    asst_updates: dict[str, Any] = {}
    if asst_in.get("name"):
        asst_updates["name"] = str(asst_in["name"]).strip()
    if asst_in.get("language"):
        asst_updates["language"] = str(asst_in["language"]).strip()
    if asst_updates:
        _upsert_yaml_fields("assistant", asst_updates)

    return get_assistant_api_settings()

def main():
    if hasattr(sys.stdout, 'reconfigure'):
        try:
            sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        except Exception:
            pass

    cfg, _ = load_cfg()
    curr_prov = (cfg.get("llm") or {}).get("provider", "ollama")
    curr_key = (cfg.get("llm") or {}).get("api_key", "")
    has_key = "YES (Configured)" if curr_key else "NO"

    print("\n" + "="*56)
    print("        MBA JINN - CHOOSE YOUR AI BRAIN")
    print("="*56)
    print(f"Current Provider:  [{curr_prov.upper()}]")
    print(f"API Key Saved:     [{has_key}]")
    print("-"*56)
    print("1) LOCAL OFFLINE BRAIN (Ollama)")
    print("   -> 100% Free, Private, Works without internet")
    print("   -> Needs Ollama running on your PC")
    print("")
    print("2) CLOUD BRAIN: GROQ (Recommended - Ultra Fast)")
    print("   -> Free Tier, extremely fast replies")
    print("   -> Free key from: https://console.groq.com/keys")
    print("")
    print("3) CLOUD BRAIN: GOOGLE GEMINI (Smart + Free)")
    print(f"   -> Free Tier ({_DEFAULT_MODELS['gemini']})")
    print("   -> Free key from: https://aistudio.google.com/app/apikey")
    print("")
    print("4) OPENROUTER (100+ Models including Free)")
    print("   -> Free models available, key from: https://openrouter.ai/keys")
    print("")
    print("0) Exit (Keep current settings)")
    print("="*56)
    
    choice = input("\nSelect option (1/2/3/4/0): ").strip()
    
    if choice == "1":
        save_cfg_provider("ollama")
        print("\nNote: Agar Ollama install nahi hai to 'INSTALL-OLLAMA.bat' chalayein.")
    elif choice == "2":
        print("\nFree Groq key lene ke liye: https://console.groq.com/keys")
        key = input("Enter your Groq API Key (gsk_...): ").strip()
        if key:
            save_cfg_provider("groq", api_key=key)  # default model from core.config
        else:
            print("No key entered. Provider set to groq (ensure env var GROQ_API_KEY is set).")
            save_cfg_provider("groq")
    elif choice == "3":
        print("\nFree Gemini key lene ke liye: https://aistudio.google.com/app/apikey")
        key = input("Enter your Gemini API Key (AIza...): ").strip()
        if key:
            save_cfg_provider("gemini", api_key=key)  # default model from core.config
        else:
            print("No key entered. Provider set to gemini (ensure env var GEMINI_API_KEY is set).")
            save_cfg_provider("gemini")
    elif choice == "4":
        print("\nOpenRouter key lene ke liye: https://openrouter.ai/keys")
        key = input("Enter your OpenRouter API Key (sk-or-...): ").strip()
        if key:
            save_cfg_provider("openrouter", api_key=key)
        else:
            save_cfg_provider("openrouter")
    elif choice == "0":
        print("Settings unchanged.")
    else:
        print("Invalid selection.")

if __name__ == "__main__":
    main()
