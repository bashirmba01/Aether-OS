# MBA JINN tests — v7 new LLM providers (all offline, HTTP mocked).
import os
import unittest
from unittest import mock

from core import llm as llm_mod
from core.llm import OpenAICompatibleLLM, make_llm


class FakeResp:
    def __init__(self, status_code=200, json_data=None, text=""):
        self.status_code = status_code
        self._json = json_data or {}
        self.text = text

    def json(self):
        return self._json


def _cfg(provider, **extra):
    llm = {"provider": provider, "api_key": "", "timeout": 30,
           "system_prompt": ""}
    llm.update(extra)
    return {"llm": llm}


class TestNewProvidersRegistered(unittest.TestCase):
    def test_all_new_providers_present(self):
        for p in ("deepseek", "mistral", "xai", "openrouter"):
            self.assertIn(p, llm_mod._PROVIDERS, p)
            info = llm_mod._PROVIDERS[p]
            for key in ("base_url", "default_model", "model_key",
                        "env_var", "key_url"):
                self.assertTrue(info[key], f"{p}.{key}")

    def test_base_urls(self):
        self.assertEqual(llm_mod._PROVIDERS["deepseek"]["base_url"],
                         "https://api.deepseek.com")
        self.assertEqual(llm_mod._PROVIDERS["mistral"]["base_url"],
                         "https://api.mistral.ai/v1")
        self.assertEqual(llm_mod._PROVIDERS["xai"]["base_url"],
                         "https://api.x.ai/v1")
        self.assertEqual(llm_mod._PROVIDERS["openrouter"]["base_url"],
                         "https://openrouter.ai/api/v1")

    def test_default_models(self):
        self.assertEqual(llm_mod._PROVIDERS["deepseek"]["default_model"],
                         "deepseek-chat")
        self.assertEqual(llm_mod._PROVIDERS["mistral"]["default_model"],
                         "mistral-large-latest")
        # xAI current flagship per docs.x.ai (checked 2026-09-27).
        self.assertEqual(llm_mod._PROVIDERS["xai"]["default_model"],
                         "grok-4.7")

    def test_groq_retired_model_replaced(self):
        # llama-3.3-70b-versatile is RETIRED (404) — must not be default.
        default = llm_mod._PROVIDERS["groq"]["default_model"]
        self.assertNotEqual(default, "llama-3.3-70b-versatile")
        self.assertEqual(default, "openai/gpt-oss-20b")


class TestMakeLlmNewProviders(unittest.TestCase):
    def _make(self, provider, env_key, cfg_extra=None):
        with mock.patch.dict(os.environ, {env_key: "k-test"}, clear=True):
            return make_llm(_cfg(provider, **(cfg_extra or {})))

    def test_deepseek(self):
        c = self._make("deepseek", "DEEPSEEK_API_KEY")
        self.assertIsInstance(c, OpenAICompatibleLLM)
        self.assertEqual(c.base_url, "https://api.deepseek.com")
        self.assertEqual(c.model, "deepseek-chat")
        self.assertEqual(c._headers()["Authorization"], "Bearer k-test")

    def test_mistral(self):
        c = self._make("mistral", "MISTRAL_API_KEY")
        self.assertEqual(c.base_url, "https://api.mistral.ai/v1")
        self.assertEqual(c.model, "mistral-large-latest")

    def test_xai(self):
        c = self._make("xai", "XAI_API_KEY")
        self.assertEqual(c.base_url, "https://api.x.ai/v1")
        self.assertEqual(c.model, "grok-4.7")

    def test_openrouter(self):
        c = self._make("openrouter", "OPENROUTER_API_KEY")
        self.assertEqual(c.base_url, "https://openrouter.ai/api/v1")
        self.assertTrue(c.model == "openrouter/free" or ":free" in c.model)
        headers = c._headers()
        self.assertIn("HTTP-Referer", headers)
        self.assertIn("X-Title", headers)
        self.assertEqual(headers["Authorization"], "Bearer k-test")

    def test_config_model_override(self):
        c = self._make("deepseek", "DEEPSEEK_API_KEY",
                       {"deepseek_model": "deepseek-reasoner"})
        self.assertEqual(c.model, "deepseek-reasoner")

    def test_missing_key_error_mentions_key_url(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(RuntimeError) as ctx:
                make_llm(_cfg("xai"))
        self.assertIn("console.x.ai", str(ctx.exception))

    def test_unknown_provider(self):
        with self.assertRaises(ValueError):
            make_llm(_cfg("nonexistent-llm"))


class TestChatPayload(unittest.TestCase):
    def test_chat_posts_openai_compatible_payload(self):
        c = OpenAICompatibleLLM(
            base_url="https://api.deepseek.com", api_key="k",
            model="deepseek-chat")
        fake = FakeResp(json_data={"choices": [{"message": {"content": "salam"}}]})
        with mock.patch("core.llm.requests.post", return_value=fake) as post:
            reply = c.chat([{"role": "user", "content": "hi"}])
        self.assertEqual(reply, "salam")
        args, kwargs = post.call_args
        self.assertTrue(args[0].endswith("/chat/completions"))
        self.assertEqual(kwargs["json"]["model"], "deepseek-chat")
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer k")

    def test_chat_http_error(self):
        c = OpenAICompatibleLLM(base_url="https://api.x.ai/v1", api_key="bad",
                                model="grok-4.7")
        fake = FakeResp(status_code=401, text="invalid key")
        with mock.patch("core.llm.requests.post", return_value=fake):
            with self.assertRaises(RuntimeError) as ctx:
                c.chat([{"role": "user", "content": "hi"}])
        self.assertIn("401", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
