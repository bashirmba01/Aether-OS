# MBA JINN v6 tests — YouTube autopilot (fake API service, offline).
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import youtube as yt


class _Call:
    def __init__(self, result):
        self._result = result
        self.kwargs = {}

    def execute(self):
        return self._result


class _Resource:
    def __init__(self, svc, name):
        self.svc = svc
        self.name = name

    def list(self, **kwargs):
        self.svc.calls.append((self.name, "list", kwargs))
        if self.name == "search":
            return _Call({"items": [{
                "id": {"videoId": "vid123"},
                "snippet": {"title": "old title", "publishedAt": "2026-09-01"}}]})
        if self.name == "videos":
            return _Call({"items": [{
                "snippet": {"title": "old title",
                            "description": "old desc",
                            "tags": ["old"],
                            "publishedAt": "2026-09-01"}}]})
        if self.name == "channels":
            return _Call({"items": [{
                "snippet": {"title": "Test Channel"},
                "statistics": {"subscriberCount": "100",
                               "viewCount": "5000", "videoCount": "10"}}]})
        return _Call({})

    def update(self, **kwargs):
        self.svc.calls.append((self.name, "update", kwargs))
        return _Call({"id": kwargs["body"]["id"]})

    def insert(self, **kwargs):
        self.svc.calls.append((self.name, "insert", kwargs))
        return _Call({"id": "newvid999"})


class FakeService:
    def __init__(self):
        self.calls = []

    def search(self):
        return _Resource(self, "search")

    def videos(self):
        return _Resource(self, "videos")

    def channels(self):
        return _Resource(self, "channels")


class FakeLLM:
    def is_available(self):
        return True

    def chat(self, messages):
        return ("TITLE: Nayi Zabardast Video — SEO Title Yahan\n"
                "DESCRIPTION:\nYe video bohat achi hai.\n#test #seo\n"
                "TAGS: test, seo, video, mba jinn")


class TestYouTube(unittest.TestCase):
    def setUp(self):
        self.svc = FakeService()
        self.cfg = {}

    def test_latest_video(self):
        v = yt.latest_video(self.cfg, service=self.svc)
        self.assertTrue(v["ok"])
        self.assertEqual(v["video_id"], "vid123")
        self.assertEqual(v["title"], "old title")
        self.assertIn("youtube.com/watch?v=vid123", v["url"])

    def test_channel_stats(self):
        out = yt.channel_stats(self.cfg, service=self.svc)
        self.assertIn("Test Channel", out)
        self.assertIn("100", out)

    def test_generate_seo_parses_llm(self):
        seo = yt.generate_seo({"video_id": "x", "title": "old",
                               "description": "d", "tags": []}, llm=FakeLLM())
        self.assertTrue(seo["title"].startswith("Nayi Zabardast"))
        self.assertLessEqual(len(seo["title"]), 100)
        self.assertIn("test", seo["tags"])
        self.assertIn("#test", seo["description"])

    def test_generate_seo_fallback_no_llm(self):
        seo = yt.generate_seo({"video_id": "x", "title": "mera title",
                               "description": "", "tags": []}, llm=None)
        self.assertEqual(seo["title"], "mera title")

    def test_seo_optimize_confirmation_gate(self):
        out = yt.seo_optimize("", self.cfg, llm=FakeLLM(), confirmed=False,
                              service=self.svc)
        self.assertIn("CONFIRMATION", out)
        self.assertIn("BEFORE", out)
        updates = [c for c in self.svc.calls if c[1] == "update"]
        self.assertEqual(len(updates), 0)

    def test_seo_optimize_confirmed_updates(self):
        out = yt.seo_optimize("", self.cfg, llm=FakeLLM(), confirmed=True,
                              service=self.svc)
        self.assertIn("live ho gaya", out)
        updates = [c for c in self.svc.calls if c[1] == "update"]
        self.assertEqual(len(updates), 1)
        body = updates[0][2]["body"]
        self.assertTrue(body["snippet"]["title"].startswith("Nayi Zabardast"))

    def test_seo_optimize_explicit_video_id(self):
        out = yt.seo_optimize("abc999", self.cfg, llm=None, confirmed=True,
                              service=self.svc)
        self.assertIn("abc999", out)

    def test_upload_video_missing_file(self):
        out = yt.upload_video("/no/such/file.mp4", self.cfg, service=self.svc)
        self.assertIn("nahi mili", out)

    def test_upload_video_fake(self):
        import tempfile
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as fh:
            fh.write(b"\x00" * 100)
            path = fh.name
        out = yt.upload_video(path, self.cfg, llm=None, title="T",
                              description="D", tags="a,b", privacy="private",
                              service=self.svc)
        self.assertIn("Upload complete", out)
        self.assertIn("newvid999", out)
        inserts = [c for c in self.svc.calls if c[1] == "insert"]
        self.assertEqual(inserts[0][2]["body"]["status"]["privacyStatus"], "private")
        os.unlink(path)

    def test_missing_libs_error(self):
        # bina _fake service aur bina google libs → seedha guide error
        import core.youtube as ytm
        orig = ytm._need_libs
        ytm._need_libs = lambda: "libs missing guide"
        try:
            with self.assertRaises(RuntimeError) as ctx:
                yt.get_service({})
            self.assertIn("libs missing", str(ctx.exception))
        finally:
            ytm._need_libs = orig


if __name__ == "__main__":
    unittest.main()
