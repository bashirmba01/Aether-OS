# MBA JINN — (c) 2026 Bashir — MIT License.
"""One-command workflows for MBA JINN video work.

These are بشیر's documentary-Shorts pipelines: drop AI-generated clips in a
folder, add the voiceover, get a finished loudness-normalized 1080x1920
Short back — no manual ffmpeg flags needed.
"""
from __future__ import annotations

import math
import os
import shutil
import tempfile

from .video import (
    VideoError,
    concat,
    loudnorm,
    mix_voiceover,
    probe,
    resolve_ffmpeg,
    to_vertical,
    trim,
)

__all__ = ["documentary_short", "voiceover_merge"]

# Clip container formats the pipeline accepts.
_VIDEO_EXTS = (".mp4", ".mov", ".mkv", ".webm")


def _collect_clips(clips_dir: str) -> list[str]:
    """Return sorted video files inside *clips_dir* (or raise VideoError)."""
    if not clips_dir or not os.path.isdir(clips_dir):
        raise VideoError(f"Clips folder not found: {clips_dir!r}")
    clips = sorted(
        os.path.join(clips_dir, name)
        for name in os.listdir(clips_dir)
        if os.path.splitext(name)[1].lower() in _VIDEO_EXTS
        and os.path.isfile(os.path.join(clips_dir, name))
    )
    if not clips:
        raise VideoError(
            f"No video clips found in {clips_dir!r} "
            f"(looking for: {', '.join(_VIDEO_EXTS)})."
        )
    return clips


def documentary_short(
    clips_dir: str,
    voiceover_mp3: str,
    out: str,
    config: dict | None = None,
    background_music: str | None = None,
    overwrite: bool = False,
) -> dict:
    """Build a finished documentary Short from clips + voiceover.

    Pipeline:
        1. collect  — gather video clips from *clips_dir* (sorted)
        2. concat   — stitch them into one video
        3. fit      — match total duration to the voiceover length
                      (trim if too long; loop the last clip if too short)
        4. mix_voiceover — voiceover over the video audio, optional music
                           ducked underneath the voice
        5. loudnorm — EBU R128 two-pass loudness normalization
        6. to_vertical — final 1080x1920 crop for Shorts/Reels

    Intermediate files live in a temp dir that is removed on success AND
    on failure. Inputs are never modified; only the final *out* is written
    (refused when it exists and ``overwrite`` is False).
    """
    ffmpeg_found = resolve_ffmpeg(config)  # fail fast if ffmpeg is missing
    del ffmpeg_found
    clips = _collect_clips(clips_dir)
    if not voiceover_mp3 or not os.path.isfile(voiceover_mp3):
        raise VideoError(f"Voiceover not found: {voiceover_mp3!r}")
    if background_music and not os.path.isfile(background_music):
        raise VideoError(f"Background music not found: {background_music!r}")
    if not out:
        raise VideoError("No output path given.")
    if os.path.exists(out) and not overwrite:
        raise VideoError(
            f"Output already exists: {out!r} — pass overwrite=True to replace it."
        )

    tmp = tempfile.mkdtemp(prefix="stonic_short_")
    steps: list[str] = []
    try:
        # 1 + 2 — collect (done above) and concat.
        steps.append("collect")
        stitched = os.path.join(tmp, "stitched.mp4")
        concat(clips, stitched, overwrite=True, config=config)
        steps.append("concat")

        # 3 — fit the stitched video to the voiceover duration.
        vo_dur = probe(voiceover_mp3, config)["duration"]
        if vo_dur <= 0:
            raise VideoError(
                f"Voiceover has no measurable duration: {voiceover_mp3!r}"
            )
        cur_dur = probe(stitched, config)["duration"]
        fitted = stitched
        if cur_dur > vo_dur:
            fitted = os.path.join(tmp, "fitted.mp4")
            trim(stitched, 0.0, vo_dur, fitted, overwrite=True, config=config)
            steps.append("fit_trim")
        elif cur_dur < vo_dur - 0.05:
            # Loop the last clip until we cover the voiceover, then trim.
            last = clips[-1]
            last_dur = probe(last, config)["duration"]
            if last_dur <= 0:
                raise VideoError(f"Last clip has no duration: {last!r}")
            repeats = max(1, math.ceil((vo_dur - cur_dur) / last_dur))
            looped = os.path.join(tmp, "looped.mp4")
            concat([stitched] + [last] * repeats, looped,
                   overwrite=True, config=config)
            fitted = os.path.join(tmp, "fitted.mp4")
            trim(looped, 0.0, vo_dur, fitted, overwrite=True, config=config)
            steps.append("fit_loop")
        # (durations already equal → nothing to do)

        # 4 — voiceover (with optional ducked background music).
        mixed = os.path.join(tmp, "mixed.mp4")
        mix_voiceover(fitted, voiceover_mp3, mixed, music=background_music,
                      overwrite=True, config=config)
        steps.append("mix_voiceover")

        # 5 — loudness normalization.
        loud = os.path.join(tmp, "loud.mp4")
        loudnorm(mixed, loud, overwrite=True, config=config)
        steps.append("loudnorm")

        # 6 — vertical 1080x1920 for Shorts/Reels.
        to_vertical(loud, out, width=1080, height=1920,
                    overwrite=overwrite, config=config)
        steps.append("to_vertical")

        return {
            "ok": True,
            "output": out,
            "steps": steps,
            "duration": probe(out, config)["duration"],
        }
    finally:
        # Clean up intermediates whether we succeeded or failed.
        shutil.rmtree(tmp, ignore_errors=True)


def voiceover_merge(video: str, audio: str, out: str,
                    config: dict | None = None,
                    overwrite: bool = False) -> dict:
    """Thin wrapper over :func:`core.video.mix_voiceover`.

    Mixes *audio* (voiceover) over *video*'s own audio → h264+aac mp4.
    """
    return mix_voiceover(video, audio, out, music=None,
                         overwrite=overwrite, config=config)
