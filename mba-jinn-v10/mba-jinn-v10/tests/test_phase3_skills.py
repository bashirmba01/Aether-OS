"""Phase 3 tests: expert skills (web_research, web_development,
channel_management, seo_expert) + the analytics extension (trend/summary).

No network, no keys, no browser. The only live-capable actions
(web_research search/fetch, seo_expert live steps) are exercised through
injected fakes or asserted to report NOT_CONFIGURED without a key.
"""

import ast
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.skills import IndexedSkillRegistry, build_skill_index  # noqa: E402

SKILLS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skills")
NEW_SKILLS = ["web_research", "web_development", "channel_management", "seo_expert"]
SECTIONS = ("Identity & Memory", "Core Mission", "Critical Rules",
            "Technical Deliverables", "Workflow", "Success Metrics")


def _fake_fetcher(url):
    return {"ok": True, "result": "Dub Studio is AI dubbing software. It clones voices. It exports 9:16 video."}


class FakeDataForSEOClient:
    """Minimal configured DataForSEO stand-in (no network)."""

    def configured(self):
        return True

    def keyword_data(self, params):
        return {"keyword": params.get("keywords", [""])[0], "volume": 1000, "difficulty": "low"}

    def serp(self, params):
        return {"keyword": params.get("keyword"), "results": [{"title": "Dub guide", "url": "https://x.test/dub"}]}

    def internal_links(self, params):
        return {"links": [{"from": "https://x.test/a", "to": "https://x.test/b"}]}


# ---------------------------------------------------------------------------
# Registry parsing (no imports) + frontmatter validation
# ---------------------------------------------------------------------------
class TestPhase3RegistryAndFrontmatter(unittest.TestCase):
    def test_new_skills_parse_without_importing(self):
        index = build_skill_index(SKILLS_DIR)
        self.assertEqual(len(index), 89)  # 84 Phase 2 + 4 Phase 3 skills + phone_call (calling add-on)
        by_name = {e["name"]: e for e in index}
        for name in NEW_SKILLS:
            self.assertIn(name, by_name, f"{name} missing from skill index")
            self.assertTrue(by_name[name].get("parse_ok"), f"{name} did not parse statically")
            self.assertTrue(by_name[name].get("description"), f"{name} has no description")
        reg = IndexedSkillRegistry(SKILLS_DIR)
        self.assertEqual(set(NEW_SKILLS) - set(reg.names()), set())

    def test_new_skills_frontmatter_and_md(self):
        for name in NEW_SKILLS + ["analytics"]:
            path = os.path.join(SKILLS_DIR, name + ".py")
            src = open(path, encoding="utf-8").read()
            self.assertIn("SKILL_FRONTMATTER", src, f"{name}.py missing SKILL_FRONTMATTER")
            tree = ast.parse(src)
            found = None
            for node in tree.body:
                if isinstance(node, ast.Assign):
                    for t in node.targets:
                        if isinstance(t, ast.Name) and t.id == "SKILL_FRONTMATTER":
                            found = ast.literal_eval(node.value)
            self.assertIsNotNone(found, f"{name} frontmatter not a literal dict")
            self.assertEqual(found["name"], name)
            self.assertLessEqual(len(found["description"]), 150, name)
            for key in ("name", "description", "color", "emoji", "vibe", "services"):
                self.assertIn(key, found, f"{name} frontmatter missing {key}")
            md = open(os.path.join(SKILLS_DIR, name + ".md"), encoding="utf-8").read()
            for section in SECTIONS:
                self.assertIn(section, md, f"{name}.md missing section {section}")
            self.assertIn("description:", md.split("---")[1])


