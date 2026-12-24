"""Tests for Composio 401 prevention, direct Chrome/OAuth Gmail fallback, Roman Urdu immediate action, and Mobile PWA endpoints."""
from __future__ import annotations

import base64
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import agent_api  # noqa: E402
import agent_server  # noqa: E402
from core import action_cards as cards_mod  # noqa: E402
from core import connected_apps as conn_mod  # noqa: E402
from core import desktop_skills  # noqa: E402
from core import mcp_client as mcp_mod  # noqa: E402
from core import memory as mem_mod  # noqa: E402


class TestComposioAndGmailExecution(unittest.TestCase):
    def setUp(self):
        # Drain any pre-existing pending cards in test process before each test
        while True:
            pending = cards_mod.get_card_store().list_feed(50).get("cards", [])
            wait_card = next((c for c in pending if c.get("status") == "waiting_approval"), None)
            if not wait_card:
                break
            cards_mod.reject_card(wait_card["id"], "test setup cleanup")

    def test_bare_composio_mcp_default_not_exposed_and_no_401(self):
        mgr = mcp_mod.get_mcp_manager()
        with mock.patch("core.connected_apps.get_composio_api_key", return_value=""), \
             mock.patch("core.connected_apps.get_composio_mcp_url", return_value="https://connect.composio.dev/mcp"), \
             mock.patch("core.connected_apps._composio_connected_accounts", return_value=[]):
            diag = conn_mod.diagnose_composio()
            self.assertFalse(diag["hasKey"])
            self.assertFalse(diag["hasCustomMcpUrl"])
            self.assertEqual(diag["connectMcpError"], "")
            cat = conn_mod.get_catalog()
            self.assertFalse(cat["configured"])
            self.assertNotIn("composio", [c["slug"] for c in cat["connected"]])
            tools = mgr.list_all_tools()
            self.assertFalse(any(t.get("server") == "composio-connect" for t in tools))
            res = mgr.call_tool("composio-connect", "COMPOSIO_MULTI_EXECUTE_TOOL", {"tools": []})
            self.assertFalse(res["ok"])
            self.assertIn("skipping unauthenticated", res["result"])

    def test_connected_apps_dispatch_falls_back_to_desktop_gmail(self):
        with mock.patch("core.connected_apps.execute_app_action", return_value={"ok": False, "error": "Composio HTTP 401"}), \
             mock.patch("core.gmail_oauth.oauth_configured", return_value=False), \
             mock.patch("core.jarvis_workspace.is_active", return_value=False), \
             mock.patch("core.desktop_skills.gmail_desktop_compose_send", return_value={"ok": True, "verified": True, "result": "Sent via Chrome Gmail"}) as m_desk:
            out = conn_mod.dispatch(
                "send_email",
                {
                    "recipient_email": "jahmedlid4@gmail.com",
                    "subject": "Urgent",
                    "body": "Jaldi ghar aa jao",
                    "confirmed": True,
                },
            )
        self.assertTrue(out["ok"])
        m_desk.assert_called_once()

    def test_roman_urdu_pronoun_email_bajo_resolves_and_sends(self):
        fd, db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        mem = mem_mod.Memory(db_path)
        try:
            mem.log("jinn", "Hum Bitcoin ki price aur jahmedlid4@gmail.com ko email bhejne ke baare mein baat kar rahe thay.")
            ctx = {"memory": mem, "config": {}, "llm": agent_api._UnavailableLLM(), "skills": {}}
            with mock.patch.object(agent_api, "get_agent_context", return_value=ctx), \
                 mock.patch("core.connected_apps.get_catalog", return_value={"connected": []}), \
                 mock.patch("core.gmail_oauth.oauth_configured", return_value=False), \
                 mock.patch("core.jarvis_workspace.is_active", return_value=False), \
                 mock.patch("core.desktop_skills.gmail_desktop_compose_send", return_value={"ok": True, "verified": True, "result": "Browser Gmail se 'jahmedlid4@gmail.com' ko email send kar diya gaya aur verify ho gaya!"}) as m_desk:
                res = agent_api.run_autonomous_work_task("to now us ko email bajo or ye kaho k jaldi s ghar ajaw kam hai ap k sat")
            self.assertTrue(res["ok"])
            self.assertEqual(m_desk.call_count, 1)
            to_called, subj_called, body_called = m_desk.call_args.args[:3]
            self.assertEqual(to_called, "jahmedlid4@gmail.com")
            self.assertIn("jaldi s ghar ajaw", body_called.lower())
            self.assertTrue(m_desk.call_args.kwargs.get("auto_send"))
        finally:
            mem.close()
            if os.path.isfile(db_path):
                os.remove(db_path)

    def test_short_voice_approval_executes_pending_card(self):
        fd, db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        mem = mem_mod.Memory(db_path)
        try:
            card = cards_mod.emit_email_card(
                to_addr="jahmedlid4@gmail.com",
                subject="Urgent",
                body="Jaldi ghar aa jao",
                status="waiting_approval",
            )
            ctx = {"memory": mem, "config": {}, "llm": agent_api._UnavailableLLM(), "skills": {}}
            with mock.patch.object(agent_api, "get_agent_context", return_value=ctx), \
                 mock.patch("core.gmail_oauth.oauth_configured", return_value=False), \
                 mock.patch("core.connected_apps.get_catalog", return_value={"connected": []}), \
                 mock.patch("core.jarvis_workspace.is_active", return_value=False), \
                 mock.patch("core.desktop_skills.gmail_desktop_compose_send", return_value={"ok": True, "verified": True, "result": "Sent via Chrome"}):
                res = agent_api.run_autonomous_work_task("haan bhej do")
            self.assertTrue(res["ok"])
            self.assertIn("Approved & executed", res["report"])
            self.assertEqual(cards_mod.get_card_store().get_card(card["id"])["status"], "sent")
        finally:
            mem.close()
            if os.path.isfile(db_path):
                os.remove(db_path)


