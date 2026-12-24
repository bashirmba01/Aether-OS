# Tests for core/llm.py provider plugins. All offline — `requests` is mocked.
import contextlib
import json
import os
import unittest
from unittest import mock

import requests

from core.llm import (
    AnthropicLLM,
    BaseLLM,
    OllamaLLM,
    OpenAICompatibleLLM,
    make_llm,
)


class _FakeResp:
    """Minimal stand-in for requests.Response."""

    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload
        self.text = text if text else (json.dumps(payload) if payload is not None else "")

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


@contextlib.contextmanager
def _env(**values):
    """Temporarily set env vars; always restores afterwards.

    Pass a value of None to ensure the var is ABSENT.
    """
    with mock.patch.dict(os.environ):
        for name, value in values.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        yield


def _cfg(**llm_overrides):
    return {"llm": llm_overrides}


class TestFactory(unittest.TestCase):
    def test_default_is_ollama(self):
        llm = make_llm({})
        self.assertIsInstance(llm, OllamaLLM)
        self.assertIsInstance(llm, BaseLLM)
        self.assertEqual(llm.host, "http://localhost:11434")
        self.assertEqual(llm.model, "qwen2.5:7b")
        self.assertEqual(llm.timeout, 120)

    def test_explicit_ollama(self):
        llm = make_llm(_cfg(provider="ollama", host="http://x:11434",
                            model="m", system_prompt="s", timeout=10))
        self.assertIsInstance(llm, OllamaLLM)
        self.assertEqual(llm.host, "http://x:11434")
        self.assertEqual(llm.model, "m")
        self.assertEqual(llm.system_prompt, "s")
        self.assertEqual(llm.timeout, 10)

    def test_groq(self):
        with _env(GROQ_API_KEY="gsk-test"):
            llm = make_llm(_cfg(provider="groq"))
        self.assertIsInstance(llm, OpenAICompatibleLLM)
        self.assertEqual(llm.base_url, "https://api.groq.com/openai/v1")
        # llama-3.3-70b-versatile RETIRED hai (404) — default ab verified model hai.
        self.assertEqual(llm.model, "openai/gpt-oss-20b")
        self.assertEqual(llm.api_key, "gsk-test")

    def test_openai(self):
        with _env(OPENAI_API_KEY="sk-test"):
            llm = make_llm(_cfg(provider="openai"))
        self.assertIsInstance(llm, OpenAICompatibleLLM)
        self.assertEqual(llm.base_url, "https://api.openai.com/v1")
        self.assertEqual(llm.model, "gpt-4o-mini")

    def test_anthropic(self):
        with _env(ANTHROPIC_API_KEY="sk-ant-test"):
            llm = make_llm(_cfg(provider="anthropic"))
        self.assertIsInstance(llm, AnthropicLLM)
        self.assertEqual(llm.model, "claude-3-5-sonnet-latest")

    def test_gemini(self):
        with _env(GEMINI_API_KEY="AIza-test"):
            llm = make_llm(_cfg(provider="gemini"))
        self.assertIsInstance(llm, OpenAICompatibleLLM)
        self.assertEqual(
            llm.base_url, "https://generativelanguage.googleapis.com/v1beta/openai"
        )
        self.assertEqual(llm.model, "gemini-3.8-flash")

    def test_bogus_provider_raises_valueerror(self):
        with self.assertRaises(ValueError) as ctx:
            make_llm(_cfg(provider="skynet"))
        msg = str(ctx.exception)
        for name in ("ollama", "groq", "openai", "anthropic", "gemini"):
            self.assertIn(name, msg)

    def test_per_provider_model_override(self):
        with _env(GROQ_API_KEY="gsk-test"):
            llm = make_llm(_cfg(provider="groq", groq_model="llama-3.1-8b-instant"))
        self.assertEqual(llm.model, "llama-3.1-8b-instant")


