# Tests for core/video.py (ffmpeg engine) — subprocess is mocked.
"""Every test here avoids running a real ffmpeg: ``subprocess.run`` is
patched with a fake that records the command line and returns canned
output. Real-ffmpeg coverage lives in tests/test_video_e2e.py."""
import json
import os
import tempfile
import unittest
from unittest import mock

from core import video
from core.video import VideoError


def _probe_json(duration=4.0, width=640, height=480, fps="30/1",
                vcodec="h264", acodec="aac"):
    """Fake ffprobe -print_format json stdout."""
    streams = [{
        "codec_type": "video", "codec_name": vcodec,
        "width": width, "height": height, "avg_frame_rate": fps,
    }]
    if acodec:
        streams.append({"codec_type": "audio", "codec_name": acodec})
    return json.dumps({
        "format": {"duration": str(duration)},
        "streams": streams,
    })


class _FakeProc:
    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def _fake_run_factory(recorded, results):
    """results: list of _FakeProc (or side_effect callables); recorded gets cmds."""
    def fake_run(cmd, **kwargs):
        recorded.append(list(cmd))
        res = results.pop(0) if results else _FakeProc()
        return res(cmd) if callable(res) else res
    return fake_run


def _tmpfile(suffix=".mp4"):
    fd, path = tempfile.mkstemp(suffix=suffix)
    os.close(fd)
    return path


class _VideoBase(unittest.TestCase):
    def setUp(self):
        self.tmp_files = []

    def tearDown(self):
        for p in self.tmp_files:
            try:
                os.remove(p)
            except OSError:
                pass

    def mk(self, suffix=".mp4"):
        p = _tmpfile(suffix)
        self.tmp_files.append(p)
        return p

    def _ctx(self, recorded, results):
        """Patch subprocess.run + resolve_ffmpeg; return (recorded, results)."""
        run_patch = mock.patch(
            "subprocess.run",
            side_effect=_fake_run_factory(recorded, results))
        ff_patch = mock.patch(
            "core.video.resolve_ffmpeg", return_value="/usr/bin/ffmpeg")
        self.addCleanup(run_patch.stop)
        self.addCleanup(ff_patch.stop)
        run_patch.start()
        ff_patch.start()
        return recorded

    def _probe(self, **kw):
        info = {"duration": 2.0, "width": 640, "height": 480, "fps": 30.0,
                "has_audio": True, "vcodec": "h264", "acodec": "aac"}
        info.update(kw)
        return info


class TestProbe(_VideoBase):
    def test_probe_parses_ffprobe_json(self):
        src = self.mk()
        with mock.patch("core.video._ffprobe_for",
                        return_value="/usr/bin/ffprobe"), \
             mock.patch("core.video.resolve_ffmpeg",
                        return_value="/usr/bin/ffmpeg"), \
             mock.patch("subprocess.run",
                        return_value=_FakeProc(
                            stdout=_probe_json(duration=4.0, width=640,
                                               height=480, fps="30/1"))):
            info = video.probe(src)
        self.assertEqual(info["duration"], 4.0)
        self.assertEqual(info["width"], 640)
        self.assertEqual(info["height"], 480)
        self.assertAlmostEqual(info["fps"], 30.0)
        self.assertTrue(info["has_audio"])
        self.assertEqual(info["vcodec"], "h264")
        self.assertEqual(info["acodec"], "aac")

    def test_probe_missing_file_raises(self):
        with self.assertRaises(VideoError):
            video.probe(os.path.join(tempfile.gettempdir(),
                                     "stonic_no_such_file_xyz.mp4"))


class TestConcat(_VideoBase):
    def test_concat_fast_path_uses_copy(self):
        a, b, out = self.mk(), self.mk(), self.mk()
        os.remove(out)  # mk created it; concat needs a fresh output path
        self.tmp_files.remove(out)
        info = self._probe()
        recorded = self._ctx([], [])
        with mock.patch("core.video.probe",
                        side_effect=[info, dict(info), {"duration": 8.0}]):
            res = video.concat([a, b], out)
        self.assertEqual(res["method"], "copy")
        self.assertTrue(res["ok"])
        cmd = recorded[0]
        self.assertIn("-c", cmd)
        self.assertIn("copy", cmd)
        self.assertNotIn("-filter_complex", cmd)

    def test_concat_reencode_fallback(self):
        a, b, out = self.mk(), self.mk(), self.mk()
        os.remove(out)
        self.tmp_files.remove(out)
        info1 = self._probe(width=640, height=480)
        info2 = self._probe(width=1280, height=720)  # different -> re-encode
        recorded = self._ctx([], [])
        with mock.patch("core.video.probe",
                        side_effect=[info1, info2, {"duration": 8.0}]):
            res = video.concat([a, b], out)
        self.assertEqual(res["method"], "reencode")
        cmd = recorded[0]
        self.assertIn("-filter_complex", cmd)
        self.assertIn("libx264", cmd)

    def test_concat_no_clips_raises(self):
        with self.assertRaises(VideoError):
            video.concat([], self.mk() + ".new.mp4")


