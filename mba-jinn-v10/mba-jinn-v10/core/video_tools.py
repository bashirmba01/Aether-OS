# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""LLM tool bridge for the ffmpeg video engine (MBA JINN v4).

This module exposes the functions in ``core.video`` and ``core.video_presets``
as planner-friendly tools, in the same registry style as ``core.actions``:

    VIDEO_TOOLS: dict[str, dict]   # like ACTIONS
    TOOL_NAMES:  set[str]
    list_tools() -> [{"name","description","args"}]
    dispatch(name, args=None, dry_run=False, config=None, confirmed=False)

Safety rules (implemented here, enforced by main.py too):
- All file paths are sandboxed: relative paths resolve inside the configured
  ``video.working_dir`` (default ``~/.stonic/video``). Absolute paths are
  accepted only when the file exists AND realpath() is inside working_dir
  or inside the user's home directory. Anything else -> ok False.
- Rendering ops (9 of them) are marked ``needs_confirmation=True`` and only
  run when dispatch is called with ``confirmed=True`` (or dry_run).
- Outputs auto-generate into ``video.output_dir`` as ``<stem>_<tool>.ext``
  and are never overwritten unless args has ``overwrite: true``.
- The sibling modules ``core.video`` / ``core.video_presets`` are imported
  lazily: if they are missing (or ffmpeg is not installed) dispatch returns
  ok False with a clear message instead of crashing.

