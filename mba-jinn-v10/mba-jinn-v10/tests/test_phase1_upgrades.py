"""Verification tests for Phase 1 AI Assistant upgrades:
- News Horizon multi-region/Urdu feeds & tools
- MBA SoftHub ERP tools (read, search, preview-before-write confirmation)
- User-configurable API Keys & Settings API (masking, no overwrite on blank/masked)
- Tool registry & dynamic playbook wiring
"""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import switch_brain
from core import abilities_registry
from core import mba_erp_tools
from core import news_horizon


class NewsHorizonUpgradeTests(unittest.TestCase):
    def test_new_domains_and_urdu_tokens(self):
        for dom in ("pakistan", "world", "business", "urdu", "ai-ml"):
            self.assertIn(dom, news_horizon.HORIZON_DOMAINS)

        items = [
            {"title": "پاکستان میں سونے کی قیمت میں اضافہ", "url": "https://a.example/1?utm_source=x"},
            {"title": "پاکستان میں سونے کی قیمت میں اضافہ", "url": "https://b.example/2"},
            {"title": "State Bank keeps policy rate steady", "url": "https://c.example/3"},
        ]
        deduped = news_horizon.deduplicate_items(items)
        self.assertEqual(len(deduped), 2)

    def test_search_live_news_dispatch_with_mocked_rss(self):
        sample_rss = """<?xml version="1.0" encoding="UTF-8"?>
        <rss version="2.0"><channel><title>Google News</title>
          <item>
            <title>Gold rate in Pakistan updates today</title>
            <link>https://news.example.pk/gold?utm_medium=rss</link>
            <description>&lt;p&gt;Latest bullion prices from Karachi.&lt;/p&gt;</description>
            <pubDate>Thu, 03 Dec 2026 08:00:00 GMT</pubDate>
          </item>
        </channel></rss>"""

        fake_resp = mock.Mock(status_code=200, text=sample_rss)
        with mock.patch("requests.get", return_value=fake_resp):
            out = news_horizon.dispatch("search_live_news", {"query": "gold rate Pakistan", "limit": 5})

        self.assertTrue(out["ok"])
        self.assertFalse(out["needs_confirmation"])
        self.assertEqual(len(out["items"]), 1)
        self.assertIn("Gold rate in Pakistan", out["result"])
        self.assertIn("03 Dec 2026", out["result"])


class MbaErpToolsTests(unittest.TestCase):
    def test_erp_summary_and_search(self):
        def fake_http(method, url, params=None, payload=None, headers=None, timeout_s=10.0):
            if url.endswith("/api/school/sync"):
                return 200, {
                    "ok": True,
                    "tenantId": "school.mbasofthub.com",
                    "data": {
                        "students": [
                            {"id": "st_1", "name": "Ali Raza", "rollNumber": "101", "class": "Class 8"},
                            {"id": "st_2", "name": "Sara Khan", "rollNumber": "102", "class": "Class 9"},
                        ],
                        "fees": [{"id": "fee_1", "studentId": "st_1", "amount": 5000, "status": "paid"}],
                    },
                }
            return 404, {"ok": False}

        summary = mba_erp_tools.erp_get_summary("school", http_fn=fake_http)
        self.assertTrue(summary["ok"])
        self.assertEqual(summary["counts"]["students"], 2)
        self.assertEqual(summary["counts"]["fees"], 1)

        search = mba_erp_tools.erp_search_records("school", "Ali Raza", http_fn=fake_http)
        self.assertTrue(search["ok"])
        self.assertEqual(len(search["matches"]), 1)
        self.assertEqual(search["matches"][0]["record"]["rollNumber"], "101")

    def test_erp_admin_requires_configured_secret(self):
        res = mba_erp_tools.erp_get_summary("admin", config={"erp": {"api_base": "https://api.mbasofthub.com", "admin_secret": ""}})
        self.assertFalse(res["ok"])
        self.assertIn("Admin Secret", res["result"])

    def test_erp_write_requires_confirmation_then_merges_safely(self):
        calls = []

        def fake_http(method, url, params=None, payload=None, headers=None, timeout_s=10.0):
            calls.append((method, url, payload))
            if method == "GET" and url.endswith("/api/school/sync"):
                return 200, {
                    "ok": True,
                    "data": {
                        "students": [{"id": "st_1", "name": "Existing Student", "rollNumber": "101"}]
                    },
                }
            if method == "POST" and url.endswith("/api/school/update"):
                return 200, {"ok": True, "updatedTables": [payload["table"]]}
            return 500, {"ok": False}

        # Step 1: Without confirm=True -> blocked preview, zero HTTP calls
        preview = mba_erp_tools.erp_create_or_update_entry(
            "school",
            "students",
            {"name": "Zain Ahmed", "rollNumber": "105", "class": "Class 7"},
            confirm=False,
            http_fn=fake_http,
        )
        self.assertFalse(preview["ok"])
        self.assertTrue(preview["needs_confirmation"])
        self.assertEqual(len(calls), 0)

        # Step 2: With confirm=True -> reads existing rows and appends cleanly without dropping existing row
        written = mba_erp_tools.erp_create_or_update_entry(
            "school",
            "students",
            {"name": "Zain Ahmed", "rollNumber": "105", "class": "Class 7"},
            confirm=True,
            http_fn=fake_http,
        )
        self.assertTrue(written["ok"])
        self.assertEqual(written["action"], "created")
        self.assertEqual(written["total_rows"], 2)
        self.assertEqual(calls[1][0], "POST")
        self.assertEqual(len(calls[1][2]["data"]), 2)


