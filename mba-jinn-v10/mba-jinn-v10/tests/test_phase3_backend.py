"""Phase 3 backend tests: emotion, PC context, camera vision, voice
pipeline, WhatsApp approval flow (incl. YES/NO) + voice notes, mobile
token gate.

No live API calls, no credentials, no camera, no microphone, no network.
All external services are faked/injected.
"""

import base64
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import vision as vision_mod  # noqa: E402
from core.emotion import EMOTIONS, EmotionState, derive_emotion, palette  # noqa: E402
from core.pc_context import PCContext  # noqa: E402
from core.voice_pipeline import VoicePipeline  # noqa: E402

# 1x1 transparent PNG (real bytes, no network, no key needed).
_TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8Xw8AAwMCAO+ip1sAAAAASUVORK5CYII=")


# ---------------------------------------------------------------------------
# Emotion
# ---------------------------------------------------------------------------
class TestEmotion(unittest.TestCase):
    def test_all_seven_emotions_have_palette(self):
        for name in ("happy", "calm", "alert", "thinking", "listening",
                     "speaking", "error"):
            spec = palette(name)
            self.assertEqual(spec["emotion"], name)
            self.assertTrue(spec["colour"].startswith("#"))
            self.assertIn("motion_speed", spec)
            self.assertIn("tone", spec)
            self.assertIn("pace", spec)
            self.assertIn("rate", spec)
        self.assertEqual(len(EMOTIONS), 7)

    def test_unknown_emotion_falls_back_to_calm(self):
        self.assertEqual(palette("ecstatic")["emotion"], "calm")

    def test_auto_derivation_priority(self):
        self.assertEqual(derive_emotion(task_state="thinking"), "thinking")
        self.assertEqual(derive_emotion(task_state="awaiting_approval"), "alert")
        self.assertEqual(derive_emotion(task_state="done"), "happy")
        self.assertEqual(derive_emotion(task_state="error"), "error")
        self.assertEqual(derive_emotion(voice_state="listening"), "listening")
        self.assertEqual(derive_emotion(voice_state="speaking"), "speaking")
        # Error beats everything; alert beats thinking.
        self.assertEqual(derive_emotion(task_state="error", voice_state="speaking"), "error")
        self.assertEqual(derive_emotion(task_state="thinking", voice_state="listening"), "thinking")
        self.assertEqual(derive_emotion(), "calm")
        self.assertEqual(derive_emotion(default="happy"), "happy")

    def test_state_transitions_and_event(self):
        st = EmotionState({})
        self.assertEqual(st.current, "calm")
        ev = st.derive(task_state="thinking")
        self.assertEqual(st.current, "thinking")
        self.assertEqual(ev["type"], "emotion")
        self.assertEqual(ev["emotion"], "thinking")
        self.assertEqual(ev["colour"], EMOTIONS["thinking"]["colour"])
        ev = st.derive(task_state="awaiting_approval")
        self.assertEqual(st.current, "alert")
        ev = st.derive(task_state="done")
        self.assertEqual(st.current, "happy")
        ev = st.derive(task_state="error")
        self.assertEqual(st.current, "error")

    def test_explicit_set_and_auto_off(self):
        st = EmotionState({"emotion": {"default": "calm", "auto": False}})
        st.set_emotion("happy", source="user")
        self.assertEqual(st.current, "happy")
        st.derive(task_state="thinking")  # auto off: user choice stays
        self.assertEqual(st.current, "happy")
        with self.assertRaises(ValueError):
            st.set_emotion("ecstatic")

    def test_voice_hints_follow_emotion(self):
        st = EmotionState({})
        st.set_emotion("error")
        hints = st.voice_hints()
        self.assertEqual(hints["emotion"], "error")
        self.assertLess(hints["rate"], 1.0)  # error speaks slower/clearer


