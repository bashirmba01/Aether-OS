# MBA JINN — (c) 2026 Bashir — MIT License.
"""ffmpeg subprocess engine for MBA JINN.

Everything here is stdlib-only and drives a real ``ffmpeg`` binary via
subprocess. Every operation writes a NEW output file and never touches
the inputs. Failures raise :class:`VideoError` with a human-readable
message (never a raw traceback / return code).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

__all__ = [
    "VideoError",
    "resolve_ffmpeg",
    "probe",
    "concat",
    "trim",
    "remove_silence",
    "mix_voiceover",
    "add_text",
    "to_vertical",
    "loudnorm",
    "extract_audio",
    "thumbnail",
]

# ---------------------------------------------------------------------------
# Errors and small guards
# ---------------------------------------------------------------------------


class VideoError(RuntimeError):
    """Every video failure surfaces as this, with a human-readable message."""


def _need_file(path: str, label: str = "Input file") -> str:
    """Raise VideoError unless *path* exists and is a readable file."""
    if not path or not os.path.isfile(path):
        raise VideoError(f"{label} not found or not readable: {path!r}")
    return path


def _guard_out(out: str, overwrite: bool) -> str:
    """Refuse to clobber an existing output unless overwrite=True.

    Also creates the output's parent directory so callers don't have to.
    """
    if not out:
        raise VideoError("No output path given.")
    if os.path.exists(out) and not overwrite:
        raise VideoError(
            f"Output already exists: {out!r} — pass overwrite=True to replace it."
        )
    parent = os.path.dirname(os.path.abspath(out))
    os.makedirs(parent, exist_ok=True)
    return out


def _flags(ffmpeg: str, overwrite: bool) -> list[str]:
    """Flags every ffmpeg command must carry (binary first)."""
    # -y only when overwriting is allowed; -n otherwise (extra safety).
    return [ffmpeg, "-hide_banner", "-loglevel", "error", "-y" if overwrite else "-n"]


def _run(cmd: list[str], cwd: str | None = None) -> subprocess.CompletedProcess:
    """Run an ffmpeg command; raise VideoError with stderr tail on failure."""
    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            cwd=cwd,
        )
    except FileNotFoundError as exc:
        raise VideoError(f"Could not start ffmpeg: {exc}") from exc
    except OSError as exc:
        raise VideoError(f"Failed to run ffmpeg: {exc}") from exc
    if proc.returncode != 0:
        tail = (proc.stderr or "").strip()[-500:] or "no error output"
        raise VideoError(f"ffmpeg failed (exit {proc.returncode}): {tail}")
    return proc


# ---------------------------------------------------------------------------
# ffmpeg discovery
# ---------------------------------------------------------------------------

_WINDOWS_INSTALL_HINT = (
    "ffmpeg not found. On Windows install it with ONE of these:\n"
    "  1) winget install Gyan.FFmpeg\n"
    "  2) download from https://www.gyan.dev/ffmpeg/builds/ and add it to PATH\n"
    "  3) choco install ffmpeg\n"
    "Then restart MBA JINN."
)


def resolve_ffmpeg(config: dict | None = None) -> str:
    """Return the ffmpeg binary path, honoring ``config["video"]["ffmpeg_path"]``.

    Raises VideoError (with exact Windows install instructions) when ffmpeg
    cannot be found.
    """
    configured = None
    if config is not None:
        try:
            configured = config["video"]["ffmpeg_path"]  # type: ignore[index]
        except (KeyError, TypeError, AttributeError):
            configured = None
    if configured:
        if os.path.isfile(configured):
            return configured
        found = shutil.which(configured)
        if found:
            return found
        raise VideoError(f"Configured ffmpeg not found: {configured!r}")
    found = shutil.which("ffmpeg")
    if not found:
        raise VideoError(_WINDOWS_INSTALL_HINT)
    return found


def _ffprobe_for(ffmpeg: str) -> str | None:
    """Locate ffprobe shipped next to ffmpeg, else on PATH, else None."""
    name = "ffprobe.exe" if sys.platform == "win32" else "ffprobe"
    sibling = os.path.join(os.path.dirname(os.path.abspath(ffmpeg)), name)
    if os.path.isfile(sibling):
        return sibling
    return shutil.which("ffprobe")


# ---------------------------------------------------------------------------
# probe()
# ---------------------------------------------------------------------------


def _parse_fraction(value: str) -> float:
    """Safely parse ffmpeg's '30000/1001' style frame-rate strings."""
    try:
        if "/" in value:
            num, den = value.split("/", 1)
            den_f = float(den)
            return float(num) / den_f if den_f else 0.0
        return float(value)
    except (ValueError, ZeroDivisionError):
        return 0.0


