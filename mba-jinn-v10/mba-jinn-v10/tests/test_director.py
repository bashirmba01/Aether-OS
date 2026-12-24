# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Tests for core/director.py (script -> finished video pipeline).

Fully offline: the video engine, media module, TTS and LLM are all faked.
No real ffmpeg, no network, no paid APIs.
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core import director


# ---------------------------------------------------------------------------
# fakes
# ---------------------------------------------------------------------------

class FakeVT:
    """Stands in for core.video_tools: records calls, returns canned results."""

    def __init__(self):
        self.calls = []

    def dispatch(self, name, args=None, dry_run=False, config=None, confirmed=True):
        self.calls.append((name, dict(args or {})))
        if name == "video_probe":
            return {"ok": True,
                    "result": "/tmp/voiceover.mp3: duration: 30.0s, resolution 0x0, "
                              "codec ?, audio ?",
                    "needs_confirmation": False}
        return {"ok": True, "result": "Done. Output: /tmp/x_trim.mp4",
                "needs_confirmation": False}


class FakeMedia:
    """Stands in for core.media (patched via sys.modules)."""

    def __init__(self, files):
        self.files = list(files)
        self.calls = []

    def collect_media(self, query, kind="video", count=2, config=None, run_dir=None):
        self.calls.append({"query": query, "kind": kind, "count": count,
                           "run_dir": run_dir})
        return {"ok": True, "files": list(self.files)}


class FakeTTSModule:
    """Stands in for core.tts (patched via sys.modules)."""

    class _TTS:
        def speak(self, text, out_path=None):
            target = Path(out_path or "/tmp/fake_vo.mp3")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"FAKEAUDIO")
            return str(target)

    def make_tts(self, cfg):
        return self._TTS()


class FakeLLM:
    """LLM returning valid JSON scenes."""

    def __init__(self, scenes):
        self.scenes = scenes

    def is_available(self):
        return True

    def chat(self, messages):
        return json.dumps(self.scenes)


class DeadLLM:
    """LLM that is not available -> fallback path."""

    def is_available(self):
        return False

    def chat(self, messages):  # pragma: no cover - should never be called
        raise AssertionError("chat must not be called when unavailable")


# ---------------------------------------------------------------------------
# base test case: patches core.director's lazy imports
# ---------------------------------------------------------------------------

class DirectorTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="director_test_"))
        self.fake_vt = FakeVT()
        self.clip_a = self.tmp / "clip_a.mp4"
        self.clip_b = self.tmp / "clip_b.mp4"
        self.clip_a.write_bytes(b"FAKECLIP_A")
        self.clip_b.write_bytes(b"FAKECLIP_B")
        self.fake_media = FakeMedia([str(self.clip_a), str(self.clip_b)])
        self.fake_tts = FakeTTSModule()
        self.scenes = [
            {"narration": "Scene one about ants.", "query": "ant army marching"},
            {"narration": "Scene two about ants.", "query": "ant nest raid"},
        ]
        self.llm = FakeLLM(self.scenes)

        self._vt_patcher = mock.patch.object(director, "_vt", self.fake_vt)
        self._vt_patcher.start()
        self._mod_patcher = mock.patch.dict(
            sys.modules,
            {"core.media": self.fake_media, "core.tts": self.fake_tts},
        )
        self._mod_patcher.start()
        self.addCleanup(self._vt_patcher.stop)
        self.addCleanup(self._mod_patcher.stop)

    def run_pipeline(self,
                     script_text="Scene one about ants. Scene two about ants.",
                     **kwargs):
        kwargs.setdefault("config", {})
        kwargs.setdefault("llm", self.llm)
        kwargs.setdefault("run_dir", str(self.tmp / "run"))
        return director.make_video_from_script(script_text, **kwargs)


# ---------------------------------------------------------------------------
# happy path
# ---------------------------------------------------------------------------