# ---------------------------------------------------------------------------
# PC context
# ---------------------------------------------------------------------------
class TestPCContext(unittest.TestCase):
    def _tree(self, tmp):
        from pathlib import Path
        base = Path(tmp) / "Docs"
        (base / "Reports").mkdir(parents=True)
        (base / ".git").mkdir()
        (base / "node_modules" / "pkg").mkdir(parents=True)
        (base / "__pycache__").mkdir()
        (base / "notes.txt").write_text("hello")
        (base / "Reports" / "q1.md").write_text("q1")
        (base / "data.db").write_text("db")
        (base / "my-secret-key.txt").write_text("x")
        (base / ".git" / "config").write_text("x")
        (base / "node_modules" / "pkg" / "index.js").write_text("x")

    def test_off_by_default(self):
        pc = PCContext({})
        self.assertFalse(pc.enabled)
        self.assertEqual(pc.scan(), {"folders": [], "files": [], "roots": []})
        self.assertEqual(pc.context_summary(), "")
        self.assertEqual(pc.jinn_uris(), ["jinn://pc/folders", "jinn://pc/open_apps",
                                          "jinn://pc/current_work"])

    def test_roots_only_and_ignore_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._tree(tmp)
            cfg = {"pc_context": {"enabled": True, "roots": [os.path.join(tmp, "Docs")]}}
            pc = PCContext(cfg)
            idx = pc.scan()
            names = [os.path.basename(p) for p in idx["files"]]
            self.assertIn("notes.txt", names)
            self.assertIn("q1.md", names)
            self.assertNotIn("data.db", names)          # .db ignored
            self.assertNotIn("my-secret-key.txt", names)  # secret-looking ignored
            self.assertNotIn("index.js", names)         # node_modules ignored
            self.assertNotIn("config", names)           # .git ignored
            folders = [os.path.basename(p) for p in idx["folders"]]
            self.assertIn("Reports", folders)
            self.assertNotIn(".git", folders)
            self.assertNotIn("node_modules", folders)
            self.assertNotIn("__pycache__", folders)

    def test_never_indexes_whole_disk_by_default(self):
        # Enabled but no roots -> nothing is walked.
        pc = PCContext({"pc_context": {"enabled": True, "roots": []}})
        self.assertEqual(pc.scan()["files"], [])

    def test_open_apps_graceful_and_current_work(self):
        pc = PCContext({"pc_context": {"enabled": True, "roots": []}},
                       window_fn=lambda: {"app": "chrome.exe", "title": "Docs"})
        self.assertEqual(pc.refresh_open_apps(),
                         [{"app": "chrome.exe", "title": "Docs"}])
        pc.note_work("Writing the Mosasaurus script")
        res = pc.resolve_jinn_uri("jinn://pc/current_work")
        self.assertEqual(res["current_work"], "Writing the Mosasaurus script")
        self.assertIn("Mosasaurus", pc.context_summary())
        self.assertIsNone(pc.resolve_jinn_uri("jinn://pc/nope"))

    def test_open_apps_degrades_on_linux(self):
        pc = PCContext({"pc_context": {"enabled": True, "roots": []}},
                       window_fn=lambda: None)
        self.assertEqual(pc.refresh_open_apps(), [])


# ---------------------------------------------------------------------------
# Vision: describe_image + camera_capture (fake backend, no network)
# ---------------------------------------------------------------------------
class TestVisionPhase3(unittest.TestCase):
    def setUp(self):
        self._ask = vision_mod._ask_vision

    def tearDown(self):
        vision_mod._ask_vision = self._ask

    def test_describe_image_bytes_with_fake_backend(self):
        vision_mod._ask_vision = lambda prompt, img, cfg, max_tokens=500: (
            "A small test image. " + ("Question seen." if "error" in prompt else ""))
        out = vision_mod.describe_image(_TINY_PNG, "what error is shown?")
        self.assertIn("test image", out)

    def test_describe_image_from_file(self):
        vision_mod._ask_vision = lambda prompt, img, cfg, max_tokens=500: "File image described."
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as fh:
            fh.write(_TINY_PNG)
            path = fh.name
        try:
            self.assertIn("described", vision_mod.describe_image(path))
        finally:
            os.remove(path)

    def test_describe_image_missing_file_is_a_message_not_a_crash(self):
        out = vision_mod.describe_image("/tmp/does-not-exist-jinn.png")
        self.assertIn("not found", out.lower())

    def test_describe_image_not_configured_is_clean(self):
        out = vision_mod.describe_image(_TINY_PNG, config={"vision": {"provider": "openai"}})
        self.assertIn("key", out.lower())

    def test_camera_capture_only_via_explicit_call(self):
        # Injectable capture_fn: the ONLY way the camera runs in tests.
        vision_mod._ask_vision = lambda prompt, img, cfg, max_tokens=500: "A camera frame: a desk."
        out = vision_mod.describe_camera_frame(
            "what is on the desk?", capture_fn=lambda: _TINY_PNG)
        self.assertIn("desk", out)

    def test_camera_capture_without_opencv_is_a_clear_error(self):
        with mock.patch.dict("sys.modules", {"cv2": None}):
            # cv2 import of None raises ImportError inside the function.
            with self.assertRaises(RuntimeError):
                vision_mod.camera_capture()


