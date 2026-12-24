"""Verification tests for Phase 2 AI Assistant upgrades:
- Expressive Voice acting tags -> emotion derivation sync
- Daily Briefing Scheduler (news + ERP digest + SQLite job CRUD + cache)
- Smart Context Memory auto-learning (city, primary MBA portal)
- Admin Command Center Analytics (/api/saas/domains + /api/licenses aggregation)
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

import agent_api
from core import abilities_registry
from core import ba_voice_engine as bve
from core import mba_erp_tools
from core import memory as memory_mod
from core import scheduler as sched_mod


class VoiceEmotionSyncTests(unittest.TestCase):
    def test_infer_emotion_from_tags(self):
        e1 = bve.infer_emotion_from_tags("[warm, delighted] Assalam-o-Alaikum Bashir!")
        self.assertEqual(e1["ui_emotion"], "happy")
        self.assertEqual(e1["tts_emotion"], "delighted")

        e2 = bve.infer_emotion_from_tags("[bright, excited] Sab records sync ho gaye!")
        self.assertEqual(e2["ui_emotion"], "excited")
        self.assertEqual(e2["tts_emotion"], "excited")

        e3 = bve.infer_emotion_from_tags("[soft and slow] Is entry se pehle confirm karein.")
        self.assertEqual(e3["ui_emotion"], "careful")
        self.assertEqual(e3["tts_emotion"], "soft")


class AdminCommandCenterAnalyticsTests(unittest.TestCase):
    def test_admin_analytics_aggregates_real_backend_routes(self):
        seen_headers = []

        def fake_http(method, url, params=None, payload=None, headers=None, timeout_s=10.0):
            seen_headers.append((url, headers))
            if url.endswith("/api/saas/domains"):
                return 200, {
                    "ok": True,
                    "domains": [
                        {"domain": "alfalah.mbasofthub.com", "clientName": "Al Falah", "productCode": "SCH", "planTier": "pro", "status": "active", "active": True, "daysRemaining": 120},
                        {"domain": "medcare.mbasofthub.com", "clientName": "MedCare", "productCode": "PHM", "planTier": "trial", "status": "trial", "active": True, "daysRemaining": 4},
                        {"domain": "oldcafe.mbasofthub.com", "clientName": "Old Cafe", "productCode": "RES", "planTier": "basic", "status": "expired", "active": False, "daysRemaining": -2},
                    ],
                }
            if url.endswith("/api/licenses"):
                return 200, {
                    "ok": True,
                    "licenses": [
                        {"id": 1, "status": "active"},
                        {"id": 2, "status": "unused"},
                        {"id": 3, "status": "active"},
                    ],
                }
            return 404, {"ok": False}

        cfg = {"erp": {"api_base": "https://api.mbasofthub.com", "admin_secret": "test-adm-secret"}}
        res = mba_erp_tools.erp_admin_analytics(config=cfg, http_fn=fake_http)

        self.assertTrue(res["ok"])
        self.assertEqual(seen_headers[0][1]["x-admin-secret"], "test-adm-secret")
        ana = res["analytics"]
        self.assertEqual(ana["total_domains"], 3)
        self.assertEqual(ana["active_paid"], 1)
        self.assertEqual(ana["active_trial"], 1)
        self.assertEqual(ana["expired_or_suspended"], 1)
        self.assertEqual(ana["by_product"]["SCH"], 1)
        self.assertEqual(ana["by_product"]["PHM"], 1)
        self.assertEqual(len(ana["expiring_soon"]), 1)
        self.assertEqual(ana["expiring_soon"][0]["domain"], "medcare.mbasofthub.com")
        self.assertEqual(ana["licenses"]["total"], 3)
        self.assertEqual(ana["licenses"]["active"], 2)
        self.assertIn("MBA SoftHub Admin Analytics", res["result"])


class SchedulerDailyBriefingTests(unittest.TestCase):
    def test_schedule_and_generate_daily_briefing(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_file = str(Path(tmp) / "jobs.db")
            cfg = {"scheduler": {"db_path": db_file}}

            # Schedule daily job & list
            out = sched_mod.dispatch(
                "schedule_daily_briefing",
                {"spec": "daily@08:30", "domains": "pakistan,business", "name": "Subah Briefing"},
                config=cfg,
            )
            self.assertTrue(out["ok"])
            self.assertIn("Subah Briefing", out["result"])

            listed = sched_mod.dispatch("list_scheduled_jobs", {}, config=cfg)
            self.assertTrue(listed["ok"])
            self.assertIn("news.daily_briefing", listed["result"])

            # Generate briefing with mocked news & ERP summaries
            with mock.patch("core.news_horizon.fetch_horizon_signals", return_value={
                "ok": True,
                "items": [{"title": "PSX crosses new milestone", "source": "Dawn Business"}],
            }), mock.patch("core.mba_erp_tools.erp_get_summary", return_value={
                "ok": True,
                "result": "School Portal (school.mbasofthub.com) — students: 240",
            }):
                brief = sched_mod.generate_daily_briefing(cfg, {"domains": ["pakistan"], "include_erp": True})

            self.assertTrue(brief["ok"])
            self.assertIn("PSX crosses new milestone", brief["briefing"])
            self.assertIn("School Portal", brief["briefing"])
            cached = sched_mod.load_latest_briefing(cfg)
            self.assertIsNotNone(cached)
            self.assertEqual(cached["headline_count"], 1)


class SmartMemoryLearningTests(unittest.TestCase):
    def test_auto_learn_city_and_portal(self):
        with tempfile.TemporaryDirectory() as tmp:
            mem = memory_mod.Memory(str(Path(tmp) / "mem.db"))
            try:
                agent_api.auto_learn_from_user("I live in Quetta", mem)
                self.assertEqual(mem.recall("user_city"), "Quetta")

                reply = agent_api.auto_learn_from_user("Mera portal alfalah.mbasofthub.com hai", mem)
                self.assertEqual(mem.recall("primary_erp_portal"), "alfalah.mbasofthub.com")
                self.assertIn("alfalah.mbasofthub.com", reply)
            finally:
                mem.close()

    def test_abilities_registry_includes_phase2_tools(self):
        cat = abilities_registry.list_all_abilities({})
        ids = {item["id"] for item in cat["abilities"]}
        for expected in (
            "erp_admin_analytics",
            "schedule_daily_briefing",
            "list_scheduled_jobs",
            "run_daily_briefing_now",
        ):
            self.assertIn(expected, ids)


if __name__ == "__main__":
    unittest.main()