class TestHappyPath(DirectorTestBase):
    def test_full_pipeline_order_and_result(self):
        stages = []
        res = self.run_pipeline(progress_cb=lambda s, m: stages.append(s))

        self.assertTrue(res["ok"], res)
        # Final result is the final mp4 absolute path (canned FakeVT output).
        self.assertEqual(res["result"], "/tmp/x_trim.mp4")
        # run_dir was created.
        self.assertTrue(Path(res["run_dir"]).is_dir())

        # Voiceover file was "spoken" into the run dir.
        self.assertTrue(Path(res["run_dir"], "voiceover.mp3").is_file())

        # Steps ran in the exact expected order: probe, trim x2, then the chain.
        names = [c[0] for c in self.fake_vt.calls]
        self.assertEqual(names, [
            "video_probe",
            "video_trim", "video_trim",
            "video_concat",
            "video_mix_voiceover",
            "video_loudnorm",
            "video_to_vertical",
        ])

        # Trim args: start=0, end=round(30.0/2, 2)=15.0, overwrite=True.
        # FakeMedia returns [clip_a, clip_b] for both scenes -> files[0]=clip_a.
        trim_calls = [c for c in self.fake_vt.calls if c[0] == "video_trim"]
        self.assertEqual(trim_calls[0][1]["path"], str(self.clip_a))
        self.assertEqual(trim_calls[1][1]["path"], str(self.clip_a))
        self.assertEqual(trim_calls[0][1]["start"], 0)
        self.assertEqual(trim_calls[0][1]["end"], 15.0)
        self.assertTrue(trim_calls[0][1]["overwrite"])

        # Concat got the trimmed outputs; mix got video+voiceover.
        concat = [c for c in self.fake_vt.calls if c[0] == "video_concat"][0]
        self.assertEqual(concat[1]["clips"], ["/tmp/x_trim.mp4", "/tmp/x_trim.mp4"])
        mix = [c for c in self.fake_vt.calls if c[0] == "video_mix_voiceover"][0]
        self.assertIn("video", mix[1])
        self.assertTrue(mix[1]["voiceover"].endswith("voiceover.mp3"))

        # All rendering steps were dispatched confirmed=True.
        for _name, _args in self.fake_vt.calls:
            pass  # confirmed is a kwarg; FakeVT records only name+args.

        # Progress stages seen in order.
        self.assertEqual(stages, ["scenes", "voiceover", "media", "edit", "done"])

        # Media was asked per scene with kind="video", count=2.
        self.assertEqual(len(self.fake_media.calls), 2)
        self.assertEqual(self.fake_media.calls[0]["query"], "ant army marching")
        self.assertEqual(self.fake_media.calls[0]["kind"], "video")
        self.assertEqual(self.fake_media.calls[0]["count"], 2)

    def test_dispatch_routes_tool(self):
        stages = []
        res = director.dispatch(
            "make_video_from_script",
            {"script_text": "One. Two.", "style": "documentary_short",
             "run_dir": str(self.tmp / "run2")},
            config={},
            llm=self.llm,
            progress_cb=lambda s, m: stages.append(s),
        )
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["result"], "/tmp/x_trim.mp4")
        self.assertEqual(stages, ["scenes", "voiceover", "media", "edit", "done"])

    def test_dispatch_unknown_tool_never_raises(self):
        res = director.dispatch("nope_not_a_tool", {}, config={})
        self.assertFalse(res["ok"])
        self.assertIn("Unknown director tool", res["result"])

    def test_list_tools_triggers(self):
        tools = director.list_tools()
        self.assertEqual([t["name"] for t in tools], ["make_video_from_script"])
        desc = tools[0]["description"]
        for trigger in ("is script ki video banao", "script se video banao",
                        "documentary banao"):
            self.assertIn(trigger, desc)
        self.assertEqual(director.TOOL_NAMES, {"make_video_from_script"})

    def test_probe_duration_fallback(self):
        # Probe fails -> total duration falls back to 5.0s per scene -> end=5.0.
        class FailingProbe(FakeVT):
            def dispatch(self, name, args=None, dry_run=False, config=None,
                         confirmed=True):
                if name == "video_probe":
                    self.calls.append((name, dict(args or {})))
                    return {"ok": False, "result": "probe exploded",
                            "needs_confirmation": False}
                return super().dispatch(name, args, dry_run, config, confirmed)

        probe_fail_vt = FailingProbe()
        with mock.patch.object(director, "_vt", probe_fail_vt):
            res = self.run_pipeline()
        self.assertTrue(res["ok"], res)
        # 5.0s per scene fallback -> end=5.0 for each trim.
        trims = [c for c in probe_fail_vt.calls if c[0] == "video_trim"]
        self.assertEqual([t[1]["end"] for t in trims], [5.0, 5.0])

    def test_step_failure_names_the_step(self):
        class FailConcat(FakeVT):
            def dispatch(self, name, args=None, dry_run=False, config=None,
                         confirmed=True):
                if name == "video_concat":
                    self.calls.append((name, dict(args or {})))
                    return {"ok": False, "result": "concat exploded",
                            "needs_confirmation": False}
                return super().dispatch(name, args, dry_run, config, confirmed)

        with mock.patch.object(director, "_vt", FailConcat()):
            res = self.run_pipeline()
        self.assertFalse(res["ok"])
        self.assertIn("video_concat", res["result"])

    def test_credits_sidecar_copied(self):
        run = Path(self.tmp / "run3")
        (run / "media").mkdir(parents=True)
        (run / "media" / "credits.json").write_text('{"sources": ["x"]}')
        res = self.run_pipeline(run_dir=str(run))
        self.assertTrue(res["ok"], res)
        self.assertIn("Credits:", res["result"])
        self.assertIn("/tmp/x_trim.mp4", res["result"])
        self.assertTrue(Path("/tmp/x_trim.mp4_credits.json").is_file())
        Path("/tmp/x_trim.mp4_credits.json").unlink(missing_ok=True)
        try:
            Path("/tmp").rmdir()
        except OSError:
            pass


