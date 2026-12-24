"""Calling add-on tests: Twilio Voice real phone calls.

No real calls, no credentials, no network. The Twilio client is
always faked/injected; the ``twilio`` package is not required to run
these tests (signature validation is tested with an injected
validator, and with the real library absent it fails closed).
"""

import os
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import action_cards as cards_mod  # noqa: E402
from core import policy as policy_mod  # noqa: E402
from core import twilio_calling as tw  # noqa: E402
from core.harness import validate_command  # noqa: E402
from core.hud_actions import request_phone_call  # noqa: E402
from skills import phone_call as phone_skill  # noqa: E402


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------
class _FakeCall:
    def __init__(self, sid="CA_fake123"):
        self.sid = sid


class _FakeCalls:
    def __init__(self):
        self.created = []

    def create(self, **kwargs):
        self.created.append(kwargs)
        return _FakeCall()


class _FakeTwilioClient:
    def __init__(self):
        self.calls = _FakeCalls()


def _fake_client():
    # Temp call log so tests never touch the real ~/.mba-jinn log.
    return tw.TwilioVoiceClient(
        account_sid="AC_fake", auth_token="tok_fake",
        from_number="+15551234567",
        voice_webhook_url="https://example.test/twilio/voice",
        client=_FakeTwilioClient(),
        log=tw.CallLog(path=os.path.join(tempfile.mkdtemp(), "calls.jsonl")))


def _drain_cards():
    store = cards_mod.get_card_store()
    for card in store.list_feed(limit=40).get("cards") or []:
        if card.get("status") == "waiting_approval":
            cards_mod.reject_card(card["id"], "test cleanup")


def _answer_first_pending(mgr, approved, timeout_s=5.0):
    import time
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        for t in mgr.list_public():
            ap = t.get("approval")
            if ap:
                return mgr.answer_approval(t["id"], ap["id"], approved)
        time.sleep(0.05)
    return False


# ---------------------------------------------------------------------------
# Number validation + emergency block
# ---------------------------------------------------------------------------
class TestNumberValidation(unittest.TestCase):
    def test_e164_normalisation(self):
        self.assertEqual(tw.normalize_phone_e164("03001234567"), "+923001234567")
        self.assertEqual(tw.normalize_phone_e164("+1 415 555 0132"), "+14155550132")
        self.assertEqual(tw.normalize_phone_e164(""), "")

    def test_emergency_numbers_blocked(self):
        for num in ("112", "911", "999", "100", "101", "102", "108", "1122",
                    "+911", "+1-911", "0911", "+92-15"):
            self.assertTrue(tw.is_emergency_number(num), num)
            ok, msg = tw.validate_call_target(num)
            self.assertFalse(ok, num)
            self.assertIn("Emergency", msg)

    def test_real_numbers_pass(self):
        for num in ("+923001234567", "03001234567", "+14155550132"):
            ok, e164 = tw.validate_call_target(num)
            self.assertTrue(ok, num)
            self.assertTrue(e164.startswith("+"))

    def test_too_short_number_rejected(self):
        ok, _ = tw.validate_call_target("123")
        self.assertFalse(ok)


# ---------------------------------------------------------------------------
# TwiML
# ---------------------------------------------------------------------------
class TestTwiml(unittest.TestCase):
    def test_greeting_twiml_gathers_speech(self):
        xml = tw.build_greeting_twiml("Hello, this is MBA Jinn.",
                                      "https://example.test/twilio/voice/gather")
        self.assertIn("<Gather", xml)
        self.assertIn("Hello, this is MBA Jinn.", xml)
        self.assertIn("https://example.test/twilio/voice/gather", xml)

    def test_greeting_without_webhook_has_no_gather(self):
        xml = tw.build_greeting_twiml("Hello.", "")
        self.assertNotIn("<Gather", xml)
        self.assertIn("Hello.", xml)

    def test_reply_twiml_hangs_up_on_end(self):
        xml = tw.build_reply_twiml("Goodbye.", "https://example.test/x", end=True)
        self.assertIn("<Hangup", xml)

    def test_reply_twiml_escapes_xml(self):
        xml = tw.build_reply_twiml("Fish & chips <yum>", "https://example.test/x")
        self.assertIn("Fish &amp; chips", xml)
        self.assertNotIn("<yum>", xml)


# ---------------------------------------------------------------------------
# Signature validation (fails closed)
# ---------------------------------------------------------------------------
class TestSignatureValidation(unittest.TestCase):
    def test_injected_validator_is_used(self):
        self.assertTrue(tw.validate_twilio_signature(
            "tok", "https://example.test/twilio/voice", {"a": "1"}, "sig",
            validator=lambda u, p, s: s == "sig"))
        self.assertFalse(tw.validate_twilio_signature(
            "tok", "https://example.test/twilio/voice", {"a": "1"}, "sig",
            validator=lambda u, p, s: False))

    def test_missing_token_or_signature_fails(self):
        self.assertFalse(tw.validate_twilio_signature(
            "", "https://example.test/x", {}, "sig"))
        self.assertFalse(tw.validate_twilio_signature(
            "tok", "https://example.test/x", {}, ""))

    def test_no_twilio_library_fails_closed(self):
        # The sandbox has no twilio package installed; validation must
        # fail closed rather than accept an unsigned webhook.
        with mock.patch.dict("sys.modules", {"twilio": None,
                                             "twilio.request_validator": None}):
            self.assertFalse(tw.validate_twilio_signature(
                "tok", "https://example.test/x", {}, "sig"))