# ---------------------------------------------------------------------------
# register() runs offline and returns a structured result
# ---------------------------------------------------------------------------
class TestPhase3RegisterOffline(unittest.TestCase):
    def test_every_new_skill_registers_and_runs(self):
        for name in NEW_SKILLS:
            reg = IndexedSkillRegistry(SKILLS_DIR).get(name)
            self.assertIsNotNone(reg, f"{name} failed to load on demand")
            # load_skills() registrations carry description/args/run (no name key).
            self.assertTrue(reg.get("description"), f"{name} has no description")
            self.assertTrue(callable(reg["run"]))
            out = reg["run"]({})
            self.assertIsInstance(out, str)
            self.assertTrue(out.strip(), f"{name} run returned empty output")

    def test_web_research_brief_dedups_and_cites(self):
        from skills import web_research
        sources = [
            {"title": "Dub guide", "url": "https://x.test/dub",
             "text": "Dub Studio clones voices with AI. It exports vertical video for Shorts."},
            {"title": "Dub guide", "url": "https://x.test/dub?ref=fb",
             "text": "Dub Studio clones voices with AI. It exports vertical video for Shorts."},
            {"title": "Other page", "url": "https://x.test/other",
             "text": "Pricing starts at seven dollars a month for the dubbing tool."},
        ]
        brief = web_research.build_research_brief("Dub Studio", sources,
                                                  questions=["How much does it cost?"])
        self.assertEqual(brief["sources_used"], 2)
        self.assertEqual(brief["sources_dropped"], 1)
        self.assertIn("[1] Dub guide", brief["brief"])
        self.assertIn("https://x.test/other", brief["brief"])
        self.assertIn("Open questions", brief["brief"])

    def test_web_research_fetch_uses_injected_fetcher(self):
        from skills import web_research
        out = web_research._run({"action": "fetch", "url": "https://x.test/dub",
                                 "fetcher": _fake_fetcher})
        self.assertIn("Dub Studio is AI dubbing software", out)
        self.assertIn("https://x.test/dub", out)

    def test_web_research_plan_is_offline(self):
        from skills import web_research
        out = web_research._run({"action": "plan", "topic": "Dub Studio"})
        self.assertIn("Research plan", out)
        self.assertIn("Dub Studio", out)

    def test_web_development_plan_starter_component_checklist(self):
        from skills import web_development
        plan = web_development.build_site_plan("Dub Studio", "landing", ["Home", "Pricing"])
        self.assertEqual(plan["pages"], ["Home", "Pricing"])
        self.assertIn("index.html", plan["files"])
        self.assertIn("pricing.html", plan["files"])
        html = web_development.build_starter_html("Dub Studio", "landing", ["Home", "Pricing"])
        self.assertIn("<!DOCTYPE html>", html)
        self.assertIn("Dub Studio", html)
        self.assertNotIn("src=", html)
        self.assertNotIn("http://", html)
        self.assertNotIn("https://", html)
        comp = web_development.build_component("pricing", "Dub Studio")
        self.assertIn("Pro", comp)
        self.assertIn("placeholder", comp.lower())
        out = web_development._run({"action": "checklist"})
        self.assertIn("Launch checklist", out)
        self.assertIn("Deploy", out)
        self.assertNotIn("deployed", web_development._run({"action": "plan", "name": "X"}).lower())

    def test_channel_management_calendar_checklist_replies(self):
        from skills import channel_management
        rows = channel_management.build_calendar(["youtube", "facebook"], ["Dubbing tips"], days=7)
        self.assertEqual(len(rows), 7)
        self.assertEqual({r["platform"] for r in rows}, {"youtube", "facebook"})
        self.assertTrue(all(r["hook"] for r in rows))
        out = channel_management._run({"action": "calendar", "platform": "all",
                                       "topics": "Dubbing tips, Voice cloning", "days": 3})
        self.assertIn("Content calendar", out)
        self.assertIn("Dubbing tips", out)
        self.assertIn("Pre-post checklist", channel_management._run({"action": "checklist", "platform": "tiktok"}))
        self.assertIn("Thank you", channel_management._run({"action": "replies", "kind": "thanks"}))

    def test_channel_management_metrics_from_supplied_numbers_only(self):
        from skills import channel_management
        out = channel_management._run({"action": "metrics", "current": "12500",
                                       "previous": "12000", "views": "85000"})
        self.assertIn("grew", out)
        self.assertIn("+500", out)
        self.assertIn("no live channel data was fetched", out)
        ex = channel_management._run({"action": "example"})
        self.assertIn("ILLUSTRATIVE", ex)

    def test_channel_management_post_never_posts(self):
        from skills import channel_management
        out = channel_management._run({"action": "post", "platform": "facebook",
                                       "message": "New video out!"})
        self.assertIn("APPROVAL_REQUIRED", out)
        self.assertIn("nothing was posted", out)
        approved = channel_management._run({"action": "post", "platform": "facebook",
                                            "message": "New video out!", "confirmed": "true"})
        self.assertNotIn("APPROVAL_REQUIRED", approved)
        self.assertIn("NOT posted", approved)