class TestTrim(_VideoBase):
    def test_trim_builds_expected_args(self):
        src, out = self.mk(), self.mk()
        os.remove(out)
        self.tmp_files.remove(out)
        recorded = self._ctx([], [])
        with mock.patch("core.video.probe", return_value={"duration": 1.0}):
            res = video.trim(src, 0, 1, out)
        cmd = recorded[0]
        self.assertIn("-ss", cmd)
        self.assertIn("-to", cmd)
        self.assertEqual(cmd[cmd.index("-ss") + 1], "0.0")
        self.assertEqual(cmd[cmd.index("-to") + 1], "1.0")
        self.assertIn("libx264", cmd)
        self.assertIn("aac", cmd)
        self.assertTrue(res["ok"])
        self.assertEqual(res["start"], 0.0)
        self.assertEqual(res["end"], 1.0)

    def test_trim_bad_range_raises(self):
        src, out = self.mk(), self.mk()
        with self.assertRaises(VideoError):
            video.trim(src, 5, 1, out)  # end <= start


class TestRemoveSilence(_VideoBase):
    def test_remove_silence_builds_silenceremove(self):
        src, out = self.mk(), self.mk()
        os.remove(out)
        self.tmp_files.remove(out)
        recorded = self._ctx([], [])
        with mock.patch("core.video.probe",
                        side_effect=[self._probe(), {"duration": 1.5}]):
            video.remove_silence(src, out, threshold_db=-30.0,
                                 min_silence=0.5)
        cmd = recorded[0]
        self.assertIn("-af", cmd)
        af = cmd[cmd.index("-af") + 1]
        self.assertIn("silenceremove", af)
        self.assertIn("start_threshold=-30.0dB", af)
        self.assertIn("stop_silence=0.5", af)

    def test_remove_silence_no_audio_raises(self):
        src, out = self.mk(), self.mk()
        self._ctx([], [])
        with mock.patch("core.video.probe",
                        return_value=self._probe(has_audio=False)):
            with self.assertRaises(VideoError):
                video.remove_silence(src, out)


class TestAddText(_VideoBase):
    def test_add_text_builds_drawtext(self):
        src, out = self.mk(), self.mk()
        os.remove(out)
        self.tmp_files.remove(out)
        recorded = self._ctx([], [])
        with mock.patch("core.video.probe", return_value={"duration": 2.0}):
            video.add_text(src, "hello", out, position="bottom",
                           fontsize=48)
        cmd = recorded[0]
        self.assertIn("-vf", cmd)
        vf = cmd[cmd.index("-vf") + 1]
        self.assertIn("drawtext=", vf)
        self.assertIn("fontsize=48", vf)
        self.assertIn("h-th-60", vf)  # bottom position y expression
        self.assertIn("hello", vf)

    def test_add_text_bad_position_raises(self):
        src, out = self.mk(), self.mk()
        with self.assertRaises(VideoError):
            video.add_text(src, "x", out, position="sideways")


class TestToVertical(_VideoBase):
    def test_to_vertical_builds_filters(self):
        src, out = self.mk(), self.mk()
        os.remove(out)
        self.tmp_files.remove(out)
        recorded = self._ctx([], [])
        with mock.patch("core.video.probe", side_effect=[
                self._probe(width=640, height=480),
                {"duration": 2.0, "width": 1080, "height": 1920}]):
            res = video.to_vertical(src, out)
        cmd = recorded[0]
        self.assertIn("-vf", cmd)
        vf = cmd[cmd.index("-vf") + 1]
        self.assertIn("scale=1080:1920", vf)
        self.assertIn("crop=1080:1920", vf)
        self.assertEqual(res["width"], 1080)
        self.assertEqual(res["height"], 1920)

    def test_to_vertical_wrong_size_raises(self):
        src, out = self.mk(), self.mk()
        self._ctx([], [])
        with mock.patch("core.video.probe", side_effect=[
                self._probe(width=640, height=480),
                {"duration": 2.0, "width": 720, "height": 1280}]):
            with self.assertRaises(VideoError):
                video.to_vertical(src, out)