class TestMobilePwaAndTunnelRoutes(unittest.TestCase):
    def setUp(self):
        self.token = "b" * 64
        self.env_patch = mock.patch.dict(os.environ, {"MBA_VOICE_TOKEN": self.token, "STONIC_VOICE_TOKEN": self.token})
        self.env_patch.start()
        try:
            agent_server.get_agent_context()
        except Exception:
            pass
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), agent_server.AgentRequestHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.env_patch.stop()

    def _req(self, path: str, method: str = "GET", body: dict | None = None, with_auth: bool = True):
        headers = {}
        if with_auth:
            headers["x-mba-voice-token"] = self.token
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = Request(f"http://127.0.0.1:{self.server.server_port}{path}", data=data, headers=headers, method=method)
        try:
            with urlopen(req, timeout=10) as r:
                return r.status, r.headers.get("Content-Type", ""), r.read().decode("utf-8")
        except HTTPError as exc:
            return exc.code, exc.headers.get("Content-Type", ""), exc.read().decode("utf-8")

    def test_pwa_assets_and_tunnel_host_guard(self):
        st_html, _, html = self._req(f"/remote?token={self.token}", with_auth=False)
        self.assertEqual(st_html, 200)
        self.assertIn("holoOrb", html)
        self.assertIn("camVideo", html)
        self.assertIn("talkBtn", html)

        st_mf, ct_mf, mf_raw = self._req(f"/manifest.json?token={self.token}", with_auth=False)
        self.assertEqual(st_mf, 200)
        self.assertIn("application/manifest+json", ct_mf)
        mf = json.loads(mf_raw)
        self.assertEqual(mf["display"], "standalone")

        st_sw, ct_sw, sw_txt = self._req("/sw.js", with_auth=False)
        self.assertEqual(st_sw, 200)
        self.assertIn("javascript", ct_sw)
        self.assertIn("addEventListener", sw_txt)

        self.assertFalse(agent_server._is_allowed_remote_host("evil.attacker.com"))
        with mock.patch.dict(os.environ, {"MBA_ALLOW_TUNNEL": "1"}):
            self.assertTrue(agent_server._is_allowed_remote_host("demo-app.trycloudflare.com"))
            self.assertTrue(agent_server._is_allowed_remote_host("my-pc.tail123.ts.net"))
            self.assertFalse(agent_server._is_allowed_remote_host("evil.attacker.com"))

    def test_remote_vision_and_voice_endpoints_require_auth_and_work(self):
        unauth_st, _, _ = self._req("/remote/vision", method="POST", body={"imageDataUrl": "data:image/png;base64,AA=="}, with_auth=False)
        self.assertEqual(unauth_st, 401)

        with mock.patch("core.vision.describe_image", return_value="On screen: laptop keyboard and coffee mug."), \
             mock.patch("core.ba_voice_engine.synthesize_speech_payload", return_value={"status": "ok", "audio": "AAAA", "format": "audio/mp3"}):
            st_v, _, raw_v = self._req("/remote/vision", method="POST", body={"imageDataUrl": "data:image/png;base64,AA==", "withAudio": True})
        self.assertEqual(st_v, 200)
        dv = json.loads(raw_v)
        self.assertTrue(dv["ok"])
        self.assertIn("laptop", dv["reply"])
        self.assertEqual(dv["audio"], "AAAA")

        tiny_b64 = base64.b64encode(b"fake-audio").decode("ascii")
        with mock.patch.object(agent_server, "_transcribe_remote_audio_b64", return_value="what time is it"), \
             mock.patch.object(agent_server, "run_autonomous_work_task", return_value={"ok": True, "report": "Abhi 6:05 PM hue hain.", "cards": []}), \
             mock.patch("core.ba_voice_engine.synthesize_speech_payload", return_value={"status": "ok", "audio": "BBBB", "format": "audio/mp3"}):
            st_vo, _, raw_vo = self._req("/remote/voice", method="POST", body={"audioBase64": tiny_b64, "mimeType": "audio/webm", "withAudio": True})
        self.assertEqual(st_vo, 200)
        dvo = json.loads(raw_vo)
        self.assertTrue(dvo["ok"])
        self.assertEqual(dvo["transcript"], "what time is it")
        self.assertIn("6:05", dvo["reply"])
        self.assertEqual(dvo["audio"], "BBBB")

    def test_remote_health_sw_offline_and_ui_voice_call_pc_controls(self):
        st_h, _, raw_h = self._req("/remote/health", with_auth=False)
        self.assertEqual(st_h, 200)
        dh = json.loads(raw_h)
        self.assertTrue(dh["ok"])
        self.assertIn("token=", dh["lan_url"])
        self.assertIn("phoneConnected", dh)

        st_html, _, html = self._req(f"/remote?token={self.token}", with_auth=False)
        self.assertEqual(st_html, 200)
        self.assertIn("safeFetchJson", html)
        self.assertIn("toggleVoiceCall", html)
        self.assertIn("startCallVadLoop", html)
        self.assertIn("/work/task", html)
        self.assertIn("/system/control", html)
        self.assertIn("/whatsapp/call", html)

    def test_vision_falls_back_when_primary_provider_returns_422(self):
        from core import vision as vis_mod

        class _FakeResp:
            def __init__(self, status_code, payload=None, text=""):
                self.status_code = status_code
                self._payload = payload or {}
                self.text = text

            def json(self):
                return self._payload

        calls = []

        def fake_post(url, headers=None, json=None, timeout=None):
            calls.append((url, (json or {}).get("model")))
            if "openrouter" in url:
                return _FakeResp(422, text="provider error")
            return _FakeResp(200, {"choices": [{"message": {"content": "Gemini sees a keyboard."}}]})

        vis_mod._VISION_COOLDOWN.clear()
        cfg = {
            "vision": {
                "provider": "openrouter",
                "openrouter_api_key": "or-test-key",
                "gemini_api_key": "gem-test-key",
                "allow_cloud_screen_capture": False,
            }
        }
        with mock.patch("requests.post", side_effect=fake_post):
            out = vis_mod.describe_image("data:image/png;base64,iVBORw0KGgo=", "what is this?", cfg)
        self.assertEqual(out, "Gemini sees a keyboard.")
        self.assertEqual(len(calls), 2)
        self.assertGreater(vis_mod._VISION_COOLDOWN.get("openrouter", 0.0), 0.0)


if __name__ == "__main__":
    unittest.main()
