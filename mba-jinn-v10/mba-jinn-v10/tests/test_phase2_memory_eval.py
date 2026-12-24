"""Phase 2 memory eval: before/after recall over a fixed 10-turn script.

OLD = Memory.search() — keyword-only (whole-phrase LIKE + FTS5 on the raw
query). NEW = Memory.recall_tiered() — working + episodic + semantic +
procedural tiers with stopword filtering and a small synonym map (no
embeddings; this is honest keyword+synonym recall, not vector search).

Measured on this fixed script (run the test to reproduce):
  old keyword-only recall: 2/6 probes
  new tiered recall:       6/6 probes
The probes are paraphrases of the planted facts (no shared content words),
which is exactly where keyword-only recall fails.
"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.memory import Memory  # noqa: E402

TURNS = [
    ("user", "My shop opens at nine in the morning."),
    ("user", "I charge seventy rupees for delivery."),
    ("user", "My supplier is Ahmed Traders in Lahore."),
    ("user", "I prefer invoices in PKR, never USD."),
    ("user", "The shop phone number is 0300-1234567."),
    ("user", "Friday is my day off."),
    ("user", "Remind me to buy more boxes tomorrow."),
    ("user", "The weather is hot today."),
    ("user", "I need to order more rice bags next week."),
    ("user", "Please send the monthly report to my accountant."),
]

# (paraphrase probe, distinctive marker that must appear in the recalled fact)
PROBES = [
    ("When does the store start trading?", "nine in the morning"),
    ("How much is the courier fee?", "seventy rupees"),
    ("Who provides my stock?", "Ahmed Traders"),
    ("Which money should bills use?", "PKR"),
    ("How do customers ring me?", "0300-1234567"),
    ("When am I closed each week?", "Friday"),
]


def run_eval():
    """Run the fixed script and return (old_hits, new_hits, detail_rows)."""
    with tempfile.TemporaryDirectory() as tmp:
        mem = Memory(os.path.join(tmp, "m.db"))
        for role, text in TURNS:
            mem.record_turn(role, text)
        counts = mem.consolidate()
        rows = []
        old_hits = new_hits = 0
        for query, marker in PROBES:
            old = mem.search(query, limit=8)
            old_hit = any(marker.lower() in str(r.get("text", "")).lower() for r in old)
            new = mem.recall_tiered(query, limit=8)
            new_hit = any(marker.lower() in it["text"].lower() for it in new["items"])
            old_hits += int(old_hit)
            new_hits += int(new_hit)
            rows.append({"query": query, "marker": marker, "old_hit": old_hit,
                         "new_hit": new_hit, "tiers": new["by_tier"]})
        mem.close()
    return old_hits, new_hits, counts, rows


class TestPhase2MemoryEval(unittest.TestCase):
    def test_tiered_recall_beats_keyword_only(self):
        old_hits, new_hits, counts, rows = run_eval()
        print(f"\n[phase2-memory-eval] old keyword-only: {old_hits}/{len(PROBES)}; "
              f"new tiered: {new_hits}/{len(PROBES)}; consolidate={counts}")
        for r in rows:
            print(f"  old={'HIT' if r['old_hit'] else 'miss'} new={'HIT' if r['new_hit'] else 'miss'} "
                  f"tiers={r['tiers']} :: {r['query']}")
        self.assertEqual(counts["semantic"], len(TURNS))
        self.assertEqual(counts["episodes"], 1)
        self.assertGreaterEqual(new_hits, 5, "tiered recall should find almost every paraphrased fact")
        self.assertGreater(new_hits, old_hits, "tiered recall must beat keyword-only recall")
        self.assertLessEqual(old_hits, 3, "keyword-only recall is expected to be weak on paraphrases")

    def test_working_episodic_semantic_procedural_tiers(self):
        with tempfile.TemporaryDirectory() as tmp:
            mem = Memory(os.path.join(tmp, "m.db"))
            mem.record_turn("user", "My shop opens at nine in the morning.")
            self.assertEqual(len(mem.working_memory()), 1)
            mem.record_turn("user", "Remind me to call Ahmed.")
            mem.record_turn("user", "Remind me to call Ahmed.")
            counts = mem.consolidate()
            self.assertEqual(counts["procedural"], 1, "repeated request promotes to procedural")
            res = mem.recall_tiered("When does the store start trading?")
            self.assertTrue(any("nine in the morning" in it["text"] for it in res["items"]))
            self.assertIn("working", res["by_tier"])
            proc = mem.recall_tiered("remind me to call Ahmed")
            self.assertTrue(any(it["tier"] == "procedural" for it in proc["items"]),
                            "repeated request must surface in the procedural tier")
            mem.close()

    def test_jinn_uri_resolution(self):
        with tempfile.TemporaryDirectory() as tmp:
            mem = Memory(os.path.join(tmp, "m.db"))
            mid = mem.add_memory("The shop opens at nine.", title="Opening hours",
                                 uri="jinn://memory/facts/opening-hours")
            l0 = mem.resolve_jinn_uri(f"jinn://memory/abstracts/{mid}")
            self.assertIsNotNone(l0)
            self.assertEqual(l0["tier"], "L0")
            self.assertIn("nine", l0["abstract"])
            l1 = mem.resolve_jinn_uri(f"jinn://memory/overviews/{mid}")
            self.assertEqual(l1["tier"], "L1")
            full = mem.resolve_jinn_uri(f"jinn://memory/{mid}")
            self.assertEqual(full["tier"], "L2")
            self.assertIsNone(mem.resolve_jinn_uri("jinn://memory/abstracts/99999"))
            self.assertIsNone(mem.resolve_jinn_uri("https://example.com/x"))
            self.assertIn("jinn://memory/facts/opening-hours",
                          mem.list_jinn_uris("jinn://memory/"))
            mem.close()


if __name__ == "__main__":
    unittest.main()