def _probe_ffprobe(ffprobe: str, path: str) -> dict:
    cmd = [
        ffprobe, "-hide_banner", "-v", "error",
        "-print_format", "json", "-show_format", "-show_streams", path,
    ]
    try:
        proc = _run(cmd)
        data = json.loads(proc.stdout or "{}")
    except VideoError as exc:
        raise VideoError(f"Cannot probe {path!r}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise VideoError(f"Cannot probe {path!r}: bad ffprobe output ({exc})") from exc

    info = {
        "duration": 0.0, "width": 0, "height": 0, "fps": 0.0,
        "has_audio": False, "vcodec": "", "acodec": "",
    }
    fmt = data.get("format") or {}
    try:
        info["duration"] = float(fmt.get("duration") or 0.0)
    except (TypeError, ValueError):
        info["duration"] = 0.0
    for stream in data.get("streams") or []:
        ctype = stream.get("codec_type")
        if ctype == "video" and not info["vcodec"]:
            info["vcodec"] = str(stream.get("codec_name") or "")
            try:
                info["width"] = int(stream.get("width") or 0)
                info["height"] = int(stream.get("height") or 0)
            except (TypeError, ValueError):
                pass
            fps = _parse_fraction(str(stream.get("avg_frame_rate") or "0"))
            if fps <= 0:
                fps = _parse_fraction(str(stream.get("r_frame_rate") or "0"))
            info["fps"] = fps
        elif ctype == "audio" and not info["has_audio"]:
            info["has_audio"] = True
            info["acodec"] = str(stream.get("codec_name") or "")
    return info


def _probe_ffmpeg_fallback(ffmpeg: str, path: str) -> dict:
    """Parse `ffmpeg -i` stderr when ffprobe is unavailable."""
    cmd = [ffmpeg, "-hide_banner", "-i", path]
    try:
        proc = subprocess.run(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
        )
    except OSError as exc:
        raise VideoError(f"Cannot probe {path!r}: {exc}") from exc
    err = proc.stderr or ""
    if "No such file" in err or proc.returncode != 0 and not err.strip():
        raise VideoError(f"Cannot probe {path!r}: file unreadable.")
    info = {
        "duration": 0.0, "width": 0, "height": 0, "fps": 0.0,
        "has_audio": False, "vcodec": "", "acodec": "",
    }
    m = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", err)
    if m:
        info["duration"] = (
            int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
        )
    mv = re.search(r"Stream #\d+:\d+.*Video:\s*([A-Za-z0-9_]+).*?(\d+)x(\d+)", err)
    if mv:
        info["vcodec"] = mv.group(1)
        info["width"] = int(mv.group(2))
        info["height"] = int(mv.group(3))
        mf = re.search(r"(\d+(?:\.\d+)?)\s*fps", err[mv.start():])
        if mf:
            info["fps"] = float(mf.group(1))
    ma = re.search(r"Stream #\d+:\d+.*Audio:\s*([A-Za-z0-9_]+)", err)
    if ma:
        info["has_audio"] = True
        info["acodec"] = ma.group(1)
    if not info["vcodec"] and not info["has_audio"] and info["duration"] <= 0:
        raise VideoError(f"Cannot probe {path!r}: not a readable media file.")
    return info


def probe(path: str, config: dict | None = None) -> dict:
    """Return media info: duration, width, height, fps, has_audio, vcodec, acodec.

    Uses ffprobe when available (shipped next to ffmpeg), else parses
    `ffmpeg -i`. Raises VideoError if the file is missing or unreadable.
    """
    _need_file(path, "Media file")
    ffmpeg = resolve_ffmpeg(config)
    ffprobe = _ffprobe_for(ffmpeg)
    if ffprobe:
        return _probe_ffprobe(ffprobe, path)
    return _probe_ffmpeg_fallback(ffmpeg, path)


def _result(out: str, **extra) -> dict:
    return {"ok": True, "output": out, **extra}


# ---------------------------------------------------------------------------
# concat()
# ---------------------------------------------------------------------------


def _same_streams(infos: list[dict]) -> bool:
    """True when every clip shares codec/resolution/fps (fast-path eligible)."""
    first = infos[0]
    for info in infos[1:]:
        if (
            info["vcodec"] != first["vcodec"]
            or info["acodec"] != first["acodec"]
            or info["width"] != first["width"]
            or info["height"] != first["height"]
            or abs(info["fps"] - first["fps"]) > 0.01
        ):
            return False
    return True


def concat(clips: list[str], out: str, overwrite: bool = False,
           config: dict | None = None) -> dict:
    """Join clips end-to-end into a new file.

    Fast path: identical vcodec/acodec/resolution/fps → concat demuxer
    with stream copy (no quality loss). Otherwise falls back to a
    re-encode through the concat filter (inputs normalized to the first
    clip's resolution, 30 fps, stereo 48 kHz).
    """
    if not clips:
        raise VideoError("concat() needs at least one clip.")
    for clip in clips:
        _need_file(clip, "Clip")
    _guard_out(out, overwrite)
    ffmpeg = resolve_ffmpeg(config)
    infos = [probe(c, config) for c in clips]
    if not infos[0]["vcodec"]:
        raise VideoError("concat() needs video clips (no video stream found).")

    if _same_streams(infos):
        # --- fast path: concat demuxer + stream copy ---------------------
        fd, list_path = tempfile.mkstemp(suffix=".txt", prefix="stonic_concat_")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                for clip in clips:
                    # Single-quote escaping for the concat demuxer file list.
                    fh.write("file '" + clip.replace("'", "'\\''") + "'\n")
            cmd = _flags(ffmpeg, overwrite) + [
                "-f", "concat", "-safe", "0", "-i", list_path,
                "-c", "copy", out,
            ]
            _run(cmd)
        finally:
            try:
                os.remove(list_path)
            except OSError:
                pass
        method = "copy"
    else:
        # --- fallback: re-encode through the concat filter ----------------
        n = len(clips)
        width = infos[0]["width"] or 1280
        height = infos[0]["height"] or 720
        all_audio = all(i["has_audio"] for i in infos)
        parts: list[str] = []
        vlabels, alabels = [], []
        for i in range(n):
            parts.append(
                f"[{i}:v]scale={width}:{height}:force_original_aspect_ratio=decrease,"
                f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black,"
                f"setsar=1,fps=30[v{i}]"
            )
            vlabels.append(f"[v{i}]")
            if all_audio:
                parts.append(f"[{i}:a]aresample=48000,aformat=channel_layouts=stereo[a{i}]")
                alabels.append(f"[a{i}]")
        if all_audio:
            parts.append(
                "".join(vlabels) + "".join(alabels)
                + f"concat=n={n}:v=1:a=1[v][a]"
            )
            maps = ["-map", "[v]", "-map", "[a]"]
        else:
            parts.append("".join(vlabels) + f"concat=n={n}:v=1:a=0[v]")
            maps = ["-map", "[v]"]
        cmd = _flags(ffmpeg, overwrite)
        for clip in clips:
            cmd += ["-i", clip]
        cmd += [
            "-filter_complex", ";".join(parts),
            *maps,
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        ]
        if all_audio:
            cmd += ["-c:a", "aac", "-b:a", "128k"]
        cmd += [out]
        _run(cmd)
        method = "reencode"

    return _result(out, duration=probe(out, config)["duration"], method=method)


# ---------------------------------------------------------------------------
# trim()
# ---------------------------------------------------------------------------


def trim(path: str, start: float, end: float, out: str,
         overwrite: bool = False, config: dict | None = None) -> dict:
    """Cut [start, end) seconds out of a video with accurate re-encode."""
    _need_file(path, "Video")
    _guard_out(out, overwrite)
    try:
        start_f, end_f = float(start), float(end)
    except (TypeError, ValueError) as exc:
        raise VideoError(f"trim(): start/end must be numbers ({exc})") from exc
    if start_f < 0 or end_f <= start_f:
        raise VideoError(
            f"trim(): need 0 <= start < end, got start={start_f}, end={end_f}."
        )
    ffmpeg = resolve_ffmpeg(config)
    cmd = _flags(ffmpeg, overwrite) + [
        "-ss", str(start_f), "-i", path, "-to", str(end_f),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-c:a", "aac", "-b:a", "128k", out,
    ]
    _run(cmd)
    return _result(out, duration=probe(out, config)["duration"],
                   start=start_f, end=end_f)


# ---------------------------------------------------------------------------
# remove_silence()
# ---------------------------------------------------------------------------


def remove_silence(path: str, out: str, threshold_db: float = -30.0,
                   min_silence: float = 0.5, overwrite: bool = False,
                   config: dict | None = None) -> dict:
    """Strip leading/trailing/embedded silence from the audio track."""
    _need_file(path, "Media file")
    _guard_out(out, overwrite)
    info = probe(path, config)
    if not info["has_audio"]:
        raise VideoError(f"remove_silence(): no audio track in {path!r}.")
    ffmpeg = resolve_ffmpeg(config)
    af = (
        "silenceremove=start_periods=1:start_threshold="
        f"{threshold_db}dB:start_silence={min_silence}:"
        f"stop_periods=-1:stop_threshold={threshold_db}dB:"
        f"stop_silence={min_silence}"
    )
    cmd = _flags(ffmpeg, overwrite) + ["-i", path, "-af", af]
    if info["width"] > 0:  # has a video stream → keep it untouched
        cmd += ["-c:v", "copy"]
    else:  # audio-only input
        cmd += ["-vn"]
    cmd += ["-c:a", "aac", "-b:a", "128k", out]
    _run(cmd)
    return _result(out, duration=probe(out, config)["duration"])


# ---------------------------------------------------------------------------
# mix_voiceover()
# ---------------------------------------------------------------------------


def mix_voiceover(video: str, voiceover: str, out: str, music: str | None = None,
                  duck_level: float = 0.25, overwrite: bool = False,
                  config: dict | None = None) -> dict:
    """Mix a voiceover track over the video's own audio.

    The voiceover always wins: the video's original audio stays underneath,
    and optional background *music* is ducked (sidechain-compressed) under
    the voice. Output is h264 + aac mp4 with the video stream mapped.
    """
    _need_file(video, "Video")
    _need_file(voiceover, "Voiceover")
    if music:
        _need_file(music, "Music")
    _guard_out(out, overwrite)
    info = probe(video, config)
    if info["width"] <= 0:
        raise VideoError(f"mix_voiceover(): no video stream in {video!r}.")
    duration = info["duration"]
    if duration <= 0:
        raise VideoError(f"mix_voiceover(): video has no measurable duration: {video!r}")
    duck = max(0.0, min(1.0, float(duck_level)))
    ffmpeg = resolve_ffmpeg(config)

    # Background bed: the video's own audio, or generated silence.
    if info["has_audio"]:
        filters = [f"[0:a]aresample=44100,atrim=0:{duration}[vbg]"]
    else:
        filters = [f"anullsrc=r=44100:cl=stereo:d={duration}[vbg]"]
    # Voice: pad/trim to exactly the video length.
    filters.append(f"[1:a]aresample=44100,apad=whole_dur={duration},atrim=0:{duration}[voice]")

    if music:
        filters.append(
            f"[2:a]aresample=44100,aloop=loop=-1:size=2147483647,"
            f"atrim=0:{duration},volume={duck}[mus]"
        )
        # Duck the music under the voice (voice is the sidechain).
        filters.append(
            "[mus][voice]sidechaincompress=threshold=0.02:ratio=8:"
            "attack=20:release=500[musd]"
        )
        filters.append(
            "[vbg][voice][musd]amix=inputs=3:duration=first:"
            "dropout_transition=0:normalize=0[mix]"
        )
    else:
        filters.append(
            "[vbg][voice]amix=inputs=2:duration=first:"
            "dropout_transition=0:normalize=0[mix]"
        )

    cmd = _flags(ffmpeg, overwrite) + ["-i", video, "-i", voiceover]
    if music:
        cmd += ["-i", music]
    cmd += [
        "-filter_complex", ";".join(filters),
        "-map", "0:v", "-map", "[mix]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-c:a", "aac", "-b:a", "160k",
        "-movflags", "+faststart", out,
    ]
    _run(cmd)
    return _result(out, duration=probe(out, config)["duration"],
                   music=bool(music), duck_level=duck)


# ---------------------------------------------------------------------------
# add_text()
# ---------------------------------------------------------------------------

_POSITIONS = {"top", "bottom", "center"}


def _escape_drawtext(text: str) -> str:
    """Escape text so it survives inside a drawtext filter argument."""
    return (
        text.replace("\\", "\\\\")
        .replace(":", "\\:")
        .replace("'", "\\'")
        .replace(",", "\\,")
        .replace("[", "\\[")
        .replace("]", "\\]")
        .replace(";", "\\;")
        .replace("\n", "\\n")
    )


def add_text(path: str, text: str, out: str, position: str = "bottom",
             start: float = 0.0, end: float | None = None,
             fontsize: int = 48, fontcolor: str = "white",
             fontfile: str | None = None, overwrite: bool = False,
             config: dict | None = None) -> dict:
    """Burn text onto the video with the drawtext filter."""
    _need_file(path, "Video")
    _guard_out(out, overwrite)
    if position not in _POSITIONS:
        raise VideoError(
            f"add_text(): position must be one of {sorted(_POSITIONS)}, got {position!r}."
        )
    if not text:
        raise VideoError("add_text(): text is empty.")
    y_expr = {"top": "40", "bottom": "h-th-60", "center": "(h-text_h)/2"}[position]
    start_f = float(start)
    enable = (
        f"between(t,{start_f},{float(end)})" if end is not None else f"gte(t,{start_f})"
    )
    if end is not None and float(end) <= start_f:
        raise VideoError(f"add_text(): need end > start, got {end} <= {start_f}.")

    ff_parts = []
    chosen_font = fontfile
    if chosen_font is None and sys.platform == "win32":
        candidate = "C:/Windows/Fonts/arial.ttf"
        if os.path.isfile(candidate):
            chosen_font = candidate
    if chosen_font:
        ff_parts.append(f"fontfile='{chosen_font}'")
    ff_parts += [
        f"text='{_escape_drawtext(str(text))}'",
        f"fontsize={int(fontsize)}",
        f"fontcolor={fontcolor}",
        "x=(w-text_w)/2",
        f"y={y_expr}",
        f"enable='{enable}'",
    ]
    vf = "drawtext=" + ":".join(ff_parts)
    ffmpeg = resolve_ffmpeg(config)
    cmd = _flags(ffmpeg, overwrite) + [
        "-i", path, "-vf", vf,
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-c:a", "copy", out,
    ]
    _run(cmd)
    return _result(out, duration=probe(out, config)["duration"])


# ---------------------------------------------------------------------------
# to_vertical()
# ---------------------------------------------------------------------------


def to_vertical(path: str, out: str, width: int = 1080, height: int = 1920,
                overwrite: bool = False, config: dict | None = None) -> dict:
    """Fit any aspect ratio into exactly WxH: scale to cover, center-crop, pad.

    The scale+crop already yields exactly WxH; the pad is a final safety net
    so the output size is guaranteed even for odd input dimensions.
    """
    _need_file(path, "Video")
    _guard_out(out, overwrite)
    w, h = int(width), int(height)
    if w <= 0 or h <= 0:
        raise VideoError(f"to_vertical(): bad size {w}x{h}.")
    info = probe(path, config)
    if info["width"] <= 0:
        raise VideoError(f"to_vertical(): no video stream in {path!r}.")
    ffmpeg = resolve_ffmpeg(config)
    vf = (
        f"scale={w}:{h}:force_original_aspect_ratio=increase,"
        f"crop={w}:{h},setsar=1,"
        f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2"
    )
    cmd = _flags(ffmpeg, overwrite) + [
        "-i", path, "-vf", vf,
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-c:a", "aac", "-b:a", "128k", out,
    ]
    _run(cmd)
    final = probe(out, config)
    if final["width"] != w or final["height"] != h:
        raise VideoError(
            f"to_vertical(): output is {final['width']}x{final['height']}, "
            f"expected {w}x{h}."
        )
    return _result(out, duration=final["duration"], width=w, height=h)


# ---------------------------------------------------------------------------
# loudnorm()
# ---------------------------------------------------------------------------

_LOUDNORM_TARGET = {"I": -16.0, "TP": -1.5, "LRA": 11.0}


def _extract_loudnorm_json(stderr: str) -> dict:
    """Pull the JSON block ffmpeg's loudnorm filter prints to stderr.

    ffmpeg 7 and older print ``measured_I``/``measured_TP``/...;
    ffmpeg 8+ prints ``input_i``/``input_tp``/... instead — both layouts
    are accepted here and normalized later.
    """
    idx = -1
    for marker in ('"measured_I"', '"input_i"'):
        idx = stderr.find(marker)
        if idx != -1:
            break
    if idx == -1:
        raise VideoError("loudnorm(): first pass produced no measurements.")
    # Walk back to the opening brace, then balance forward.
    start = stderr.rfind("{", 0, idx)
    if start == -1:
        raise VideoError("loudnorm(): could not locate measurement JSON.")
    depth = 0
    for pos in range(start, len(stderr)):
        ch = stderr[pos]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(stderr[start:pos + 1])
                except json.JSONDecodeError as exc:
                    raise VideoError(
                        f"loudnorm(): bad measurement JSON ({exc})"
                    ) from exc
    raise VideoError("loudnorm(): truncated measurement JSON.")


def _normalize_measurements(measured: dict) -> dict:
    """Map pass-1 JSON to the pass-2 ``measured_*`` parameters.

    Old layout (ffmpeg <= 7): measured_I / measured_TP / measured_LRA /
    measured_thresh / offset / linear.
    New layout (ffmpeg 8+):   input_i / input_tp / input_lra /
    input_thresh / target_offset / normalization_type.
    """
    try:
        if "measured_I" in measured:
            return {
                "measured_I": measured["measured_I"],
                "measured_TP": measured["measured_TP"],
                "measured_LRA": measured["measured_LRA"],
                "measured_thresh": measured["measured_thresh"],
                "offset": measured["offset"],
                "linear": str(measured.get("linear", "true")).lower() == "true",
            }
        return {
            "measured_I": measured["input_i"],
            "measured_TP": measured["input_tp"],
            "measured_LRA": measured["input_lra"],
            "measured_thresh": measured["input_thresh"],
            "offset": measured["target_offset"],
            "linear": str(measured.get("normalization_type", "linear")).lower()
            == "linear",
        }
    except KeyError as exc:
        raise VideoError(f"loudnorm(): missing measurement {exc}") from exc


def loudnorm(path: str, out: str, overwrite: bool = False,
             config: dict | None = None) -> dict:
    """Two-pass EBU R128 loudness normalization (I=-16, TP=-1.5, LRA=11).

    Pass 1 measures with `-f null`; measured values are parsed from stderr
    JSON and fed into pass 2 via the ``measured_*`` parameters.
    """
    _need_file(path, "Media file")
    _guard_out(out, overwrite)
    info = probe(path, config)
    if not info["has_audio"]:
        raise VideoError(f"loudnorm(): no audio track in {path!r}.")
    ffmpeg = resolve_ffmpeg(config)
    t = _LOUDNORM_TARGET
    pass1_af = (
        f"loudnorm=I={t['I']}:TP={t['TP']}:LRA={t['LRA']}:print_format=json"
    )
    # NOTE: pass 1 deliberately does NOT use _flags() (loglevel error):
    # loudnorm prints its measurement JSON at info level, which
    # -loglevel error would swallow.
    proc = subprocess.run(
        [ffmpeg, "-hide_banner", "-loglevel", "info", "-n",
         "-i", path, "-af", pass1_af, "-f", "null", "-"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    if proc.returncode != 0:
        tail = (proc.stderr or "").strip()[-500:] or "no error output"
        raise VideoError(f"loudnorm(): first pass failed: {tail}")
    measured = _extract_loudnorm_json(proc.stderr or "")
    m = _normalize_measurements(measured)
    pass2_af = (
        f"loudnorm=I={t['I']}:TP={t['TP']}:LRA={t['LRA']}:"
        f"measured_I={m['measured_I']}:"
        f"measured_TP={m['measured_TP']}:"
        f"measured_LRA={m['measured_LRA']}:"
        f"measured_thresh={m['measured_thresh']}:"
        f"offset={m['offset']}:"
        f"linear={'true' if m['linear'] else 'false'}"
    )
    cmd = _flags(ffmpeg, overwrite) + ["-i", path, "-af", pass2_af]
    if info["width"] > 0:  # keep video untouched
        cmd += ["-c:v", "copy"]
    else:
        cmd += ["-vn"]
    cmd += ["-c:a", "aac", "-b:a", "192k", out]
    _run(cmd)
    return _result(out, duration=probe(out, config)["duration"])


# ---------------------------------------------------------------------------
# extract_audio() / thumbnail()
# ---------------------------------------------------------------------------


def extract_audio(path: str, out: str, overwrite: bool = False,
                  config: dict | None = None) -> dict:
    """Extract the audio track to MP3 (libmp3lame, 192 kbps)."""
    _need_file(path, "Media file")
    _guard_out(out, overwrite)
    if not probe(path, config)["has_audio"]:
        raise VideoError(f"extract_audio(): no audio track in {path!r}.")
    ffmpeg = resolve_ffmpeg(config)
    cmd = _flags(ffmpeg, overwrite) + [
        "-i", path, "-vn", "-c:a", "libmp3lame", "-b:a", "192k", out,
    ]
    _run(cmd)
    return _result(out, duration=probe(out, config)["duration"])


def thumbnail(path: str, at_seconds: float, out: str,
              overwrite: bool = False, config: dict | None = None) -> dict:
    """Grab a single PNG frame at *at_seconds*."""
    _need_file(path, "Video")
    _guard_out(out, overwrite)
    try:
        at = float(at_seconds)
    except (TypeError, ValueError) as exc:
        raise VideoError(f"thumbnail(): at_seconds must be a number ({exc})") from exc
    if at < 0:
        raise VideoError(f"thumbnail(): at_seconds must be >= 0, got {at}.")
    ffmpeg = resolve_ffmpeg(config)
    cmd = _flags(ffmpeg, overwrite) + [
        "-ss", str(at), "-i", path, "-frames:v", "1", out,
    ]
    _run(cmd)
    return _result(out, at_seconds=at)
