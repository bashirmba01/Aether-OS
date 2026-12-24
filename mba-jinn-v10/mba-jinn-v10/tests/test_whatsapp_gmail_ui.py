"""Tests for smart UIA/OCR screen inspection, WhatsApp send/autopilot, and Gmail fixes."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import action_cards as cards_mod
from core import connected_apps as conn_mod
from core import desktop_skills
from core import whatsapp as wa_mod


class TestLiveScreenPerception(unittest.TestCase):
    def test_summarize_app_ui_context_detects_whatsapp_and_gmail(self):
        wa_ctx = desktop_skills._summarize_app_ui_context(
            "WhatsApp",
            [
                {"type": "edit", "name": "Search or start a new chat", "aid": "search", "value": "bashir", "center": [120, 110]},
                {"type": "edit", "name": "Type a message", "aid": "InputBarTextBox", "value": "", "center": [520, 480]},
                {"type": "button", "name": "Voice call", "aid": "AudioCall", "center": [650, 90]},
            ],
            [{"text": "Type a message", "center": [520, 480]}],
        )
        self.assertEqual(wa_ctx["kind"], "whatsapp")
        self.assertTrue(wa_ctx["composer_visible"])
        self.assertEqual(wa_ctx["composer_center"], [520, 480])

        gm_ctx = desktop_skills._summarize_app_ui_context(
            "Inbox (2) - bashir@gmail.com - Google Chrome",
            [
                {"type": "button", "name": "Compose", "aid": "", "center": [60, 140]},
                {"type": "button", "name": "Send", "aid": "", "center": [820, 680]},
                {"type": "edit", "name": "Search mail", "aid": "", "value": "", "center": [400, 90]},
            ],
            [{"text": "New Message"}, {"text": "Send"}],
        )
        self.assertEqual(gm_ctx["kind"], "gmail_web")
        self.assertTrue(gm_ctx["compose_visible"])
        self.assertTrue(gm_ctx["send_visible"])


class TestWhatsAppSendReadAndAutopilot(unittest.TestCase):
    def test_desktop_send_never_lies_when_typing_and_delivery_fail(self):
        fake_out = "SENT:True|False|False|False|Bashir\n"
        with mock.patch.object(desktop_skills, "_run_ps", return_value=(0, fake_out, "")), \
             mock.patch.object(wa_mod.WhatsAppClient, "is_connected", return_value=False):
            res = wa_mod.whatsapp_desktop_send("bashir", "ksy ho")
        self.assertFalse(res["ok"])
        self.assertFalse(res["verified"])
        self.assertIn("nahi ho saka", res["result"])

    def test_desktop_send_succeeds_when_delivered_verified(self):
        fake_out = "SENT:True|True|True|True|Bashir\n"
        with mock.patch.object(desktop_skills, "_run_ps", return_value=(0, fake_out, "")), \
             mock.patch.object(wa_mod.WhatsAppClient, "is_connected", return_value=False):
            res = wa_mod.whatsapp_desktop_send("bashir", "ksy ho")
        self.assertTrue(res["ok"])
        self.assertTrue(res["verified"])
        self.assertEqual(res["matched_contact"], "Bashir")

    def test_uia_helper_early_returns_and_uses_sendinput_unicode(self):
        helper = wa_mod._ps_wa_uia_helpers(launch_if_closed=False)
        self.assertIn("return [PSCustomObject]@{ selected=$true; headerMatched=$true", helper)
        self.assertIn("Send-WaUnicode", helper)
        self.assertNotIn("Clipboard]::SetText($rec)", helper)

    def test_desktop_read_includes_summary_and_extracts_unread(self):
        fake_json = json.dumps({
            "ok": True,
            "window": "WhatsApp",
            "contactMatched": False,
            "matchedContact": "",
            "chats": ["Ali Khan  1 unread message  Salam bhai rate kya hai?", "Group Family  2 unread messages  Hi all"],
            "texts": ["Salam bhai rate kya hai?"],
        })
        with mock.patch.object(desktop_skills, "_run_ps", return_value=(0, fake_json, "")), \
             mock.patch.object(wa_mod.WhatsAppClient, "is_connected", return_value=False):
            r = wa_mod.whatsapp_desktop_read()
        self.assertTrue(r["ok"])
        self.assertIn("summary", r)
        self.assertIn("Ali Khan", r["summary"])
        cands = wa_mod._extract_unread_candidates(r)
        self.assertEqual(len(cands), 2)
        self.assertEqual(cands[0]["contact"], "Ali Khan")
        self.assertFalse(cands[0]["is_group"])
        self.assertTrue(cands[1]["is_group"])

    def test_autopilot_once_filters_groups_allowed_contacts_and_dedups(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_file = Path(tmp) / "whatsapp_autopilot.json"
            unread_payload = {
                "ok": True,
                "via": "whatsapp_desktop",
                "chats": [
                    "Ali Khan  1 unread message  Bhai meeting kab hai?",
                    "RandomPerson  1 unread message  Hello?",
                    "Office Group  3 unread messages  Ali: Hi team",
                ],
                "texts": [],
            }
            sent_calls = []
            with mock.patch.object(wa_mod, "_autopilot_cfg_path", return_value=cfg_file), \
                 mock.patch.object(wa_mod, "whatsapp_desktop_read", return_value=unread_payload), \
                 mock.patch.object(wa_mod, "whatsapp_desktop_send", side_effect=lambda c, m, **k: sent_calls.append((c, m)) or {"ok": True}):
                wa_mod.set_whatsapp_autopilot_config(
                    enabled=True,
                    persona_prompt="Reply briefly in Roman Urdu",
                    reply_groups=False,
                    auto_contacts=["Ali Khan"],
                )
                first = wa_mod.run_whatsapp_autopilot_once(ask_fn=lambda p: "Meeting 4pm par hogi.")
                second = wa_mod.run_whatsapp_autopilot_once(ask_fn=lambda p: "Duplicate should not send.")
            self.assertEqual(first["replied"], 1)
            self.assertEqual(sent_calls, [("Ali Khan", "Meeting 4pm par hogi.")])
            self.assertEqual(second["replied"], 0)


class TestGmailPoisonGuardAndFallbacks(unittest.TestCase):
    def test_unavailable_email_body_blocked_on_emit_and_approve(self):
        card = cards_mod.emit_email_card(
            to_addr="test@example.com",
            subject="Salam",
            body="UNAVAILABLE",
        )
        body_f = next(f for f in card["fields"] if f["key"] == "body")
        self.assertEqual(body_f["value"], "")

        res = cards_mod.approve_and_execute_card(card["id"], {"body": "UNAVAILABLE"})
        self.assertFalse(res["ok"])
        self.assertIn("UNAVAILABLE", res["result"])

    def test_composio_mcp_inner_failure_not_reported_ok(self):
        fake_mgr = mock.MagicMock()
        fake_mgr.call_tool.return_value = {
            "ok": True,
            "result": json.dumps({
                "data": {
                    "results": [{
                        "response": {
                            "successful": False,
                            "error": "No connected account found for gmail",
                        }
                    }]
                }
            }),
        }
        with mock.patch("core.connected_apps._composio_connected_accounts", return_value=[{"slug": "gmail", "id": "acc1", "via": "composio_mcp"}]), \
             mock.patch("core.connected_apps._load_prefs", return_value={"local_connections": {}}), \
             mock.patch("core.connected_apps.get_toolkit_skills", return_value={"skills": [{"id": "GMAIL_SEND_EMAIL", "kind": "write", "enabled": True}]}), \
             mock.patch("core.mcp_client.get_mcp_manager", return_value=fake_mgr):
            out = conn_mod.execute_app_action(
                "send_email",
                {"recipient_email": "x@y.com", "subject": "Hi", "body": "Test", "confirmed": True},
            )
        self.assertFalse(out["ok"])
        self.assertIn("No connected account", out["error"])

    def test_approve_email_falls_back_to_desktop_when_composio_fails(self):
        card = cards_mod.emit_email_card(
            to_addr="friend@example.com",
            subject="Hello",
            body="How are you?",
        )
        with mock.patch("core.gmail_oauth.oauth_configured", return_value=False), \
             mock.patch("core.connected_apps.get_catalog", return_value={"connected": [{"slug": "gmail", "name": "Gmail"}]}), \
             mock.patch("core.connected_apps.execute_app_action", return_value={"ok": False, "error": "Composio expired"}), \
             mock.patch("core.jarvis_workspace.is_active", return_value=False), \
             mock.patch("core.desktop_skills.gmail_desktop_compose_send", return_value={"ok": True, "verified": True, "result": "Sent via Chrome Gmail"}) as dmock:
            res = cards_mod.approve_and_execute_card(card["id"])
        self.assertTrue(res["ok"])
        dmock.assert_called_once()

    def test_whatsapp_web_skips_ctrl_f_and_verifies_chat_before_send(self):
        with mock.patch.object(desktop_skills, "control_browser_tab", return_value={"ok": True, "browser": "chrome", "result": "switched"}), \
             mock.patch.object(desktop_skills, "click_button", return_value={"ok": True}), \
             mock.patch.object(desktop_skills, "_run_ps", side_effect=[(0, "WEB_CHAT_SELECTED\n", ""), (0, "WEB_WHATSAPP_SENT\n", "")]) as mps, \
             mock.patch.object(desktop_skills, "inspect_screen_ui", side_effect=[
                 {"ok": True, "targetTitle": "WhatsApp — Chrome", "ocrLines": [{"text": "Bashir"}, {"text": "last seen today"}]},
                 {"ok": True, "targetTitle": "WhatsApp — Chrome", "ocrLines": [{"text": "Bashir"}, {"text": "hello dost"}]},
             ]):
            res = wa_mod.whatsapp_desktop_send("Bashir", "hello dost", browser="chrome")
        self.assertTrue(res["ok"])
        self.assertTrue(res["verified"])
        for call in mps.call_args_list:
            self.assertNotIn("SendKeyChord(0x11, 0x46)", call.args[0])

    def test_whatsapp_desktop_uses_textpattern_and_click_and_type_checks_foreground(self):
        import inspect
        src = inspect.getsource(wa_mod.whatsapp_desktop_send)
        self.assertIn("TextPattern]::Pattern", src)
        self.assertIn("Test-WaComposerHasText $msgRaw", src)

        # click_and_type avoids ctrl+a on non-search/message fields by default and aborts if foreground drifted
        with mock.patch.object(desktop_skills, "click_button", return_value={"ok": True, "method": "uia", "window": "Notepad"}), \
             mock.patch.object(desktop_skills, "_focus_target_window", return_value="Notepad"), \
             mock.patch.object(desktop_skills, "press_hotkey") as mhk, \
             mock.patch.object(desktop_skills, "type_text_window", return_value={"ok": True, "window": "Notepad"}):
            out = desktop_skills.click_and_type("editor body", "Salam", app="notepad")
        self.assertTrue(out["ok"])
        mhk.assert_not_called()

    def test_gmail_oauth_nonblocking_and_twilio_proxy_url(self):
        import inspect
        import agent_server as srv
        src_srv = inspect.getsource(srv.AgentRequestHandler.do_POST)
        self.assertIn("Opened Google sign-in consent window", src_srv)
        self.assertIn("X-Forwarded-Proto", src_srv)
        self.assertIn("TWILIO_VOICE_WEBHOOK_URL", src_srv)


if __name__ == "__main__":
    unittest.main()
