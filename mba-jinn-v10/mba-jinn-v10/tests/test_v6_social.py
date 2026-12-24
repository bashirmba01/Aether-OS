# MBA JINN v6 tests — Facebook (fake HTTP, offline).
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import social as so


# ---------------------------------------------------------------------------
# Facebook
# ---------------------------------------------------------------------------

def fake_get(path, token, params):
    assert token == "TOKEN123"
    if path.endswith("/posts"):
        return {"data": [
            {"message": "Nayi offer!", "created_time": "2026-09-27T10:00:00+0000",
             "likes": {"summary": {"total_count": 42}}},
            {"created_time": "2026-09-26T10:00:00+0000",
             "likes": {"summary": {"total_count": 5}}},
        ]}
    return {"name": "Test Page", "followers_count": 1234}


def fake_post(path, token, payload):
    assert token == "TOKEN123"
    assert payload["message"]
    return {"id": "post_1"}


def fake_get_error(path, token, params):
    raise RuntimeError("Facebook API error: bad token")


class TestFacebook(unittest.TestCase):
    def _cfg(self):
        return {"facebook": {"access_token": "TOKEN123"}}

    def test_recent(self):
        out = so.fb_recent("me", 5, self._cfg(), _http_get=fake_get)
        self.assertIn("Nayi offer", out)
        self.assertIn("42", out)

    def test_post(self):
        out = so.fb_post("Hello dosto!", "me", self._cfg(), _http_post=fake_post)
        self.assertIn("post ho gaya", out)

    def test_post_empty(self):
        out = so.fb_post("   ", "me", self._cfg(), _http_post=fake_post)
        self.assertIn("khaali", out)

    def test_info(self):
        out = so.fb_page_info("me", self._cfg(), _http_get=fake_get)
        self.assertIn("Test Page", out)
        self.assertIn("1234", out)

    def test_missing_token(self):
        with self.assertRaises(RuntimeError):
            so._token({})

    def test_api_error_surfaced(self):
        out = so.fb_recent("me", 5, self._cfg(), _http_get=fake_get_error)
        self.assertIn("bad token", out)


if __name__ == "__main__":
    unittest.main()
