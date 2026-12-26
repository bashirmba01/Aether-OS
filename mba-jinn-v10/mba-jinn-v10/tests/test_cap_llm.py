# AREA C tests for core/llm.py + core/config.py + switch_brain.py.
# All offline: transports are mocked, no live provider is contacted.
import contextlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import requests
import yaml

import switch_brain
from core.config import DEFAULTS, DEFAULT_LLM_MODELS
from core.llm import (
    AnthropicLLM,
    OllamaLLM,
    OpenAICompatibleLLM,
    make_llm,
)

CLOUD = {
    "groq": "GROQ_API_KEY",
    "openai": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "deepseek": "DEEPSEEK_API_KEY",
    "mistral": "MISTRAL_API_KEY",
    "xai": "XAI_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
}
ALL_ENV = list(CLOUD.values()) + ["MBA_FORCE_OPENROUTER"]
MSG = [{"role": "user", "content": "hi"}]
TOOLS = [{"name": "shell", "description": "run", "args": {"cmd": "string"}}]


class _FakeResp:
    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload
        self.text = text if text else (json.dumps(payload) if payload is not None else "")

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


@contextlib.contextmanager
def _clean_env(**values):
    with mock.patch.dict(os.environ):
        for name in ALL_ENV:
            os.environ.pop(name, None)
        for name, value in values.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        yield


def _cfg(**llm):
    return {"llm": llm}


def _openai_llm(model="m1", base="https://api.groq.com/openai/v1"):
    return OpenAICompatibleLLM(base_url=base, api_key="k", model=model)


def _ok(content="hello", tool_calls=None):
    msg = {"content": content}
    if tool_calls is not None:
        msg["tool_calls"] = tool_calls
    return _FakeResp(payload={"choices": [{"message": msg}]})


class TestFactoryAllProviders(unittest.TestCase):
    def test_ollama_default_no_key(self):
        with _clean_env():
            llm = make_llm({})
        self.assertIsInstance(llm, OllamaLLM)
        self.assertEqual(llm.model, DEFAULT_LLM_MODELS["ollama"])

    def test_each_cloud_provider_builds_with_env_key(self):
        for provider, env_var in CLOUD.items():
            with self.subTest(provider=provider), _clean_env(**{env_var: "env-key"}):
                llm = make_llm(_cfg(provider=provider))
                self.assertEqual(llm.api_key, "env-key")
                self.assertEqual(llm.model, DEFAULT_LLM_MODELS[provider])
                expected_cls = AnthropicLLM if provider == "anthropic" else OpenAICompatibleLLM
                self.assertIsInstance(llm, expected_cls)

    def test_each_cloud_provider_missing_key_raises(self):
        for provider in CLOUD:
            with self.subTest(provider=provider), _clean_env():
                with self.assertRaises(RuntimeError) as ctx:
                    make_llm(_cfg(provider=provider))
                self.assertIn(f"llm.{provider}_api_key", str(ctx.exception))
                self.assertIn(CLOUD[provider], str(ctx.exception))

    def test_unknown_provider_raises(self):
        with self.assertRaises(ValueError):
            make_llm(_cfg(provider="skynet"))

    def test_default_models_single_source(self):
        # config DEFAULTS, llm factory and switch_brain specs all agree.
        for provider, model in DEFAULT_LLM_MODELS.items():
            key = "model" if provider == "ollama" else f"{provider}_model"
            self.assertEqual(DEFAULTS["llm"][key], model, provider)
        with tempfile.TemporaryDirectory() as tmp:
            cfg_file = Path(tmp) / "config.yaml"
            cfg_file.write_text("llm:\n  provider: ollama\n", encoding="utf-8")
            with mock.patch.object(switch_brain, "CONFIG_PATH", cfg_file), _clean_env():
                specs = switch_brain.get_all_brain_settings()["providers"]
            for provider, model in DEFAULT_LLM_MODELS.items():
                self.assertEqual(specs[provider]["model"], model, provider)