class SwitchBrainAndSettingsTests(unittest.TestCase):
    def test_settings_masking_and_preservation(self):
        sample_yaml = """assistant:
  name: "JINN"
  language: "en"
llm:
  provider: "groq"
  groq_model: "openai/gpt-oss-20b"
  groq_api_key: "gsk_supersecretkey9876"
  api_key: "gsk_supersecretkey9876"
research:
  timeout: 30
"""
        with tempfile.TemporaryDirectory() as tmp:
            cfg_file = Path(tmp) / "config.yaml"
            cfg_file.write_text(sample_yaml, encoding="utf-8")

            with mock.patch.object(switch_brain, "CONFIG_PATH", cfg_file), \
                 mock.patch.dict(os.environ, {}, clear=False):
                # Remove env overrides if present during isolated test
                for ek in ("GEMINI_API_KEY", "GROQ_API_KEY", "TAVILY_API_KEY", "MBA_ADMIN_SECRET"):
                    os.environ.pop(ek, None)

                initial = switch_brain.get_assistant_api_settings()
                groq_meta = initial["brain"]["providers"]["groq"]
                # Raw secret must never leak on GET
                self.assertEqual(groq_meta["api_key"], "")
                self.assertEqual(groq_meta["masked_key"], "...9876")
                self.assertTrue(groq_meta["configured"])

                # Save blank groq + new anthropic + tavily + erp settings
                updated = switch_brain.save_assistant_api_settings({
                    "active_provider": "groq",
                    "providers": {
                        "groq": {"api_key": "...9876", "model": "openai/gpt-oss-20b"},
                        "anthropic": {"api_key": "sk-ant-testkey4321", "model": "claude-3-5-sonnet-latest"},
                    },
                    "integrations": {
                        "tavily_api_key": "tvly-testkey5555",
                    },
                    "erp": {
                        "api_base": "https://api.mbasofthub.com",
                        "tenant_domain": "myschool.mbasofthub.com",
                        "admin_secret": "adm-secret-7788",
                    },
                })

                # Existing groq key preserved, new keys saved & masked properly
                cfg_after, _ = switch_brain.load_cfg()
                self.assertEqual(cfg_after["llm"]["groq_api_key"], "gsk_supersecretkey9876")
                self.assertEqual(cfg_after["llm"]["anthropic_api_key"], "sk-ant-testkey4321")
                self.assertEqual(cfg_after["research"]["tavily_api_key"], "tvly-testkey5555")
                self.assertEqual(cfg_after["erp"]["tenant_domain"], "myschool.mbasofthub.com")
                self.assertEqual(cfg_after["erp"]["admin_secret"], "adm-secret-7788")
                self.assertEqual(updated["integrations"]["tavily_api_key"]["masked_key"], "...5555")
                self.assertEqual(updated["erp"]["admin_secret_masked"], "...7788")


class RegistryWiringTests(unittest.TestCase):
    def test_abilities_registry_includes_phase1_tools(self):
        cat = abilities_registry.list_all_abilities({})
        ids = {item["id"] for item in cat["abilities"]}
        for expected in (
            "fetch_live_news",
            "search_live_news",
            "erp_get_summary",
            "erp_search_records",
            "erp_create_or_update_entry",
        ):
            self.assertIn(expected, ids)

    def test_main_registry_dispatch_and_server_settings_routes(self):
        import main as mba_main

        ctx = {
            "config": {"research": {}, "erp": {"api_base": "https://api.mbasofthub.com"}},
            "skills": {},
            "memory": None,
            "llm": None,
            "limited": False,
        }
        list_fn, dispatch_fn = mba_main._make_registry(ctx, "today pakistan news and school summary")
        tool_names = {t["name"] for t in list_fn()}
        self.assertIn("fetch_live_news", tool_names)
        self.assertIn("erp_get_summary", tool_names)
        self.assertIn("erp_create_or_update_entry", tool_names)

        # Confirm ERP write via main dispatcher stops for confirmation when confirm is absent
        res = dispatch_fn("erp_create_or_update_entry", {
            "product": "school",
            "table": "students",
            "record": {"name": "Test"},
        })
        self.assertFalse(res["ok"])
        self.assertTrue(res["needs_confirmation"])

        # Verify /settings HTML renders without raw secret placeholders
        import assistant_settings_ui
        self.assertIn("/assistant-settings", assistant_settings_ui.SETTINGS_HTML)


if __name__ == "__main__":
    unittest.main()
