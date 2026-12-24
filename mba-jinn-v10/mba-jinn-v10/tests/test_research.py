# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
# Tests for core/research.py (fetch_page SSRF guard, text extraction,
# byte cap, YouTube transcripts, dispatcher). All tests are offline —
# network, DNS and third-party libs are mocked.
import builtins
import socket
import sys
import types
import unittest
from unittest import mock

from core import research


_PUBLIC = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 80))]


def _fake_getaddrinfo_blocked(host, port, *args, **kwargs):
    mapping = {
        "127.0.0.1": "127.0.0.1",
        "localhost": "127.0.0.1",
        "169.254.169.254": "169.254.169.254",
    }
    ip = mapping.get(host, "93.184.216.34")
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port or 80))]


def _block_trafilatura_import():
    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "trafilatura":
            raise ImportError("blocked for test")
        return real_import(name, *args, **kwargs)

    return mock.patch("builtins.__import__", side_effect=fake_import)


class _FakeResponse:
    def __init__(self, body=b"", status=200, headers=None):
        self.status = status
        self.headers = headers or {"Content-Type": "text/html; charset=utf-8"}
        self.body = bytes(body)
        self.offset = 0
        self.bytes_read = 0

    def getheader(self, name):
        return self.headers.get(name)

    def read(self, amount):
        chunk = self.body[self.offset:self.offset + amount]
        self.offset += len(chunk)
        self.bytes_read += len(chunk)
        return chunk

    def close(self):
        pass


class _FakeSocket:
    def settimeout(self, _seconds):
        pass


class _FakeConnection:
    def __init__(self, response):
        self.response = response
        self.sock = None
        self.request_args = None
        self.closed = False

    def connect(self):
        self.sock = _FakeSocket()

    def request(self, method, target, headers=None):
        self.request_args = (method, target, headers or {})

    def getresponse(self):
        return self.response

    def close(self):
        self.closed = True


def _fake_response(html_bytes, status=200, headers=None):
    return _FakeResponse(html_bytes, status=status, headers=headers)


class TestSsrfGuard(unittest.TestCase):
    @mock.patch("socket.getaddrinfo", side_effect=_fake_getaddrinfo_blocked)
    @mock.patch("core.research._open_pinned_connection")
    def test_blocked_urls(self, mock_get, _mock_dns):
        bad_urls = [
            "http://127.0.0.1/x",
            "http://localhost/x",
            "http://169.254.169.254/",
            "file:///etc/passwd",
            "ftp://x",
        ]
        for url in bad_urls:
            with self.subTest(url=url):
                result = research.fetch_page(url)
                self.assertFalse(result["ok"], url)
                self.assertIn("result", result)
        mock_get.assert_not_called()

    @mock.patch("socket.getaddrinfo", side_effect=_fake_getaddrinfo_blocked)
    def test_blocked_message_mentions_public(self, _mock_dns):
        result = research.fetch_page("http://127.0.0.1/x")
        self.assertFalse(result["ok"])
        self.assertIn("public", result["result"].lower())

    @mock.patch("socket.getaddrinfo", side_effect=_fake_getaddrinfo_blocked)
    @mock.patch("core.research._open_pinned_connection")
    def test_empty_hostname_rejected(self, mock_get, _mock_dns):
        result = research.fetch_page("http:///no-host")
        self.assertFalse(result["ok"])
        mock_get.assert_not_called()

    @mock.patch("socket.getaddrinfo",
                side_effect=socket.gaierror("name resolution failed"))
    @mock.patch("core.research._open_pinned_connection")
    def test_unresolvable_host_fails(self, mock_get, _mock_dns):
        result = research.fetch_page("http://does-not-exist.invalid/x")
        self.assertFalse(result["ok"])
        mock_get.assert_not_called()


