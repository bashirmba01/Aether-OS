# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source.
"""Pluggable LLM clients for MBA JINN.

Providers: ``ollama`` (local, free — the default), ``groq`` (free tier, fast),
``openai``, ``anthropic``, ``gemini`` (bring-your-own-key), plus
``deepseek``, ``mistral``, ``xai`` (Grok) and ``openrouter`` (one key,
many models incl. free tier).

Every provider exposes one unified interface:

- ``chat(messages) -> str``          — reply text for a list of role/content msgs
- ``plan(user_text, tools) -> dict`` — tool-calling planner, shared on BaseLLM
- ``is_available() -> bool``         — True when the backend answers

Use :func:`make_llm` to build the provider chosen in ``config.llm.provider``.
Uses only ``requests`` + stdlib. No network calls happen at import time.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time

logger = logging.getLogger(__name__)

import requests

_ORIG_REQUESTS_GET = requests.get
_ORIG_REQUESTS_POST = requests.post
_HTTP_TLS = threading.local()
_AVAIL_LOCK = threading.Lock()
_AVAIL_CACHE: dict[tuple[str, str, str], tuple[bool, float]] = {}
_AVAIL_TRUE_TTL = 120.0
_AVAIL_FALSE_TTL = 8.0
_MODEL_COOLDOWN: dict[tuple[str, str], float] = {}


def _model_is_cooled(base_url: str, model_id: str) -> bool:
    if requests.post is not _ORIG_REQUESTS_POST:
        return False
    key = (base_url.rstrip("/").lower(), str(model_id or "").lower())
    with _AVAIL_LOCK:
        until = _MODEL_COOLDOWN.get(key, 0.0)
        if until > time.monotonic():
            return True
        if until:
            _MODEL_COOLDOWN.pop(key, None)
    return False


def _cool_model(base_url: str, model_id: str, seconds: float = 300.0) -> None:
    if requests.post is not _ORIG_REQUESTS_POST:
        return
    key = (base_url.rstrip("/").lower(), str(model_id or "").lower())
    with _AVAIL_LOCK:
        _MODEL_COOLDOWN[key] = time.monotonic() + float(seconds)


def _http_get(url: str, **kwargs):
    """Use pooled keep-alive Session in production while honoring patched requests.get in tests."""
    if requests.get is not _ORIG_REQUESTS_GET:
        return requests.get(url, **kwargs)
    sess = getattr(_HTTP_TLS, "session", None)
    if sess is None:
        sess = requests.Session()
        _HTTP_TLS.session = sess
    return sess.get(url, **kwargs)


def _http_post(url: str, **kwargs):
    """Use pooled keep-alive Session in production while honoring patched requests.post in tests."""
    if requests.post is not _ORIG_REQUESTS_POST:
        return requests.post(url, **kwargs)
    sess = getattr(_HTTP_TLS, "session", None)
    if sess is None:
        sess = requests.Session()
        _HTTP_TLS.session = sess
    return sess.post(url, **kwargs)


def _gemini_minimal_thinking_extra(model_id: str) -> dict | None:
    """Disable multi-second default thinking on Flash-Lite / Gemini 3 Flash for sub-second responses."""
    low = str(model_id or "").lower()
    if "3.8-flash" in low:
        return None
    if any(k in low for k in ("flash-lite", "3.5-flash", "3-flash", "3.1-flash")):
        return {"google": {"thinking_config": {"thinking_level": "minimal"}}}
    return None

from core.config import DEFAULT_LLM_MODELS, get

_OLLAMA_FALLBACK_LOCK = threading.Lock()
_OPENROUTER_DAILY_COOLDOWN_UNTIL = 0.0
_OPENROUTER_FREE_MODELS = (
    "openrouter/free",
    "google/gemma-4-31b-it:free",
    "google/gemma-4-26b-a4b-it:free",
    "nvidia/nemotron-3.5-lightning:free",
    "nvidia/nemotron-3-ultra-550b-a55b:free",
)


_INSTALL_HINT = (
    "Ollama is not reachable. Install it from https://ollama.com "
    "and run: ollama pull qwen2.5:7b"
)

_JSON_BLOCK_RE = re.compile(r"\{.*\}", re.DOTALL)

_ANTHROPIC_BASE_URL = "https://api.anthropic.com/v1"
_ANTHROPIC_VERSION = "2023-06-01"


_ANCHOR_TOOLS = (
    "finish", "get_time", "get_date", "mcp__pc_exec_session", "pc_exec_session",
    "desktop_action", "open_app", "open_url", "web_search",
    "mcp__fs_write", "mcp__fs_read", "mcp__fs_list", "mcp__fs_edit",
    "fs_write", "fs_read", "fs_list", "fs_edit", "mcp__pc_open",
    "app_skill", "list_agents", "assign_agent_task", "run_agent_workflow",
    "get_agent_report", "download_media", "schedule_agent_job",
)


def _select_relevant_tools(tools: list, user_text: str, limit: int = 64) -> list:
    """Focus oversized tool lists: essential anchors first (never starved), then name and desc matches."""
    valid = [t for t in (tools or []) if isinstance(t, dict) and t.get("name")]
    if len(valid) <= limit:
        return valid
    by_name = {str(t["name"]): t for t in valid}
    goal_line = next(
        (ln[5:] for ln in str(user_text or "").splitlines() if ln.startswith("Goal:")),
        str(user_text or "")[:400],
    ).lower()
    words = [w for w in re.findall(r"[a-z0-9_]{3,}", goal_line) if w not in ("the", "and", "for", "with", "that", "this", "right", "now")]
    picked: list = []
    seen: set[str] = set()

    def _add(t):
        n = str(t["name"])
        if n not in seen:
            picked.append(t)
            seen.add(n)

    # 1) Guaranteed core anchors FIRST so essential file/web/OS tools are never starved out
    for aname in _ANCHOR_TOOLS:
        if len(picked) >= limit:
            break
        if aname in by_name:
            _add(by_name[aname])

    # 2) Tool name direct keyword matches (e.g. 'time' -> get_time, 'email' -> search_email/send_email)
    if words and len(picked) < limit:
        for t in valid:
            if len(picked) >= limit:
                break
            n = str(t["name"]).lower()
            if any(w in n for w in words):
                _add(t)

    # 3) Description keyword matches to fill remaining slots
    if words and len(picked) < limit:
        for t in valid:
            if len(picked) >= limit:
                break
            desc = str(t.get("description") or "").lower()
            if any(w in desc for w in words):
                _add(t)

    if "finish" in by_name and "finish" not in seen and picked:
        picked[-1] = by_name["finish"]
    return picked


class BaseLLM:
    """Shared base: model/system_prompt/timeout + the JSON tool-calling plan()."""

    def __init__(
        self,
        model: str,
        system_prompt: str = "",
        timeout: int = 120,
    ):
        self.model = model
        self.system_prompt = system_prompt
        self.timeout = timeout
        # Set when a reply came from a fallback model/provider instead of
        # self.model (e.g. local Ollama rescue after a cloud failure), so
        # callers/UI can tell the user the model changed. Shape:
        # {"provider": str, "model": str, "reason": str} or None.
        # plan() copies it into the returned dict under "fallback".
        self.last_fallback: "dict | None" = None

    def _note_fallback(self, provider: str, model: str, reason: str) -> None:
        self.last_fallback = {"provider": provider, "model": model, "reason": reason}
        logger.warning(
            "LLM fallback used: configured model %r failed (%s); "
            "reply came from %s model %r instead.",
            self.model, reason, provider, model,
        )

    # -- must be provided by each provider --------------------------------
    def chat(self, messages) -> str:  # pragma: no cover - abstract
        raise NotImplementedError

    def is_available(self) -> bool:  # pragma: no cover - abstract
        raise NotImplementedError

    def chat_with_tools(self, messages, tools: list) -> dict:
        """Native tool-calling hook; providers without a tools API use plain chat."""
        return {"content": self.chat(messages), "tool_calls": []}

    @staticmethod
    def _resolve_tool_name(name: str, known: set[str]) -> str:
        raw = str(name or "").strip()
        if not raw or not known or raw in known or raw == "finish":
            return raw
        norm = re.sub(r"[\s\-]+", "_", raw)
        for cand in (norm, norm.lower(), f"mcp__{norm}", f"mcp__{norm.lower()}"):
            if cand in known:
                return cand
        low_map = {str(k).lower(): k for k in known}
        for cand in (raw.lower(), norm.lower(), f"mcp__{norm.lower()}"):
            if cand in low_map:
                return low_map[cand]
        return raw

    @staticmethod
    def _parse_text_plan(raw: str, known: set[str]) -> dict:
        text = re.sub(r"<think>.*?</think>", "", str(raw or ""), flags=re.I | re.S).strip()
        try:
            fn_m = re.search(r"<function=([A-Za-z0-9_.:-]+)>(.*?)(?:</function>|</tool_call>|$)", text, re.I | re.S)
            if fn_m:
                act_name = BaseLLM._resolve_tool_name(fn_m.group(1).strip(), known)
                body = fn_m.group(2)
                parsed_args = {}
                for pm in re.finditer(r"<parameter=([A-Za-z0-9_.-]+)>(.*?)</parameter>", body, re.I | re.S):
                    k, v = pm.group(1).strip(), pm.group(2).strip()
                    try:
                        parsed_args[k] = json.loads(v) if (v.startswith("{") or v.startswith("[") or v in ("true", "false") or v.isdigit()) else v
                    except Exception:
                        parsed_args[k] = v
                if not known or act_name in known or act_name == "finish":
                    return {"action": act_name, "args": parsed_args}

            tc_m = re.search(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", text, re.I | re.S)
            if tc_m:
                text = tc_m.group(1)

            cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.I).strip()
            start = cleaned.find("{")
            if start == -1:
                raise ValueError("no JSON")
            parsed, _ = json.JSONDecoder().raw_decode(cleaned[start:])
            if not isinstance(parsed, dict):
                raise ValueError("not an object")
            if "action" not in parsed and "name" in parsed:
                parsed = {"action": parsed["name"], "args": parsed.get("arguments") or parsed.get("args") or {}}
            elif "action" not in parsed and "tool" in parsed:
                parsed = {"action": parsed["tool"], "args": parsed.get("args") or parsed.get("arguments") or {}}
            act = BaseLLM._resolve_tool_name(str(parsed.get("action") or "").strip(), known)
            if not act:
                raise ValueError("missing action")
            if act == "chat":
                return parsed
            if known and act not in known and act != "finish":
                return {"action": "chat", "reply": text or f"I cannot call unknown tool '{act}'."}
            args_val = parsed.get("args") if "args" in parsed else parsed.get("arguments")
            if isinstance(args_val, str):
                try:
                    args_val = json.loads(args_val)
                except Exception:
                    args_val = {}
            parsed["args"] = args_val if isinstance(args_val, dict) else {}
            return parsed
        except Exception:
            return {"action": "chat", "reply": text}

    # -- shared planner (native tool-calling + mocked/offline JSON compatibility) --
    def plan(self, user_text: str, tools: list) -> dict:
        """Ask the model to pick a tool (or just chat) for *user_text*."""
        focused_tools = _select_relevant_tools(tools, user_text, limit=28)
        known = {str(t.get("name")) for t in focused_tools if isinstance(t, dict) and t.get("name")}
        messages = [
            {"role": "system", "content": self.system_prompt} if self.system_prompt else None,
            {"role": "user", "content": user_text},
        ]
        messages = [m for m in messages if m is not None]
        self.last_fallback = None
        try:
            result = self.chat_with_tools(messages, focused_tools)
        except Exception as exc:
            return {"action": "chat", "reply": f"LLM error: {exc}"}

        calls = (result or {}).get("tool_calls") or []
        if calls:
            call = calls[0]
            name = self._resolve_tool_name(str(call.get("name") or "").strip(), known)
            args = call.get("arguments") or {}
            if not isinstance(args, dict):
                args = {}
            if name and (not known or name in known or name == "finish"):
                return self._with_fallback({"action": name, "args": args})
            return self._with_fallback({"action": "chat", "reply": (result or {}).get("content") or f"I cannot call unknown tool '{name}'."})

        content = (result or {}).get("content") or ""
        if "chat" in getattr(self, "__dict__", {}) or (content.lstrip().startswith(("{", "```", "<tool_call>", "<function="))):
            return self._with_fallback(self._parse_text_plan(content, known))
        return self._with_fallback({"action": "chat", "reply": content})

    def _with_fallback(self, plan: dict) -> dict:
        """Attach fallback metadata so the caller can show the model changed."""
        if getattr(self, "last_fallback", None):
            plan = dict(plan)
            plan["fallback"] = dict(self.last_fallback)
        return plan


def _tools_to_openai(tools: list) -> list:
    out = []
    for t in tools or []:
        if not isinstance(t, dict) or not t.get("name"):
            continue
        props = {}
        for arg_name, arg_spec in (t.get("args") or {}).items():
            if isinstance(arg_spec, dict):
                props[str(arg_name)] = {
                    "type": str(arg_spec.get("type") or "string"),
                    "description": str(arg_spec.get("description") or ""),
                }
            else:
                props[str(arg_name)] = {"type": "string", "description": str(arg_spec or "")}
        out.append({
            "type": "function",
            "function": {
                "name": str(t["name"]),
                "description": str(t.get("description") or "")[:500],
                "parameters": {"type": "object", "properties": props, "required": []},
            },
        })
    return out


def _tools_to_anthropic(tools: list) -> list:
    out = []
    for t in tools or []:
        if not isinstance(t, dict) or not t.get("name"):
            continue
        props = {}
        for arg_name, arg_spec in (t.get("args") or {}).items():
            if isinstance(arg_spec, dict):
                props[str(arg_name)] = {
                    "type": str(arg_spec.get("type") or "string"),
                    "description": str(arg_spec.get("description") or ""),
                }
            else:
                props[str(arg_name)] = {"type": "string", "description": str(arg_spec or "")}
        out.append({
            "name": str(t["name"]),
            "description": str(t.get("description") or "")[:500],
            "input_schema": {"type": "object", "properties": props, "required": []},
        })
    return out


def _parse_openai_tool_calls(message: dict) -> list:
    calls = []
    for tc in (message or {}).get("tool_calls") or []:
        fn = (tc or {}).get("function") or {}
        name = str(fn.get("name") or "").strip()
        raw_args = fn.get("arguments") or {}
        if isinstance(raw_args, str):
            try:
                raw_args = json.loads(raw_args) if raw_args.strip() else {}
            except Exception:
                raw_args = {}
        if name and isinstance(raw_args, dict):
            calls.append({"name": name, "arguments": raw_args})
    return calls


class OllamaLLM(BaseLLM):
    """Local Ollama client. Identical behaviour to the original implementation."""

    def __init__(
        self,
        host: str = "http://localhost:11434",
        model: str = "qwen2.5:7b",
        system_prompt: str = "",
        timeout: int = 120,
    ):
        super().__init__(model=model, system_prompt=system_prompt, timeout=timeout)
        self.host = host.rstrip("/")

    def is_available(self) -> bool:
        """True if an Ollama or llama-server answers at {host}. False on any error."""
        cache_key = ("ollama", self.host, self.model)
        if requests.get is _ORIG_REQUESTS_GET:
            now = time.monotonic()
            with _AVAIL_LOCK:
                hit = _AVAIL_CACHE.get(cache_key)
                if hit and hit[1] > now:
                    return hit[0]
        ok = False
        try:
            resp = _http_get(f"{self.host}/v1/models", timeout=3)
            if resp.status_code == 200:
                ok = True
            else:
                resp2 = _http_get(f"{self.host}/api/tags", timeout=3)
                ok = resp2.status_code == 200
        except Exception:
            ok = False
        if requests.get is _ORIG_REQUESTS_GET:
            with _AVAIL_LOCK:
                ttl = _AVAIL_TRUE_TTL if ok else _AVAIL_FALSE_TTL
                _AVAIL_CACHE[cache_key] = (ok, time.monotonic() + ttl)
        return ok

    def chat_with_tools(self, messages, tools: list) -> dict:
        if "chat" in getattr(self, "__dict__", {}):
            return {"content": self.chat(messages), "tool_calls": []}
        openai_tools = _tools_to_openai(tools)
        if openai_tools:
            try:
                resp = requests.post(
                    f"{self.host}/v1/chat/completions",
                    json={"model": self.model, "messages": messages, "tools": openai_tools, "tool_choice": "auto"},
                    timeout=self.timeout,
                )
                if resp.status_code == 200:
                    data = resp.json()
                    _record_usage_from_payload("ollama", self.model, data)
                    msg = (data.get("choices") or [{}])[0].get("message") or {}
                    return {"content": msg.get("content") or "", "tool_calls": _parse_openai_tool_calls(msg)}
            except Exception:
                pass
            try:
                resp = requests.post(
                    f"{self.host}/api/chat",
                    json={"model": self.model, "messages": messages, "tools": openai_tools, "stream": False},
                    timeout=self.timeout,
                )
                if resp.status_code == 200:
                    data = resp.json()
                    _record_usage_from_payload("ollama", self.model, data)
                    msg = data.get("message") or {}
                    return {"content": msg.get("content") or "", "tool_calls": _parse_openai_tool_calls(msg)}
            except Exception:
                pass
        return {"content": self.chat(messages), "tool_calls": []}

    def chat(self, messages) -> str:
        """Send a chat request; return the assistant's reply text."""
        # 1. Try /v1/chat/completions first (universal OpenAI standard, used by llama-server & Ollama)
        try:
            payload = {"model": self.model, "messages": messages, "stream": False}
            resp = requests.post(f"{self.host}/v1/chat/completions", json=payload, timeout=self.timeout)
            if resp.status_code == 200:
                data = resp.json()
                _record_usage_from_payload("ollama", self.model, data)
                choices = data.get("choices") if isinstance(data, dict) else None
                if choices:
                    content = (choices[0].get("message") or {}).get("content")
                    if isinstance(content, str):
                        return content
                    # None/non-str content: fall through to /api/chat
                    # instead of returning None to callers expecting str.
        except Exception:
            pass

        # 2. Try /api/chat
        payload = {"model": self.model, "messages": messages, "stream": False}
        try:
            resp = requests.post(f"{self.host}/api/chat", json=payload, timeout=self.timeout)
        except Exception as exc:
            raise RuntimeError(_INSTALL_HINT) from exc
        if resp.status_code != 200:
            raise RuntimeError(f"Ollama request failed (HTTP {resp.status_code}): {resp.text[:300]}")
        try:
            data = resp.json()
            _record_usage_from_payload("ollama", self.model, data)
            content = data["message"]["content"]
        except (KeyError, TypeError, ValueError) as exc:
            raise RuntimeError("Ollama returned an unexpected response shape.") from exc
        if content is None:
            return ""
        if not isinstance(content, str):
            raise RuntimeError("Ollama returned an unexpected response shape.")
        return content