# ---------------------------------------------------------------------------
# Outbound dialling (fake client — never a real call)
# ---------------------------------------------------------------------------
class TestOutboundDialling(unittest.TestCase):
    def test_place_call_dials_fake_client(self):
        client = _fake_client()
        res = client.place_call("+923001234567", "Hello, this is MBA Jinn.")
        self.assertTrue(res["ok"])
        self.assertEqual(res["call_sid"], "CA_fake123")
        self.assertEqual(res["to"], "+923001234567")
        created = client._client.calls.created
        self.assertEqual(len(created), 1)
        self.assertEqual(created[0]["to"], "+923001234567")
        self.assertEqual(created[0]["from_"], "+15551234567")
        self.assertIn("Hello, this is MBA Jinn.", created[0]["twiml"])

    def test_place_call_not_configured(self):
        client = tw.TwilioVoiceClient(config={}, client=_FakeTwilioClient())
        with mock.patch.dict(os.environ, {}, clear=False):
            for var in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN",
                        "TWILIO_PHONE_NUMBER"):
                os.environ.pop(var, None)
            with self.assertRaises(RuntimeError):
                client.place_call("+923001234567", "Hello.")

    def test_place_call_emergency_never_dials(self):
        client = _fake_client()
        with self.assertRaises(ValueError):
            client.place_call("911", "Hello.")
        self.assertEqual(client._client.calls.created, [])

    def test_place_call_needs_message_or_webhook(self):
        client = tw.TwilioVoiceClient(
            account_sid="AC_fake", auth_token="tok_fake",
            from_number="+15551234567", client=_FakeTwilioClient())
        with self.assertRaises(ValueError):
            client.place_call("+923001234567", "")


# ---------------------------------------------------------------------------
# Inbound Gather turns
# ---------------------------------------------------------------------------
class TestGatherTurns(unittest.TestCase):
    def test_gather_brain_reply(self):
        client = _fake_client()
        xml = client.handle_gather("what time is it",
                                   brain_fn=lambda t: "It is three o'clock.",
                                   from_number="+923001234567",
                                   call_sid="CA_x")
        self.assertIn("three o'clock", xml)
        self.assertIn("<Gather", xml)

    def test_gather_end_word_hangs_up(self):
        client = _fake_client()
        xml = client.handle_gather("goodbye, thanks",
                                   brain_fn=lambda t: "never reached")
        self.assertIn("<Hangup", xml)

    def test_gather_empty_speech_asks_again(self):
        client = _fake_client()
        xml = client.handle_gather("", brain_fn=lambda t: "x")
        self.assertIn("did not catch", xml)


# ---------------------------------------------------------------------------
# Call log (transcripts gated)
# ---------------------------------------------------------------------------
class TestCallLog(unittest.TestCase):
    def test_record_and_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = tw.CallLog(path=os.path.join(tmp, "calls.jsonl"))
            log.record(direction="outbound", to="+923001234567",
                       status="initiated", call_sid="CA_1",
                       outcome="Dialled.")
            log.record(direction="inbound", from_="+92300999999",
                       status="completed", call_sid="CA_2", duration_s=42.0,
                       outcome="Done.")
            calls = log.list_calls(limit=10)
            self.assertEqual(len(calls), 2)
            self.assertEqual(calls[0]["call_sid"], "CA_2")  # newest first
            self.assertEqual(calls[0]["duration_s"], 42.0)

    def test_transcript_dropped_by_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = tw.CallLog(path=os.path.join(tmp, "calls.jsonl"))
            entry = log.record(direction="inbound", status="completed",
                               transcript="secret words here")
            self.assertNotIn("transcript", entry)

    def test_transcript_kept_only_when_enabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = tw.CallLog(path=os.path.join(tmp, "calls.jsonl"),
                             log_transcripts=True)
            entry = log.record(direction="inbound", status="completed",
                               transcript="hello world")
            self.assertEqual(entry.get("transcript"), "hello world")