NOTE: a matching ``confirmed`` kwarg on dispatch() is intentional — main.py
re-dispatches with confirmed=True after the user says "y"/"haan banao".
"""

from __future__ import annotations

import os

# ---------------------------------------------------------------------------
# lazy sibling imports (sibling subagent may still be writing core/video.py)
# ---------------------------------------------------------------------------

_MISSING_ENGINE = (
    "Video engine not available: core/video.py and core/video_presets.py are "
    "still being built. Tell Bashir the video engine modules are not on disk yet."
)

_FFMPEG_INSTALL_HINT = (
    "ffmpeg nahi mila (ffmpeg not found).\n"
    "Install karo:\n"
    "  Windows: winget install Gyan.FFmpeg  (ya https://www.gyan.dev/ffmpeg/builds/ se zip download karo)\n"
    "  Linux:   sudo apt install ffmpeg\n"
    "  macOS:   brew install ffmpeg"
)


def _load_engine():
    """Return (video_mod, presets_mod) or raise RuntimeError with a clear msg."""
    try:
        from core import video as _video_mod
        from core import video_presets as _presets_mod
    except ImportError as exc:
        raise RuntimeError(f"{_MISSING_ENGINE} ({exc})")
    return _video_mod, _presets_mod


def _video_error(video_mod):
    return getattr(video_mod, "VideoError", RuntimeError)


# ---------------------------------------------------------------------------
# path sandboxing
# ---------------------------------------------------------------------------

_VIDEO_EXTS = (".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v")


def _video_cfg(config: dict | None) -> dict:
    config = config or {}
    v = config.get("video") or {}
    working = os.path.expanduser(v.get("working_dir") or "~/.stonic/video")
    output = os.path.expanduser(v.get("output_dir") or os.path.join(working, "output"))
    return {
        "working_dir": working,
        "output_dir": output,
        "ffmpeg_path": v.get("ffmpeg_path") or "",
        "font_path": v.get("font_path") or "",
    }


def _ensure_dirs(cfg: dict) -> None:
    os.makedirs(cfg["working_dir"], exist_ok=True)
    os.makedirs(cfg["output_dir"], exist_ok=True)


def _resolve_in(path: str, cfg: dict) -> tuple[str | None, str | None]:
    """Sandbox a user-supplied input path. Returns (realpath, error)."""
    if not path or not str(path).strip():
        return None, "Missing file path."
    raw = str(path).strip()
    cand = raw if os.path.isabs(raw) else os.path.join(cfg["working_dir"], raw)
    real = os.path.realpath(cand)
    home = os.path.realpath(os.path.expanduser("~"))
    wdir = os.path.realpath(cfg["working_dir"])
    inside = lambda root: real == root or real.startswith(root + os.sep)
    if os.path.isabs(raw):
        if not (inside(wdir) or inside(home)):
            return None, f"Path not allowed (sirf home folder ya video working_dir ke andar): {raw}"
    elif not inside(wdir):
        # Relative paths resolve inside working_dir — ".." escaping it is rejected.
        return None, f"Path not allowed (sirf video working_dir ke andar): {raw}"
    if not os.path.exists(real):
        return None, f"File not found: {raw}"
    return real, None


def _auto_out(cfg: dict, tool: str, src_path: str, ext: str, args: dict) -> tuple[str | None, str | None]:
    """Resolve the output path: user 'out' (sandboxed) or auto-generated."""
    want = (args.get("out") or "").strip()
    if want:
        cand = want if os.path.isabs(want) else os.path.join(cfg["output_dir"], want)
        out = os.path.realpath(cand)
        wdir = os.path.realpath(cfg["working_dir"])
        if not (out == wdir or out.startswith(wdir + os.sep)):
            return None, f"Output path not allowed (sirf video working_dir ke andar): {want}"
    else:
        stem = os.path.splitext(os.path.basename(src_path or "video"))[0] or "video"
        out = os.path.join(cfg["output_dir"], f"{stem}_{tool}{ext}")
    if os.path.exists(out) and not args.get("overwrite"):
        return None, f"Output already exists: {out} (dubara banane ke liye 'overwrite: true' do)"
    return out, None


def _ff_ok(video_mod, config: dict | None) -> str | None:
    """Check ffmpeg availability. Returns error string or None when OK."""
    try:
        video_mod.resolve_ffmpeg(config or {})
    except Exception as exc:
        return str(exc) or _FFMPEG_INSTALL_HINT
    return None


def _run_safe(fn, *fargs, **fkwargs) -> dict:
    """Call a sibling engine op; convert return dict / VideoError to a report."""
    try:
        res = fn(*fargs, **fkwargs)
    except Exception as exc:
        return {"ok": False, "result": f"Video op failed: {exc}",
                "needs_confirmation": False}
    if isinstance(res, dict):
        out = res.get("output")
        extra = " ".join(f"{k}={v}" for k, v in res.items()
                         if k not in ("ok", "output") and not k.startswith("_"))
        result = f"Done. Output: {out}" if out else "Done."
        if extra:
            result += f" ({extra})"
        return {"ok": True, "result": result, "needs_confirmation": False}
    return {"ok": True, "result": f"Done: {res}", "needs_confirmation": False}


# ---------------------------------------------------------------------------
# per-tool runners: (args, dry_run, config) -> {"ok","result","needs_confirmation"}
# ---------------------------------------------------------------------------

def _r_probe(args, dry_run, config):
    cfg = _video_cfg(config)
    _ensure_dirs(cfg)
    src, err = _resolve_in(args.get("path"), cfg)
    if err:
        return {"ok": False, "result": err, "needs_confirmation": False}
    if dry_run:
        return {"ok": True, "result": f"Would probe video metadata: {src}",
                "needs_confirmation": False}
    vmod, _ = _load_engine()
    ferr = _ff_ok(vmod, config)
    if ferr:
        return {"ok": False, "result": ferr, "needs_confirmation": False}
    try:
        info = vmod.probe(src)
    except Exception as exc:
        return {"ok": False, "result": f"probe failed: {exc}",
                "needs_confirmation": False}
    dur = info.get("duration", "?")
    res = info.get("resolution") or f"{info.get('width','?')}x{info.get('height','?')}"
    return {"ok": True,
            "result": f"{src}: duration {dur}s, resolution {res}, "
                      f"codec {info.get('vcodec','?')}, audio {info.get('acodec','?')}",
            "needs_confirmation": False}


def _r_concat(args, dry_run, config):
    cfg = _video_cfg(config)
    _ensure_dirs(cfg)
    clips = args.get("clips") or []
    if isinstance(clips, str):
        clips = [c.strip() for c in clips.split(",") if c.strip()]
    if len(clips) < 2:
        return {"ok": False, "result": "concat needs at least 2 clips (clips=[...]).",
                "needs_confirmation": False}
    resolved = []
    for c in clips:
        src, err = _resolve_in(c, cfg)
        if err:
            return {"ok": False, "result": err, "needs_confirmation": False}
        resolved.append(src)
    out, err = _auto_out(cfg, "concat", resolved[0], ".mp4", args)
    if err:
        return {"ok": False, "result": err, "needs_confirmation": False}
    if dry_run:
        return {"ok": True,
                "result": f"Would join {len(resolved)} clips into {out}",
                "needs_confirmation": False}
    vmod, _ = _load_engine()
    ferr = _ff_ok(vmod, config)
    if ferr:
        return {"ok": False, "result": ferr, "needs_confirmation": False}
    return _run_safe(vmod.concat, resolved, out,
                     overwrite=bool(args.get("overwrite")))


def _r_trim(args, dry_run, config):
    cfg = _video_cfg(config)
    _ensure_dirs(cfg)
    src, err = _resolve_in(args.get("path"), cfg)
    if err:
        return {"ok": False, "result": err, "needs_confirmation": False}
    try:
        start = float(args.get("start", 0))
        end = float(args.get("end", 0))
    except (TypeError, ValueError):
        return {"ok": False, "result": "start/end must be numbers (seconds).",
                "needs_confirmation": False}
    if end <= start:
        return {"ok": False, "result": "end must be greater than start.",
                "needs_confirmation": False}
    out, err = _auto_out(cfg, "trim", src, ".mp4", args)
    if err:
        return {"ok": False, "result": err, "needs_confirmation": False}
    if dry_run:
        return {"ok": True,
                "result": f"Would cut {start}s–{end}s from {src} -> {out}",
                "needs_confirmation": False}
    vmod, _ = _load_engine()
    ferr = _ff_ok(vmod, config)
    if ferr:
        return {"ok": False, "result": ferr, "needs_confirmation": False}
    return _run_safe(vmod.trim, src, start, end, out,
                     overwrite=bool(args.get("overwrite")))


def _r_remove_silence(args, dry_run, config):
    cfg = _video_cfg(config)
    _ensure_dirs(cfg)
    src, err = _resolve_in(args.get("path"), cfg)
    if err:
        return {"ok": False, "result": err, "needs_confirmation": False}
    out, err = _auto_out(cfg, "remove_silence", src, ".mp4", args)
    if err:
        return {"ok": False, "result": err, "needs_confirmation": False}
    try:
        thr = float(args.get("threshold_db", -30.0))
        msil = float(args.get("min_silence", 0.5))
    except (TypeError, ValueError):
        return {"ok": False, "result": "threshold_db/min_silence must be numbers.",
                "needs_confirmation": False}
    if dry_run:
        return {"ok": True,
                "result": f"Would cut silent parts (< {thr} dB, >= {msil}s) from {src} -> {out}",
                "needs_confirmation": False}
    vmod, _ = _load_engine()
    ferr = _ff_ok(vmod, config)
    if ferr:
        return {"ok": False, "result": ferr, "needs_confirmation": False}
    return _run_safe(vmod.remove_silence, src, out,
                     threshold_db=thr, min_silence=msil,
                     overwrite=bool(args.get("overwrite")))


def _r_mix_voiceover(args, dry_run, config):
    cfg = _video_cfg(config)
    _ensure_dirs(cfg)
    video, err = _resolve_in(args.get("video"), cfg)
    if err:
        return {"ok": False, "result": f"video: {err}", "needs_confirmation": False}
    voice, err = _resolve_in(args.get("voiceover"), cfg)
    if err:
        return {"ok": False, "result": f"voiceover: {err}", "needs_confirmation": False}
    music = None
    if args.get("music"):
        music, err = _resolve_in(args.get("music"), cfg)
        if err:
            return {"ok": False, "result": f"music: {err}", "needs_confirmation": False}
    out, err = _auto_out(cfg, "voiceover", video, ".mp4", args)
    if err:
        return {"ok": False, "result": err, "needs_confirmation": False}
    try:
        duck = float(args.get("duck_level", 0.25))
    except (TypeError, ValueError):
        return {"ok": False, "result": "duck_level must be a number.",
                "needs_confirmation": False}
    if dry_run:
        return {"ok": True,
                "result": f"Would lay voiceover {voice} over {video} -> {out}"
                          + (f" (music ducked to {duck})" if music else ""),
                "needs_confirmation": False}
    vmod, _ = _load_engine()
    ferr = _ff_ok(vmod, config)
    if ferr:
        return {"ok": False, "result": ferr, "needs_confirmation": False}
    return _run_safe(vmod.mix_voiceover, video, voice, out,
                     music=music, duck_level=duck,
                     overwrite=bool(args.get("overwrite")))


def _r_add_text(args, dry_run, config):
    cfg = _video_cfg(config)
    _ensure_dirs(cfg)
    src, err = _resolve_in(args.get("path"), cfg)
    if err:
        return {"ok": False, "result": err, "needs_confirmation": False}
    text = (args.get("text") or "").strip()
    if not text:
        return {"ok": False, "result": "Missing 'text' to overlay.",
                "needs_confirmation": False}
    out, err = _auto_out(cfg, "caption", src, ".mp4", args)
    if err:
        return {"ok": False, "result": err, "needs_confirmation": False}
    position = str(args.get("position", "bottom")).strip().lower() or "bottom"
    if position not in ("top", "center", "bottom"):
        position = "bottom"
    try:
        fontsize = int(args.get("fontsize", 48))
    except (TypeError, ValueError):
        fontsize = 48
    try:
        start = float(args.get("start", 0.0))
    except (TypeError, ValueError):
        start = 0.0
    end = args.get("end")
    try:
        end = float(end) if end not in (None, "") else None
    except (TypeError, ValueError):
        end = None
    kwargs = dict(position=position, start=start, end=end,
                  fontsize=fontsize,
                  fontcolor=str(args.get("fontcolor", "white")),
                  overwrite=bool(args.get("overwrite")))
    ff = (args.get("fontfile") or _video_cfg(config)["font_path"]).strip()
    if ff:
        kwargs["fontfile"] = ff
    if dry_run:
        return {"ok": True,
                "result": f'Would overlay text "{text[:40]}" on {src} ({position}) -> {out}',
                "needs_confirmation": False}
    vmod, _ = _load_engine()
    ferr = _ff_ok(vmod, config)
    if ferr:
        return {"ok": False, "result": ferr, "needs_confirmation": False}
    return _run_safe(vmod.add_text, src, text, out, **kwargs)


def _r_to_vertical(args, dry_run, config):
    cfg = _video_cfg(config)
    _ensure_dirs(cfg)
    src, err = _resolve_in(args.get("path"), cfg)
    if err:
        return {"ok": False, "result": err, "needs_confirmation": False}
    out, err = _auto_out(cfg, "vertical", src, ".mp4", args)
    if err:
        return {"ok": False, "result": err, "needs_confirmation": False}
    try:
        w = int(args.get("width", 1080)); h = int(args.get("height", 1920))
    except (TypeError, ValueError):
        w, h = 1080, 1920
    if dry_run:
        return {"ok": True,
                "result": f"Would convert {src} to vertical {w}x{h} -> {out}",
                "needs_confirmation": False}
    vmod, _ = _load_engine()
    ferr = _ff_ok(vmod, config)
    if ferr:
        return {"ok": False, "result": ferr, "needs_confirmation": False}
    return _run_safe(vmod.to_vertical, src, out, width=w, height=h,
                     overwrite=bool(args.get("overwrite")))


def _r_loudnorm(args, dry_run, config):
    cfg = _video_cfg(config)
    _ensure_dirs(cfg)
    src, err = _resolve_in(args.get("path"), cfg)
    if err:
        return {"ok": False, "result": err, "needs_confirmation": False}
    out, err = _auto_out(cfg, "loudnorm", src, ".mp4", args)
    if err:
        return {"ok": False, "result": err, "needs_confirmation": False}
    if dry_run:
        return {"ok": True,
                "result": f"Would normalize loudness of {src} -> {out}",
                "needs_confirmation": False}
    vmod, _ = _load_engine()
    ferr = _ff_ok(vmod, config)
    if ferr:
        return {"ok": False, "result": ferr, "needs_confirmation": False}
    return _run_safe(vmod.loudnorm, src, out, overwrite=bool(args.get("overwrite")))


def _r_extract_audio(args, dry_run, config):
    cfg = _video_cfg(config)
    _ensure_dirs(cfg)
    src, err = _resolve_in(args.get("path"), cfg)
    if err:
        return {"ok": False, "result": err, "needs_confirmation": False}
    out, err = _auto_out(cfg, "audio", src, ".mp3", args)
    if err:
        return {"ok": False, "result": err, "needs_confirmation": False}
    if dry_run:
        return {"ok": True,
                "result": f"Would extract audio from {src} -> {out}",
                "needs_confirmation": False}
    vmod, _ = _load_engine()
    ferr = _ff_ok(vmod, config)
    if ferr:
        return {"ok": False, "result": ferr, "needs_confirmation": False}
    return _run_safe(vmod.extract_audio, src, out, overwrite=bool(args.get("overwrite")))


def _r_thumbnail(args, dry_run, config):
    cfg = _video_cfg(config)
    _ensure_dirs(cfg)
    src, err = _resolve_in(args.get("path"), cfg)
    if err:
        return {"ok": False, "result": err, "needs_confirmation": False}
    try:
        at = float(args.get("at_seconds", 1.0))
    except (TypeError, ValueError):
        at = 1.0
    out, err = _auto_out(cfg, "thumbnail", src, ".png", args)
    if err:
        return {"ok": False, "result": err, "needs_confirmation": False}
    if dry_run:
        return {"ok": True,
                "result": f"Would grab thumbnail at {at}s from {src} -> {out}",
                "needs_confirmation": False}
    vmod, _ = _load_engine()
    ferr = _ff_ok(vmod, config)
    if ferr:
        return {"ok": False, "result": ferr, "needs_confirmation": False}
    return _run_safe(vmod.thumbnail, src, at, out, overwrite=bool(args.get("overwrite")))


def _r_documentary_short(args, dry_run, config):
    cfg = _video_cfg(config)
    _ensure_dirs(cfg)
    clips_dir, err = _resolve_in(args.get("clips_dir"), cfg)
    if err:
        return {"ok": False, "result": f"clips_dir: {err}", "needs_confirmation": False}
    if not os.path.isdir(clips_dir):
        return {"ok": False, "result": f"clips_dir is not a folder: {clips_dir}",
                "needs_confirmation": False}
    voice, err = _resolve_in(args.get("voiceover_mp3"), cfg)
    if err:
        return {"ok": False, "result": f"voiceover_mp3: {err}", "needs_confirmation": False}
    music = None
    if args.get("background_music"):
        music, err = _resolve_in(args.get("background_music"), cfg)
        if err:
            return {"ok": False, "result": f"background_music: {err}",
                    "needs_confirmation": False}
    out, err = _auto_out(cfg, "documentary", voice, ".mp4", args)
    if err:
        return {"ok": False, "result": err, "needs_confirmation": False}
    if dry_run:
        return {"ok": True,
                "result": f"Would build documentary Short: clips from {clips_dir} + "
                          f"voiceover {voice} -> {out}",
                "needs_confirmation": False}
    vmod, pmod = _load_engine()
    ferr = _ff_ok(vmod, config)
    if ferr:
        return {"ok": False, "result": ferr, "needs_confirmation": False}
    return _run_safe(pmod.documentary_short, clips_dir, voice, out,
                     config=config, background_music=music,
                     overwrite=bool(args.get("overwrite")))


def _r_voiceover_merge(args, dry_run, config):
    cfg = _video_cfg(config)
    _ensure_dirs(cfg)
    video, err = _resolve_in(args.get("video"), cfg)
    if err:
        return {"ok": False, "result": f"video: {err}", "needs_confirmation": False}
    audio, err = _resolve_in(args.get("audio"), cfg)
    if err:
        return {"ok": False, "result": f"audio: {err}", "needs_confirmation": False}
    out, err = _auto_out(cfg, "merged", video, ".mp4", args)
    if err:
        return {"ok": False, "result": err, "needs_confirmation": False}
    if dry_run:
        return {"ok": True,
                "result": f"Would merge audio {audio} into {video} -> {out}",
                "needs_confirmation": False}
    vmod, pmod = _load_engine()
    ferr = _ff_ok(vmod, config)
    if ferr:
        return {"ok": False, "result": ferr, "needs_confirmation": False}
    return _run_safe(pmod.voiceover_merge, video, audio, out,
                     config=config, overwrite=bool(args.get("overwrite")))


# ---------------------------------------------------------------------------
# registry (same style as core.actions.ACTIONS)
# ---------------------------------------------------------------------------

def _entry(description: str, argmap: dict, needs_confirmation: bool, run) -> dict:
    return {"description": description, "args": argmap,
            "needs_confirmation": needs_confirmation, "run": run}


VIDEO_TOOLS: dict[str, dict] = {
    "video_probe": _entry(
        "Get video metadata (duration, resolution, codecs). ('probe karo', info dekho)",
        {"path": "video file path",
         "out": "optional output path (auto-generated if omitted)",
         "overwrite": "true to overwrite an existing output"}, False, _r_probe),
    "video_concat": _entry(
        "Join multiple clips into one video. (Trigger words: 'jor do', 'clips jor do')",
        {"clips": "list of clip file paths (or comma-separated string)",
         "out": "optional output path", "overwrite": "true to overwrite"}, True, _r_concat),
    "video_trim": _entry(
        "Cut a section from a video between start and end seconds. ('kaat do', 'trim karo')",
        {"path": "video file path", "start": "start seconds",
         "end": "end seconds", "out": "optional output path",
         "overwrite": "true to overwrite"}, True, _r_trim),
    "video_remove_silence": _entry(
        "Cut silent parts from a video. ('khamoshi kaat do')",
        {"path": "video file path", "threshold_db": "silence threshold dB (default -30)",
         "min_silence": "min silence length in seconds (default 0.5)",
         "out": "optional output path", "overwrite": "true to overwrite"}, True, _r_remove_silence),
    "video_mix_voiceover": _entry(
        "Lay a voiceover MP3 over a video, optionally ducking background music. ('voiceover lagao')",
        {"video": "video file path", "voiceover": "voiceover audio file path",
         "music": "optional background music path",
         "duck_level": "music volume under voiceover 0-1 (default 0.25)",
         "out": "optional output path", "overwrite": "true to overwrite"}, True, _r_mix_voiceover),
    "video_add_text": _entry(
        "Burn text/caption onto a video for a time range. ('text lagao', 'caption dalo')",
        {"path": "video file path", "text": "text to overlay",
         "position": "top|center|bottom (default bottom)",
         "start": "start seconds (default 0)", "end": "end seconds (optional)",
         "fontsize": "font size (default 48)", "fontcolor": "color (default white)",
         "fontfile": "optional font file path",
         "out": "optional output path", "overwrite": "true to overwrite"}, True, _r_add_text),
    "video_to_vertical": _entry(
        "Convert to 1080x1920 vertical for Shorts. ('vertical banao')",
        {"path": "video file path", "width": "default 1080", "height": "default 1920",
         "out": "optional output path", "overwrite": "true to overwrite"}, True, _r_to_vertical),
    "video_loudnorm": _entry(
        "Normalize loudness of a video. ('awaz tez karo', 'awaz barabar karo')",
        {"path": "video file path", "out": "optional output path",
         "overwrite": "true to overwrite"}, True, _r_loudnorm),
    "video_extract_audio": _entry(
        "Extract the audio track of a video as MP3. ('audio nikalo', 'awaz nikalo')",
        {"path": "video file path", "out": "optional output path",
         "overwrite": "true to overwrite"}, False, _r_extract_audio),
    "video_thumbnail": _entry(
        "Grab a still thumbnail image from a video. ('thumbnail banao')",
        {"path": "video file path", "at_seconds": "frame time (default 1.0)",
         "out": "optional output path", "overwrite": "true to overwrite"}, False, _r_thumbnail),
    "video_documentary_short": _entry(
        "ONE-COMMAND documentary Short: concat clips in a folder, fit to voiceover length, "
        "mix voiceover, normalize, vertical 1080x1920. ('documentary banao', 'short banao')",
        {"clips_dir": "folder containing clip files",
         "voiceover_mp3": "voiceover audio file path",
         "background_music": "optional background music path",
         "out": "optional output path", "overwrite": "true to overwrite"}, True, _r_documentary_short),
    "video_voiceover_merge": _entry(
        "Merge one audio file into one video (replace/add audio track). ('audio milao', 'awaz milao')",
        {"video": "video file path", "audio": "audio file path",
         "out": "optional output path", "overwrite": "true to overwrite"}, True, _r_voiceover_merge),
}

TOOL_NAMES = set(VIDEO_TOOLS)

# Rendering ops that change media -> need confirmation. The three safe
# read-only ops (probe, thumbnail, extract_audio) run without it.
_SAFE_READONLY_VIDEO = {"video_probe", "video_thumbnail", "video_extract_audio"}


def list_tools() -> list[dict]:
    """Return [{"name","description","args"}] for the LLM planner."""
    return [{"name": name,
             "description": entry["description"],
             "args": entry["args"]}
            for name, entry in VIDEO_TOOLS.items()]


def dispatch(name: str, args: dict | None = None, dry_run: bool = False,
             config: dict | None = None, confirmed: bool = False) -> dict:
    """Dispatch a video tool.

    Returns {"ok","result","needs_confirmation"}. A confirmation-requiring
    tool called with confirmed=False returns {"ok": True, "needs_confirmation":
    True} without running — call again with confirmed=True to render.
    """
    args = dict(args or {})
    entry = VIDEO_TOOLS.get(name)
    if entry is None:
        return {"ok": False, "result": f"Unknown video tool '{name}'.",
                "needs_confirmation": False}
    if dry_run:
        return entry["run"](args, True, config)
    if entry["needs_confirmation"] and not confirmed:
        return {"ok": True,
                "result": (f"'{name}' video render karega — confirm karne ke "
                           f"liye 'haan banao' likho, ya text mode me y/n."),
                "needs_confirmation": True}
    try:
        result = entry["run"](args, False, config)
    except RuntimeError as exc:  # engine missing / ffmpeg missing
        return {"ok": False, "result": str(exc), "needs_confirmation": False}
    except Exception as exc:
        return {"ok": False, "result": f"'{name}' failed: {exc}",
                "needs_confirmation": False}
    if not isinstance(result, dict) or "ok" not in result:
        return {"ok": False, "result": f"'{name}' returned an invalid result.",
                "needs_confirmation": False}
    result.setdefault("needs_confirmation", False)
    return result
