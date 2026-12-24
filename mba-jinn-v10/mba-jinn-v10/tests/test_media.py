# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Tests for core/media.py (free stock media collection).

Fully offline: requests.get is mocked for every test. Covers key
resolution, Pexels video/image search, Pixabay fallback, caps,
credits.json attribution, the tool registry and dispatch().
"""
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import requests

from core import media


# ---------------------------------------------------------------------------
# fake API payloads
# ---------------------------------------------------------------------------

PEXELS_VIDEO_JSON = {
    "videos": [
        {"url": "https://www.pexels.com/video/cats-123/",
         "user": {"name": "Jane Doe"},
         "video_files": [
             {"link": "https://videos.pexels.com/files/cats_720.mp4",
              "width": 1280, "file_type": "video/mp4"},
             {"link": "https://videos.pexels.com/files/cats_1080.mp4",
              "width": 1920, "file_type": "video/mp4"},
         ]},
        {"url": "https://www.pexels.com/video/dogs-456/",
         "user": {"name": "John Smith"},
         "video_files": [
             {"link": "https://videos.pexels.com/files/dogs_540.mp4",
              "width": 960, "file_type": "video/mp4"},
         ]},
    ]
}

PEXELS_IMAGE_JSON = {
    "photos": [
        {"url": "https://www.pexels.com/photo/sunset-1/",
         "photographer": "Annie Leib",
         "src": {"large": "https://images.pexels.com/photos/1/large.jpg"}},
        {"url": "https://www.pexels.com/photo/sunset-2/",
         "photographer": "Bob Ray",
         "src": {"large": "https://images.pexels.com/photos/2/large.jpg"}},
    ]
}

PIXABAY_VIDEO_JSON = {
    "hits": [
        {"pageURL": "https://pixabay.com/videos/birds-789/",
         "user": "pixuser",
         "videos": {
             "medium": {"url": "https://cdn.pixabay.com/video/birds_medium.mp4"},
             "large": {"url": "https://cdn.pixabay.com/video/birds_large.mp4"},
             "tiny": {"url": "https://cdn.pixabay.com/video/birds_tiny.mp4"},
         }},
    ]
}

PIXABAY_IMAGE_JSON = {
    "hits": [
        {"pageURL": "https://pixabay.com/photos/mountain-321/",
         "user": "mountainfan",
         "largeImageURL": "https://cdn.pixabay.com/photo/mountain_large.jpg"},
    ]
}

FAKE_VIDEO_BYTES = b"\x00\x00\x00\x18ftypmp42" + b"x" * 4096
FAKE_IMAGE_BYTES = b"\xff\xd8\xff\xe0" + b"y" * 2048


class _FakeResp:
    def __init__(self, json_data=None, content=b"", status=200):
        self._json = json_data
        self._content = content
        self.status_code = status
        self.headers = {}

    def json(self):
        return self._json

    def iter_content(self, chunk_size=8192):
        for i in range(0, len(self._content), chunk_size):
            yield self._content[i:i + chunk_size]


def make_fake_get(fail_urls=()):
    """Return a fake requests.get: API URLs get JSON, file URLs get bytes."""
    downloaded = []

    def fake_get(url, **kwargs):
        if url.startswith("https://api.pexels.com/videos/"):
            return _FakeResp(json_data=PEXELS_VIDEO_JSON)
        if url.startswith("https://api.pexels.com/v1/"):
            return _FakeResp(json_data=PEXELS_IMAGE_JSON)
        if url.startswith("https://pixabay.com/api/videos/"):
            return _FakeResp(json_data=PIXABAY_VIDEO_JSON)
        if url.startswith("https://pixabay.com/api/"):
            return _FakeResp(json_data=PIXABAY_IMAGE_JSON)
        for bad in fail_urls:
            if bad in url:
                raise requests.ConnectionError(f"fake failure for {url}")
        downloaded.append(url)
        body = FAKE_IMAGE_BYTES if url.lower().endswith((".jpg", ".jpeg", ".png")) \
            else FAKE_VIDEO_BYTES
        return _FakeResp(content=body)

    fake_get.downloaded = downloaded
    return fake_get


def _no_keys_env():
    """Patch env so no API keys leak into the missing-key tests."""
    return mock.patch.dict(os.environ,
                           {"PEXELS_API_KEY": "", "PIXABAY_API_KEY": ""})


def _cfg(**media_overrides):
    cfg = {"media": {"pexels_key": "fake-pexels-key",
                     "pixabay_key": "fake-pixabay-key"}}
    cfg["media"].update(media_overrides)
    return cfg


def _read_credits(media_dir):
    with open(os.path.join(media_dir, "credits.json"), encoding="utf-8") as fh:
        return json.load(fh)


class _MediaBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="stonic_media_")
        self.run_dir = os.path.join(self.tmp, "run1")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def media_dir(self):
        return os.path.join(self.run_dir, "media")


# ---------------------------------------------------------------------------
# Pexels video flow
# ---------------------------------------------------------------------------

class TestPexelsVideo(_MediaBase):
    def test_collect_two_videos_with_credits(self):
        fake = make_fake_get()
        with mock.patch.object(media.requests, "get", side_effect=fake):
            res = media.collect_media("cats", kind="video", count=2,
                                      config=_cfg(), run_dir=self.run_dir)
        self.assertTrue(res["ok"], res["result"])
        self.assertEqual(len(res["files"]), 2)
        for f in res["files"]:
            self.assertTrue(os.path.isabs(f), f)
            self.assertTrue(os.path.isfile(f), f)
            self.assertTrue(f.endswith(".mp4"), f)
        with open(res["files"][0], "rb") as fh:
            self.assertEqual(fh.read(), FAKE_VIDEO_BYTES)

        credits = _read_credits(self.media_dir())
        self.assertEqual(len(credits), 2)
        first, second = credits
        self.assertEqual(first["file"], "pexels_1.mp4")
        self.assertEqual(first["source"], "pexels")
        self.assertEqual(first["license"], "Pexels License")
        self.assertEqual(first["author"], "Jane Doe")
        self.assertEqual(first["page_url"],
                         "https://www.pexels.com/video/cats-123/")
        self.assertEqual(second["author"], "John Smith")

    def test_picks_largest_mp4(self):
        fake = make_fake_get()
        with mock.patch.object(media.requests, "get", side_effect=fake):
            media.collect_media("cats", kind="video", count=1,
                                config=_cfg(), run_dir=self.run_dir)
        self.assertIn("https://videos.pexels.com/files/cats_1080.mp4",
                      fake.downloaded)

    def test_skips_failed_downloads(self):
        fake = make_fake_get(fail_urls=("cats_1080.mp4", "cats_720.mp4"))
        with mock.patch.object(media.requests, "get", side_effect=fake):
            res = media.collect_media("cats", kind="video", count=2,
                                      config=_cfg(), run_dir=self.run_dir)
        self.assertTrue(res["ok"], res["result"])
        self.assertEqual(len(res["files"]), 1)
        credits = _read_credits(self.media_dir())
        self.assertEqual(credits[0]["author"], "John Smith")


# ---------------------------------------------------------------------------
# Pixabay fallback
# ---------------------------------------------------------------------------

class TestPixabayFallback(_MediaBase):
    def test_falls_back_when_pexels_raises_http_error(self):
        fake = make_fake_get()
        with mock.patch.object(media.requests, "get", side_effect=fake), \
             mock.patch.object(media, "pexels_search",
                               side_effect=requests.HTTPError("HTTP 401")):
            res = media.collect_media("birds", kind="video", count=1,
                                      config=_cfg(), run_dir=self.run_dir)
        self.assertTrue(res["ok"], res["result"])
        self.assertEqual(len(res["files"]), 1)
        credits = _read_credits(self.media_dir())
        self.assertEqual(credits[0]["source"], "pixabay")
        self.assertEqual(credits[0]["license"], "Pixabay Content License")
        self.assertEqual(credits[0]["author"], "pixuser")
        self.assertEqual(credits[0]["page_url"],
                         "https://pixabay.com/videos/birds-789/")
        # prefers the medium rendition
        self.assertIn("https://cdn.pixabay.com/video/birds_medium.mp4",
                      fake.downloaded)

    def test_falls_back_when_pexels_key_missing(self):
        fake = make_fake_get()
        cfg = {"media": {"pixabay_key": "fake-pixabay-key"}}  # no pexels key
        with _no_keys_env(), \
             mock.patch.object(media.requests, "get", side_effect=fake):
            res = media.collect_media("birds", kind="video", count=1,
                                      config=cfg, run_dir=self.run_dir)
        self.assertTrue(res["ok"], res["result"])
        credits = _read_credits(self.media_dir())
        self.assertEqual(credits[0]["source"], "pixabay")


# ---------------------------------------------------------------------------
# image kind
# ---------------------------------------------------------------------------

class TestImageKind(_MediaBase):
    def test_pexels_images(self):
        fake = make_fake_get()
        with mock.patch.object(media.requests, "get", side_effect=fake):
            res = media.collect_media("sunset", kind="image", count=2,
                                      config=_cfg(), run_dir=self.run_dir)
        self.assertTrue(res["ok"], res["result"])
        self.assertEqual(len(res["files"]), 2)
        for f in res["files"]:
            self.assertTrue(f.endswith(".jpg"), f)
        with open(res["files"][0], "rb") as fh:
            self.assertEqual(fh.read(), FAKE_IMAGE_BYTES)
        credits = _read_credits(self.media_dir())
        self.assertEqual(credits[0]["author"], "Annie Leib")
        self.assertEqual(credits[0]["license"], "Pexels License")
        self.assertEqual(credits[0]["page_url"],
                         "https://www.pexels.com/photo/sunset-1/")

    def test_pixabay_images(self):
        fake = make_fake_get()
        with mock.patch.object(media.requests, "get", side_effect=fake), \
             mock.patch.object(media, "pexels_search", return_value=[]):
            res = media.collect_media("mountain", kind="image", count=1,
                                      config=_cfg(), run_dir=self.run_dir)
        self.assertTrue(res["ok"], res["result"])
        credits = _read_credits(self.media_dir())
        self.assertEqual(credits[0]["source"], "pixabay")
        self.assertEqual(credits[0]["author"], "mountainfan")
        self.assertIn("tasweer", res["result"])


# ---------------------------------------------------------------------------
# caps
# ---------------------------------------------------------------------------

class TestCaps(_MediaBase):
    def _fill(self, n):
        os.makedirs(self.media_dir(), exist_ok=True)
        for i in range(n):
            with open(os.path.join(self.media_dir(), f"old_{i}.mp4"), "wb") as fh:
                fh.write(b"old")

    def test_max_files_refuses_16th(self):
        self._fill(15)
        fake = make_fake_get()
        with mock.patch.object(media.requests, "get", side_effect=fake):
            res = media.collect_media("cats", kind="video", count=1,
                                      config=_cfg(), run_dir=self.run_dir)
        self.assertFalse(res["ok"])
        self.assertEqual(res["files"], [])
        self.assertIn("max_files", res["result"])
        self.assertEqual(len(fake.downloaded), 0)  # nothing fetched

    def test_max_mb_zero_refuses(self):
        fake = make_fake_get()
        cfg = _cfg(max_mb=0)
        with mock.patch.object(media.requests, "get", side_effect=fake):
            res = media.collect_media("cats", kind="video", count=1,
                                      config=cfg, run_dir=self.run_dir)
        self.assertFalse(res["ok"])
        self.assertEqual(res["files"], [])
        self.assertIn("max_mb", res["result"])

    def test_max_files_override(self):
        self._fill(2)
        fake = make_fake_get()
        cfg = _cfg(max_files=2)
        with mock.patch.object(media.requests, "get", side_effect=fake):
            res = media.collect_media("cats", kind="video", count=1,
                                      config=cfg, run_dir=self.run_dir)
        self.assertFalse(res["ok"])
        self.assertIn("max_files", res["result"])


# ---------------------------------------------------------------------------
# key resolution
# ---------------------------------------------------------------------------

class TestApiKey(unittest.TestCase):
    def test_missing_key_raises_with_url(self):
        with _no_keys_env():
            with self.assertRaises(RuntimeError) as ctx:
                media._api_key({}, "pexels_key", "PEXELS_API_KEY",
                               "https://www.pexels.com/api/")
        self.assertIn("https://www.pexels.com/api/", str(ctx.exception))
        self.assertIn("nahi mili", str(ctx.exception))

    def test_pixabay_missing_key_url(self):
        with _no_keys_env():
            with self.assertRaises(RuntimeError) as ctx:
                media.pixabay_key({})
        self.assertIn("https://pixabay.com/api/docs/", str(ctx.exception))

    def test_config_beats_env(self):
        with mock.patch.dict(os.environ, {"PEXELS_API_KEY": "env-key"}):
            self.assertEqual(
                media.pexels_key({"media": {"pexels_key": "cfg-key"}}),
                "cfg-key")

    def test_env_used_when_config_empty(self):
        with mock.patch.dict(os.environ, {"PEXELS_API_KEY": "env-key"}):
            self.assertEqual(media.pexels_key({"media": {}}), "env-key")

    def test_collect_media_no_keys_reports_url(self):
        fake = make_fake_get()
        with _no_keys_env(), \
             mock.patch.object(media.requests, "get", side_effect=fake):
            res = media.collect_media("cats", kind="video", count=1,
                                      config={}, run_dir=tempfile.mkdtemp())
        self.assertFalse(res["ok"])
        self.assertIn("https://www.pexels.com/api/", res["result"])


# ---------------------------------------------------------------------------
# registry + dispatch
# ---------------------------------------------------------------------------

class TestRegistry(_MediaBase):
    def test_tool_names(self):
        self.assertEqual(media.TOOL_NAMES, {"collect_media"})

    def test_list_tools_shape_and_triggers(self):
        tools = media.list_tools()
        self.assertEqual(len(tools), 1)
        t = tools[0]
        self.assertEqual(t["name"], "collect_media")
        self.assertIn("description", t)
        self.assertIn("args", t)
        for trigger in ("clips dhoondo", "stock video lao", "tasweer dhoondo"):
            self.assertIn(trigger, t["description"])
        self.assertIn("query", t["args"])
        self.assertIn("kind", t["args"])
        self.assertIn("count", t["args"])
        self.assertIn("run_dir", t["args"])

    def test_dispatch_unknown_name_never_raises(self):
        res = media.dispatch("nope", {}, {})
        self.assertFalse(res["ok"])
        self.assertIn("files", res)

    def test_dispatch_collect_media(self):
        fake = make_fake_get()
        with mock.patch.object(media.requests, "get", side_effect=fake):
            res = media.dispatch(
                "collect_media",
                {"query": "cats", "kind": "video", "count": 1,
                 "run_dir": self.run_dir},
                _cfg())
        self.assertTrue(res["ok"], res["result"])
        self.assertEqual(len(res["files"]), 1)

    def test_dispatch_never_raises_on_network_error(self):
        with mock.patch.object(media.requests, "get",
                               side_effect=requests.ConnectionError("down")):
            res = media.dispatch("collect_media", {"query": "cats"},
                                 _cfg())
        self.assertFalse(res["ok"])
        self.assertEqual(res["files"], [])

    def test_empty_query_refused(self):
        res = media.collect_media("", config=_cfg(), run_dir=self.run_dir)
        self.assertFalse(res["ok"])

    def test_bad_kind_refused(self):
        res = media.collect_media("cats", kind="audio",
                                  config=_cfg(), run_dir=self.run_dir)
        self.assertFalse(res["ok"])


if __name__ == "__main__":
    unittest.main()
