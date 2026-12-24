# MBA JINN — (c) 2026 Bashir — MIT License.
"""Incoming-WhatsApp webhook receiver (stdlib http.server only).

The Node bridge (../whatsapp-bridge/) POSTs every incoming WhatsApp message
to ``POST /whatsapp/incoming`` here. The coordinator wires a real ``turn_fn``
(the assistant turn function) into :func:`run_receiver`; each message becomes
one assistant turn and the reply is sent back to the sender over WhatsApp.

The server never crashes on bad input or handler errors — it logs and keeps
serving.
"""

from __future__ import annotations

import json
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .config import get
from .whatsapp import WhatsAppClient


class _ReceiverState:
    """Mutable wiring passed to the handler class."""

    def __init__(self, turn_fn, sender):
        self.turn_fn = turn_fn
        self.sender = sender


def _make_handler(state: _ReceiverState):
    """Build the request handler class bound to *state*."""
    class _WhatsAppHandler(BaseHTTPRequestHandler):
        # Silence the default per-request stderr logging; we log our own lines.
        def log_message(self, fmt, *args):  # noqa: N802
            pass

        def _json(self, code: int, payload: dict):
            body = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)
            self.wfile.flush()

        def do_POST(self):  # noqa: N802
            try:
                length = max(0, min(1_048_576, int(self.headers.get("Content-Length") or 0)))
                raw = self.rfile.read(length) if length else b""
                if self.path != "/whatsapp/incoming":
                    self._json(404, {"ok": False, "error": "not found"})
                    return

                try:
                    data = json.loads(raw.decode("utf-8") or "{}")
                except (ValueError, UnicodeDecodeError):
                    self._json(400, {"ok": False, "error": "malformed JSON"})
                    return

                sender_jid = str(data.get("from") or "")
                body = str(data.get("body") or "")
                print(
                    f"[whatsapp] incoming from {sender_jid}: {body[:60]}",
                    flush=True,
                )

                reply = state.turn_fn(body)
                reply_text = reply if reply else "..."
                state.sender.send_message(sender_jid, reply_text)

                self._json(200, {"ok": True})
            except Exception:  # never crash the server
                traceback.print_exc()
                try:
                    self._json(500, {"ok": False, "error": "internal error"})
                except Exception:
                    pass

        def do_GET(self):  # noqa: N802
            self._json(404, {"ok": False, "error": "not found"})

    return _WhatsAppHandler


def run_receiver(cfg: dict, turn_fn, sender=None, port=None):
    """Start the WhatsApp webhook receiver. Blocks (serve_forever).

    *turn_fn*  – callable(body: str) -> reply: str, the assistant turn.
    *sender*   – WhatsAppClient-compatible sender (defaults from config).
    *port*     – listen port (defaults to get(cfg, "whatsapp.webhook_port", 8763)).

    Raises ValueError immediately if *turn_fn* is None.
    """
    if turn_fn is None:
        raise ValueError("turn_fn is required (the coordinator wires it).")

    if sender is None:
        sender = WhatsAppClient(
            get(cfg, "whatsapp.bridge_url", "http://127.0.0.1:8762")
        )
    listen_port = port if port is not None else get(cfg, "whatsapp.webhook_port", 8763)

    handler = _make_handler(_ReceiverState(turn_fn, sender))
    server = ThreadingHTTPServer(("127.0.0.1", listen_port), handler)
    _active_servers[listen_port] = server
    print(
        f"[whatsapp] receiver listening on http://127.0.0.1:{listen_port}",
        flush=True,
    )
    try:
        server.serve_forever()
    finally:
        _active_servers.pop(listen_port, None)
        server.server_close()


_active_servers: dict = {}


def shutdown_receiver(port: int) -> bool:
    """Gracefully stop a receiver started by :func:`run_receiver` on *port*.

    Safe to call for a port with no running receiver (returns False).
    """
    server = _active_servers.pop(port, None)
    if server is None:
        return False
    server.shutdown()
    server.server_close()
    return True
