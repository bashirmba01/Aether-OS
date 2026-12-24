"""Regression tests for Stonic -> Aether OS full voice, search, weather, news & agent integration."""

import base64
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import agent_api
from core import actions, agent as agent_mod, ba_voice_engine as bve, free_apis


class _FakeHTTPResp:
    def __init__(self, payload: dict, status_code: int = 200):
        self._payload = payload
        self.status_code = status_code
        self.text = json.dumps(payload)

    def read(self):
        return self.text.encode("utf-8")

    def json(self):
        return self._payload

    def iter_lines(self, decode_unicode=True):
        yield "data: " + json.dumps(self._payload)

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass


class StonicAetherIntegrationTests(unittest.TestCase):
    def test_web_search_uses_gemini_google_search_grounding(self):
        actions._GEMINI_SEARCH_COOLDOWN.clear()
        payload = {
            "candidates": [{
                "content": {"parts": [{"text": "Aaj gold rate Rs 285000 per tola hai."}]},
                "groundingMetadata": {
                    "groundingChunks": [
                        {"web": {"title": "Dawn Business", "uri": "https://www.dawn.com/news/gold"}},
                        {"web": {"title": "Geo News", "uri": "https://www.geo.tv/gold"}},
                    ]
                },
            }]
        }
        seen_urls = []

        def _fake_urlopen(req, timeout=10):
            seen_urls.append(req.full_url)
            if "generativelanguage.googleapis.com" in req.full_url:
                return _FakeHTTPResp(payload)
            return _FakeHTTPResp({})

        with mock.patch("core.actions._resolve_search_key", return_value=""), \
             mock.patch("core.ba_voice_engine._resolve_gemini_keys", return_value=["test-gem-key"]), \
             mock.patch("urllib.request.urlopen", side_effect=_fake_urlopen), \
             mock.patch("core.actions._ddgs_search", return_value=[]), \
             mock.patch("core.actions._rss_search", return_value=[]), \
             mock.patch("core.actions._wiki_search", return_value=[]):
            res = actions.run_web_search({"query": "gold rate Pakistan today"}, dry_run=False)

        self.assertTrue(res["ok"])
        self.assertIn("[Gemini Search]", res["result"])
        self.assertIn("https://www.dawn.com/news/gold", res["result"])
        self.assertTrue(any(":generateContent" in u for u in seen_urls))

    def test_weather_falls_back_to_met_norway_on_open_meteo_failure(self):
        def _fake_get(url, params=None, headers=None, timeout=15):
            if "geocoding-api" in url:
                return _FakeHTTPResp({"results": [{"name": "Islamabad", "latitude": 33.68, "longitude": 73.05}]})
            if "api.open-meteo" in url:
                raise ConnectionError("open-meteo down")
            if "api.met.no" in url:
                return _FakeHTTPResp({
                    "properties": {
                        "timeseries": [{
                            "data": {
                                "instant": {"details": {"air_temperature": 21.4, "wind_speed": 2.5}},
                                "next_1_hours": {"summary": {"symbol_code": "fair_day"}},
                            }
                        }]
                    }
                })
            raise AssertionError(f"unexpected url: {url}")

        with mock.patch("core.free_apis.requests.get", side_effect=_fake_get):
            out = free_apis.weather("Islamabad")
        self.assertIn("Islamabad: 21.4", out)
        self.assertIn("fair day", out)
        self.assertIn("hawa 9.0 km/h", out)

    def test_news_fast_path_calls_news_horizon_not_hallucinated_chat(self):
        from core import memory as mem_mod
        mem = mem_mod.Memory(":memory:")
        try:
            ctx = {"config": {}, "memory": mem, "skills": {}, "limited": False}
            fake_news = {
                "ok": True,
                "result": "AI & Machine Learning (2 headlines):\n1. [Simon] Live Headline — https://example.com",
            }
            with mock.patch("core.news_horizon.dispatch", return_value=fake_news) as disp, \
                 mock.patch.object(agent_api, "_ba_fast_chat_reply", side_effect=AssertionError("must not hallucinate chat")):
                out = agent_api._ask_agent_inner("latest AI news batao", None, ctx, mem, allow_chat_fallback=True)
        finally:
            mem._conn.close()
        disp.assert_called_once()
        self.assertEqual(disp.call_args[0][0], "fetch_live_news")
        self.assertEqual(disp.call_args[0][1]["domain"], "ai-ml")
        self.assertIn("Live Headline", out)

    def test_compound_open_and_check_screen_routes_to_tracked_multi_step(self):
        from core import memory as mem_mod
        mem = mem_mod.Memory(":memory:")
        try:
            ctx = {"config": {}, "memory": mem, "skills": {}, "limited": False, "llm": object()}
            with mock.patch.object(agent_api, "get_agent_context", return_value=ctx), \
                 mock.patch.object(agent_api, "_execute_tracked_work_task", return_value={"ok": True, "report": "compound-ran", "steps": 2}) as track, \
                 mock.patch.object(agent_api, "_ask_agent_inner", side_effect=AssertionError("compound must not stop at single app open")):
                out = agent_api.run_autonomous_work_task("open notepad and check my screen", allow_fast_path=True, async_mode=False)
        finally:
            mem._conn.close()
        track.assert_called_once()
        self.assertTrue(out["ok"])
        self.assertEqual(out["report"], "compound-ran")

    def test_flagged_words_masks_benign_phrases_but_blocks_real_delete(self):
        import shutil
        tmp = tempfile.mkdtemp(prefix="aether_flagged_")
        try:
            from tests.test_agent import FakeLLM, make_config, recording_dispatch
            disp = recording_dispatch()
            benign_llm = FakeLLM(plan_text="1. inspect the json format output and do not delete files\n2. report summary")
            res_ok = agent_mod.run_goal("check format", config=make_config(tmp), llm=benign_llm, list_tools_fn=lambda: [], dispatch_fn=disp, interactive=False)
            self.assertTrue(res_ok["ok"])

            danger_llm = FakeLLM(plan_text="1. delete the old database\n2. finish")
            res_blocked = agent_mod.run_goal("clean up", config=make_config(tmp), llm=danger_llm, list_tools_fn=lambda: [], dispatch_fn=disp, interactive=False)
            self.assertFalse(res_blocked["ok"])
            self.assertIn("flagged", res_blocked["result"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_ba_voice_sentence_first_cooldown_and_prefetch_stream(self):
        segs = [("warm", "First quick sentence is right here! Now comes the much longer explanatory second sentence that exceeds one hundred and forty characters easily when read in full.")]
        split_segs = bve._split_first_fast_sentence(segs, max_chars=80)
        self.assertEqual(len(split_segs), 2)
        self.assertTrue(split_segs[0][1].endswith("!"))

        self.assertEqual(bve._cooldown_seconds_for_error(429, "Quota exceeded per_day"), 1800.0)
        self.assertGreaterEqual(bve._cooldown_seconds_for_error(429, "Please retry in 14s"), 15.0)

        fake_pcm = b"\x01\x00" * 100
        bve._COOLDOWN_UNTIL.clear()

        def _fake_post(url, json=None, headers=None, stream=True, timeout=14.0):
            return _FakeHTTPResp({
                "candidates": [{"content": {"parts": [{"inlineData": {"data": base64.b64encode(fake_pcm).decode("ascii")}}]}}]
            })

        with mock.patch("core.ba_voice_engine._resolve_gemini_keys", return_value=["k-test"]), \
             mock.patch("core.ba_voice_engine.requests.post", side_effect=_fake_post):
            chunks = list(bve.iter_gemini_tts_pcm_chunks("First quick sentence! Second sentence follows here.", persona="mira", voice="Aoede"))
        self.assertGreaterEqual(len(chunks), 1)
        self.assertEqual(chunks[0]["pcm_bytes"], fake_pcm)

    def test_minimal_thinking_payload_full_ask_speech_and_tts_tail_fallback(self):
        from core import llm as llm_mod

        # 1. Gemini OpenAI-compat adds thinking_level=minimal on 3.5-flash-lite and omits on 3.8-flash
        client_lite = llm_mod.OpenAICompatibleLLM(
            base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
            api_key="gem-k",
            model="gemini-3.5-flash-lite",
        )
        ok_resp = _FakeHTTPResp({"choices": [{"message": {"content": "Tez jawab"}}]})
        with mock.patch("core.llm.requests.post", return_value=ok_resp) as mpost:
            out = client_lite.chat([{"role": "user", "content": "Salam"}])
        self.assertEqual(out, "Tez jawab")
        sent_json = mpost.call_args.kwargs["json"]
        self.assertEqual(sent_json["extra_body"]["google"]["thinking_config"]["thinking_level"], "minimal")

        client_38 = llm_mod.OpenAICompatibleLLM(
            base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
            api_key="gem-k",
            model="gemini-3.8-flash",
        )
        with mock.patch("core.llm.requests.post", return_value=ok_resp) as mpost38:
            client_38.chat([{"role": "user", "content": "Salam"}])
        self.assertNotIn("extra_body", mpost38.call_args.kwargs["json"])

        # 2. Quota 429 error cools down >= 300s so dead quota models aren't retried every 20s
        self.assertGreaterEqual(bve._cooldown_seconds_for_error(429, "You exceeded your current quota."), 300.0)

        # 3. Normal conversational /ask reply (>320 chars) is NOT amputated at 240 chars anymore
        long_chat = (
            "Pehla jumla yahan hai. Doosra jumla bhi clear hai. "
            "Teesra jumla jo pehle chop ho jata tha ab poora bola jaye ga. "
            "Chautha jumla aur paanchwa jumla bhi bilkul sahi awaz ke saath sunai de ga jab agent jawab de ga. "
            "Yeh sab ab ek hi smooth stream mein chale ga baghair kisi rukawat ke."
        ) * 2
        spoken = agent_api.format_quiet_speech_summary(long_chat, steps=1, ok=True)
        self.assertGreater(len(spoken), 400)
        self.assertIn("Teesra jumla", spoken)

        # 4. Multi-segment TTS emits explicit segment_failed with remaining_text when seg 1 yields empty audio
        fake_pcm = b"\x02\x00" * 100
        long_tts_txt = (
            "Sentence one is crisp and short for instant playback. "
            "Sentence two starts the second segment and is long enough to sit in segment two. "
            "Sentence three finishes the paragraph completely so nothing is dropped!"
        )
        bve._COOLDOWN_UNTIL.clear()
        calls = {"n": 0}

        def _seg0_ok_seg1_fail(url, json=None, headers=None, stream=True, timeout=14.0):
            calls["n"] += 1
            if calls["n"] == 1:
                return _FakeHTTPResp({
                    "candidates": [{"content": {"parts": [{"inlineData": {"data": base64.b64encode(fake_pcm).decode("ascii")}}]}}]
                })
            return _FakeHTTPResp({"error": {"message": "temporary fail"}}, status_code=500)

        with mock.patch("core.ba_voice_engine._resolve_gemini_keys", return_value=["k-test"]), \
             mock.patch("core.ba_voice_engine.requests.post", side_effect=_seg0_ok_seg1_fail):
            events = list(bve.iter_gemini_tts_stream_events(long_tts_txt, persona="mira", voice="Aoede"))
        types = [e["type"] for e in events]
        self.assertIn("chunk", types)
        self.assertEqual(types[-1], "segment_failed")
        self.assertIn("Sentence", events[-1]["remaining_text"])


if __name__ == "__main__":
    unittest.main()
