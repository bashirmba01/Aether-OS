"""Offline tests for WhatsApp Auto-Munshi (core/munshi.py).

Intents, FAQ lookup, working hours, owner-only controls, order forwarding
and customer privacy (no business internals leak to unknown numbers).
"""

import datetime as dt
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.munshi import Munshi, classify  # noqa: E402

FAQ = {
    "shop_name": "Test Dukaan",
    "greeting": "Assalam-o-Alaikum! Farmaiye?",
    "closed_message": "Dukaan band hai.",
    "unknown_reply": "Samajh nahi aaya.",
    "no_answer": "Malik se poochein.",
    "faqs": [
        {"triggers": ["timing", "khulne"], "answer": "Subah 9 se raat 9."},
        {"triggers": ["chawal rate"], "answer": "Super kernel Rs 8500/bori."},
    ],
}

OWNER = "923001234567"


def _cfg(**over):
    mcfg = {"enabled": True, "owner_number": OWNER,
            "working_hours": {"start": 9, "end": 21}}
    mcfg.update(over)
    return {"munshi": mcfg}


def _munshi(**kw):
    # Phase 2: default to midday so behaviour tests do not depend on the
    # wall clock (the old default used real time, so the whole suite failed
    # whenever it ran outside 9-21 working hours).
    now = kw.pop("now", dt.datetime(2026, 1, 1, 12, 0))
    return Munshi(_cfg(), faq=dict(FAQ), sender=kw.pop("sender", None),
                  business_fn=kw.pop("business_fn", None),
                  now_fn=(lambda: now) if now else None, **kw)


class ClassifyTests(unittest.TestCase):
    def test_intents(self):
        self.assertEqual(classify("Assalam-o-Alaikum"), "greeting")
        self.assertEqual(classify("chawal ka rate kya hai?"), "rate_inquiry")
        self.assertEqual(classify("stock me hai kya?"), "stock_check")
        self.assertEqual(classify("2 bori order karna hai"), "order")
        self.assertEqual(classify("malik se baat karni hai"), "human_handoff")
        self.assertEqual(classify("munshi band karo"), "owner_off")
        self.assertEqual(classify("munshi chalu karo"), "owner_on")
        self.assertIsNone(classify("xyz abc def"))

    def test_greeting_hi_does_not_fire_inside_words(self):
        # "hi" must not match inside "chahiye"
        self.assertEqual(classify("mujhe chawal chahiye"), "order")