def _record_usage_from_payload(provider_hint: str, model_id: str, data: dict) -> None:
    """Extract OpenAI/Anthropic/Ollama token usage safely and forward to core.harness."""
    if not isinstance(data, dict):
        return
    usage = data.get("usage")
    in_tok = out_tok = cached_tok = 0
    if isinstance(usage, dict):
        in_tok = int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
        out_tok = int(usage.get("completion_tokens") or usage.get("output_tokens") or 0)
        det = usage.get("prompt_tokens_details") or {}
        cached_tok = int(det.get("cached_tokens") or usage.get("cache_read_input_tokens") or 0)
    elif "prompt_eval_count" in data or "eval_count" in data:
        in_tok = int(data.get("prompt_eval_count") or 0)
        out_tok = int(data.get("eval_count") or 0)
    else:
        return
    try:
        from core.harness import record_llm_usage
        record_llm_usage(provider_hint, model_id, input_tokens=in_tok, output_tokens=out_tok, cached_tokens=cached_tok)
    except Exception:
        pass


class OpenAICompatibleLLM(BaseLLM):
    """Any OpenAI-compatible /chat/completions endpoint.

    Covers groq, openai, gemini, deepseek, mistral, xai and openrouter —
    they all speak the same chat-completions dialect; only the base_url,
    key and default model differ. ``extra_headers`` is for providers
    like OpenRouter that recommend HTTP-Referer / X-Title headers.
    """

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        system_prompt: str = "",
        timeout: int = 120,
        extra_headers: "dict | None" = None,
    ):
        super().__init__(model=model, system_prompt=system_prompt, timeout=timeout)
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.extra_headers = dict(extra_headers or {})

    def _headers(self) -> dict:
        headers = {"Authorization": f"Bearer {self.api_key}"}
        headers.update(self.extra_headers)
        return headers

    def is_available(self) -> bool:
        """True if {base_url}/models answers 200 with this key. Cached in production to avoid 650ms overhead/turn."""
        cache_key = (self.base_url, str(self.api_key or "")[:12], self.model)
        if requests.get is _ORIG_REQUESTS_GET:
            now = time.monotonic()
            with _AVAIL_LOCK:
                hit = _AVAIL_CACHE.get(cache_key)
                if hit and hit[1] > now:
                    return hit[0]
        ok = False
        try:
            resp = _http_get(
                f"{self.base_url}/models", headers=self._headers(), timeout=10
            )
            ok = resp.status_code == 200
        except Exception:
            ok = False
        if requests.get is _ORIG_REQUESTS_GET:
            with _AVAIL_LOCK:
                ttl = _AVAIL_TRUE_TTL if ok else _AVAIL_FALSE_TTL
                _AVAIL_CACHE[cache_key] = (ok, time.monotonic() + ttl)
        return ok

    def chat_with_tools(self, messages, tools: list) -> dict:
        if "chat" in getattr(self, "__dict__", {}):
            return {"content": self.chat(messages), "tool_calls": []}
        openai_tools = _tools_to_openai(tools)
        if not openai_tools:
            return {"content": self.chat(messages), "tool_calls": []}
        self.last_fallback = None
        candidates = [self.model]
        is_openrouter = "openrouter.ai" in self.base_url.lower()
        is_gemini = "generativelanguage.googleapis.com" in self.base_url.lower()
        if is_openrouter:
            for fb in _OPENROUTER_FREE_MODELS:
                if fb not in candidates:
                    candidates.append(fb)
        elif is_gemini:
            for fb in ("gemini-3.5-flash-lite", "gemini-flash-lite-latest", "gemini-3-flash-preview", "gemini-3.8-flash"):
                if fb not in candidates:
                    candidates.append(fb)
        if is_gemini:
            warm = [m for m in candidates if not _model_is_cooled(self.base_url, m)]
            if warm:
                candidates = warm
        last_err = None
        for model_id in candidates:
            payload = {"model": model_id, "messages": messages, "tools": openai_tools, "tool_choice": "auto"}
            if is_gemini:
                extra = _gemini_minimal_thinking_extra(model_id)
                if extra:
                    payload["extra_body"] = extra
            try:
                per_call_to = min(self.timeout, (6 if model_id == "gemini-3.8-flash" else 18) if is_gemini else 60)
                resp = _http_post(
                    f"{self.base_url}/chat/completions",
                    headers=self._headers(),
                    json=payload,
                    timeout=per_call_to,
                )
                if resp.status_code == 200:
                    try:
                        data = resp.json()
                    except Exception:
                        data = None
                    _record_usage_from_payload(self.base_url, model_id, data if isinstance(data, dict) else {})
                    choices = data.get("choices") if isinstance(data, dict) else None
                    msg = choices[0].get("message") if choices and isinstance(choices[0], dict) else None
                    if isinstance(msg, dict):
                        content = msg.get("content") or ""
                        calls = _parse_openai_tool_calls(msg)
                        if calls or (isinstance(content, str) and content.strip()):
                            if model_id != self.model:
                                self._note_fallback(self.base_url, model_id, last_err or "primary model unavailable")
                            return {"content": content if isinstance(content, str) else "", "tool_calls": calls}
                    # 200 but malformed/empty: NOT a fake empty success —
                    # try the next candidate, else raise below.
                    last_err = "empty response (HTTP 200 with no content or tool calls)"
                    continue
                last_err = f"HTTP {resp.status_code}: {resp.text[:220]}"
                if is_gemini and resp.status_code in (404, 429):
                    _cool_model(self.base_url, model_id, 300.0)
                if resp.status_code in (401, 403) and requests.get is _ORIG_REQUESTS_GET:
                    with _AVAIL_LOCK:
                        _AVAIL_CACHE.pop((self.base_url, str(self.api_key or "")[:12], self.model), None)
                if resp.status_code not in (400, 402, 404, 408, 429, 500, 502, 503, 504):
                    break
            except Exception as exc:
                last_err = str(exc)
                if is_gemini:
                    _cool_model(self.base_url, model_id, 300.0)
        raise RuntimeError(f"LLM tool-calling request failed ({last_err or 'no response'})")

    def chat(self, messages) -> str:
        """POST {base_url}/chat/completions with Gemini minimal-thinking boost, OpenRouter free fallback + Ollama rescue.

        If a fallback model/provider produced the reply, ``self.last_fallback``
        describes it ({"provider", "model", "reason"}) and a warning is logged —
        the rescue is never silent.
        """
        global _OPENROUTER_DAILY_COOLDOWN_UNTIL
        self.last_fallback = None
        candidates = [self.model]
        is_openrouter = "openrouter.ai" in self.base_url.lower()
        is_gemini = "generativelanguage.googleapis.com" in self.base_url.lower()
        if is_openrouter:
            for fb in _OPENROUTER_FREE_MODELS:
                if fb not in candidates:
                    candidates.append(fb)
        elif is_gemini:
            for fb in ("gemini-3.5-flash-lite", "gemini-flash-lite-latest", "gemini-3-flash-preview", "gemini-3.8-flash"):
                if fb not in candidates:
                    candidates.append(fb)
            warm = [m for m in candidates if not _model_is_cooled(self.base_url, m)]
            if warm:
                candidates = warm

        last_err = None
        skip_openrouter = (
            is_openrouter
            and str(self.model).endswith(":free") or (is_openrouter and self.model == "openrouter/free")
        ) and time.monotonic() < _OPENROUTER_DAILY_COOLDOWN_UNTIL
        if skip_openrouter:
            last_err = "HTTP 429: OpenRouter daily free-tier limit active (cooling down)"
            candidates = []

        for model_id in candidates:
            payload = {"model": model_id, "messages": messages}
            if is_gemini:
                extra = _gemini_minimal_thinking_extra(model_id)
                if extra:
                    payload["extra_body"] = extra
            try:
                per_call_to = min(self.timeout, (6 if model_id == "gemini-3.8-flash" else 15) if is_gemini else 30)
                resp = _http_post(
                    f"{self.base_url}/chat/completions",
                    headers=self._headers(),
                    json=payload,
                    timeout=per_call_to,
                )
                if resp.status_code == 200:
                    try:
                        data = resp.json()
                    except Exception:
                        data = None
                    _record_usage_from_payload(self.base_url, model_id, data if isinstance(data, dict) else {})
                    choices = data.get("choices") if isinstance(data, dict) else None
                    msg = choices[0].get("message") if choices and isinstance(choices[0], dict) else None
                    content = msg.get("content") if isinstance(msg, dict) else None
                    if isinstance(content, str) and content.strip():
                        if model_id != self.model:
                            self._note_fallback(self.base_url, model_id, last_err or "primary model unavailable")
                        return content
                    last_err = "empty response (HTTP 200 with no content)"
                    continue
                last_err = f"HTTP {resp.status_code}: {resp.text[:220]}"
                if is_gemini and resp.status_code in (404, 429):
                    _cool_model(self.base_url, model_id, 300.0)
                if resp.status_code in (401, 403) and requests.get is _ORIG_REQUESTS_GET:
                    with _AVAIL_LOCK:
                        _AVAIL_CACHE.pop((self.base_url, str(self.api_key or "")[:12], self.model), None)
                if is_openrouter and resp.status_code == 429 and "free-models-per-day" in resp.text:
                    # Account-level daily free quota exhausted; cool down 30m before re-probing.
                    _OPENROUTER_DAILY_COOLDOWN_UNTIL = time.monotonic() + 1800.0
                    break
                if resp.status_code not in (400, 402, 404, 408, 429, 500, 502, 503, 504):
                    break
            except Exception as exc:
                last_err = str(exc)
                if is_gemini:
                    _cool_model(self.base_url, model_id, 300.0)

        # Last-resort free offline fallback: local Ollama if running on this PC
        try:
            tags = _http_get("http://localhost:11434/api/tags", timeout=1.5)
            if tags.status_code == 200:
                models = [m.get("name") for m in (tags.json().get("models") or []) if m.get("name")]
                local_model = models[0] if models else "qwen2.5:1.5b"
                with _OLLAMA_FALLBACK_LOCK:
                    oresp = requests.post(
                        "http://localhost:11434/api/chat",
                        json={
                            "model": local_model,
                            "messages": messages,
                            "stream": False,
                            "keep_alive": "10m",
                            "options": {"num_ctx": 4096, "num_predict": 220, "temperature": 0.1},
                        },
                        timeout=max(self.timeout, 120),
                    )
                if oresp.status_code == 200:
                    ocontent = (oresp.json().get("message") or {}).get("content")
                    if isinstance(ocontent, str) and ocontent.strip():
                        self._ollama_fallback_used = True
                        # Surface it: caller/UI must be able to know the
                        # cloud model failed and local Ollama answered.
                        self._note_fallback(
                            "ollama", local_model,
                            last_err or "cloud provider unavailable",
                        )
                        return ocontent
        except Exception:
            pass

        raise RuntimeError(f"LLM request failed ({last_err or 'no response'})")


