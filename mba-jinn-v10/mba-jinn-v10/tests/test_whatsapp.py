# MBA JINN — (c) 2026 Bashir — MIT License.
"""Offline tests for core.whatsapp and core.whatsapp_receiver.

All network access is mocked (WhatsAppClient) or looped back to a real
localhost HTTP server started in-process (receiver).
"""

from __future__ import annotations

import json
import threading
import time
import unittest
import urllib.request
import urllib.error
from unittest.mock import MagicMock, patch

from core import whatsapp
from core.whatsapp import WhatsAppClient
from core import whatsapp_receiver
from core.whatsapp_receiver import run_receiver, shutdown_receiver


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
class _FakeResp:
    """Minimal stand-in for requests.Response."""

    def __init__(self, payload=None, status=200):
        self._payload = payload or {}
        self.status_code = status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise whatsapp.requests.HTTPError(f"HTTP {self.status_code}")

    def json(self):
        return self._payload


class _FakeSender:
    """Records send_message calls instead of hitting the network."""

    def __init__(self):
        self.calls = []

    def send_message(self, to, message):
        self.calls.append((to, message))
        return {"ok": True, "id": "fake"}


def _free_port() -> int:
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _post(port, path, body: bytes, content_type="application/json"):
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=body,
        headers={"Content-Type": content_type},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8")
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, {"raw": raw}


# ---------------------------------------------------------------------------
# WhatsAppClient
# ---------------------------------------------------------------------------
class TestWhatsAppClient(unittest.TestCase):
    def test_normalize_bare_digits(self):
        client = WhatsAppClient()
        with patch.object(
            whatsapp.requests, "post", return_value=_FakeResp({"ok": True})
        ) as m:
            client.send_message("923001234567", "hello")
        _, kwargs = m.call_args
        self.assertEqual(
            kwargs["json"]["to"], "923001234567@c.us"
        )

    def test_normalize_already_suffixed(self):
        client = WhatsAppClient()
        with patch.object(
            whatsapp.requests, "post", return_value=_FakeResp({"ok": True})
        ) as m:
            client.send_message("923001234567@c.us", "hello")
        _, kwargs = m.call_args
        self.assertEqual(kwargs["json"]["to"], "923001234567@c.us")

    def test_normalize_strips_formatting(self):
        client = WhatsAppClient()
        with patch.object(
            whatsapp.requests, "post", return_value=_FakeResp({"ok": True})
        ) as m:
            client.send_message("+92 300 1234567", "hello")
        _, kwargs = m.call_args
        self.assertEqual(kwargs["json"]["to"], "923001234567@c.us")

    def test_send_message_posts_correct_json(self):
        client = WhatsAppClient("http://127.0.0.1:8762")
        with patch.object(
            whatsapp.requests, "post", return_value=_FakeResp({"ok": True, "id": "x"})
        ) as m:
            result = client.send_message("923001234567", "hi there")
        (url,), kwargs = m.call_args
        self.assertEqual(url, "http://127.0.0.1:8762/send")
        self.assertEqual(
            kwargs["json"],
            {"to": "923001234567@c.us", "message": "hi there"},
        )
        self.assertEqual(result, {"ok": True, "id": "x"})

    def test_send_message_empty_args(self):
        client = WhatsAppClient()
        with self.assertRaises(ValueError):
            client.send_message("", "hello")
        with self.assertRaises(ValueError):
            client.send_message("923001234567", "")

    def test_is_connected_true(self):
        client = WhatsAppClient()
        with patch.object(
            whatsapp.requests,
            "get",
            return_value=_FakeResp({"connected": True, "wid": "923001234567"}),
        ):
            self.assertTrue(client.is_connected())

    def test_is_connected_false(self):
        client = WhatsAppClient()
        with patch.object(
            whatsapp.requests,
            "get",
            return_value=_FakeResp({"connected": False}),
        ):
            self.assertFalse(client.is_connected())

    def test_bridge_down_raises_runtime_error(self):
        client = WhatsAppClient("http://127.0.0.1:8762")
        with patch.object(
            whatsapp.requests,
            "get",
            side_effect=whatsapp.requests.ConnectionError("refused"),
        ):
            with self.assertRaises(RuntimeError) as ctx:
                client.get_status()
        self.assertIn("node bridge.js", str(ctx.exception))


