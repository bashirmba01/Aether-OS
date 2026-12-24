# End-to-end video tests with a REAL ffmpeg binary.
"""The whole class is skipped unless ``ffmpeg`` is on PATH. Tests generate
small synthetic clips (testsrc + sine) in a temp dir, run the real engine
ops, and assert on probe() results. Slower than the mocked unit tests, but
they prove the ffmpeg command lines actually work."""
import os
import shutil
import subprocess
import tempfile
import unittest

from core import video
from core import video_presets

FFMPEG = shutil.which("ffmpeg")


def _ff(*args):
    subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
                    *args], check=True)


@unittest.skipUnless(FFMPEG, "ffmpeg not installed - skipping real-ffmpeg e2e")
class VideoE2E(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="stonic_e2e_")
        cls.clip1 = os.path.join(cls.tmp, "clip1.mp4")
        cls.clip2 = os.path.join(cls.tmp, "clip2.mp4")
        for clip in (cls.clip1, cls.clip2):
            _ff("-f", "lavfi", "-i",
                "testsrc=duration=2:size=640x480:rate=30",
                "-f", "lavfi", "-i", "sine=frequency=1000:duration=2",
                "-c:v", "libx264", "-pix_fmt", "yuv420p",
                "-preset", "veryfast",
                "-c:a", "aac", "-shortest", clip)
        # 5s voiceover: longer than the 4s of joined clips -> exercises
        # documentary_short's loop-to-fit path.
        cls.voice = os.path.join(cls.tmp, "voice.mp3")
        _ff("-f", "lavfi", "-i", "sine=frequency=440:duration=5",
            "-c:a", "libmp3lame", "-b:a", "128k", cls.voice)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_concat_two_clips(self):
        out = os.path.join(self.tmp, "joined.mp4")
        res = video.concat([self.clip1, self.clip2], out)
        self.assertTrue(res["ok"])
        self.assertEqual(res["method"], "copy")
        dur = video.probe(out)["duration"]
        self.assertAlmostEqual(dur, 4.0, delta=0.3)

    def test_trim(self):
        out = os.path.join(self.tmp, "trimmed.mp4")
        res = video.trim(self.clip1, 0, 1, out)
        self.assertTrue(res["ok"])
        dur = video.probe(out)["duration"]
        self.assertAlmostEqual(dur, 1.0, delta=0.3)

    def test_to_vertical(self):
        out = os.path.join(self.tmp, "vert.mp4")
        res = video.to_vertical(self.clip1, out)
        self.assertTrue(res["ok"])
        info = video.probe(out)
        self.assertEqual(info["width"], 1080)
        self.assertEqual(info["height"], 1920)

    def test_thumbnail(self):
        out = os.path.join(self.tmp, "thumb.png")
        res = video.thumbnail(self.clip1, 1.0, out)
        self.assertTrue(res["ok"])
        self.assertTrue(os.path.isfile(out))
        self.assertGreater(os.path.getsize(out), 0)

    def test_documentary_short(self):
        clips_dir = os.path.join(self.tmp, "clips")
        os.makedirs(clips_dir, exist_ok=True)
        shutil.copy(self.clip1, os.path.join(clips_dir, "a.mp4"))
        shutil.copy(self.clip2, os.path.join(clips_dir, "b.mp4"))
        out = os.path.join(self.tmp, "short.mp4")
        vo_dur = video.probe(self.voice)["duration"]
        self.assertGreater(vo_dur, 0)
        res = video_presets.documentary_short(clips_dir, self.voice, out)
        self.assertTrue(res["ok"])
        self.assertTrue(os.path.isfile(out))
        info = video.probe(out)
        self.assertEqual(info["width"], 1080)
        self.assertEqual(info["height"], 1920)
        self.assertAlmostEqual(info["duration"], vo_dur, delta=0.6)


if __name__ == "__main__":
    unittest.main()