# ---------------------------------------------------------------------------
# Analytics extension (trend + summary; funnel unchanged)
# ---------------------------------------------------------------------------
class TestAnalyticsExtension(unittest.TestCase):
    def test_funnel_unchanged(self):
        from skills import analytics
        out = analytics._run({"action": "funnel", "visitors": "1000",
                              "signups": "100", "paying": "10"})
        self.assertIn("Biggest leak", out)

    def test_trend_and_summary(self):
        from skills import analytics
        out = analytics._run({"action": "trend", "metric": "Subscribers",
                              "current": "12500", "previous": "12000"})
        self.assertIn("Subscribers: 12000 -> 12500", out)
        self.assertIn("+4.2%", out)
        summary = analytics._run({"action": "summary",
                                  "metrics": json.dumps({"views": 85000, "subs": 12500}),
                                  "previous_metrics": json.dumps({"views": 70000, "subs": 12000})})
        self.assertIn("Biggest mover", summary)
        self.assertIn("views: 85000 (+21.4%", summary)
        self.assertIn("no live data fetched", summary)


# ---------------------------------------------------------------------------
# seo_expert orchestrator
# ---------------------------------------------------------------------------
class TestSeoExpert(unittest.TestCase):
    def test_dry_run_returns_not_configured_steps_without_key(self):
        from skills import seo_expert
        out = seo_expert._run({"action": "dry_run", "keyword": "dubbing software",
                               "urls": "https://x.test/a, https://x.test/b"})
        self.assertIn("DRY RUN", out)
        self.assertIn("keyword_research", out)
        self.assertIn("content_brief", out)
        self.assertIn("internal_linking", out)
        # The payload names the env vars only in the "credentials NOT included" label;
        # no credential value is ever present (Phase 2 dry_run_payload design).
        self.assertIn("credentials NOT included", out)

    def test_run_without_key_reports_not_configured(self):
        from skills import seo_expert
        out = seo_expert._run({"action": "run", "keyword": "dubbing software",
                               "urls": "https://x.test/a, https://x.test/b"})
        self.assertIn("DATAFORSEO_NOT_CONFIGURED", out)
        self.assertIn("keyword_research", out)
        self.assertIn("not_configured", out)

    def test_run_with_supplied_html_audits_offline(self):
        from skills import seo_expert
        html = ("<html><head><title>Dub Studio</title></head><body><h1>Dub</h1>"
                "</body></html>")
        report = seo_expert.run_seo_workflow(
            {"keyword": "dubbing software", "html": html, "url": "https://x.test/dub"},
            client=None)
        steps = {s["step"]: s for s in report["steps"]}
        self.assertEqual(steps["audit"]["status"], "ok")
        self.assertIn("SEO audit", steps["audit"]["detail"])
        self.assertEqual(steps["keyword_research"]["status"], "not_configured")
        self.assertEqual(steps["internal_linking"]["status"], "skipped")

    def test_run_with_fake_client_completes_live_steps(self):
        from skills import seo_expert
        report = seo_expert.run_seo_workflow(
            {"keyword": "dubbing software",
             "urls": "https://x.test/a, https://x.test/b"},
            client=FakeDataForSEOClient())
        steps = {s["step"]: s for s in report["steps"]}
        self.assertEqual(steps["keyword_research"]["status"], "ok")
        self.assertEqual(steps["content_brief"]["status"], "ok")
        self.assertEqual(steps["internal_linking"]["status"], "ok")
        self.assertEqual(report["summary"]["ok"], 3)


if __name__ == "__main__":
    unittest.main()
