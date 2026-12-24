# MBA JINN v6 tests — inbox guard (fake IMAP, offline).
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import inbox as ib
from core import email_marketing as em


RAW_EMAIL = (
    b"From: =?utf-8?b?QWhtYWQgS2hhbg==?= <ahmad@example.com>\r\n"
    b"To: me@example.com\r\n"
    b"Subject: =?utf-8?q?Kal_ki_meeting_=E2=80=93_zaroori?=\r\n"
    b"Date: Sat, 27 Sep 2026 10:00:00 +0500\r\n"
    b"Content-Type: text/plain; charset=utf-8\r\n"
    b"\r\n"
    b"Assalam-o-Alaikum, kal subah 10 baje meeting hai. Zaroor ana."
)

RAW_EMAIL2 = (
    b"From: spam@example.com\r\n"
    b"To: me@example.com\r\n"
    b"Subject: newsletter\r\n"
    b"Date: Fri, 26 Sep 2026 09:00:00 +0500\r\n"
    b"Content-Type: text/plain; charset=utf-8\r\n"
    b"\r\n"
    b"Weekly deals inside."
)


class FakeIMAP:
    def __init__(self, host):
        self.host = host

    def login(self, u, p):
        pass

    def select(self, box):
        return "OK", [b""]

    def uid(self, cmd, *args):
        if cmd == "search":
            # args: None, "UNSEEN"  ya  None, "TEXT", '"q"'
            if "UNSEEN" in args:
                return "OK", [b"1 2"]
            return "OK", [b"1"]
        if cmd == "fetch":
            uid = args[0]
            raw = RAW_EMAIL if uid == "2" else RAW_EMAIL2
            return "OK", [(b"2 (RFC822)", raw)]
        return "OK", [b""]

    def close(self):
        pass

    def logout(self):
        pass


def _cfg(tmp):
    return {
        "email": {"imap": {"host": "imap.gmail.com", "username": "me@example.com",
                           "app_password": "secret"},
                  "smtp": {"host": "x", "port": 587, "username": "u", "app_password": "p"}},
        "email_marketing": {"backend": "smtp", "from_email": "me@example.com",
                            "db_path": os.path.join(tmp, "m.db"),
                            "templates_dir": os.path.join(tmp, "tpl")},
    }


class FakeSMTP:
    sent = []

    def __init__(self, host, port, timeout=30):
        pass

    def starttls(self):
        pass

    def login(self, u, p):
        pass

    def send_message(self, msg):
        FakeSMTP.sent.append(msg)

    def quit(self):
        pass


class TestInbox(unittest.TestCase):
    def setUp(self):
        FakeSMTP.sent = []
        self.tmp = tempfile.mkdtemp()
        self.cfg = _cfg(self.tmp)

    def test_unread_important(self):
        client = ib.InboxClient(self.cfg, imap_class=FakeIMAP)
        try:
            emails = client.unread_important(10)
        finally:
            client.close()
        self.assertEqual(len(emails), 2)
        # latest first → uid 2
        self.assertEqual(emails[0]["uid"], "2")
        self.assertIn("meeting", emails[0]["subject"])
        self.assertIn("Ahmad Khan", emails[0]["from"])  # encoded header decode
        self.assertIn("meeting hai", emails[0]["snippet"])

    def test_search(self):
        client = ib.InboxClient(self.cfg, imap_class=FakeIMAP)
        try:
            res = client.search_inbox("meeting")
        finally:
            client.close()
        self.assertEqual(len(res), 1)

    def test_read_email(self):
        client = ib.InboxClient(self.cfg, imap_class=FakeIMAP)
        try:
            e = client.read_email("2")
        finally:
            client.close()
        self.assertIsNotNone(e)
        self.assertIn("zaroori", e["subject"])

    def test_summarize_without_llm(self):
        out = ib.summarize_inbox(self.cfg, llm=None, n=5, imap_class=FakeIMAP)
        self.assertIn("unread emails", out)
        self.assertIn("meeting", out)

    def test_summarize_with_fake_llm(self):
        class FakeLLM:
            def is_available(self):
                return True

            def chat(self, messages):
                return "Khulasa: 2 emails, ek meeting wali important hai."

        out = ib.summarize_inbox(self.cfg, llm=FakeLLM(), n=5, imap_class=FakeIMAP)
        self.assertIn("Khulasa", out)

    def test_send_requires_address_book(self):
        out = ib.send_email("anjaan@example.com", "Hi", "body", self.cfg,
                            confirmed=True, smtp_class=FakeSMTP)
        self.assertIn("Inkar", out)
        self.assertEqual(len(FakeSMTP.sent), 0)

    def test_send_confirmation_gate(self):
        em.add_contact("Ali", "ali@example.com", "", self.cfg)
        out = ib.send_email("ali@example.com", "Salam", "Kal ana", self.cfg,
                            confirmed=False, smtp_class=FakeSMTP)
        self.assertIn("CONFIRMATION", out)
        self.assertEqual(len(FakeSMTP.sent), 0)
        out = ib.send_email("Ali", "Salam", "Kal ana", self.cfg,
                            confirmed=True, smtp_class=FakeSMTP)
        self.assertIn("bhej di gayi", out)
        self.assertEqual(len(FakeSMTP.sent), 1)

    def test_missing_credentials(self):
        with self.assertRaises(RuntimeError):
            ib.InboxClient({}, imap_class=FakeIMAP)


if __name__ == "__main__":
    unittest.main()