# ---------------------------------------------------------------------------
# Receiver
# ---------------------------------------------------------------------------
class TestReceiver(unittest.TestCase):
    def setUp(self):
        self.port = _free_port()
        self.sender = _FakeSender()
        self.turn_fn = lambda body: f"echo:{body}"
        self.thread = threading.Thread(
            target=run_receiver,
            kwargs={
                "cfg": {},
                "turn_fn": self.turn_fn,
                "sender": self.sender,
                "port": self.port,
            },
            daemon=True,
        )
        self.thread.start()
        # Wait until the server is accepting connections.
        deadline = time.time() + 10
        while time.time() < deadline:
            try:
                _post(self.port, "/bad", b"{}")
                break
            except (ConnectionRefusedError, urllib.error.URLError):
                time.sleep(0.05)

    def tearDown(self):
        self.assertTrue(
            shutdown_receiver(self.port), "receiver should stop cleanly"
        )
        self.thread.join(timeout=10)
        self.assertFalse(self.thread.is_alive())

    def test_incoming_message_flow(self):
        status, payload = _post(
            self.port,
            "/whatsapp/incoming",
            json.dumps({"from": "923001234567@c.us", "body": "salam"}).encode(),
        )
        self.assertEqual(status, 200)
        self.assertEqual(payload, {"ok": True})
        # Fake sender got exactly one call with the right target and reply.
        self.assertEqual(len(self.sender.calls), 1)
        to, message = self.sender.calls[0]
        self.assertEqual(to, "923001234567@c.us")
        self.assertEqual(message, "echo:salam")

    def test_unknown_path_404(self):
        status, payload = _post(self.port, "/bad", b"{}")
        self.assertEqual(status, 404)
        self.assertFalse(payload["ok"])

    def test_malformed_json_400(self):
        status, payload = _post(
            self.port, "/whatsapp/incoming", b"this is not json"
        )
        self.assertEqual(status, 400)
        self.assertFalse(payload["ok"])

    def test_handler_error_never_crashes_server(self):
        # turn_fn raising -> 500, server still alive for the next request.
        def boom(_body):
            raise RuntimeError("kaboom")

        # swap turn_fn for one request via a fresh receiver? Simpler: the
        # handler catches handler exceptions, so just assert server survives
        # a turn_fn failure by monkeypatching the module-level state is not
        # accessible; instead start a second receiver on another port.
        port2 = _free_port()
        sender2 = _FakeSender()
        t2 = threading.Thread(
            target=run_receiver,
            kwargs={
                "cfg": {},
                "turn_fn": boom,
                "sender": sender2,
                "port": port2,
            },
            daemon=True,
        )
        t2.start()
        try:
            deadline = time.time() + 10
            while time.time() < deadline:
                try:
                    _post(port2, "/bad", b"{}")
                    break
                except (ConnectionRefusedError, urllib.error.URLError):
                    time.sleep(0.05)
            status, _ = _post(
                port2,
                "/whatsapp/incoming",
                json.dumps({"from": "1@c.us", "body": "x"}).encode(),
            )
            self.assertEqual(status, 500)
            # Server still responds after the error.
            status2, _ = _post(port2, "/bad", b"{}")
            self.assertEqual(status2, 404)
        finally:
            self.assertTrue(shutdown_receiver(port2))
            t2.join(timeout=10)
            self.assertFalse(t2.is_alive())

    def test_missing_turn_fn_raises(self):
        with self.assertRaises(ValueError):
            run_receiver({}, None)

    def test_missing_turn_fn_raises_without_binding(self):
        # The ValueError must fire before any socket is bound.
        port = _free_port()
        with self.assertRaises(ValueError):
            run_receiver({}, None, port=port)
        import socket

        with socket.socket() as s:  # port still free -> nothing bound
            s.bind(("127.0.0.1", port))


if __name__ == "__main__":
    unittest.main()