# ---------------------------------------------------------------------------
# Voice pipeline (fakes only)
# ---------------------------------------------------------------------------
class _FakeWake:
    def __init__(self):
        self.waited = 0

    def wait(self, timeout=None):
        self.waited += 1
        return True


class _FakeSTT:
    def __init__(self, text="what time is it"):
        self.text = text
        self.listened = 0

    def listen(self, seconds=5.0):
        self.listened += 1
        return self.text


class _FakeTTS:
    def __init__(self):
        self.spoken = []

    def speak(self, text, out_path=None):
        self.spoken.append(text)
        return out_path or "/tmp/fake.wav"


class TestVoicePipeline(unittest.TestCase):
    def _pipe(self, **kw):
        stt = kw.pop("stt", _FakeSTT())
        tts = kw.pop("tts", _FakeTTS())
        brain = kw.pop("brain", lambda t: f"Reply to: {t}")
        states = []
        return VoicePipeline({}, wake=_FakeWake(), stt=stt, tts=tts, brain=brain,
                             on_state=lambda s, d: states.append(s)), states, stt, tts

    def test_full_turn_states(self):
        pipe, states, stt, tts = self._pipe()
        res = pipe.run_turn()
        self.assertTrue(res["ok"])
        self.assertEqual(res["transcript"], "what time is it")
        self.assertIn("Reply to", res["reply"])
        self.assertEqual(stt.listened, 1)
        self.assertEqual(tts.spoken, ["Reply to: what time is it"])
        for want in ("listening", "thinking", "speaking", "idle"):
            self.assertIn(want, states)
        self.assertEqual(pipe.state, "idle")

    def test_turn_with_given_text_skips_listening(self):
        pipe, states, stt, tts = self._pipe()
        res = pipe.run_turn(text="hello jinn")
        self.assertEqual(res["transcript"], "hello jinn")
        self.assertEqual(stt.listened, 0)
        self.assertNotIn("listening", states)

    def test_brain_error_is_reported_not_raised(self):
        pipe, states, _, _ = self._pipe(brain=lambda t: (_ for _ in ()).throw(RuntimeError("brain down")))
        res = pipe.run_turn(text="hi")
        self.assertFalse(res["ok"])
        self.assertEqual(res["state"], "error")
        self.assertIn("brain down", res["error"])

    def test_listening_loop_waits_for_wake(self):
        pipe, states, _, _ = self._pipe()
        results = pipe.run_listening_loop(max_turns=2, wake_timeout=5)
        self.assertEqual(len(results), 2)
        self.assertTrue(all(r["ok"] for r in results))

    def test_emotion_follows_pipeline_states(self):
        emo = EmotionState({})
        pipe = VoicePipeline({}, wake=_FakeWake(), stt=_FakeSTT(), tts=_FakeTTS(),
                             brain=lambda t: "ok", emotion=emo)
        pipe.listen_once()
        self.assertEqual(emo.current, "listening")
        pipe.think("hi")
        self.assertEqual(emo.current, "thinking")


