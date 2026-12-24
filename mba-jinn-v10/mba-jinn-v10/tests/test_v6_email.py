# MBA JINN v6 tests — email marketing (mocked SMTP, temp DB, offline).
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import email_marketing as em


class FakeSMTP:
    sent = []

    def __init__(self, host, port, timeout=30):
        self.host = host
        self.port = port

    def starttls(self):
        pass

    def login(self, u, p):
        pass

    def send_message(self, msg):
        FakeSMTP.sent.append(msg)

    def quit(self):
        pass


def _cfg(tmp):
    return {
        "email_marketing": {
            "backend": "smtp",
            "from_email": "dukaan@example.com",
            "sender_name": "Test Dukaan",
            "db_path": os.path.join(tmp, "m.db"),
            "templates_dir": os.path.join(tmp, "tpl"),
            "rate_per_minute": 6000,
        },
        "email": {"smtp": {"host": "x", "port": 587, "tls": True,
                            "username": "u", "app_password": "p"}},
    }


class TestEmailMarketing(unittest.TestCase):
    def setUp(self):
        FakeSMTP.sent = []
        self.tmp = tempfile.mkdtemp()
        self.cfg = _cfg(self.tmp)

    def test_add_and_list_contact(self):
        out = em.add_contact("Ali", "ali@example.com", "vip", self.cfg)
        self.assertIn("ali@example.com", out)
        out = em.list_contacts(config=self.cfg)
        self.assertIn("ali@example.com", out)
        # ghalat email reject
        out = em.add_contact("X", "not-an-email", "", self.cfg)
        self.assertIn("Ghalat", out)

    def test_import_csv(self):
        p = os.path.join(self.tmp, "c.csv")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("name,email,tags\nAli,ali@example.com,vip\nBad,bad-email,\nSara,sara@example.com,\n")
        out = em.import_contacts_csv(p, self.cfg)
        self.assertIn("2 naye", out)
        self.assertIn("1 skip", out)

    def test_template_render_and_unsubscribe(self):
        subject, body = em.render_template("offer_roman_urdu.txt",
                                            {"name": "Ali", "email": "ali@example.com"},
                                            self.cfg, "Test Dukaan")
        self.assertIn("Ali", subject)
        self.assertIn("Ali", body)
        self.assertNotIn("{{name}}", body)
        self.assertNotIn("{{name}}", subject)
        self.assertIn("unsubscribe", body.lower())

    def test_campaign_flow_with_confirmation_gate(self):
        em.add_contact("Ali", "ali@example.com", "vip", self.cfg)
        em.add_contact("Sara", "sara@example.com", "", self.cfg)
        out = em.create_campaign("Offer1", "offer_roman_urdu.txt", "vip", "", self.cfg)
        self.assertIn("ban gayi", out)
        # pehle confirmation mangta hai — kuch nahi jata
        out = em.send_campaign(1, self.cfg, confirmed=False, smtp_class=FakeSMTP,
                               sleep_fn=lambda s: None)
        self.assertIn("CONFIRMATION", out)
        self.assertEqual(len(FakeSMTP.sent), 0)
        # confirmed → sirf vip wala jata hai
        out = em.send_campaign(1, self.cfg, confirmed=True, smtp_class=FakeSMTP,
                               sleep_fn=lambda s: None)
        self.assertIn("Sent: 1", out)
        self.assertEqual(len(FakeSMTP.sent), 1)
        self.assertEqual(FakeSMTP.sent[0]["To"], "ali@example.com")
        st = em.campaign_status(1, self.cfg)
        self.assertIn("Sent: 1", st)

    def test_opted_out_skipped(self):
        em.add_contact("Ali", "ali@example.com", "", self.cfg)
        em.opt_out("ali@example.com", self.cfg)
        em.create_campaign("C2", "welcome_en.txt", "", "", self.cfg)
        out = em.send_campaign(1, self.cfg, confirmed=True, smtp_class=FakeSMTP,
                               sleep_fn=lambda s: None)
        self.assertIn("khaali", out)
        self.assertEqual(len(FakeSMTP.sent), 0)

    def test_due_campaigns(self):
        import datetime
        em.create_campaign("Future", "welcome_en.txt", "", "2099-01-01 00:00", self.cfg)
        em.create_campaign("Past", "welcome_en.txt", "",
                           (datetime.datetime.now() - datetime.timedelta(minutes=1)).strftime("%Y-%m-%d %H:%M"),
                           self.cfg)
        due = em.due_campaigns(self.cfg)
        self.assertEqual(due, [2])


if __name__ == "__main__":
    unittest.main()
