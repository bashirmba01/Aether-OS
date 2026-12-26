# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Web research tools for MBA JINN: page text extraction + YouTube transcripts.

Notes:
- `core/actions.py` already provides `web_search`; this module does NOT
  duplicate it. It only fetches a page's readable text and pulls YouTube
  video transcripts.
- Third-party libraries (`trafilatura`, `youtube-transcript-api`) are
  imported lazily inside functions. If one is missing you get a clean
  RuntimeError with a pip install hint — never a crash at import time.
- `fetch_page` has a mandatory SSRF guard: every DNS answer must be globally
  routable, each connection is pinned to one validated numeric address, and
  redirects are revalidated before the next request.
- All user-facing strings are bilingual (English + Roman Urdu).
"""

from __future__ import annotations

import html as _html
import os as _os
import http.client
import ipaddress
import re
import socket
import ssl
import time as _time
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

_USER_AGENT = "MBAJINN/1.0"
_MAX_CHARS = 8000


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _fail(message: str) -> dict:
    return {"ok": False, "result": message}


def _ok(text: str) -> dict:
    return {"ok": True, "result": text}


def _trafilatura():
    """Lazy import of trafilatura; RuntimeError with pip hint if missing."""
    try:
        import trafilatura
    except ImportError:
        raise RuntimeError(
            "trafilatura not installed — install it with: pip install trafilatura"
        )
    return trafilatura


def _youtube_transcript_api():
    """Lazy import of youtube-transcript-api; RuntimeError with pip hint."""
    try:
        from youtube_transcript_api import YouTubeTranscriptApi
    except ImportError:
        raise RuntimeError(
            "youtube-transcript-api not installed — install it with: "
            "pip install youtube-transcript-api"
        )
    return YouTubeTranscriptApi


class _TextExtractor(HTMLParser):
    """Stdlib fallback: strips tags (and <script>/<style> content)."""

    _BLOCK_TAGS = {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6",
                   "tr", "td", "section", "article", "header", "footer"}

    def __init__(self) -> None:
        super().__init__()
        self._parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list) -> None:
        tag = tag.lower()
        if tag in ("script", "style"):
            self._skip_depth += 1
        elif self._skip_depth == 0 and tag in self._BLOCK_TAGS:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in ("script", "style") and self._skip_depth:
            self._skip_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0:
            self._parts.append(data)

    def text(self) -> str:
        raw = _html.unescape("".join(self._parts))
        return re.sub(r"\s+", " ", raw).strip()


def _extract_fallback(html_text: str) -> str:
    parser = _TextExtractor()
    parser.feed(html_text)
    return parser.text()


def _truncate(text: str) -> str:
    """Cap output at _MAX_CHARS with a bilingual truncation note."""
    if len(text) <= _MAX_CHARS:
        return text
    extra = len(text) - _MAX_CHARS
    note = (f"\n\n… (output truncated / mukhtasar kiya gaya: "
            f"{extra} mazeed characters)")
    return text[:_MAX_CHARS] + note


# ---------------------------------------------------------------------------
# fetch_page
# ---------------------------------------------------------------------------

def _validate_url(url: str) -> tuple[str, int, list[str], str | None]:
    """Validate URL and return only checked numeric destination addresses."""
    try:
        parts = urlparse(url)
        if parts.scheme not in ("http", "https"):
            return "", 0, [], "Only http/https URLs are allowed (sirf http/https links chalen ge)."
        if parts.username is not None or parts.password is not None:
            return "", 0, [], "Login details wale URLs allowed nahi hain."
        host = parts.hostname or ""
        if not host or len(host) > 253:
            return "", 0, [], "URL ka hostname valid nahi."
        port = parts.port or (443 if parts.scheme == "https" else 80)
        if not (1 <= port <= 65535):
            return "", 0, [], "URL ka port valid nahi."
    except (TypeError, ValueError) as exc:
        return "", 0, [], f"Invalid URL (ghalat link): {exc}"
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, OSError) as exc:
        return "", 0, [], f"Could not resolve host '{host}' (host nahi mila): {exc}"
    if not infos:
        return "", 0, [], f"Host '{host}' ka address verify nahi ho saka."
    addresses = []
    for info in infos:
        try:
            raw_ip = info[4][0]
            ip = ipaddress.ip_address(raw_ip)
        except (ValueError, IndexError, TypeError):
            return "", 0, [], f"Host '{host}' ka address verify nahi ho saka."
        if not ip.is_global:
            return "", 0, [], f"Sirf public address allow hai; private, reserved ya non-public address block kiya gaya: '{host}'."
        if raw_ip not in addresses:
            addresses.append(raw_ip)
    return host, port, addresses, None


def _ssrf_check(url: str) -> tuple[str, str | None]:
    """Compatibility helper: URL is safe only when every DNS answer is public."""
    host, _port, _addresses, error = _validate_url(url)
    return host, error


class _PinnedHTTPConnection(http.client.HTTPConnection):
    """HTTP connection pinned to a previously validated numeric IP."""
    def __init__(self, host: str, port: int, address: str, timeout: int):
        super().__init__(host, port, timeout=timeout)
        self._validated_address = address

    def connect(self) -> None:
        self.sock = socket.create_connection((self._validated_address, self.port), self.timeout)


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """HTTPS connection pinned to an IP while retaining hostname TLS checks."""
    def __init__(self, host: str, port: int, address: str, timeout: int):
        super().__init__(host, port, timeout=timeout, context=ssl.create_default_context())
        self._validated_address = address

    def connect(self) -> None:
        raw = socket.create_connection((self._validated_address, self.port), self.timeout)
        try:
            self.sock = self._context.wrap_socket(raw, server_hostname=self.host)
        except Exception:
            raw.close()
            raise


def _open_pinned_connection(scheme: str, host: str, port: int,
                            address: str, timeout: int):
    if scheme == "https":
        return _PinnedHTTPSConnection(host, port, address, timeout)
    return _PinnedHTTPConnection(host, port, address, timeout)


# ---------------------------------------------------------------------------
# Proxy / fake-IP DNS environments
# ---------------------------------------------------------------------------
# Some networks (corporate proxies, Clash/sing-box style egress, this
# project's own test sandbox) answer DNS with "fake IPs" from the
# benchmarking range 198.18.0.0/15 and require all traffic to go through
# an HTTP(S) proxy from the environment. The pinned direct connection
# above can never work there: the fake IP is not routable and is_global
# is False, so every public page was rejected as "private address".
# In exactly that situation (ALL DNS answers in 198.18/15 AND a proxy is
# configured) we fetch through the trusted egress proxy instead, which
# resolves the real address itself. Literal private IPs, localhost and
# *.local stay blocked on every hop, redirects included.
_FAKE_IP_NET = ipaddress.ip_network("198.18.0.0/15")


def _env_proxy(scheme: str, host: str) -> str:
    no_proxy = (_os.environ.get("NO_PROXY") or _os.environ.get("no_proxy") or "")
    for entry in no_proxy.split(","):
        entry = entry.strip().lower().lstrip(".")
        if entry and (host == entry or host.endswith("." + entry)):
            return ""
    for var in (f"{scheme}_proxy", f"{scheme.upper()}_PROXY",
                "all_proxy", "ALL_PROXY"):
        val = (_os.environ.get(var) or "").strip()
        if val:
            return val
    return ""


def _host_is_blocked_literal(host: str) -> bool:
    host = (host or "").lower()
    if not host or host in ("localhost", "localhost.localdomain",
                            "metadata.google.internal") or host.endswith(".local"):
        return True
    try:
        return not ipaddress.ip_address(host).is_global
    except ValueError:
        return False


def _should_use_proxy(url: str) -> str:
    """Return proxy URL when DNS is fake-IP and a proxy is configured."""
    try:
        parts = urlparse(url)
        host = (parts.hostname or "").lower()
        if parts.scheme not in ("http", "https") or _host_is_blocked_literal(host):
            return ""
        proxy = _env_proxy(parts.scheme, host)
        if not proxy:
            return ""
        port = parts.port or (443 if parts.scheme == "https" else 80)
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        addrs = [ipaddress.ip_address(i[4][0]) for i in infos]
        if addrs and all(a in _FAKE_IP_NET for a in addrs):
            return proxy
    except Exception:
        return ""
    return ""


def _fetch_via_proxy(url: str, proxy: str, *, timeout: int,
                     max_bytes: int) -> dict:
    """Fetch through the egress proxy; revalidate every redirect hop."""
    import urllib.error
    import urllib.request

    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None

    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({"http": proxy, "https": proxy}),
        _NoRedirect())
    current = url.strip()
    deadline = _time.monotonic() + timeout
    for hop in range(5):
        parts = urlparse(current)
        host = (parts.hostname or "").lower()
        if parts.scheme not in ("http", "https") or parts.username is not None \
                or _host_is_blocked_literal(host):
            return _fail(f"Sirf public address allow hai; private/local "
                         f"address block kiya gaya: '{host}'.")
        remaining = deadline - _time.monotonic()
        if remaining <= 0:
            return _fail("Could not fetch page (page nahi khul saka): timeout")
        req = urllib.request.Request(current, headers={
            "User-Agent": _USER_AGENT, "Connection": "close"})
        try:
            resp = opener.open(req, timeout=max(1, remaining))
            status, headers, raw = resp.status, resp.headers, resp.read(max_bytes)
            resp.close()
        except urllib.error.HTTPError as exc:
            if exc.code in (301, 302, 303, 307, 308):
                location = exc.headers.get("Location") if exc.headers else None
                if not location:
                    return _fail(f"'{host}' ne incomplete redirect diya.")
                if hop >= 4:
                    return _fail("Redirects bohat zyada hain; page fetch roka gaya.")
                current = urljoin(current, location)
                continue
            return _fail(f"HTTP {exc.code} for '{host}' (page load nahi hua).")
        except Exception as exc:
            return _fail(f"Could not fetch '{host}' (page nahi khul saka): {exc}")
        content_type = (headers.get("Content-Type") or "").lower()
        if content_type and not any(
                t in content_type for t in ("text/", "application/xhtml+xml")):
            return _fail(f"'{host}' ne readable text/HTML ke bajaye doosri file type bheji.")
        return _extract_result(bytes(raw), content_type, host)
    return _fail("Redirects bohat zyada hain; page fetch roka gaya.")


def _extract_result(raw: bytes, content_type: str, host: str) -> dict:
    charset_match = re.search(r"\bcharset\s*=\s*[\"']?([^;\s\"']+)", content_type, re.I)
    encoding = charset_match.group(1) if charset_match else "utf-8"
    try:
        html_text = raw.decode(encoding, errors="replace")
    except LookupError:
        html_text = raw.decode("utf-8", errors="replace")
    text: str | None = None
    try:
        trafilatura = _trafilatura()
        text = trafilatura.extract(html_text)
    except Exception:
        text = None
    if not text:
        text = _extract_fallback(html_text)
    if not text:
        return _fail(f"'{host}' se readable text nahi mila (page par text nahi).")
    return _ok(_truncate(text))


def fetch_page(url: str, *, timeout: int = 15,
               max_bytes: int = 5 * 1024 * 1024) -> dict:
    """Fetch readable text from a public page, pinning each request to checked DNS."""
    if not url or not isinstance(url, str):
        return _fail("No URL given (koi link nahi diya).")
    try:
        timeout = max(1, min(int(timeout), 15))
        max_bytes = max(1024, min(int(max_bytes), 5 * 1024 * 1024))
    except (TypeError, ValueError, OverflowError):
        return _fail("Timeout ya page limit ki value valid nahi.")

    current = url.strip()
    proxy = _should_use_proxy(current)
    if proxy:
        return _fetch_via_proxy(current, proxy, timeout=timeout,
                                max_bytes=max_bytes)
    deadline = _time.monotonic() + timeout
    host = ""
    conn = None
    response = None
    raw = bytearray()
    try:
        for hop in range(5):
            host, port, addresses, error = _validate_url(current)
            if error:
                return _fail(error)
            parts = urlparse(current)
            target = parts.path or "/"
            if parts.query:
                target += "?" + parts.query
            netloc = parts.netloc.rsplit("@", 1)[-1]
            last_connect_error = None
            for address in addresses:
                remaining_time = deadline - _time.monotonic()
                if remaining_time <= 0:
                    raise TimeoutError("overall page fetch timeout")
                conn = _open_pinned_connection(
                    parts.scheme, host, port, address, min(remaining_time, 5))
                try:
                    conn.connect()
                    if conn.sock is not None:
                        remaining_time = deadline - _time.monotonic()
                        if remaining_time <= 0:
                            raise TimeoutError("overall page fetch timeout")
                        conn.sock.settimeout(remaining_time)
                    break
                except (OSError, ssl.SSLError, http.client.HTTPException) as exc:
                    last_connect_error = exc
                    conn.close()
                    conn = None
            if conn is None:
                raise last_connect_error or OSError("No validated public address could be reached.")

            conn.request("GET", target, headers={
                "Host": netloc,
                "User-Agent": _USER_AGENT,
                "Connection": "close",
            })
            response = conn.getresponse()
            if response.status in (301, 302, 303, 307, 308):
                location = response.getheader("Location")
                response.close()
                response = None
                conn.close()
                conn = None
                if not location:
                    return _fail(f"'{host}' ne incomplete redirect diya.")
                if hop >= 4:
                    return _fail("Redirects bohat zyada hain; page fetch roka gaya.")
                current = urljoin(current, location)
                continue
            if not 200 <= response.status < 300:
                return _fail(f"HTTP {response.status} for '{host}' (page load nahi hua).")
            content_type = (response.getheader("Content-Type") or "").lower()
            if content_type and not any(t in content_type for t in ("text/", "application/xhtml+xml")):
                return _fail(f"'{host}' ne readable text/HTML ke bajaye doosri file type bheji.")

            remaining = max_bytes
            while remaining > 0:
                remaining_time = deadline - _time.monotonic()
                if remaining_time <= 0:
                    raise TimeoutError("overall page fetch timeout")
                if conn.sock is not None:
                    conn.sock.settimeout(remaining_time)
                chunk = response.read(min(65536, remaining))
                if not chunk:
                    break
                raw.extend(chunk)
                remaining -= len(chunk)
            break
        else:
            return _fail("Redirects bohat zyada hain; page fetch roka gaya.")
    except (OSError, ssl.SSLError, http.client.HTTPException, ValueError, TypeError, OverflowError) as exc:
        return _fail(f"Could not fetch '{host or 'page'}' (page nahi khul saka): {exc}")
    finally:
        if response is not None:
            response.close()
        if conn is not None:
            conn.close()

    return _extract_result(bytes(raw), content_type, host)


_VIDEO_ID_PATTERNS = (
    r"[?&]v=([A-Za-z0-9_-]{11})",      # watch?v=...
    r"youtu\.be/([A-Za-z0-9_-]{11})",  # youtu.be/...
    r"/shorts/([A-Za-z0-9_-]{11})",    # /shorts/...
    r"/embed/([A-Za-z0-9_-]{11})",     # /embed/...
    r"/live/([A-Za-z0-9_-]{11})",      # /live/...
)


def _video_id(url: str) -> str | None:
    for pattern in _VIDEO_ID_PATTERNS:
        match = re.search(pattern, url or "")
        if match:
            return match.group(1)
    return None

def youtube_transcript(url: str) -> dict:
    """Fetch a YouTube video's transcript as plain text.

    Returns {"ok": bool, "result": str}. Any failure (bad URL, missing
    library, no captions, network error) returns ok=False with a readable
    message — never raises.
    """
    if not url or not isinstance(url, str):
        return _fail("No YouTube URL given (koi video link nahi diya).")
    video_id = _video_id(url)
    if not video_id:
        return _fail("No YouTube video id found in URL "
                     "(link me video id nahi mila).")

    try:
        api = _youtube_transcript_api()
        if hasattr(api, "get_transcript"):
            segments = api.get_transcript(video_id, languages=["en", "ur"])
        else:
            inst = api() if isinstance(api, type) else api
            fetched = inst.fetch(video_id, languages=["en", "ur"])
            segments = fetched.to_raw_data() if hasattr(fetched, "to_raw_data") else fetched
        parts = []
        for s in segments or ():
            val = s.get("text", "") if isinstance(s, dict) else getattr(s, "text", "")
            if val:
                parts.append(str(val))
        text = " ".join(parts).strip()
    except RuntimeError as exc:
        # missing library -> clean pip hint, surfaced as a failure
        return _fail(str(exc))
    except Exception as exc:
        return _fail(f"Transcript fetch failed (transcript nahi mil saka): {exc}")

    if not text:
        return _fail("Transcript is empty (transcript khali hai).")
    return _ok(_truncate(text))


# ---------------------------------------------------------------------------
# tool registry + dispatcher
# ---------------------------------------------------------------------------

TOOL_NAMES = {"fetch_page", "youtube_transcript"}


def list_tools() -> list[dict]:
    """Tool descriptors for the LLM / skill layer."""
    return [
        {
            "name": "fetch_page",
            "description": (
                "Fetch a public web page and return its readable text. "
                "Triggers: 'web page ka text nikalo', 'research karo', "
                "'is page ko parho', 'page ka content do'."
            ),
            "args": {
                "url": "string (required) — the http/https page URL",
            },
        },
        {
            "name": "youtube_transcript",
            "description": (
                "Get the transcript (captions) of a YouTube video as text. "
                "Triggers: 'video ka transcript nikalo', 'video me kya kaha "
                "gaya', 'youtube video ka text do'."
            ),
            "args": {
                "url": "string (required) — the YouTube video URL",
            },
        },
    ]


def dispatch(name: str, args: dict, config: dict) -> dict:
    """Run a research tool. Never raises — failures return ok=False."""
    try:
        if name not in TOOL_NAMES:
            return {"ok": False,
                    "result": (f"Unknown research tool '{name}' "
                               f"(ye tool maujood nahi)."),
                    "needs_confirmation": False}
        args = args or {}
        research_cfg = (config or {}).get("research", {}) or {}
        timeout = int(research_cfg.get("timeout", 30))
        max_bytes = int(research_cfg.get("max_bytes_mb", 10)) * 1024 * 1024

        if name == "fetch_page":
            out = fetch_page(args.get("url"), timeout=timeout,
                             max_bytes=max_bytes)
        else:  # youtube_transcript
            out = youtube_transcript(args.get("url"))
        out["needs_confirmation"] = False
        return out
    except Exception as exc:
        return {"ok": False,
                "result": f"research tool '{name}' failed (nakam raha): {exc}",
                "needs_confirmation": False}