# ---------------------------------------------------------------------------
# WhatsApp approval flow (incl. YES/NO) + voice notes
# ---------------------------------------------------------------------------
class TestWhatsAppApproval(unittest.TestCase):
    def setUp(self):
        from core import action_cards as cards_mod
        from core import hud_actions as hud
        self.cards_mod = cards_mod
        self.hud = hud
        self.sent = []

    def _sender(self, to, text):
        self.sent.append((to, text))
        return {"ok": True}

    def _pending_card(self):
        return self.cards_mod.emit_whatsapp_card(contact="923001234567",
                                                 message="Test send — approve?")

    def _patch_cloud_send(self):
        """Make approve_and_execute_card's Cloud API path record a send."""
        from core import whatsapp_cloud as cloud_mod
        calls = []

        def fake_send(self, to, message):
            calls.append((to, message))
            return {"ok": True, "via": "whatsapp_cloud", "to": to}

        p1 = mock.patch.object(cloud_mod, "cloud_configured", return_value=True)
        p2 = mock.patch.object(cloud_mod.WhatsAppCloudClient, "send_text", fake_send)
        p1.start()
        p2.start()
        self.addCleanup(p1.stop)
        self.addCleanup(p2.stop)
        return calls

    def test_parse_yes_no(self):
        self.assertTrue(self.hud.parse_whatsapp_approval_reply("YES"))
        self.assertTrue(self.hud.parse_whatsapp_approval_reply("yes please send it"))
        self.assertTrue(self.hud.parse_whatsapp_approval_reply("haan"))
        self.assertFalse(self.hud.parse_whatsapp_approval_reply("NO"))
        self.assertFalse(self.hud.parse_whatsapp_approval_reply("nahi"))
        self.assertIsNone(self.hud.parse_whatsapp_approval_reply("what time is it"))
        self.assertIsNone(self.hud.parse_whatsapp_approval_reply(""))

    def test_yes_approves_and_executes(self):
        calls = self._patch_cloud_send()
        card = self._pending_card()
        res = self.hud.handle_whatsapp_incoming(
            "923001234567", "YES", sender=self._sender)
        self.assertEqual(res["status"], "approved")
        self.assertTrue(res["ok"])
        self.assertEqual(len(calls), 1)  # the card's send actually ran
        self.assertEqual(calls[0][1], "Test send — approve?")
        self.assertEqual(self.cards_mod.get_card_store().get_card(card["id"])["status"], "sent")

    def test_no_denies_and_never_executes(self):
        calls = self._patch_cloud_send()
        card = self._pending_card()
        res = self.hud.handle_whatsapp_incoming(
            "923001234567", "NO", sender=self._sender)
        self.assertEqual(res["status"], "denied")
        self.assertEqual(calls, [])  # nothing executed
        self.assertEqual(self.cards_mod.get_card_store().get_card(card["id"])["status"], "rejected")

    def test_yes_with_no_pending_card_executes_nothing(self):
        # The card store is process-global and other test files leave
        # waiting cards behind — drain them first so this test really
        # proves "no pending card -> nothing executes".
        while True:
            pending = self.hud.find_pending_approval_card()
            if pending is None:
                break
            self.cards_mod.reject_card(pending["id"], "test cleanup")
        res = self.hud.handle_whatsapp_incoming(
            "923001234567", "YES", sender=self._sender)
        self.assertEqual(res["status"], "no_pending_approval")
        self.assertFalse(res["ok"])

    def test_approver_allowlist_blocks_strangers(self):
        self._patch_cloud_send()
        card = self._pending_card()
        res = self.hud.handle_whatsapp_incoming(
            "923009999999", "YES", sender=self._sender,
            approvers={"923001234567"})
        self.assertEqual(res["status"], "not_authorized_approver")
        self.assertEqual(self.cards_mod.get_card_store().get_card(card["id"])["status"],
                         "waiting_approval")
        # The real approver can still approve it afterwards.
        res = self.hud.handle_whatsapp_incoming(
            "923001234567", "YES", sender=self._sender,
            approvers={"923001234567"})
        self.assertEqual(res["status"], "approved")

    def test_send_whatsapp_message_creates_card_only(self):
        res = self.hud.handle_whatsapp_incoming(
            "923001234567", "send whatsapp to 923007654321: hello there",
            sender=self._sender)
        self.assertEqual(res["status"], "waiting_approval")
        self.assertIn("YES", res["reply_text"])
        # Clean up: deny it so it does not leak into other tests.
        self.hud.handle_whatsapp_incoming("923001234567", "NO", sender=self._sender)

    def test_voice_note_voice_reply(self):
        class FakeClient:
            def __init__(self):
                self.audio_sent = []

            def download_media(self, media_id):
                assert media_id == "media-1"
                return b"fake-ogg-bytes"

            def send_audio(self, to, audio_bytes):
                self.audio_sent.append((to, audio_bytes))
                return {"ok": True, "via": "whatsapp_cloud"}

        class FakeSTTFile:
            def transcribe(self, path):
                assert path.endswith(".ogg")
                return "what time is it"

        class FakeTTSFile:
            def speak(self, text, out_path):
                with open(out_path, "wb") as fh:
                    fh.write(b"fake-wav-bytes")
                return out_path

        client = FakeClient()
        res = self.hud.handle_whatsapp_voice_note(
            "923001234567", "media-1", client=client, stt=FakeSTTFile(),
            brain=lambda t: "It is noon.", tts=FakeTTSFile(), sender=self._sender)
        self.assertTrue(res["ok"])
        self.assertEqual(res["transcript"], "what time is it")
        self.assertEqual(res["reply"], "It is noon.")
        self.assertEqual(res["via"], "voice")
        self.assertEqual(len(client.audio_sent), 1)

    def test_voice_note_text_fallback_without_tts(self):
        class FakeClient:
            def download_media(self, media_id):
                return b"fake-ogg-bytes"

        class FakeSTTFile:
            def transcribe(self, path):
                assert path.endswith(".ogg")
                return "hello"

        res = self.hud.handle_whatsapp_voice_note(
            "923001234567", "media-1", client=FakeClient(), stt=FakeSTTFile(),
            brain=lambda t: "hello back", tts=None, sender=self._sender)
        self.assertEqual(res["via"], "text_fallback")
        self.assertEqual(res["reply"], "hello back")
        self.assertEqual(self.sent[-1][1], "hello back")