class TestCrossProviderKeyGuard(unittest.TestCase):
    def test_tagged_generic_key_blocked_for_other_provider(self):
        with _clean_env():
            with self.assertRaises(RuntimeError) as ctx:
                make_llm(_cfg(provider="openai", api_key="groq-key",
                              api_key_provider="groq"))
        self.assertIn("NOT used", str(ctx.exception))
        self.assertIn("groq", str(ctx.exception))

    def test_stale_copy_of_other_provider_key_blocked(self):
        with _clean_env():
            with self.assertRaises(RuntimeError):
                make_llm(_cfg(provider="openai", api_key="same-key",
                              groq_api_key="same-key"))

    def test_recognisable_prefix_blocked(self):
        with _clean_env():
            with self.assertRaises(RuntimeError):
                make_llm(_cfg(provider="openai", api_key="gsk_leftover"))

    def test_blocked_generic_falls_back_to_env_not_stale_key(self):
        with _clean_env(OPENAI_API_KEY="real-openai-key"):
            llm = make_llm(_cfg(provider="openai", api_key="gsk_leftover"))
        self.assertEqual(llm.api_key, "real-openai-key")

    def test_explicit_match_generic_key_used(self):
        with _clean_env():
            llm = make_llm(_cfg(provider="groq", api_key="gsk_mine",
                                api_key_provider="groq"))
        self.assertEqual(llm.api_key, "gsk_mine")

    def test_provider_specific_key_wins(self):
        with _clean_env(GROQ_API_KEY="env-key"):
            llm = make_llm(_cfg(provider="groq", groq_api_key="specific",
                                api_key="generic", api_key_provider="groq"))
        self.assertEqual(llm.api_key, "specific")


class TestAnthropic(unittest.TestCase):
    def _llm(self):
        return AnthropicLLM(api_key="sk-ant-test", model="claude-x")

    def test_chat_exact_url_no_double_v1(self):
        with mock.patch("core.llm.requests") as req:
            req.post.return_value = _FakeResp(
                payload={"content": [{"type": "text", "text": "hi"}]})
            self.assertEqual(self._llm().chat(MSG), "hi")
        self.assertEqual(req.post.call_args[0][0],
                         "https://api.anthropic.com/v1/messages")

    def test_chat_with_tools_exact_url_and_calls(self):
        payload = {"content": [
            {"type": "text", "text": "ok"},
            {"type": "tool_use", "name": "shell", "input": {"cmd": "ls"}},
        ]}
        with mock.patch("core.llm.requests") as req:
            req.post.return_value = _FakeResp(payload=payload)
            out = self._llm().chat_with_tools(MSG, TOOLS)
        self.assertEqual(req.post.call_args[0][0],
                         "https://api.anthropic.com/v1/messages")
        self.assertEqual(out["tool_calls"],
                         [{"name": "shell", "arguments": {"cmd": "ls"}}])

    def test_chat_with_tools_malformed_json_raises(self):
        with mock.patch("core.llm.requests") as req:
            req.post.return_value = _FakeResp(payload=ValueError("no json"),
                                              text="<html>")
            with self.assertRaises(RuntimeError):
                self._llm().chat_with_tools(MSG, TOOLS)

    def test_chat_with_tools_bad_blocks_raise(self):
        for payload in ({"content": "nope"}, {}, {"content": []},
                        {"content": [{"type": "text", "text": None}]},
                        ["not", "a", "dict"]):
            with self.subTest(payload=payload), \
                    mock.patch("core.llm.requests") as req:
                req.post.return_value = _FakeResp(payload=payload)
                with self.assertRaises(RuntimeError):
                    self._llm().chat_with_tools(MSG, TOOLS)

    def test_chat_401_raises_no_retry(self):
        with mock.patch("core.llm.requests") as req:
            req.post.return_value = _FakeResp(status_code=401, text="bad key")
            with self.assertRaises(RuntimeError):
                self._llm().chat(MSG)
        self.assertEqual(req.post.call_count, 1)


