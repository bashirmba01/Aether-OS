"""Phase 2 end-to-end test: one marketing/SEO workflow, start to finish,
with NO live API calls.

Pipeline: prospecting (rank) -> cold_email (sequence) -> copywriting (PAS)
-> seo_audit (offline HTML audit) -> cro (teardown) -> analytics (funnel)
-> openseo keyword dry-run (payload only, no key, no network).
Each step's output feeds the next; the test asserts the chain holds.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from skills import analytics, cold_email, copywriting, cro, prospecting, seo_audit  # noqa: E402
from skills import openseo_keyword_research  # noqa: E402


class TestMarketingSeoWorkflowE2E(unittest.TestCase):
    def test_full_workflow_dry_run(self):
        product = "BA Dub Studio Pro"
        audience = "YouTube creators"
        pain = "slow manual dubbing"
        offer = "AI dubbing in minutes"

        ranked = prospecting._run({
            "action": "score",
            "prospects": "Sara, founder of a creator agency; Bilal, YouTube creator; Ahmed, shop owner",
            "icp": "creators and agencies, 10k+ subscribers",
        })
        self.assertIn("Ranked prospects", ranked)
        self.assertIn("Sara", ranked)

        sequence = cold_email._run({
            "action": "sequence", "product": product, "audience": audience,
            "pain": pain, "offer": offer,
        })
        self.assertIn("Step 1", sequence)
        self.assertIn(product, sequence)

        pas = copywriting._run({
            "action": "pas", "product": product, "audience": audience,
            "problem": pain, "offer": offer,
        })
        self.assertIn("PROBLEM", pas)
        self.assertIn("SOLVE", pas)

        html = (
            "<html><head><title>BA Dub Studio Pro — AI dubbing for creators</title>"
            "<meta name=\"description\" content=\"Dub any video in minutes with AI voice cloning.\">"
            "</head><body><h1>AI dubbing for creators</h1>"
            "<a href=\"/pricing\">Start free trial</a>"
            "<img src=\"hero.png\" alt=\"Dub Studio dashboard\">"
            "</body></html>"
        )
        audit = seo_audit._run({"action": "audit", "html": html, "url": "https://example.com/"})
        self.assertIn("/100", audit)
        self.assertIn("PASS", audit)

        teardown = cro._run({
            "action": "teardown",
            "copy": "Start free trial today. Dub any video in minutes. 500+ creators use it.",
            "goal": "signup",
        })
        self.assertIn("/100", teardown)

        funnel = analytics._run({
            "action": "funnel", "visitors": "5000", "signups": "250", "paying": "25",
        })
        self.assertIn("Biggest leak", funnel)
        self.assertIn("5.0%", funnel)  # 250/5000 visitor->signup

        dry = openseo_keyword_research._run({
            "action": "dry_run", "keyword": "ai dubbing software",
        })
        self.assertIn("DRY RUN", dry)
        self.assertIn("dataforseo", dry.lower())

        live = openseo_keyword_research._run({
            "action": "run", "keyword": "ai dubbing software",
        })
        self.assertIn("DATAFORSEO_NOT_CONFIGURED", live)

        print("\n[phase2-e2e] marketing/SEO workflow dry-run OK: "
              "prospecting -> cold_email -> copywriting -> seo_audit -> "
              "cro -> analytics -> openseo dry-run (no live calls)")


if __name__ == "__main__":
    unittest.main()