class MunshiBehaviorTests(unittest.TestCase):
    def test_greeting(self):
        m = _munshi()
        self.assertEqual(m.handle("923009876543", "salam"), "Assalam-o-Alaikum! Farmaiye?")

    def test_faq_rate_lookup(self):
        m = _munshi()
        self.assertIn("8500", m.handle("923009876543", "chawal rate"))

    def test_faq_timing_lookup(self):
        m = _munshi()
        self.assertIn("Subah 9", m.handle("923009876543", "timing kya hai"))

    def test_working_hours_closed(self):
        # Phase 2 (intent first, hours second): the closed message now applies
        # to TRANSACTIONAL intents (order / handoff) outside working hours.
        # Informational intents (greeting / FAQ) are answered any time.
        night = dt.datetime(2026, 1, 1, 23, 30)
        m = _munshi(now=night)
        self.assertEqual(m.handle("923009876543", "2 bori order karna hai"), "Dukaan band hai.")

    def test_greeting_answered_at_night_intent_first(self):
        night = dt.datetime(2026, 1, 1, 23, 30)
        m = _munshi(now=night)
        self.assertEqual(m.handle("923009876543", "salam"), "Assalam-o-Alaikum! Farmaiye?")

    def test_order_at_night_does_not_notify_owner(self):
        sent = []

        class FakeSender:
            def send_message(self, to, msg):
                sent.append((to, msg))

        night = dt.datetime(2026, 1, 1, 23, 30)
        m = _munshi(now=night, sender=FakeSender())
        self.assertEqual(m.handle("923009876543", "2 bori order karna hai"), "Dukaan band hai.")
        self.assertEqual(sent, [])

    def test_working_hours_owner_bypass(self):
        night = dt.datetime(2026, 1, 1, 23, 30)
        m = _munshi(now=night)
        self.assertEqual(m.handle(OWNER, "salam"), "Assalam-o-Alaikum! Farmaiye?")

    def test_customer_never_gets_business_internals(self):
        m = _munshi(business_fn=lambda q: "Aaj ki sale: Rs 99999")
        reply = m.handle("923009876543", "super kernel rate?")
        self.assertNotIn("99999", reply)
        self.assertIn("Malik se poochein", reply)

    def test_owner_gets_business_answer(self):
        m = _munshi(business_fn=lambda q: "Aaj ki sale: Rs 99999")
        reply = m.handle(OWNER, "super kernel rate?")
        self.assertIn("99999", reply)

    def test_order_forwards_to_owner(self):
        sent = []

        class FakeSender:
            def send_message(self, to, msg):
                sent.append((to, msg))

        m = _munshi(sender=FakeSender())
        reply = m.handle("923009876543", "2 bori chawal order karna hai")
        self.assertIn("Order note kar liya", reply)
        self.assertEqual(len(sent), 1)
        self.assertIn(OWNER, sent[0][0])
        self.assertIn("2 bori", sent[0][1])

    def test_human_handoff_notifies_owner(self):
        sent = []

        class FakeSender:
            def send_message(self, to, msg):
                sent.append((to, msg))

        m = _munshi(sender=FakeSender())
        reply = m.handle("923009876543", "malik se baat karni hai")
        self.assertIn("ittila", reply)
        self.assertEqual(len(sent), 1)

    def test_unknown_intent_customer_gets_bounded_reply(self):
        m = _munshi()
        reply = m.handle("923009876543", "xyz abc def")
        self.assertEqual(reply, "Samajh nahi aaya.")

    def test_unknown_intent_owner_falls_through(self):
        m = _munshi()
        self.assertIsNone(m.handle(OWNER, "xyz abc def"))

    def test_owner_can_toggle(self):
        m = _munshi()
        self.assertEqual(m.handle(OWNER, "munshi band karo"),
                         "Munshi band kar diya hai. Ab messages ka jawab aap khud dein.")
        self.assertFalse(m.enabled)
        # band honay ke baad normal message fall-through (None)
        self.assertIsNone(m.handle("923009876543", "salam"))
        # dobara chalu
        self.assertIn("chalu", m.handle(OWNER, "munshi chalu karo"))
        self.assertTrue(m.enabled)

    def test_non_owner_cannot_toggle(self):
        m = _munshi()
        reply = m.handle("923009876543", "munshi band karo")
        self.assertTrue(m.enabled)  # still on
        self.assertNotIn("band kar diya", reply or "")

    def test_disabled_munshi_falls_through(self):
        m = Munshi(_cfg(enabled=False), faq=dict(FAQ))
        self.assertIsNone(m.handle("923009876543", "salam"))

    def test_wrap_turn_fn(self):
        m = _munshi()
        wrapped = m.wrap_turn_fn(lambda body: "FALLBACK:" + body)
        self.assertIn("Farmaiye", wrapped("salam", "923009876543"))
        self.assertEqual(wrapped("xyz abc def", OWNER), "FALLBACK:xyz abc def")

    def test_load_faq_from_file(self):
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False,
                                         encoding="utf-8") as fh:
            fh.write("shop_name: X\ngreeting: Hi\nfaqs:\n"
                     "  - triggers: [a]\n    answer: b\n")
            path = fh.name
        try:
            faq = Munshi.load_faq(path)
            self.assertEqual(faq["greeting"], "Hi")
        finally:
            os.unlink(path)


if __name__ == "__main__":
    unittest.main()