# ---------------------------------------------------------------------------
# WhatsApp Cloud media helpers
# ---------------------------------------------------------------------------
class TestWhatsAppCloudMedia(unittest.TestCase):
    def test_parse_webhook_payload(self):
        from core.whatsapp_cloud import parse_webhook_payload
        payload = {"entry": [{"changes": [{"value": {"messages": [{
            "from": "923001234567", "id": "wamid.1", "timestamp": "123",
            "type": "audio", "audio": {"id": "media-9", "mime_type": "audio/ogg"},
        }]}}]}]}
        msg = parse_webhook_payload(payload)
        self.assertEqual(msg["from"], "923001234567")
        self.assertEqual(msg["type"], "audio")
        self.assertEqual(msg["media_id"], "media-9")
        self.assertIsNone(parse_webhook_payload({"entry": [{"changes": [{"value": {}}]}]}))
        self.assertIsNone(parse_webhook_payload("not a dict"))

    def test_download_media_two_step_with_fake_http(self):
        from core.whatsapp_cloud import WhatsAppCloudClient

        class Resp:
            def __init__(self, payload=None, content=b""):
                self._payload = payload or {}
                self.content = content

            def raise_for_status(self):
                return None

            def json(self):
                return self._payload

        calls = []

        def fake_get(url, headers=None, timeout=None):
            calls.append(url)
            if url.startswith("https://graph.facebook.com"):
                return Resp({"url": "https://example.com/dl/media-1"})
            return Resp(content=b"audio-bytes")

        client = WhatsAppCloudClient({}, http_post=lambda *a, **k: None,
                                     phone_number_id="123", token="tok")
        data = client.download_media("media-1", http_get=fake_get)
        self.assertEqual(data, b"audio-bytes")
        self.assertEqual(len(calls), 2)


# ---------------------------------------------------------------------------
# Mobile token gate (env-var rule, no server needed)
# ---------------------------------------------------------------------------
class TestMobileTokenRule(unittest.TestCase):
    def test_empty_token_means_disabled(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("MBA_JINN_MOBILE_TOKEN", None)
            import agent_server as srv
            self.assertEqual(srv._mobile_token(), "")

    def test_token_is_read_from_env(self):
        with mock.patch.dict(os.environ, {"MBA_JINN_MOBILE_TOKEN": "secret-token-123"}):
            import agent_server as srv
            self.assertEqual(srv._mobile_token(), "secret-token-123")


if __name__ == "__main__":
    unittest.main()
