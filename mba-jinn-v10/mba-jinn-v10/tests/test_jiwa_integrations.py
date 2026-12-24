import io
import random
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import desktop_pilot, hinglish_norm, instant_commands, motion_guard, safety_gate


def _make_jpeg(size=(320, 200), bg=(30, 40, 60), box=None, dot=None) -> bytes:
    im = Image.new("RGB", size, bg)
    draw = ImageDraw.Draw(im)
    if box:
        draw.rectangle(box, fill=(80, 180, 250))
    if dot:
        cx, cy = dot
        draw.ellipse((cx - 3, cy - 3, cx + 3, cy + 3), fill=(255, 80, 80))
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=92)
    return buf.getvalue()


class TestJiwaIntegrations(unittest.TestCase):
    def test_romanize_hinglish_and_instant_commands(self):
        out_yt = hinglish_norm.romanize_hinglish("ठीक है, यूट्यूब खोलो")
        self.assertIn("theek hai", out_yt)
        self.assertIn("YouTube kholo", out_yt)

        intent_yt = instant_commands.match_instant("यूट्यूब खोलो")
        self.assertIsNotNone(intent_yt)
        self.assertEqual(intent_yt.lines, ('open "https://www.youtube.com/"',))

        intent_num = instant_commands.match_instant("नंबर दिखाओ")
        self.assertIsNotNone(intent_num)
        self.assertEqual(intent_num.kind, "numbers")

        intent_clk = instant_commands.match_instant("3 pe click karo")
        self.assertIsNotNone(intent_clk)
        self.assertEqual(intent_clk.kind, "click_num")
        self.assertEqual(intent_clk.lines, ("click_num 3",))

    def test_human_pointer_path_curve_overshoot_and_clamping(self):
        rng = random.Random(42)
        path = motion_guard.human_pointer_path(
            (20, 20), (620, 420), bounds=(0, 0, 800, 600), rng=rng
        )
        self.assertGreater(len(path), 6)
        self.assertEqual((path[-1][0], path[-1][1]), (620, 420))
        for x, y, _ in path:
            self.assertTrue(0 <= x < 800)
            self.assertTrue(0 <= y < 600)

    def test_patch_matches_detects_shift_and_ignores_cursor_dot(self):
        base = _make_jpeg(box=(110, 80, 210, 120))
        with_cursor = _make_jpeg(box=(110, 80, 210, 120), dot=(160, 100))
        shifted = _make_jpeg(box=(20, 20, 100, 60))

        self.assertTrue(motion_guard.patch_matches(base, base, 160, 100))
        self.assertTrue(motion_guard.patch_matches(base, with_cursor, 160, 100))
        self.assertFalse(motion_guard.patch_matches(base, shifted, 160, 100))

    def test_layout_number_badges_avoids_overlaps(self):
        els = [
            {"n": i + 1, "role": "button", "name": f"Btn {i+1}", "rect": [40 + (i % 5) * 140, 40 + (i // 5) * 80, 90, 34]}
            for i in range(12)
        ]
        badges = motion_guard.layout_number_badges(els, 1280, 720)
        self.assertEqual(len(badges), 12)
        self.assertEqual([b["n"] for b in badges], list(range(1, 13)))
        self.assertEqual(badges[0]["element_n"], 1)

    def test_contextual_cost_gate_quotes_typed_message_and_allows_harmless_orders(self):
        gate = safety_gate.PilotSafetyGate()
        # Typed line accumulated in WhatsApp -> Return prompts with quoted text
        v1 = gate.finalize_ordered("type", {"text": "jaldi ghar aa jao"}, gate.assess("type", {"text": "jaldi ghar aa jao"}, 'type "jaldi ghar aa jao"', app_name="whatsapp", element={"role": "edit", "name": "Type a message"}))
        self.assertEqual(v1.action, "allow")

        v_send = gate.assess("press", {"keys": "return"}, "press return", app_name="whatsapp", element={"role": "edit", "name": "Type a message"})
        self.assertEqual(v_send.action, "confirm")
        self.assertIn("jaldi ghar aa jao", v_send.reason)

        # Harmless button "Orders" must NOT trigger contextual pay gate
        self.assertIsNone(safety_gate.classify_contextual_cost("el_press", {"n": 1}, element={"name": "Orders"}, app_name="chrome"))
        self.assertEqual(safety_gate.classify_contextual_cost("el_press", {"n": 2}, element={"name": "Pay Now"}, app_name="chrome"), "pay")

    def test_desktop_pilot_show_numbers_and_click_number(self):
        pilot = desktop_pilot.DesktopPilot()
        fake_worker = MagicMock()
        fake_worker.snapshot.return_value = {
            "ok": True,
            "target": {"process": "notepad", "title": "Notepad", "hwnd": 100, "rect": [0, 0, 1280, 720]},
            "elements": [
                {"n": 7, "role": "button", "name": "Bold", "rect": [120, 90, 60, 28], "center": [150, 104]},
            ],
        }
        fake_worker.act_element.return_value = {"ok": True, "via": "ax-press"}

        with patch("core.desktop_pilot.publish") as mock_pub:
            res_show = pilot.run_task("numbers dikhao", mode="background", worker=fake_worker)
        self.assertTrue(res_show["ok"])
        self.assertEqual(len(res_show["numbers"]), 1)
        self.assertEqual(res_show["numbers"][0]["n"], 1)
        pub_events = [c.args[0] for c in mock_pub.call_args_list]
        self.assertIn("target_preview", pub_events)

        res_click = pilot.run_task("click 1", mode="background", worker=fake_worker)
        self.assertTrue(res_click["ok"])
        self.assertIn("Bold", res_click["report"])

        res_expired = pilot.run_task("click 1", mode="background", worker=fake_worker)
        self.assertFalse(res_expired["ok"])


if __name__ == "__main__":
    unittest.main()