class AnthropicLLM(BaseLLM):
    """Anthropic Messages API client (system msgs become a top-level param)."""

    def __init__(
        self,
        api_key: str,
        model: str,
        system_prompt: str = "",
        timeout: int = 120,
    ):
        super().__init__(model=model, system_prompt=system_prompt, timeout=timeout)
        self.api_key = api_key

    def _headers(self) -> dict:
        return {
            "x-api-key": self.api_key,
            "anthropic-version": _ANTHROPIC_VERSION,
            "content-type": "application/json",
        }

    def is_available(self) -> bool:
        """True if the /v1/models endpoint answers 200 with this key. False on any error."""
        try:
            resp = requests.get(
                f"{_ANTHROPIC_BASE_URL}/models", headers=self._headers(), timeout=10
            )
            return resp.status_code == 200
        except Exception:
            return False

    def chat_with_tools(self, messages, tools: list) -> dict:
        if "chat" in getattr(self, "__dict__", {}):
            return {"content": self.chat(messages), "tool_calls": []}
        anthropic_tools = _tools_to_anthropic(tools)
        if not anthropic_tools:
            return {"content": self.chat(messages), "tool_calls": []}
        system_parts = [m["content"] for m in messages if m.get("role") == "system"]
        other = [m for m in messages if m.get("role") != "system"]
        payload = {
            "model": self.model,
            "max_tokens": 1024,
            "system": "\n\n".join(system_parts),
            "messages": other,
            "tools": anthropic_tools,
        }
        try:
            resp = requests.post(
                f"{_ANTHROPIC_BASE_URL}/messages",  # base already ends /v1
                headers=self._headers(),
                json=payload,
                timeout=self.timeout,
            )
        except Exception as exc:
            raise RuntimeError(f"Anthropic request failed: {exc}") from exc
        if resp.status_code != 200:
            raise RuntimeError(f"Anthropic request failed (HTTP {resp.status_code}): {resp.text[:300]}")
        try:
            data = resp.json()
        except Exception as exc:
            raise RuntimeError("Anthropic returned a malformed (non-JSON) response.") from exc
        _record_usage_from_payload("anthropic", self.model, data if isinstance(data, dict) else {})
        blocks = data.get("content") if isinstance(data, dict) else None
        if not isinstance(blocks, list):
            raise RuntimeError("Anthropic returned an unexpected response shape (no content blocks).")
        content = "".join(
            b.get("text") or "" for b in blocks
            if isinstance(b, dict) and b.get("type") == "text"
        )
        calls = [
            {"name": str(b.get("name") or ""), "arguments": b.get("input") or {}}
            for b in blocks
            if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name")
        ]
        if not calls and not content.strip():
            raise RuntimeError("Anthropic returned an empty response (no text or tool calls).")
        return {"content": content, "tool_calls": calls}

    def chat(self, messages) -> str:
        """POST /v1/messages; hoist role=='system' msgs into the top-level system param."""
        system_parts = [m["content"] for m in messages if m.get("role") == "system"]
        other = [m for m in messages if m.get("role") != "system"]
        payload = {
            "model": self.model,
            "max_tokens": 1024,
            "system": "\n\n".join(system_parts),
            "messages": other,
        }
        try:
            resp = requests.post(
                f"{_ANTHROPIC_BASE_URL}/messages",  # base already ends /v1
                headers=self._headers(),
                json=payload,
                timeout=self.timeout,
            )
        except Exception as exc:
            raise RuntimeError(f"Anthropic request failed: {exc}") from exc
        if resp.status_code != 200:
            raise RuntimeError(
                f"Anthropic request failed (HTTP {resp.status_code}): {resp.text[:300]}"
            )
        try:
            data = resp.json()
            _record_usage_from_payload("anthropic", self.model, data if isinstance(data, dict) else {})
            blocks = data["content"]
            if not isinstance(blocks, list):
                raise TypeError("content is not a list")
            return "".join(
                b.get("text") or "" for b in blocks
                if isinstance(b, dict) and b.get("type") == "text"
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise RuntimeError(
                "Anthropic returned an unexpected response shape."
            ) from exc


# base_url / default model / key env var / where to get a free key
# "extra_headers" is merged into the Authorization header (OpenRouter).
_PROVIDERS = {
    "groq": {
        "class": OpenAICompatibleLLM,
        "base_url": "https://api.groq.com/openai/v1",
        # NOTE (verified 2026-09-27): llama-3.3-70b-versatile is RETIRED
        # (404 model_not_found). openai/gpt-oss-20b works on the free tier.
        "default_model": DEFAULT_LLM_MODELS["groq"],
        "model_key": "groq_model",
        "env_var": "GROQ_API_KEY",
        "key_url": "https://console.groq.com/keys",
    },
    "openai": {
        "class": OpenAICompatibleLLM,
        "base_url": "https://api.openai.com/v1",
        "default_model": DEFAULT_LLM_MODELS["openai"],
        "model_key": "openai_model",
        "env_var": "OPENAI_API_KEY",
        "key_url": "https://platform.openai.com/api-keys",
    },
    "gemini": {
        "class": OpenAICompatibleLLM,
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "default_model": DEFAULT_LLM_MODELS["gemini"],
        "model_key": "gemini_model",
        "env_var": "GEMINI_API_KEY",
        "key_url": "https://aistudio.google.com/app/apikey",
    },
    "anthropic": {
        "class": AnthropicLLM,
        "base_url": _ANTHROPIC_BASE_URL,
        "default_model": DEFAULT_LLM_MODELS["anthropic"],
        "model_key": "anthropic_model",
        "env_var": "ANTHROPIC_API_KEY",
        "key_url": "https://console.anthropic.com/",
    },
    "deepseek": {
        "class": OpenAICompatibleLLM,
        "base_url": "https://api.deepseek.com",
        "default_model": DEFAULT_LLM_MODELS["deepseek"],
        "model_key": "deepseek_model",
        "env_var": "DEEPSEEK_API_KEY",
        "key_url": "https://platform.deepseek.com/api_keys",
    },
    "mistral": {
        "class": OpenAICompatibleLLM,
        "base_url": "https://api.mistral.ai/v1",
        "default_model": DEFAULT_LLM_MODELS["mistral"],
        "model_key": "mistral_model",
        "env_var": "MISTRAL_API_KEY",
        "key_url": "https://console.mistral.ai/api-keys",
    },
    "xai": {
        "class": OpenAICompatibleLLM,
        "base_url": "https://api.x.ai/v1",
        # Current flagship per docs.x.ai (checked 2026-09-27): grok-4.7.
        "default_model": DEFAULT_LLM_MODELS["xai"],
        "model_key": "xai_model",
        "env_var": "XAI_API_KEY",
        "key_url": "https://console.x.ai/",
    },
    "openrouter": {
        "class": OpenAICompatibleLLM,
        "base_url": "https://openrouter.ai/api/v1",
        # ":free" suffix = free-tier models; the free list rotates, see
        # https://openrouter.ai/models — any "model:free" id works here.
        "default_model": DEFAULT_LLM_MODELS["openrouter"],
        "model_key": "openrouter_model",
        "env_var": "OPENROUTER_API_KEY",
        "key_url": "https://openrouter.ai/keys",
        "extra_headers": {
            "HTTP-Referer": "https://github.com/mba-jinn",
            "X-Title": "MBA JINN",
        },
    },
}

_VALID_PROVIDERS = ["ollama"] + sorted(_PROVIDERS)

# Recognisable key prefixes per provider, used to stop a stale generic
# llm.api_key (left over from a previous provider) being silently sent to
# a different provider. Only unambiguous prefixes are listed.
_KEY_PREFIX_OWNERS = (
    ("gsk_", "groq"),
    ("sk-ant-", "anthropic"),
    ("sk-or-", "openrouter"),
    ("AIza", "gemini"),
    ("xai-", "xai"),
)


def _generic_key_block_reason(cfg: dict, provider: str, generic_key: str) -> "str | None":
    """Why the generic llm.api_key must not go to *provider*, or None if OK.

    Blocked when (a) llm.api_key_provider explicitly tags it as another
    provider's key, (b) it is an exact copy of another provider's
    provider-specific key (stale mirror from switch_brain), or (c) its
    prefix unambiguously belongs to another provider. An untagged legacy
    key with no such evidence is still accepted for back-compat.
    """
    tagged = str(get(cfg, "llm.api_key_provider", "") or "").strip().lower()
    if tagged and tagged != provider:
        return f"llm.api_key is tagged as belonging to provider {tagged!r}"
    for other in _PROVIDERS:
        if other == provider:
            continue
        other_key = str(get(cfg, f"llm.{other}_api_key", "") or "").strip()
        if other_key and other_key == generic_key:
            return f"llm.api_key is a stale copy of llm.{other}_api_key"
    for prefix, owner in _KEY_PREFIX_OWNERS:
        if generic_key.startswith(prefix) and owner != provider:
            return f"llm.api_key looks like a {owner!r} key (prefix {prefix!r})"
    return None


def _resolve_api_key(cfg: dict, provider: str) -> "tuple[str, str | None]":
    """Return (api_key, block_reason) for *provider*.

    Order: provider-specific config key, then generic llm.api_key (only if
    not blocked as another provider's stale key), then the env var.
    """
    info = _PROVIDERS[provider]
    specific = str(get(cfg, f"llm.{provider}_api_key", "") or "").strip()
    if specific:
        return specific, None
    generic = str(get(cfg, "llm.api_key", "") or "").strip()
    block_reason = _generic_key_block_reason(cfg, provider, generic) if generic else None
    if generic and not block_reason:
        return generic, None
    env_key = str(os.environ.get(info["env_var"], "") or "").strip()
    if env_key:
        return env_key, None
    return "", block_reason


def make_llm(cfg: dict) -> BaseLLM:
    """Build the LLM client selected by ``llm.provider`` in *cfg*.

    Defaults to local ``ollama`` (works with zero config). For cloud providers
    the API key comes from ``llm.<provider>_api_key``, then the generic
    ``llm.api_key`` (refused if it belongs to a different provider — see
    :func:`_generic_key_block_reason`), then the provider's env var.
    A cloud provider with no usable key raises RuntimeError with the
    key-getting URL.
    """
    provider = get(cfg, "llm.provider", "ollama") or "ollama"
    provider = str(provider).strip().lower()

    system_prompt = get(cfg, "llm.system_prompt", "") or ""
    try:
        timeout = max(5, min(600, int(get(cfg, "llm.timeout", 120) or 120)))
    except (TypeError, ValueError):
        raise ValueError("llm.timeout must be a number of seconds.") from None

    if provider == "ollama":
        return OllamaLLM(
            host=get(cfg, "llm.host", "http://localhost:11434"),
            model=get(cfg, "llm.model", DEFAULT_LLM_MODELS["ollama"]),
            system_prompt=system_prompt,
            timeout=timeout,
        )

    if provider not in _PROVIDERS:
        raise ValueError(
            f"Unknown LLM provider {provider!r}. "
            f"Valid options: {', '.join(_VALID_PROVIDERS)}."
        )

    info = _PROVIDERS[provider]

    api_key, block_reason = _resolve_api_key(cfg, provider)
    if not api_key:
        stale = (
            f" The generic llm.api_key was NOT used: {block_reason} — "
            f"a stale key is never sent to a different provider."
            if block_reason else ""
        )
        raise RuntimeError(
            f"LLM provider {provider!r} needs an API key, but none was found "
            f"(checked llm.{provider}_api_key, llm.api_key and the "
            f"{info['env_var']} environment variable).{stale} "
            f"Get a free key at {info['key_url']} and set it in config.yaml "
            f"under llm.{provider}_api_key, or export {info['env_var']}."
        )

    model = get(cfg, f"llm.{info['model_key']}", info["default_model"]) or info["default_model"]

    if info["class"] is AnthropicLLM:
        return AnthropicLLM(
            api_key=api_key,
            model=model,
            system_prompt=system_prompt,
            timeout=timeout,
        )
    return OpenAICompatibleLLM(
        base_url=info["base_url"],
        api_key=api_key,
        model=model,
        system_prompt=system_prompt,
        timeout=timeout,
        extra_headers=info.get("extra_headers"),
    )


def make_escalation_llm(cfg: dict) -> BaseLLM | None:
    """Return a stronger reasoning model instance for stalled multi-step agent tasks."""
    provider = str(get(cfg, "llm.provider", "ollama") or "ollama").strip().lower()
    if provider == "ollama" or provider not in _PROVIDERS:
        return None
    escalation_models = {
        "openrouter": "google/gemma-4-31b-it:free",
        "gemini": "gemini-3.8-flash",
        "anthropic": "claude-3-5-sonnet-latest",
        "openai": "gpt-4o",
        "deepseek": "deepseek-reasoner",
        "groq": "openai/gpt-oss-120b",
    }
    esc_model = get(cfg, f"llm.{provider}_escalation_model", "") or escalation_models.get(provider, "")
    if not esc_model:
        return None
    info = _PROVIDERS[provider]
    api_key, _block_reason = _resolve_api_key(cfg, provider)
    if not api_key:
        return None
    system_prompt = get(cfg, "llm.system_prompt", "") or ""
    timeout = int(get(cfg, "llm.timeout", 120) or 120)
    if info["class"] is AnthropicLLM:
        return AnthropicLLM(api_key=api_key, model=esc_model, system_prompt=system_prompt, timeout=timeout)
    return OpenAICompatibleLLM(
        base_url=info["base_url"],
        api_key=api_key,
        model=esc_model,
        system_prompt=system_prompt,
        timeout=timeout,
        extra_headers=info.get("extra_headers"),
    )