class TestApiKeyResolution(unittest.TestCase):
    # (provider, env var name, key-getting URL)
    CASES = [
        ("groq", "GROQ_API_KEY", "https://console.groq.com/keys"),
        ("openai", "OPENAI_API_KEY", "https://platform.openai.com/api-keys"),
        ("anthropic", "ANTHROPIC_API_KEY", "https://console.anthropic.com/"),
        ("gemini", "GEMINI_API_KEY", "https://aistudio.google.com/app/apikey"),
    ]

    def test_missing_key_raises_with_key_url(self):
        for provider, env_var, key_url in self.CASES:
            with self.subTest(provider=provider), _env(**{env_var: None}):
                with self.assertRaises(RuntimeError) as ctx:
                    make_llm(_cfg(provider=provider, api_key=""))
                self.assertIn(key_url, str(ctx.exception))

    def test_env_var_picked_up_when_config_empty(self):
        for provider, env_var, _key_url in self.CASES:
            with self.subTest(provider=provider), _env(**{env_var: "env-key-123"}):
                llm = make_llm(_cfg(provider=provider, api_key=""))
                self.assertEqual(llm.api_key, "env-key-123")

    def test_config_key_wins_over_env(self):
        with _env(GROQ_API_KEY="env-key-123"):
            llm = make_llm(_cfg(provider="groq", api_key="cfg-key-456"))
        self.assertEqual(llm.api_key, "cfg-key-456")

    def test_ollama_needs_no_key(self):
        with _env(GROQ_API_KEY=None, OPENAI_API_KEY=None,
                  ANTHROPIC_API_KEY=None, GEMINI_API_KEY=None):
            llm = make_llm(_cfg(provider="ollama"))  # must not raise
        self.assertIsInstance(llm, OllamaLLM)


class TestOpenAICompatibleChat(unittest.TestCase):
    def _llm(self):
        return OpenAICompatibleLLM(
            base_url="https://api.groq.com/openai/v1",
            api_key="gsk-test",
            model="llama-3.3-70b-versatile",
        )

    def test_chat_request_shape_and_response(self):
        messages = [{"role": "user", "content": "hi"}]
        with mock.patch("core.llm.requests") as mock_req:
            mock_req.post.return_value = _FakeResp(
                payload={"choices": [{"message": {"content": "hello there"}}]}
            )
            out = self._llm().chat(messages)

        self.assertEqual(out, "hello there")
        mock_req.post.assert_called_once()
        args, kwargs = mock_req.post.call_args
        self.assertTrue(args[0].endswith("/chat/completions"))
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer gsk-test")
        self.assertEqual(kwargs["json"]["model"], "llama-3.3-70b-versatile")
        self.assertEqual(kwargs["json"]["messages"], messages)

    def test_chat_http_error_raises(self):
        with mock.patch("core.llm.requests") as mock_req:
            mock_req.post.return_value = _FakeResp(status_code=401, text="bad key")
            with self.assertRaises(RuntimeError):
                self._llm().chat([{"role": "user", "content": "hi"}])

    def test_chat_connection_error_raises(self):
        with mock.patch("core.llm.requests") as mock_req:
            mock_req.post.side_effect = requests.ConnectionError("down")
            with self.assertRaises(RuntimeError):
                self._llm().chat([{"role": "user", "content": "hi"}])

    def test_is_available(self):
        with mock.patch("core.llm.requests") as mock_req:
            mock_req.get.return_value = _FakeResp(status_code=200)
            self.assertTrue(self._llm().is_available())
            args, _ = mock_req.get.call_args
            self.assertTrue(args[0].endswith("/models"))

        with mock.patch("core.llm.requests") as mock_req:
            mock_req.get.side_effect = requests.ConnectionError("down")
            self.assertFalse(self._llm().is_available())


