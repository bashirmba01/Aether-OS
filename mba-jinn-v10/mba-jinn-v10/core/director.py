# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Script -> finished video pipeline (MBA JINN v4 director).

Ye module poori "script se video" chain chalata hai:

    script text -> scenes (LLM ya fallback) -> voiceover (TTS)
    -> har scene ke liye stock clip -> trim -> concat
    -> voiceover mix -> loudnorm -> vertical 1080x1920

Tool layer (public API):

    TOOL_NAMES = {"make_video_from_script"}
    list_tools()   -> [{"name","description","args"}]
    dispatch(name, args, config, *, llm=None, progress_cb=None)
    split_scenes(script_text, llm=None) -> [{"narration","query"}]
    make_video_from_script(script_text, *, config, llm=None,
                           progress_cb=None, run_dir=None,
                           style="documentary_short") -> {"ok","result","run_dir"}

Video kaam ``core.video_tools`` ke through hota hai (defensive import:
agar module nahi hai to steps crash nahi karte, sirf fail dict dete hain).
Media (stock clips) aur TTS ke sibling modules lazily import hote hain.
"""

from __future__ import annotations

import json
import os
import re
import shutil
from datetime import datetime
from pathlib import Path

# ---------------------------------------------------------------------------
# defensive video-engine import (sibling modules may still be missing)
# ---------------------------------------------------------------------------

try:
    from core import video_tools as _vt
    _VIDEO_OK = True
except Exception:
    _vt = None
    _VIDEO_OK = False


def _video_missing() -> dict:
    """Fail dict used whenever the video engine is not importable."""
    return {
        "ok": False,
        "result": ("Video engine abhi tayyar nahi — MBA JINN v4 ka video "
                   "module chahiye. (The video engine is not ready yet.)"),
    }


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------

_SCENE_SYSTEM_HINT = (
    'Split this script into at most 6 scenes. Reply ONLY JSON: '
    '[{"narration": "...", "query": "english stock-video search words"}, ...]'
)

_DURATION_RE = re.compile(r"[Dd]uration[:= ]\s*([\d.]+)")
_OUTPUT_RE = re.compile(r"Output:\s*(\S+)")
_SENTENCE_SPLIT_RE = re.compile(r"[.!?\n]+")


def _data_dir(config: dict) -> str:
    paths = (config or {}).get("paths") or {}
    return os.path.expanduser(paths.get("data_dir") or "~/.stonic")


def _resolve_run_dir(config: dict, run_dir: str | None) -> str:
    """Pick the run folder: explicit override or <data_dir>/runs/<stamp>/."""
    if run_dir:
        return os.path.abspath(os.path.expanduser(str(run_dir)))
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return os.path.join(_data_dir(config), "runs", stamp)


def _video_output_dir(config: dict) -> str:
    """Mirror core.video_tools._video_cfg output_dir resolution."""
    v = (config or {}).get("video") or {}
    working = os.path.expanduser(v.get("working_dir") or "~/.stonic/video")
    return os.path.expanduser(v.get("output_dir") or os.path.join(working, "output"))


def _auto_out_name(output_dir: str, src_path: str, tool: str) -> str:
    """Expected auto-generated output name: <stem>_<tool>.mp4 (video_tools._auto_out)."""
    stem = os.path.splitext(os.path.basename(src_path or "video"))[0] or "video"
    return os.path.join(output_dir, f"{stem}_{tool}.mp4")


def _parse_output_path(result_text: str, fallback: str) -> str:
    """Pull the 'Output: <path>' path out of a video_tools result string."""
    match = _OUTPUT_RE.search(result_text or "")
    if match:
        return match.group(1)
    return fallback


def _media_files(got) -> list:
    """Normalize collect_media() return -> list of file paths."""
    if got is None:
        return []
    if isinstance(got, dict):
        files = got.get("files") or []
    elif isinstance(got, (list, tuple)):
        files = got
    else:
        files = getattr(got, "files", None) or []
    return [str(f) for f in files if f]


# ---------------------------------------------------------------------------
# scene splitting
# ---------------------------------------------------------------------------

def _parse_scenes_json(reply: str, script_text: str) -> list[dict]:
    """Extract a JSON scene list from an LLM reply. Raises on any problem."""
    match = re.search(r"\[.*\]", reply or "", re.S)
    if not match:
        raise ValueError("no JSON array in reply")
    data = json.loads(match.group(0))
    if not isinstance(data, list) or not data:
        raise ValueError("JSON is not a non-empty list")
    scenes = []
    for item in data[:6]:
        if not isinstance(item, dict):
            continue
        narration = str(item.get("narration") or "").strip()
        if not narration:
            continue
        query = str(item.get("query") or "").strip()
        if not query:
            query = " ".join(narration.split()[:8])
        scenes.append({"narration": narration, "query": query})
    if not scenes:
        raise ValueError("no usable scenes in JSON")
    return scenes


def _fallback_scenes(script_text: str) -> list[dict]:
    """Split into sentences, group into at most 6 chunks."""
    parts = [p.strip() for p in _SENTENCE_SPLIT_RE.split(script_text) if p.strip()]
    if not parts:
        return []
    n_chunks = min(6, len(parts))
    chunk_size = max(1, -(-len(parts) // n_chunks))  # ceil division
    scenes = []
    for i in range(0, len(parts), chunk_size):
        narration = " ".join(parts[i:i + chunk_size]).strip()
        if narration:
            scenes.append({
                "narration": narration,
                "query": " ".join(narration.split()[:8]),
            })
    return scenes[:6]


def split_scenes(script_text: str, llm=None) -> list[dict]:
    """Split a script into at most 6 scenes: [{"narration","query"}].

    Tries the LLM first (when available); any failure falls back to a
    sentence-based splitter. Never raises.
    """
    text = (script_text or "").strip()
    if not text:
        return []
    if llm is not None:
        try:
            if llm.is_available():
                prompt = f"{_SCENE_SYSTEM_HINT}\n\nScript:\n{text}"
                reply = llm.chat([{"role": "user", "content": prompt}])
                return _parse_scenes_json(reply, text)
        except Exception:
            pass
    return _fallback_scenes(text)


# ---------------------------------------------------------------------------
# main pipeline
# ---------------------------------------------------------------------------

def make_video_from_script(
    script_text: str,
    *,
    config: dict | None = None,
    llm=None,
    progress_cb=None,
    run_dir: str | None = None,
    style: str = "documentary_short",
) -> dict:
    """Build a finished video from a script.

    Returns {"ok","result","run_dir"} — ok True mein result final mp4 ka
    absolute path hota hai, ok False mein error message.
    """
    config = config or {}
    if not _VIDEO_OK:
        return _video_missing()

    run_dir = _resolve_run_dir(config, run_dir)
    run_path = Path(run_dir)

    def _progress(stage: str, msg: str) -> None:
        if progress_cb is not None:
            try:
                progress_cb(stage, msg)
            except Exception:
                pass

    def _fail(msg: str) -> dict:
        return {"ok": False, "result": msg, "run_dir": str(run_path)}

    def _vt_step(tool_name: str, args: dict) -> tuple[str | None, dict | None]:
        """Run one video_tools op; return (output_path, fail_dict)."""
        res = _vt.dispatch(tool_name, args, config=config, confirmed=True)
        if not isinstance(res, dict) or not res.get("ok"):
            detail = (res or {}).get("result", "unknown error")
            return None, _fail(
                f"Step '{tool_name}' fail hua: {detail} "
                f"(step '{tool_name}' failed)"
            )
        return str(res.get("result") or ""), None

    try:
        run_path.mkdir(parents=True, exist_ok=True)
    except Exception as exc:
        return _fail(f"Run folder nahi ban saka: {exc}")

    script = (script_text or "").strip()
    if not script:
        return _fail("Script khali hai. (The script is empty — pehle script text do.)")

    # --- 1. scenes ---------------------------------------------------------
    _progress("scenes", "Script ko scenes me baant raha hun... (splitting script into scenes)")
    scenes = split_scenes(script, llm)
    if not scenes:
        return _fail("Script se koi scene nahi bana. (No scenes could be made from the script.)")

    # --- 2. voiceover ------------------------------------------------------
    _progress("voiceover", "Voiceover bana raha hun... (generating voiceover)")
    try:
        from core.tts import make_tts
    except Exception:
        return _fail("TTS module nahi mila (core/tts) — voiceover ke liye MBA JINN v4 ka tts module chahiye.")
    try:
        tts = make_tts(config)
        vo_path = str(run_path / "voiceover.mp3")
        vo_path = str(tts.speak(script, vo_path))
    except Exception as exc:
        return _fail(f"Voiceover fail hua: {exc}")

    # --- 3. total voiceover duration ---------------------------------------
    probe = _vt.dispatch("video_probe", {"path": vo_path}, config=config, confirmed=True)
    total_dur: float | None = None
    if isinstance(probe, dict) and probe.get("ok"):
        match = _DURATION_RE.search(str(probe.get("result") or ""))
        if match:
            try:
                total_dur = float(match.group(1))
            except ValueError:
                total_dur = None
    if not total_dur or total_dur <= 0:
        total_dur = 5.0 * len(scenes)

    # --- 4. media: one clip per scene --------------------------------------
    _progress("media", "Scenes ke liye clips la raha hun... (fetching clips for scenes)")
    # NOTE: importlib.import_module consults sys.modules FIRST, unlike
    # "from core import media" which short-circuits via the package attribute
    # once the real submodule was imported elsewhere. That keeps test fakes
    # (patched into sys.modules) working.
    try:
        import importlib
        media_mod = importlib.import_module("core.media")
    except Exception:
        return _fail("Media module nahi mila (core/media) — clips ke liye MBA JINN v4 ka media module chahiye.")

    output_dir = _video_output_dir(config)
    scene_dur = total_dur / len(scenes)
    trimmed: list[str] = []
    prev_clip: str | None = None

    for i, scene in enumerate(scenes):
        try:
            got = media_mod.collect_media(
                scene.get("query", ""),
                kind="video",
                count=2,
                config=config,
                run_dir=str(run_path),
            )
        except Exception as exc:
            return _fail(f"Scene {i + 1} ke liye media lane me error: {exc}")
        files = _media_files(got)
        clip = files[0] if files else prev_clip
        if not clip:
            return _fail(
                f"Scene {i + 1} ke liye koi clip nahi mila. "
                f"(No clip found for scene {i + 1}.)"
            )
        prev_clip = clip
        text, fail = _vt_step(
            "video_trim",
            {"path": clip, "start": 0, "end": round(scene_dur, 2), "overwrite": True},
        )
        if fail:
            fail["result"] = fail["result"].replace(
                f"Step 'video_trim'", f"Step 'video_trim' (scene {i + 1})", 1
            )
            return fail
        trimmed.append(_parse_output_path(text, _auto_out_name(output_dir, clip, "trim")))

    # --- 5. edit chain ------------------------------------------------------
    _progress("edit", "Video edit ho raha hai... (editing video)")
    text, fail = _vt_step("video_concat", {"clips": trimmed, "overwrite": True})
    if fail:
        return fail
    concat_out = _parse_output_path(text, _auto_out_name(output_dir, trimmed[0], "concat"))

    text, fail = _vt_step(
        "video_mix_voiceover",
        {"video": concat_out, "voiceover": vo_path, "overwrite": True},
    )
    if fail:
        return fail
    mix_out = _parse_output_path(text, _auto_out_name(output_dir, concat_out, "voiceover"))

    text, fail = _vt_step("video_loudnorm", {"path": mix_out, "overwrite": True})
    if fail:
        return fail
    loud_out = _parse_output_path(text, _auto_out_name(output_dir, mix_out, "loudnorm"))

    text, fail = _vt_step("video_to_vertical", {"path": loud_out, "overwrite": True})
    if fail:
        return fail
    final = _parse_output_path(text, _auto_out_name(output_dir, loud_out, "vertical"))

    # --- 6. credits sidecar -------------------------------------------------
    result_text = final
    credits_src = run_path / "media" / "credits.json"
    if credits_src.is_file():
        credits_dst = Path(f"{final}_credits.json")
        try:
            credits_dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(credits_src, credits_dst)
            result_text = f"{final}\nCredits: {credits_dst}"
        except Exception:
            fallback_dst = output_dir / f"{Path(final).name}_credits.json"
            try:
                fallback_dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(credits_src, fallback_dst)
                result_text = f"{final}\nCredits: {fallback_dst}"
            except Exception:
                pass

    _progress("done", "Video tayyar ho gaya. (Video is ready.)")
    return {"ok": True, "result": result_text, "run_dir": str(run_path)}


# ---------------------------------------------------------------------------
# tool registry (planner-friendly, like core.actions / core.video_tools)
# ---------------------------------------------------------------------------

TOOL_NAMES = {"make_video_from_script"}


def list_tools() -> list[dict]:
    """Return [{"name","description","args"}] for the LLM planner."""
    return [{
        "name": "make_video_from_script",
        "description": (
            "Script se puri documentary-style vertical video banao: scenes split, "
            "voiceover, har scene ke liye stock clip, trim, concat, voiceover mix, "
            "loudnorm, vertical 1080x1920. "
            "(Trigger words: 'is script ki video banao', 'script se video banao', "
            "'documentary banao')"
        ),
        "args": {
            "script_text": "poora script text (required)",
            "style": "video style, default 'documentary_short'",
            "run_dir": "optional custom run folder (default <data_dir>/runs/<stamp>/)",
        },
    }]


def dispatch(name: str, args: dict | None = None, config: dict | None = None,
             *, llm=None, progress_cb=None) -> dict:
    """Route a director tool call. Never raises — failures come back as dicts."""
    try:
        if name == "make_video_from_script":
            args = dict(args or {})
            return make_video_from_script(
                args.get("script_text", ""),
                config=config or {},
                llm=llm,
                progress_cb=progress_cb,
                run_dir=args.get("run_dir"),
                style=args.get("style") or "documentary_short",
            )
        return {
            "ok": False,
            "result": f"Unknown director tool '{name}'.",
            "run_dir": None,
        }
    except Exception as exc:
        return {
            "ok": False,
            "result": f"Director error: {exc}",
            "run_dir": None,
        }