class TestLoudnorm(_VideoBase):
    _MEASURED_STDERR = (
        "Parsed_loudnorm_0 ...\n"
        "{\n"
        '  "input_i" : "-23.08",\n'
        '  "input_tp" : "-2.11",\n'
        '  "input_lra" : "7.50",\n'
        '  "input_thresh" : "-34.49",\n'
        '  "output_i" : "-16.00",\n'
        '  "output_tp" : "-1.50",\n'
        '  "output_lra" : "11.00",\n'
        '  "output_thresh" : "-34.49",\n'
        '  "measured_I" : "-23.08",\n'
        '  "measured_TP" : "-2.11",\n'
        '  "measured_LRA" : "7.50",\n'
        '  "measured_thresh" : "-34.49",\n'
        '  "offset" : "0.00",\n'
        '  "linear" : "true"\n'
        "}\n"
    )

    def test_loudnorm_two_passes(self):
        src, out = self.mk(), self.mk()
        os.remove(out)
        self.tmp_files.remove(out)
        recorded = []
        pass1 = _FakeProc(returncode=0, stderr=self._MEASURED_STDERR)
        pass2 = _FakeProc(returncode=0)
        with mock.patch("subprocess.run",
                        side_effect=_fake_run_factory(recorded,
                                                      [pass1, pass2])), \
             mock.patch("core.video.resolve_ffmpeg",
                        return_value="/usr/bin/ffmpeg"), \
             mock.patch("core.video.probe",
                        side_effect=[self._probe(width=0, has_audio=True),
                                     {"duration": 5.0}]):
            res = video.loudnorm(src, out)
        # exactly two ffmpeg invocations: pass 1 (-f null) + pass 2
        self.assertEqual(len(recorded), 2)
        self.assertIn("null", recorded[0])
        pass1_af = recorded[0][recorded[0].index("-af") + 1]
        self.assertIn("print_format=json", pass1_af)
        # pass 1 must NOT run at -loglevel error: loudnorm prints its
        # measurement JSON at info level.
        lvl_idx = recorded[0].index("-loglevel")
        self.assertNotEqual(recorded[0][lvl_idx + 1], "error")
        self.assertIn("-af", recorded[1])
        pass2_af = recorded[1][recorded[1].index("-af") + 1]
        for frag in ("measured_I=-23.08", "measured_TP=-2.11",
                     "measured_LRA=7.50", "measured_thresh=-34.49",
                     "offset=0.00", "linear=true"):
            self.assertIn(frag, pass2_af)
        self.assertTrue(res["ok"])

    # ffmpeg 8+ changed the pass-1 JSON layout (input_i/... instead of
    # measured_I/...): pass 2 must still receive measured_* parameters.
    _MEASURED_STDERR_FF8 = (
        "[Parsed_loudnorm_0 @ 0x123] \n"
        "{\n"
        '\t"input_i" : "-21.81",\n'
        '\t"input_tp" : "-2.11",\n'
        '\t"input_lra" : "7.50",\n'
        '\t"input_thresh" : "-31.81",\n'
        '\t"output_i" : "-16.00",\n'
        '\t"output_tp" : "-1.50",\n'
        '\t"output_lra" : "11.00",\n'
        '\t"output_thresh" : "-26.00",\n'
        '\t"normalization_type" : "linear",\n'
        '\t"target_offset" : "-0.00"\n'
        "}\n"
    )

    def test_loudnorm_ffmpeg8_json_layout(self):
        src, out = self.mk(), self.mk()
        os.remove(out)
        self.tmp_files.remove(out)
        recorded = []
        pass1 = _FakeProc(returncode=0, stderr=self._MEASURED_STDERR_FF8)
        pass2 = _FakeProc(returncode=0)
        with mock.patch("subprocess.run",
                        side_effect=_fake_run_factory(recorded,
                                                      [pass1, pass2])), \
             mock.patch("core.video.resolve_ffmpeg",
                        return_value="/usr/bin/ffmpeg"), \
             mock.patch("core.video.probe",
                        side_effect=[self._probe(width=0, has_audio=True),
                                     {"duration": 5.0}]):
            res = video.loudnorm(src, out)
        self.assertTrue(res["ok"])
        self.assertEqual(len(recorded), 2)
        pass2_af = recorded[1][recorded[1].index("-af") + 1]
        for frag in ("measured_I=-21.81", "measured_TP=-2.11",
                     "measured_LRA=7.50", "measured_thresh=-31.81",
                     "offset=-0.00", "linear=true"):
            self.assertIn(frag, pass2_af)


class TestGuards(_VideoBase):
    def test_ffmpeg_binary_is_first_arg(self):
        # Regression: the engine once built commands without the ffmpeg
        # binary (FileNotFoundError: '-hide_banner'). The binary resolved
        # from config/PATH must lead every command.
        src, out = self.mk(), self.mk()
        os.remove(out)
        self.tmp_files.remove(out)
        recorded = self._ctx([], [])
        with mock.patch("core.video.resolve_ffmpeg",
                        return_value="/opt/ffmpeg/bin/ffmpeg"), \
             mock.patch("core.video.probe", return_value={"duration": 1.0}):
            video.trim(src, 0, 1, out)
        self.assertEqual(recorded[0][0], "/opt/ffmpeg/bin/ffmpeg")

    def test_existing_output_without_overwrite_raises(self):
        src = self.mk()
        out = self.mk()  # exists already
        with self.assertRaisesRegex(VideoError, "already exists"):
            video.trim(src, 0, 1, out)

    def test_resolve_ffmpeg_missing_gives_install_hint(self):
        with mock.patch("shutil.which", return_value=None):
            with self.assertRaisesRegex(VideoError, "winget install Gyan.FFmpeg"):
                video.resolve_ffmpeg()


if __name__ == "__main__":
    unittest.main()