class TestAnthropicChat(unittest.TestCase):
    def _llm(self):
        return AnthropicLLM(api_key="sk-ant-test", model="claude-3-5-sonnet-latest")

    def test_chat_system_extraction_and_headers(self):
        messages = [
            {"role": "system", "content": "sys one"},
            {"role": "system", "content": "sys two"},
            {"role": "user", "content": "hi"},
        ]
        with mock.patch("core.llm.requests") as mock_req:
            mock_req.post.return_value = _FakeResp(
                payload={"content": [
                    {"type": "text", "text": "Hello"},
                    {"type": "text", "text": " there"},
                ]}
            )
            out = self._llm().chat(messages)

        self.assertEqual(out, "Hello there")
        mock_req.post.assert_called_once()
        args, kwargs = mock_req.post.call_args
        self.assertTrue(args[0].endswith("/v1/messages"))
        self.assertEqual(kwargs["headers"]["x-api-key"], "sk-ant-test")
        self.assertEqual(kwargs["headers"]["anthropic-version"], "2023-06-01")
        body = kwargs["json"]
        self.assertEqual(body["model"], "claude-3-5-sonnet-latest")
        self.assertEqual(body["max_tokens"], 1024)
        # system hoisted to top level, never inside messages
        self.assertEqual(body["system"], "sys one\n\nsys two")
        self.assertEqual(body["messages"], [{"role": "user", "content": "hi"}])
        self.assertTrue(
            all(m["role"] != "system" for m in body["messages"])
        )

    def test_chat_http_error_raises(self):
        with mock.patch("core.llm.requests") as mock_req:
            mock_req.post.return_value = _FakeResp(status_code=401, text="bad key")
            with self.assertRaises(RuntimeError):
                self._llm().chat([{"role": "user", "content": "hi"}])

    def test_is_available_false_on_connection_error(self):
        with mock.patch("core.llm.requests") as mock_req:
            mock_req.get.side_effect = requests.ConnectionError("down")
            self.assertFalse(self._llm().is_available())


class TestOllamaBackCompat(unittest.TestCase):
    def test_plan_comes_from_basellm(self):
        self.assertIs(OllamaLLM.plan, BaseLLM.plan)

    def test_chat_shape_unchanged(self):
        llm = OllamaLLM(host="http://localhost:11434/", model="qwen2.5:7b")
        self.assertEqual(llm.host, "http://localhost:11434")  # trailing slash stripped
        with mock.patch("core.llm.requests") as mock_req:
            mock_req.post.return_value = _FakeResp(
                payload={"message": {"content": "yo"}}
            )
            self.assertEqual(llm.chat([{"role": "user", "content": "hi"}]), "yo")
            args, kwargs = mock_req.post.call_args
            self.assertTrue(args[0].endswith("/api/chat"))
            self.assertFalse(kwargs["json"]["stream"])

    def test_is_available_false_on_connection_error(self):
        with mock.patch("core.llm.requests") as mock_req:
            mock_req.get.side_effect = requests.ConnectionError("down")
            self.assertFalse(OllamaLLM().is_available())


class TestPlan(unittest.TestCase):
    TOOLS = [{"name": "shell", "args": {"cmd": "string"}}]

    def _llm_with_chat(self, reply):
        llm = OpenAICompatibleLLM(
            base_url="https://x", api_key="k", model="m"
        )
        llm.chat = mock.Mock(return_value=reply)
        return llm

    def test_valid_tool_json(self):
        llm = self._llm_with_chat('{"action": "shell", "args": {"cmd": "ls"}}')
        plan = llm.plan("list files", self.TOOLS)
        self.assertEqual(plan, {"action": "shell", "args": {"cmd": "ls"}})

    def test_tool_json_without_args_gets_empty_args(self):
        llm = self._llm_with_chat('noise {"action": "shell"} trailing')
        plan = llm.plan("list files", self.TOOLS)
        self.assertEqual(plan, {"action": "shell", "args": {}})

    def test_chat_action_json(self):
        llm = self._llm_with_chat('{"action": "chat", "reply": "hi there"}')
        plan = llm.plan("hello", self.TOOLS)
        self.assertEqual(plan, {"action": "chat", "reply": "hi there"})

    def test_garbage_falls_back_to_chat_reply(self):
        llm = self._llm_with_chat("just some plain words, no json here")
        plan = llm.plan("hello", self.TOOLS)
        self.assertEqual(
            plan, {"action": "chat", "reply": "just some plain words, no json here"}
        )

    def test_chat_exception_falls_back(self):
        llm = OpenAICompatibleLLM(base_url="https://x", api_key="k", model="m")
        llm.chat = mock.Mock(side_effect=RuntimeError("boom"))
        plan = llm.plan("hello", self.TOOLS)
        self.assertEqual(plan["action"], "chat")
        self.assertIn("boom", plan["reply"])


if __name__ == "__main__":
    unittest.main()