class TestFetchPage(unittest.TestCase):
    _HTML = (b"<html><head><title>T</title>"
             b"<script>var evil = 1;</script>"
             b"<style>.x { color: red; }</style></head>"
             b"<body><h1>Hello World</h1>"
             b"<p>This is a test page.</p></body></html>")

    @mock.patch("socket.getaddrinfo", return_value=_PUBLIC)
    @mock.patch("core.research._open_pinned_connection")
    def test_success_fallback_strips_tags(self, mock_get, _mock_dns):
        mock_get.return_value = _FakeConnection(_fake_response(self._HTML))
        with _block_trafilatura_import():
            result = research.fetch_page("http://example.com/page")
        self.assertTrue(result["ok"])
        text = result["result"]
        self.assertIn("Hello World", text)
        self.assertIn("This is a test page.", text)
        self.assertNotIn("evil", text)
        self.assertNotIn("<script", text)
        self.assertNotIn("<h1>", text)
        mock_get.assert_called_once_with("http", "example.com", 80, "93.184.216.34", 5)

    @mock.patch("socket.getaddrinfo", return_value=_PUBLIC)
    @mock.patch("core.research._open_pinned_connection")
    def test_non_2xx_fails(self, mock_get, _mock_dns):
        mock_get.return_value = _FakeConnection(_fake_response(b"nope", status=404))
        result = research.fetch_page("http://example.com/missing")
        self.assertFalse(result["ok"])
        self.assertIn("404", result["result"])

    @mock.patch("socket.getaddrinfo", return_value=_PUBLIC)
    @mock.patch("core.research._open_pinned_connection")
    def test_request_exception_fails(self, mock_get, _mock_dns):
        mock_get.side_effect = OSError("boom")
        result = research.fetch_page("http://example.com/")
        self.assertFalse(result["ok"])

    @mock.patch("socket.getaddrinfo", return_value=_PUBLIC)
    @mock.patch("core.research._open_pinned_connection")
    def test_byte_cap(self, mock_get, _mock_dns):
        body = b"<html><body><p>" + b"a" * 5000 + b"</p></body></html>"
        resp = _fake_response(body)
        mock_get.return_value = _FakeConnection(resp)
        with _block_trafilatura_import():
            result = research.fetch_page("http://example.com/big",
                                         max_bytes=1024)
        self.assertLessEqual(resp.bytes_read, 1024)
        self.assertTrue(result["ok"])

    @mock.patch("socket.getaddrinfo", return_value=_PUBLIC)
    @mock.patch("core.research._open_pinned_connection")
    def test_truncation_note(self, mock_get, _mock_dns):
        long_html = b"<html><body><p>" + b"word " * 5000 + b"</p></body></html>"
        mock_get.return_value = _FakeConnection(_fake_response(long_html))
        with _block_trafilatura_import():
            result = research.fetch_page("http://example.com/long")
        self.assertTrue(result["ok"])
        self.assertLessEqual(len(result["result"]), 8000 + 200)
        self.assertIn("truncated", result["result"].lower())