class TestOpenAICompatible(unittest.TestCase):
    def test_chat_success(self):
        with mock.patch("core.llm.requests") as req:
            req.post.return_value = _ok("hello there")
            self.assertEqual(_openai_llm().chat(MSG), "hello there")
        self.assertTrue(req.post.call_args[0][0].endswith("/chat/completions"))

    def test_chat_401_no_retry(self):
        with mock.patch("core.llm.requests") as req:
            req.post.return_value = _FakeResp(status_code=401, text="bad key")
            req.get.return_value = _FakeResp(status_code=404)  # no Ollama rescue
            with self.assertRaises(RuntimeError) as ctx:
                _openai_llm().chat(MSG)
        self.assertEqual(req.post.call_count, 1)
        self.assertIn("401", str(ctx.exception))

    def test_chat_timeout_raises(self):
        with mock.patch("core.llm.requests") as req:
            req.post.side_effect = requests.Timeout("slow")
            req.get.return_value = _FakeResp(status_code=404)
            with self.assertRaises(RuntimeError):
                _openai_llm().chat(MSG)

    def test_chat_empty_200_clear_message(self):
        for payload in ({"choices": [{"message": {"content": ""}}]},
                        {"choices": []}, {}, {"choices": [{"message": {}}]}):
            with self.subTest(payload=payload), \
                    mock.patch("core.llm.requests") as req:
                req.post.return_value = _FakeResp(payload=payload)
                req.get.return_value = _FakeResp(status_code=404)
                with self.assertRaises(RuntimeError) as ctx:
                    _openai_llm().chat(MSG)
            self.assertIn("empty response", str(ctx.exception))
            self.assertNotIn("failed (HTTP 200", str(ctx.exception))

    def test_chat_429_falls_back_to_next_model_and_surfaces_it(self):
        llm = _openai_llm(model="vendor/model:free",
                          base="https://openrouter.ai/api/v1")
        with mock.patch("core.llm.requests") as req:
            req.post.side_effect = [
                _FakeResp(status_code=429, text="rate limited"),
                _ok("fallback reply"),
            ]
            self.assertEqual(llm.chat(MSG), "fallback reply")
        self.assertIsNotNone(llm.last_fallback)
        self.assertEqual(llm.last_fallback["model"], "openrouter/free")
        self.assertIn("429", llm.last_fallback["reason"])

    def test_chat_with_tools_success_with_calls(self):
        calls = [{"function": {"name": "shell",
                               "arguments": json.dumps({"cmd": "ls"})}}]
        with mock.patch("core.llm.requests") as req:
            req.post.return_value = _ok("", tool_calls=calls)
            out = _openai_llm().chat_with_tools(MSG, TOOLS)
        self.assertEqual(out["tool_calls"],
                         [{"name": "shell", "arguments": {"cmd": "ls"}}])

    def test_chat_with_tools_malformed_200_raises_not_fake_success(self):
        for payload in ({"choices": [{"message": {"content": ""}}]},
                        {"choices": []}, {}, ValueError("no json")):
            with self.subTest(payload=repr(payload)), \
                    mock.patch("core.llm.requests") as req:
                req.post.return_value = _FakeResp(payload=payload, text="x")
                with self.assertRaises(RuntimeError):
                    _openai_llm().chat_with_tools(MSG, TOOLS)

    def test_chat_with_tools_401_no_retry(self):
        with mock.patch("core.llm.requests") as req:
            req.post.return_value = _FakeResp(status_code=401, text="bad key")
            with self.assertRaises(RuntimeError):
                _openai_llm().chat_with_tools(MSG, TOOLS)
        self.assertEqual(req.post.call_count, 1)

    def test_ollama_rescue_is_surfaced_not_silent(self):
        llm = _openai_llm()
        with mock.patch("core.llm.requests") as req:
            req.post.side_effect = [
                _FakeResp(status_code=500, text="cloud down"),
                _FakeResp(payload={"message": {"content": "local reply"}}),
            ]
            req.get.return_value = _FakeResp(
                payload={"models": [{"name": "qwen2.5:7b"}]})
            with self.assertLogs("core.llm", level="WARNING"):
                self.assertEqual(llm.chat(MSG), "local reply")
        self.assertEqual(llm.last_fallback["provider"], "ollama")
        self.assertEqual(llm.last_fallback["model"], "qwen2.5:7b")
        self.assertIn("500", llm.last_fallback["reason"])

    def test_plan_carries_fallback_metadata(self):
        llm = _openai_llm()
        with mock.patch("core.llm.requests") as req:
            req.post.side_effect = [
                _FakeResp(status_code=500, text="cloud down"),
                _FakeResp(payload={"message": {"content": "local reply"}}),
            ]
            req.get.return_value = _FakeResp(
                payload={"models": [{"name": "qwen2.5:7b"}]})
            plan = llm.plan("hi", [])
        self.assertEqual(plan["action"], "chat")
        self.assertEqual(plan["fallback"]["provider"], "ollama")