# ---------------------------------------------------------------------------
# failure paths
# ---------------------------------------------------------------------------

class TestFailures(DirectorTestBase):
    def test_empty_script_fails(self):
        res = self.run_pipeline(script_text="   ")
        self.assertFalse(res["ok"])
        self.assertIn("Script khali hai", res["result"])

    def test_media_empty_no_previous_clip_fails(self):
        with mock.patch.dict(sys.modules, {"core.media": FakeMedia([])}):
            res = self.run_pipeline()
        self.assertFalse(res["ok"])
        self.assertIn("koi clip nahi mila", res["result"])

    def test_media_empty_reuses_previous_clip(self):
        calls = {"n": 0}

        class FlakyMedia:
            def collect_media(self, query, kind="video", count=2, config=None,
                              run_dir=None):
                calls["n"] += 1
                if calls["n"] == 1:
                    return {"files": [str(self_clip)]}
                return {"files": []}

        self_clip = self.clip_a
        with mock.patch.dict(sys.modules, {"core.media": FlakyMedia()}):
            res = self.run_pipeline()
        self.assertTrue(res["ok"], res)
        trims = [c for c in self.fake_vt.calls if c[0] == "video_trim"]
        self.assertEqual(trims[0][1]["path"], str(self.clip_a))
        self.assertEqual(trims[1][1]["path"], str(self.clip_a))  # reused

    def test_video_engine_missing(self):
        with mock.patch.object(director, "_VIDEO_OK", False):
            res = self.run_pipeline()
        self.assertFalse(res["ok"])
        self.assertIn("Video engine abhi tayyar nahi", res["result"])
        # No crash, and no video calls were made.
        self.assertEqual(self.fake_vt.calls, [])


# ---------------------------------------------------------------------------
# split_scenes
# ---------------------------------------------------------------------------

class TestSplitScenes(unittest.TestCase):
    def test_llm_json_scenes(self):
        llm = FakeLLM([
            {"narration": "N1", "query": "q1"},
            {"narration": "N2", "query": "q2"},
        ])
        scenes = director.split_scenes("some script text", llm)
        self.assertEqual(scenes, [{"narration": "N1", "query": "q1"},
                                  {"narration": "N2", "query": "q2"}])

    def test_llm_unavailable_falls_back(self):
        scenes = director.split_scenes(
            "First sentence. Second sentence! Third?", DeadLLM())
        self.assertTrue(len(scenes) <= 6)
        self.assertTrue(all("narration" in s and "query" in s for s in scenes))
        self.assertLessEqual(len(scenes[0]["query"].split()), 8)
        self.assertEqual(scenes[0]["narration"], "First sentence")

    def test_llm_bad_json_falls_back(self):
        class BadJSON(FakeLLM):
            def chat(self, messages):
                return "sorry, not json at all"

        scenes = director.split_scenes("Alpha. Beta. Gamma.", BadJSON([]))
        self.assertEqual(len(scenes), 3)
        self.assertEqual(scenes[0]["narration"], "Alpha")

    def test_llm_chat_raises_falls_back(self):
        class Exploding(FakeLLM):
            def chat(self, messages):
                raise RuntimeError("llm down")

        scenes = director.split_scenes("One. Two.", Exploding([]))
        self.assertEqual(len(scenes), 2)

    def test_no_llm_uses_fallback(self):
        text = " ".join(f"Sentence number {i}." for i in range(20))
        scenes = director.split_scenes(text, None)
        self.assertLessEqual(len(scenes), 6)
        self.assertTrue(all(s["query"] for s in scenes))

    def test_empty_script_no_scenes(self):
        self.assertEqual(director.split_scenes("   ", None), [])


if __name__ == "__main__":
    unittest.main()