# ---------------------------------------------------------------------------
# Approval gate: HUD request + card approve/reject
# ---------------------------------------------------------------------------
class TestApprovalGate(unittest.TestCase):
    def setUp(self):
        _drain_cards()

    def tearDown(self):
        _drain_cards()

    def _manager(self):
        mgr = policy_mod.PilotTaskManager()
        mgr.note_hud_poll()
        return mgr

    def test_approved_call_dials_fake_caller(self):
        mgr = self._manager()
        dialled = []

        def caller(to, message):
            dialled.append((to, message))
            return {"ok": True, "call_sid": "CA_fake123"}

        result = {}

        def run():
            result.update(request_phone_call(
                to="03001234567", message="Hello, this is MBA Jinn.",
                caller=caller, manager=mgr, timeout_s=10.0))

        th = threading.Thread(target=run, daemon=True)
        th.start()
        self.assertTrue(_answer_first_pending(mgr, True))
        th.join(timeout=12)
        self.assertTrue(result.get("ok"))
        self.assertEqual(dialled, [("+923001234567", "Hello, this is MBA Jinn.")])

    def test_denied_call_never_dials(self):
        mgr = self._manager()
        dialled = []

        def caller(to, message):
            dialled.append((to, message))
            return {"ok": True}

        result = {}

        def run():
            result.update(request_phone_call(
                to="+923001234567", message="Hello.",
                caller=caller, manager=mgr, timeout_s=10.0))

        th = threading.Thread(target=run, daemon=True)
        th.start()
        self.assertTrue(_answer_first_pending(mgr, False))
        th.join(timeout=12)
        self.assertFalse(result.get("ok"))
        self.assertEqual(dialled, [], "denied call must never dial")

    def test_emergency_refused_before_any_card(self):
        mgr = self._manager()
        res = request_phone_call(to="911", message="Hello.",
                                 caller=lambda *a: {"ok": True},
                                 manager=mgr, timeout_s=2.0)
        self.assertFalse(res["ok"])
        self.assertEqual(res["status"], "refused")
        self.assertIn("Emergency", res["error"])

    def test_card_approve_dials_via_mocked_client(self):
        card = cards_mod.emit_phone_call_card(to="+923001234567",
                                              message="Hello, this is MBA Jinn.")
        fake = _FakeTwilioClient()
        with mock.patch.object(tw, "TwilioVoiceClient") as mock_cls:
            instance = mock.Mock()
            instance.place_call.return_value = {"ok": True, "call_sid": "CA_fake123"}
            mock_cls.return_value = instance
            res = cards_mod.approve_and_execute_card(card["id"])
        self.assertTrue(res["ok"])
        instance.place_call.assert_called_once_with("+923001234567",
                                                   "Hello, this is MBA Jinn.")
        self.assertEqual(res["card"]["status"], "sent")

    def test_card_reject_never_dials(self):
        card = cards_mod.emit_phone_call_card(to="+923001234567",
                                              message="Hello.")
        with mock.patch.object(tw, "TwilioVoiceClient") as mock_cls:
            res = cards_mod.reject_card(card["id"], "No.")
        self.assertTrue(res["ok"])
        self.assertEqual(res["card"]["status"], "rejected")
        mock_cls.assert_not_called()

    def test_harness_phone_call_command_validates(self):
        ok, cmd = validate_command({"type": "phone_call", "to": "+923001234567"})
        self.assertTrue(ok)
        self.assertEqual(cmd["type"], "phone_call")
        ok, err = validate_command({"type": "phone_call"})
        self.assertFalse(ok)
        self.assertIn("to", err["error"])


# ---------------------------------------------------------------------------
# Skill: never dials directly
# ---------------------------------------------------------------------------
class TestPhoneCallSkill(unittest.TestCase):
    def setUp(self):
        _drain_cards()

    def tearDown(self):
        _drain_cards()

    def test_call_action_creates_card_not_a_dial(self):
        with mock.patch.dict(os.environ, {
                "TWILIO_ACCOUNT_SID": "AC_fake",
                "TWILIO_AUTH_TOKEN": "tok_fake",
                "TWILIO_PHONE_NUMBER": "+15551234567"}, clear=False):
            out = phone_skill._run({"action": "call", "to": "03001234567",
                                    "message": "Hello, this is MBA Jinn."})
        self.assertIn("APPROVAL_REQUIRED", out)
        self.assertIn("+923001234567", out)
        self.assertNotIn("Dialled", out)

    def test_call_action_emergency_refused(self):
        out = phone_skill._run({"action": "call", "to": "911"})
        self.assertIn("refused", out.lower())
        self.assertIn("Emergency", out)

    def test_call_action_not_configured(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            for var in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN",
                        "TWILIO_PHONE_NUMBER"):
                os.environ.pop(var, None)
            out = phone_skill._run({"action": "call", "to": "+923001234567"})
        self.assertIn("NOT_CONFIGURED", out)

    def test_status_and_history(self):
        with mock.patch.dict(os.environ, {
                "TWILIO_ACCOUNT_SID": "AC_fake",
                "TWILIO_AUTH_TOKEN": "tok_fake",
                "TWILIO_PHONE_NUMBER": "+15551234567"}, clear=False):
            out = phone_skill._run({"action": "status"})
        self.assertIn("configured", out)
        out = phone_skill._run({"action": "history", "limit": 5})
        self.assertIn("call", out.lower())

    def test_help_lists_actions(self):
        out = phone_skill._run({"action": "help"})
        self.assertIn("call", out)
        self.assertIn("APPROVAL", out)


if __name__ == "__main__":
    unittest.main()