class TestOllamaNoneContent(unittest.TestCase):
    def test_none_content_v1_falls_through_to_api_chat(self):
        llm = OllamaLLM()
        with mock.patch("core.llm.requests") as req:
            req.post.side_effect = [
                _FakeResp(payload={"choices": [{"message": {"content": None}}]}),
                _FakeResp(payload={"message": {"content": "yo"}}),
            ]
            self.assertEqual(llm.chat(MSG), "yo")

    def test_none_content_both_paths_returns_empty_str_never_none(self):
        llm = OllamaLLM()
        with mock.patch("core.llm.requests") as req:
            req.post.side_effect = [
                _FakeResp(payload={"choices": [{"message": {"content": None}}]}),
                _FakeResp(payload={"message": {"content": None}}),
            ]
            out = llm.chat(MSG)
        self.assertEqual(out, "")
        self.assertIsInstance(out, str)


class TestSwitchBrain(unittest.TestCase):
    def test_load_cfg_missing_config_creates_from_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_file = Path(tmp) / "config.yaml"
            with mock.patch.object(switch_brain, "CONFIG_PATH", cfg_file):
                cfg, raw = switch_brain.load_cfg()
            self.assertTrue(cfg_file.exists())
            self.assertEqual(cfg["llm"]["provider"], "ollama")
            self.assertEqual(cfg["llm"]["gemini_model"],
                             DEFAULT_LLM_MODELS["gemini"])
            self.assertIn("llm:", raw)

    def test_save_cfg_provider_missing_config_actually_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_file = Path(tmp) / "config.yaml"
            with mock.patch.object(switch_brain, "CONFIG_PATH", cfg_file), \
                    _clean_env():
                switch_brain.save_cfg_provider("groq", api_key="gsk_test123")
            cfg = yaml.safe_load(cfg_file.read_text(encoding="utf-8"))
            self.assertEqual(cfg["llm"]["provider"], "groq")
            self.assertEqual(cfg["llm"]["groq_api_key"], "gsk_test123")
            self.assertEqual(cfg["llm"]["api_key_provider"], "groq")

    def test_switch_without_key_clears_stale_generic_mirror(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_file = Path(tmp) / "config.yaml"
            cfg_file.write_text(
                "llm:\n  provider: groq\n  api_key: gsk_old\n"
                "  api_key_provider: groq\n  groq_api_key: gsk_old\n",
                encoding="utf-8")
            with mock.patch.object(switch_brain, "CONFIG_PATH", cfg_file), \
                    _clean_env():
                switch_brain.save_cfg_provider("openai")
            cfg = yaml.safe_load(cfg_file.read_text(encoding="utf-8"))
            self.assertEqual(cfg["llm"]["provider"], "openai")
            self.assertEqual(cfg["llm"]["api_key"], "")
            self.assertEqual(cfg["llm"]["groq_api_key"], "gsk_old")  # kept

    def test_invalid_provider_raises_and_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_file = Path(tmp) / "config.yaml"
            with mock.patch.object(switch_brain, "CONFIG_PATH", cfg_file):
                with self.assertRaises(ValueError):
                    switch_brain.save_cfg_provider("skynet", api_key="k")
                with self.assertRaises(ValueError):
                    switch_brain.save_provider_key("skynet", "k")
                with self.assertRaises(ValueError):
                    switch_brain.save_provider_key("groq", "")
            self.assertFalse(cfg_file.exists())

    def test_upsert_empty_updates_raises_not_silent_noop(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_file = Path(tmp) / "config.yaml"
            with self.assertRaises(ValueError):
                switch_brain._upsert_yaml_fields("llm", {}, cfg_path=cfg_file)

    def test_upsert_missing_file_creates_and_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_file = Path(tmp) / "sub" / "config.yaml"
            self.assertTrue(switch_brain._upsert_yaml_fields(
                "llm", {"provider": "groq"}, cfg_path=cfg_file))
            cfg = yaml.safe_load(cfg_file.read_text(encoding="utf-8"))
            self.assertEqual(cfg["llm"]["provider"], "groq")


if __name__ == "__main__":
    unittest.main()