class TestYoutubeTranscript(unittest.TestCase):
    def _fake_yt_module(self):
        fake_mod = types.ModuleType("youtube_transcript_api")
        fake_api = mock.Mock()
        fake_api.get_transcript.return_value = [
            {"text": "hello"}, {"text": "world"},
        ]
        fake_mod.YouTubeTranscriptApi = fake_api
        return fake_mod, fake_api

    def test_success_joins_text(self):
        fake_mod, fake_api = self._fake_yt_module()
        url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        with mock.patch.dict(sys.modules,
                             {"youtube_transcript_api": fake_mod}):
            result = research.youtube_transcript(url)
        self.assertTrue(result["ok"])
        self.assertEqual(result["result"], "hello world")
        fake_api.get_transcript.assert_called_once_with(
            "dQw4w9WgXcQ", languages=["en", "ur"])

    def test_url_variants(self):
        fake_mod, _ = self._fake_yt_module()
        urls = [
            "https://youtu.be/dQw4w9WgXcQ",
            "https://www.youtube.com/shorts/dQw4w9WgXcQ",
            "https://www.youtube.com/embed/dQw4w9WgXcQ",
            "https://www.youtube.com/live/dQw4w9WgXcQ",
        ]
        for url in urls:
            with self.subTest(url=url), \
                    mock.patch.dict(sys.modules,
                                    {"youtube_transcript_api": fake_mod}):
                result = research.youtube_transcript(url)
                self.assertTrue(result["ok"], url)

    def test_bad_url_no_id(self):
        result = research.youtube_transcript("https://example.com/noid")
        self.assertFalse(result["ok"])
        self.assertIn("video id", result["result"].lower())

    def test_missing_library_clean_failure(self):
        with mock.patch.dict(sys.modules, {"youtube_transcript_api": None}):
            result = research.youtube_transcript(
                "https://www.youtube.com/watch?v=dQw4w9WgXcQ")
        self.assertFalse(result["ok"])
        self.assertIn("pip install", result["result"])

    def test_api_error_fails_readably(self):
        fake_mod, fake_api = self._fake_yt_module()
        fake_api.get_transcript.side_effect = Exception("captions disabled")
        url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        with mock.patch.dict(sys.modules,
                             {"youtube_transcript_api": fake_mod}):
            result = research.youtube_transcript(url)
        self.assertFalse(result["ok"])
        self.assertIn("captions disabled", result["result"])


class TestRegistryAndDispatch(unittest.TestCase):
    def test_tool_names(self):
        self.assertEqual(research.TOOL_NAMES,
                         {"fetch_page", "youtube_transcript"})

    def test_list_tools_shape_and_triggers(self):
        tools = research.list_tools()
        self.assertIsInstance(tools, list)
        names = {t["name"] for t in tools}
        self.assertEqual(names, research.TOOL_NAMES)
        by_name = {t["name"]: t for t in tools}
        self.assertIn("web page ka text nikalo",
                      by_name["fetch_page"]["description"])
        self.assertIn("research karo", by_name["fetch_page"]["description"])
        self.assertIn("video ka transcript nikalo",
                      by_name["youtube_transcript"]["description"])
        for t in tools:
            self.assertIn("name", t)
            self.assertIn("description", t)
            self.assertIn("args", t)
            self.assertIsInstance(t["args"], dict)

    def test_dispatch_unknown_tool(self):
        result = research.dispatch("nope", {}, {})
        self.assertFalse(result["ok"])
        self.assertFalse(result["needs_confirmation"])

    @mock.patch("core.research.fetch_page")
    def test_dispatch_passes_config_overrides(self, mock_fetch):
        mock_fetch.return_value = {"ok": True, "result": "x"}
        config = {"research": {"timeout": 5, "max_bytes_mb": 2}}
        result = research.dispatch("fetch_page", {"url": "http://e.com"},
                                   config)
        mock_fetch.assert_called_once_with("http://e.com", timeout=5,
                                           max_bytes=2 * 1024 * 1024)
        self.assertTrue(result["ok"])
        self.assertFalse(result["needs_confirmation"])

    @mock.patch("core.research.fetch_page", side_effect=ValueError("boom"))
    def test_dispatch_never_raises(self, _mock_fetch):
        result = research.dispatch("fetch_page", {"url": "http://e.com"}, {})
        self.assertFalse(result["ok"])
        self.assertIn("boom", result["result"])
        self.assertFalse(result["needs_confirmation"])

    @mock.patch("core.research.fetch_page")
    def test_dispatch_defaults_without_config(self, mock_fetch):
        mock_fetch.return_value = {"ok": True, "result": "x"}
        research.dispatch("fetch_page", {"url": "http://e.com"}, {})
        mock_fetch.assert_called_once_with("http://e.com", timeout=30,
                                           max_bytes=10 * 1024 * 1024)


if __name__ == "__main__":
    unittest.main()
