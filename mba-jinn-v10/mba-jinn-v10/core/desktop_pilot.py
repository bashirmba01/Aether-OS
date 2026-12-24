"""Streaming Line-by-Line Desktop Pilot for Aether OS & MBA JINN.

Implements Freefall-grade end-to-end execution across Windows desktop & browsers:
  - 0-ms Instant Commands (`core.instant_commands`)
  - Streaming multi-provider planner (`Gemini`, `OpenRouter`, `OpenAI`, `Ollama`, `Anthropic`)
    yielding one executable command per newline
  - Coordinate space normalization (`0..1000` for Gemini/Qwen3-VL/Holo3/DeepSeek -> pixels)
  - Numbered UIA `#N` element targeting (`el_press #N`, `el_type #N "..."`, `el_focus #N`)
  - Multi-tier `PilotSafetyGate` + 30 s HUD Countdown Confirmation Pill
  - Three explicit execution modes (`dry_run` | `background` | `drive`) + Esc×2 KillSwitch
  - Zoomed `inspect X Y W H` re-capture + post-action verification + Six Clocks metrics
  - Live SSE `task_progress` steps, `target_preview` overlay cues, and `clock_report`
"""
from __future__ import annotations

import base64
from dataclasses import dataclass, field
import io
import json
import os
import re
import time
import urllib.parse
import webbrowser
from typing import Any, Callable, Iterator

import requests
from PIL import Image

from core.config import get
from core.event_bus import publish
from core import hands as hands_mod
from core import instant_commands as instant_mod
from core import killswitch as ks_mod
from core import motion_guard as mg_mod
from core import policy as policy_mod
from core import safety_gate as sg_mod
from core import uia_worker as uia_mod

GRID_MAX = 1000
MAX_WAIT_MS = 10_000
MAX_TYPE_CHARS = 2_000
DRIVE_TYPE_MAX_CHARS = 1_000

_NORM1000_HINTS = ("gemini", "qwen3-vl", "qwen3.5", "holo3", "holo-3", "deepseek")

_BULLET_PREFIX = re.compile(r"^\s*(?:[-*•]+|\d+[.)])\s+")
_ELEMENT_PREFIX = re.compile(r"^#(\d{1,5})\b(.*)$")
_SCROLL_AMT_PER_NOTCH = 120


@dataclass
class ParsedCommand:
    verb: str
    args: dict[str, Any]
    raw: str
    element_n: int | None = None
    point: tuple[int, int] | None = None


@dataclass
class PilotClocks:
    observe_ms: float = 0.0
    think_ms: float = 0.0
    gate_ms: float = 0.0
    dispatch_ms: float = 0.0
    app_ms: float = 0.0
    total_ms: float = 0.0

    def to_dict(self) -> dict[str, float]:
        return {
            "observeMs": round(self.observe_ms, 1),
            "thinkMs": round(self.think_ms, 1),
            "gateMs": round(self.gate_ms, 1),
            "dispatchMs": round(self.dispatch_ms, 1),
            "appMs": round(self.app_ms, 1),
            "totalMs": round(self.total_ms, 1),
        }


def uses_norm1000(model_name: str, provider_name: str = "") -> bool:
    blob = f"{provider_name} {model_name}".lower()
    return any(h in blob for h in _NORM1000_HINTS)


def _scale_coord(v: int, size: int, norm1000: bool) -> int:
    if not norm1000:
        return max(0, min(size - 1, int(v)))
    clamped = max(0, min(GRID_MAX, int(v)))
    return max(0, min(size - 1, int(round((clamped / 1000.0) * max(1, size - 1)))))


def _scale_len(v: int, size: int, norm1000: bool) -> int:
    if not norm1000:
        return max(1, int(v))
    return max(1, int(round((max(1, int(v)) / 1000.0) * size)))


def _unquote(text: str) -> str:
    s = str(text or "").strip()
    if len(s) >= 2 and s[0] == '"' and s[-1] == '"':
        inner = s[1:-1]
        return inner.replace('\\n', '\n').replace('\\t', '\t').replace('\\"', '"').replace('\\\\', '\\')
    if len(s) >= 2 and s[0] == "'" and s[-1] == "'":
        return s[1:-1]
    return s


def parse_command_line(
    line: str,
    *,
    frame_w: int = 1280,
    frame_h: int = 720,
    norm1000: bool = False,
    elements: dict[int, dict[str, Any]] | None = None,
) -> ParsedCommand | None:
    """Parse one canonical command line emitted by the streaming planner."""
    raw = str(line or "").strip()
    if not raw or raw.startswith("```") or raw.startswith("# "):
        return None
    raw = _BULLET_PREFIX.sub("", raw).strip()
    if raw.startswith("`") and raw.endswith("`") and len(raw) > 2:
        raw = raw[1:-1].strip()
    if not raw:
        return None

    parts = raw.split(None, 1)
    verb = parts[0].lower()
    rest = parts[1].strip() if len(parts) > 1 else ""

    aliases = {
        "doubleclick": "double", "double_click": "double", "dblclick": "double",
        "rightclick": "click", "mouse_move": "move", "hover": "move",
        "hotkey": "press", "key": "press", "keypress": "press",
        "sleep": "wait", "finish": "done", "write": "type",
        "launch": "open",
    }
    if verb in aliases:
        if verb == "rightclick" and "right" not in rest.lower():
            rest = f"{rest} right".strip()
        verb = aliases[verb]

    if verb == "clear":
        return ParsedCommand("clear", {}, raw)

    if verb in ("numbers", "show_numbers"):
        return ParsedCommand("numbers", {}, raw)

    if verb == "click_num":
        nums = [int(x) for x in re.findall(r"\d+", rest)[:1]]
        if not nums:
            return None
        return ParsedCommand("click_num", {"n": nums[0]}, raw, element_n=nums[0])

    if verb in ("say", "done", "note"):
        return ParsedCommand(verb, {"text": _unquote(rest)[:600]}, raw)

    if verb == "open":
        return ParsedCommand("open", {"target": _unquote(rest)[:200]}, raw)

    if verb == "type":
        if rest.startswith("#"):
            em = _ELEMENT_PREFIX.match(rest)
            if not em:
                return None
            n = int(em.group(1))
            txt = _unquote(em.group(2).strip())[:MAX_TYPE_CHARS]
            el = (elements or {}).get(n)
            c = el.get("center") if el else None
            pt = (int(c[0]), int(c[1])) if isinstance(c, (list, tuple)) and len(c) == 2 else None
            return ParsedCommand("el_type", {"n": n, "text": txt}, f'el_type #{n} "{txt[:40]}"', element_n=n, point=pt)
        txt = _unquote(rest)[:MAX_TYPE_CHARS]
        return ParsedCommand("type", {"text": txt}, raw)

    if verb in ("el_press", "el_focus", "el_type", "focus"):
        em = _ELEMENT_PREFIX.match(rest)
        if not em:
            return None
        n = int(em.group(1))
        el = (elements or {}).get(n)
        c = el.get("center") if el else None
        pt = (int(c[0]), int(c[1])) if isinstance(c, (list, tuple)) and len(c) == 2 else None
        if verb == "el_type":
            txt = _unquote(em.group(2).strip())[:MAX_TYPE_CHARS]
            return ParsedCommand("el_type", {"n": n, "text": txt}, raw, element_n=n, point=pt)
        vname = "el_focus" if verb in ("el_focus", "focus") else "el_press"
        return ParsedCommand(vname, {"n": n}, raw, element_n=n, point=pt)

    if verb == "press" and rest.startswith("#"):
        em = _ELEMENT_PREFIX.match(rest)
        if not em:
            return None
        n = int(em.group(1))
        el = (elements or {}).get(n)
        c = el.get("center") if el else None
        pt = (int(c[0]), int(c[1])) if isinstance(c, (list, tuple)) and len(c) == 2 else None
        return ParsedCommand("el_press", {"n": n}, raw, element_n=n, point=pt)

    if verb in ("press", "hold", "release"):
        return ParsedCommand(verb, {"keys": _unquote(rest).lower()}, raw)

    if verb == "wait":
        nums = re.findall(r"-?\d+", rest)
        ms = max(50, min(MAX_WAIT_MS, int(nums[0]))) if nums else 500
        return ParsedCommand("wait", {"ms": ms}, raw)

    if verb in ("move", "click", "double"):
        nums = [int(x) for x in re.findall(r"-?\d+", rest)[:2]]
        if len(nums) < 2:
            return None
        px = _scale_coord(nums[0], frame_w, norm1000)
        py = _scale_coord(nums[1], frame_h, norm1000)
        button = "right" if re.search(r"\bright\b", rest, re.I) else "left"
        return ParsedCommand(verb, {"x": px, "y": py, "button": button}, raw, point=(px, py))

    if verb == "drag":
        nums = [int(x) for x in re.findall(r"-?\d+", rest)[:4]]
        if len(nums) < 4:
            return None
        x1 = _scale_coord(nums[0], frame_w, norm1000)
        y1 = _scale_coord(nums[1], frame_h, norm1000)
        x2 = _scale_coord(nums[2], frame_w, norm1000)
        y2 = _scale_coord(nums[3], frame_h, norm1000)
        return ParsedCommand("drag", {"x1": x1, "y1": y1, "x2": x2, "y2": y2}, raw, point=(x1, y1))

    if verb == "scroll":
        nums = [int(x) for x in re.findall(r"-?\d+", rest)[:4]]
        if len(nums) >= 4:
            px = _scale_coord(nums[0], frame_w, norm1000)
            py = _scale_coord(nums[1], frame_h, norm1000)
            dx, dy = nums[2], nums[3]
            return ParsedCommand("scroll", {"x": px, "y": py, "dx": dx, "dy": dy}, raw, point=(px, py))
        if len(nums) >= 2:
            return ParsedCommand("scroll", {"x": frame_w // 2, "y": frame_h // 2, "dx": nums[0], "dy": nums[1]}, raw)
        if len(nums) == 1:
            return ParsedCommand("scroll", {"x": frame_w // 2, "y": frame_h // 2, "dx": 0, "dy": nums[0]}, raw)
        return None

    if verb == "inspect":
        nums = [int(x) for x in re.findall(r"-?\d+", rest)[:4]]
        if len(nums) < 4:
            return None
        x = _scale_coord(nums[0], frame_w, norm1000)
        y = _scale_coord(nums[1], frame_h, norm1000)
        w = _scale_len(nums[2], frame_w, norm1000)
        h = _scale_len(nums[3], frame_h, norm1000)
        return ParsedCommand("inspect", {"x": x, "y": y, "w": w, "h": h}, raw, point=(x + w // 2, y + h // 2))

    return None


def _build_planner_prompts(
    task_text: str,
    mode: str,
    snapshot: dict[str, Any],
    frame: uia_mod.CapturedFrame | None,
    feedback: list[str],
    turn: int,
    max_turns: int,
    norm1000: bool,
) -> tuple[str, str]:
    tgt = snapshot.get("target") or {}
    app_name = str(tgt.get("process") or tgt.get("title") or "desktop")
    els = snapshot.get("elements") or []
    el_lines = []
    for el in els[:75]:
        n = el.get("n")
        role = el.get("role", "item")
        nm = str(el.get("name") or el.get("aid") or "").replace('"', "'")[:70]
        val = str(el.get("value") or "").replace('"', "'")[:40]
        c = el.get("center") or [0, 0]
        state_sfx = "" if el.get("enabled", True) else " (disabled)"
        val_sfx = f' = "{val}"' if val else ""
        el_lines.append(f'#{n} {role} "{nm}"{val_sfx}{state_sfx} @{c[0]},{c[1]}')

    wins = snapshot.get("windows") or []
    win_summary = ", ".join(f"{w.get('process', '')}:{str(w.get('title') or '')[:28]}" for w in wins[:8])
    space_note = "Coordinates X Y are 0..1000 normalized grid (0,0 top-left, 1000,1000 bottom-right)." if norm1000 else (
        f"Coordinates X Y are frame pixels (0..{frame.width if frame else 1280} x 0..{frame.height if frame else 720})."
    )
    sys_prompt = (
        "You are Aether Pilot, a fast Windows computer-use planner. Emit ONLY one command per line — no markdown fences, no commentary.\n"
        "Prefer #N UIA element actions (`el_press #N`, `el_type #N \"text\"`, `el_focus #N`) whenever an element matches.\n"
        "Valid commands:\n"
        "  el_press #N | el_type #N \"text\" | el_focus #N\n"
        "  click X Y [right] | double X Y | drag X1 Y1 X2 Y2 | scroll X Y DX DY\n"
        "  type \"text\" | press control+t | wait MS | open \"app_or_https_url\"\n"
        "  inspect X Y W H | say \"brief spoken/UI note\" | done \"short factual summary\"\n"
        "Rules: On Windows use `control` (not `cmd`) for shortcuts. Never invent results before observing them. "
        "Keep each batch short (1-4 lines ending cleanly cleanly at an observation point, or `done \"...\"` once finished).\n"
        + space_note
    )
    focused = snapshot.get("focused") or {}
    user_prompt = (
        f"Task: {task_text}\n"
        f"Execution Mode: {mode} | Turn {turn}/{max_turns}\n"
        f"Target App: {app_name}\n"
        f"Open Windows: {win_summary or 'none'}\n"
        f"Focused Control: {focused.get('role', '?')} \"{focused.get('name', '')}\"\n"
        f"Screen Frame: {frame.width if frame else 0}x{frame.height if frame else 0}\n"
        f"Accessible Elements (#N):\n" + ("\n".join(el_lines) if el_lines else "(none detected — use screenshot pixels or press/open)") + "\n"
        + ("Recent Feedback:\n" + "\n".join(f"- {f}" for f in feedback[-6:]) + "\n" if feedback else "")
        + "Write commands now:"
    )
    return sys_prompt, user_prompt


def _pick_streaming_route(cfg: dict[str, Any]) -> tuple[str, str, str, str]:
    """Return (vendor, model, api_key, base_url) for lowest-latency multimodal planning."""
    prov = str(get(cfg, "llm.provider", "") or "openrouter").lower()
    gem_key = str(get(cfg, "llm.gemini_api_key", "") or get(cfg, "vision.gemini_api_key", "") or os.environ.get("GEMINI_API_KEY", "")).strip()
    or_key = str(get(cfg, "llm.openrouter_api_key", "") or get(cfg, "vision.openrouter_api_key", "") or os.environ.get("OPENROUTER_API_KEY", "")).strip()
    oa_key = str(get(cfg, "llm.openai_api_key", "") or os.environ.get("OPENAI_API_KEY", "")).strip()
    an_key = str(get(cfg, "llm.anthropic_api_key", "") or os.environ.get("ANTHROPIC_API_KEY", "")).strip()

    if prov == "gemini" and gem_key:
        m = str(get(cfg, "llm.gemini_model", "gemini-3.5-flash-lite") or "gemini-3.5-flash-lite")
        if m == "gemini-3.8-flash":
            m = "gemini-3.5-flash-lite"
        return "gemini", m, gem_key, "https://generativelanguage.googleapis.com/v1beta"
    if prov == "openrouter" and or_key:
        m = str(get(cfg, "llm.openrouter_model", "google/gemini-3-flash-preview") or "google/gemini-3-flash-preview")
        return "openrouter", m, or_key, "https://openrouter.ai/api/v1"
    if prov == "openai" and oa_key:
        m = str(get(cfg, "llm.openai_model", "gpt-4o-mini") or "gpt-4o-mini")
        return "openai", m, oa_key, "https://api.openai.com/v1"
    if prov == "anthropic" and an_key:
        m = str(get(cfg, "llm.anthropic_model", "claude-haiku-4-5") or "claude-haiku-4-5")
        return "anthropic", m, an_key, "https://api.anthropic.com/v1"
    if gem_key:
        m = str(get(cfg, "llm.gemini_model", "gemini-3.5-flash-lite") or "gemini-3.5-flash-lite")
        if m == "gemini-3.8-flash":
            m = "gemini-3.5-flash-lite"
        return "gemini", m, gem_key, "https://generativelanguage.googleapis.com/v1beta"
    if or_key:
        return "openrouter", "google/gemini-3-flash-preview", or_key, "https://openrouter.ai/api/v1"
    if oa_key:
        return "openai", "gpt-4o-mini", oa_key, "https://api.openai.com/v1"
    return "ollama", str(get(cfg, "llm.model", "qwen3-vl:4b") or "qwen3-vl:4b"), "", str(get(cfg, "llm.host", "http://127.0.0.1:11434") or "http://127.0.0.1:11434").rstrip("/") + "/v1"


def stream_planner_deltas(
    sys_prompt: str,
    user_prompt: str,
    images_jpeg: list[bytes],
    cfg: dict[str, Any],
    *,
    fake_stream_fn: Callable[[str, str, list[bytes]], Iterator[str]] | None = None,
) -> tuple[str, Iterator[str]]:
    """Stream text deltas from the active multimodal provider (line-by-line SSE)."""
    if fake_stream_fn is not None:
        return "fake:pilot", fake_stream_fn(sys_prompt, user_prompt, images_jpeg)

    vendor, model, key, base_url = _pick_streaming_route(cfg)

    def _iter_gemini() -> Iterator[str]:
        parts: list[dict[str, Any]] = [
            {"inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(im).decode("ascii")}}
            for im in images_jpeg if im
        ]
        parts.append({"text": user_prompt})
        candidates = [model] + [fb for fb in ("gemini-3.5-flash-lite", "gemini-3-flash-preview") if fb != model]
        last_exc: Exception | None = None
        for idx_m, cand in enumerate(candidates):
            gen_cfg: dict[str, Any] = {"temperature": 0.15, "maxOutputTokens": 600}
            if "3-" in cand and "3.8" not in cand:
                gen_cfg["thinkingConfig"] = {"thinkingLevel": "MINIMAL"}
            payload: dict[str, Any] = {
                "systemInstruction": {"parts": [{"text": sys_prompt}]},
                "contents": [{"role": "user", "parts": parts}],
                "generationConfig": gen_cfg,
            }
            url = f"{base_url}/models/{urllib.parse.quote(cand, safe='')}:streamGenerateContent?alt=sse"
            try:
                with requests.post(url, headers={"x-goog-api-key": key, "Content-Type": "application/json"}, json=payload, stream=True, timeout=35) as resp:
                    if resp.status_code in (400, 404, 429) and idx_m + 1 < len(candidates):
                        continue
                    resp.raise_for_status()
                    for raw_line in resp.iter_lines(decode_unicode=True):
                        if not raw_line or not raw_line.startswith("data:"):
                            continue
                        body = raw_line[5:].strip()
                        if not body or body == "[DONE]":
                            continue
                        try:
                            ev = json.loads(body)
                            for part in ev.get("candidates", [{}])[0].get("content", {}).get("parts", []):
                                if not part.get("thought") and part.get("text"):
                                    yield str(part["text"])
                        except Exception:
                            continue
                    return
            except Exception as exc:
                last_exc = exc
                if idx_m + 1 >= len(candidates):
                    raise
        if last_exc is not None:
            raise last_exc

    def _iter_openai_sse() -> Iterator[str]:
        content: list[dict[str, Any]] = [
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(im).decode("ascii")}}
            for im in images_jpeg if im
        ]
        content.append({"type": "text", "text": user_prompt})
        headers = {"Content-Type": "application/json"}
        if key:
            headers["Authorization"] = f"Bearer {key}"
        if vendor == "openrouter":
            headers["X-Title"] = "Aether OS Pilot"
        payload = {
            "model": model,
            "stream": True,
            "temperature": 0.15,
            "max_tokens": 600,
            "messages": [
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": content},
            ],
        }
        with requests.post(f"{base_url}/chat/completions", headers=headers, json=payload, stream=True, timeout=60 if vendor != "ollama" else 180) as resp:
            resp.raise_for_status()
            for raw_line in resp.iter_lines(decode_unicode=True):
                if not raw_line or not raw_line.startswith("data:"):
                    continue
                body = raw_line[5:].strip()
                if body == "[DONE]":
                    break
                try:
                    delta = json.loads(body)["choices"][0]["delta"].get("content")
                    if delta:
                        yield str(delta)
                except Exception:
                    continue

    def _iter_anthropic() -> Iterator[str]:
        content: list[dict[str, Any]] = [
            {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(im).decode("ascii")}}
            for im in images_jpeg if im
        ]
        content.append({"type": "text", "text": user_prompt})
        payload = {
            "model": model,
            "system": sys_prompt,
            "max_tokens": 600,
            "stream": True,
            "messages": [{"role": "user", "content": content}],
        }
        with requests.post(
            f"{base_url}/messages",
            headers={"x-api-key": key, "anthropic-version": "2023-06-01", "Content-Type": "application/json"},
            json=payload,
            stream=True,
            timeout=45,
        ) as resp:
            resp.raise_for_status()
            for raw_line in resp.iter_lines(decode_unicode=True):
                if not raw_line or not raw_line.startswith("data:"):
                    continue
                try:
                    ev = json.loads(raw_line[5:].strip())
                    if ev.get("type") == "content_block_delta":
                        txt = (ev.get("delta") or {}).get("text")
                        if txt:
                            yield str(txt)
                except Exception:
                    continue

    spec = f"{vendor}:{model}"
    if vendor == "gemini":
        return spec, _iter_gemini()
    if vendor == "anthropic":
        return spec, _iter_anthropic()
    return spec, _iter_openai_sse()


def _emit_target_preview(
    cmd: ParsedCommand,
    mode: str,
    elements: dict[int, dict[str, Any]],
    *,
    outcome: str = "pending",
    withdrawn: bool = False,
) -> None:
    rect = None
    label = cmd.verb
    x, y = (cmd.point[0], cmd.point[1]) if cmd.point else (None, None)
    if cmd.element_n is not None and cmd.element_n in elements:
        el = elements[cmd.element_n]
        rect = el.get("rect")
        c = el.get("center") or [0, 0]
        x, y = int(c[0]), int(c[1])
        label = f"#{cmd.element_n} {el.get('name') or el.get('role') or ''}".strip()[:40]
    elif cmd.verb == "inspect":
        rect = [cmd.args.get("x", 0), cmd.args.get("y", 0), cmd.args.get("w", 0), cmd.args.get("h", 0)]
        label = "Inspect"
    publish(
        "target_preview",
        mode=mode,
        x=x,
        y=y,
        rect=rect,
        label=label,
        outcome=outcome,
        withdrawn=withdrawn,
        ts=time.time(),
    )


def _crop_inspect_jpeg(frame: uia_mod.CapturedFrame | None, args: dict[str, Any]) -> bytes | None:
    if frame is None or not frame.jpeg:
        return None
    try:
        with Image.open(io.BytesIO(frame.jpeg)) as im:
            left = max(0, min(im.width - 1, int(args.get("x", 0))))
            top = max(0, min(im.height - 1, int(args.get("y", 0))))
            right = max(left + 8, min(im.width, left + int(args.get("w", 200))))
            bottom = max(top + 8, min(im.height, top + int(args.get("h", 200))))
            crop = im.crop((left, top, right, bottom))
            scale = min(4.0, 640.0 / max(crop.width, crop.height, 1))
            if scale > 1.05:
                crop = crop.resize((int(crop.width * scale), int(crop.height * scale)), Image.Resampling.BILINEAR)
            buf = io.BytesIO()
            crop.convert("RGB").save(buf, format="JPEG", quality=82)
            return buf.getvalue()
    except Exception:
        return None


def _execute_command(
    cmd: ParsedCommand,
    mode: str,
    elements: dict[int, dict[str, Any]],
    snapshot: dict[str, Any],
    frame: uia_mod.CapturedFrame | None,
    worker: uia_mod.PersistentUIAWorker,
    cfg: dict[str, Any],
    ks: ks_mod.GlobalKillSwitch,
    *,
    last_scroll_box: list[Any],
) -> tuple[bool, str, bool]:
    """Execute one gate-approved command in dry_run | background | drive mode.

    Returns (ok, detail, mutated_ui).
    """
    v = cmd.verb
    args = cmd.args
    tgt = snapshot.get("target") or {}
    hwnd = int(tgt.get("hwnd") or 0)
    app_name = str(tgt.get("process") or tgt.get("title") or "")

    # Map frame coordinates back to virtual desktop pixels if screen is scaled
    def _to_screen_xy(fx: int, fy: int) -> tuple[int, int]:
        if not frame or not frame.width or not frame.height:
            return int(fx), int(fy)
        ox, oy = frame.screen_origin
        sx = ox + int(round((fx + 0.5) * frame.screen_w / frame.width))
        sy = oy + int(round((fy + 0.5) * frame.screen_h / frame.height))
        return sx, sy

    if v == "wait":
        time.sleep(min(MAX_WAIT_MS, int(args.get("ms", 300))) / 1000.0)
        return True, f"Waited {args.get('ms', 300)} ms", False

    if v in ("say", "note"):
        return True, str(args.get("text") or ""), False

    if v == "inspect":
        return True, f"Inspected region ({args.get('x')},{args.get('y')} {args.get('w')}x{args.get('h')})", False

    if mode == "dry_run":
        return True, f"Dry-run preview: {cmd.raw}", False

    if ks.stopped or (mode == "drive" and ks.took_over):
        return False, ks.reason or "Stopped", False

    if v == "open":
        target = str(args.get("target") or "").strip()
        if re.match(r"^(https?|mailto):", target, re.I):
            webbrowser.open(target)
            return True, f"Opened link {target}", True
        from core import desktop_skills
        res = desktop_skills.focus_app(target) if mode == "drive" else desktop_skills.launch_app(target)
        return bool(res.get("ok")), str(res.get("result") or target), bool(res.get("ok"))

    # Background mode: UIA first, then PostMessageW — NEVER moves physical mouse cursor!
    if mode == "background":
        if v in ("el_press", "el_focus", "el_type"):
            el = elements.get(int(cmd.element_n or 0))
            if not el:
                return False, f"Element #{cmd.element_n} missing in current UIA tree", False
            act_kind = "press" if v == "el_press" else ("focus" if v == "el_focus" else "type")
            res = worker.act_element(act_kind, element=el, text=str(args.get("text") or ""), hwnd=hwnd, target_app=app_name)
            if res.get("ok"):
                return True, f"{v} #{cmd.element_n} ({el.get('name') or el.get('role')}) via {res.get('via', 'ax')}", True
            if v == "el_press" and el.get("center"):
                cx, cy = el["center"]
                sx, sy = _to_screen_xy(int(cx), int(cy))
                pm = worker.act_element("post_click", hwnd=hwnd, target_app=app_name, x=sx, y=sy)
                if pm.get("ok"):
                    return True, f"Pressed #{cmd.element_n} via background window message", True
            return False, f"Background action failed ({res.get('error', 'ax_error')})", False

        if v == "click":
            sx, sy = _to_screen_xy(int(args["x"]), int(args["y"]))
            pm = worker.act_element("post_click", hwnd=hwnd, target_app=app_name, x=sx, y=sy)
            if pm.get("ok"):
                return True, f"Background click ({sx}, {sy})", True
            return False, f"Background click refused ({pm.get('error', 'off_target_window')}): switch to Drive or lock target window.", False

        if v == "type":
            txt = str(args.get("text") or "")
            bg_try = worker.act_element("type_window", hwnd=hwnd, target_app=app_name, text=txt)
            if bg_try.get("ok"):
                return True, f"Typed {len(txt)} chars in background via {bg_try.get('via', 'win32')}", True
            err_code = str(bg_try.get("error") or "").strip().lower()
            if err_code == "no_target_app" or (app_name and "not_found" in err_code):
                return False, f"Target window '{app_name or hwnd or 'requested app'}' not open or not found.", False
            from core import desktop_skills
            res = desktop_skills.type_text_window(txt, app=app_name, submit=False, config=cfg)
            return bool(res.get("ok")), str(res.get("result") or "Typed in window"), bool(res.get("ok"))

        if v == "press":
            from core import desktop_skills
            res = desktop_skills.press_hotkey(str(args.get("keys") or ""), app=app_name)
            return bool(res.get("ok")), str(res.get("result") or f"Pressed {args.get('keys')}"), bool(res.get("ok"))

        if v == "scroll":
            from core import desktop_skills
            # Ensure target window is active/scrolled gently or note unsupported
            if hwnd and snapshot.get("target", {}).get("foreground"):
                hands_cfg = {**cfg, "hands": {**(cfg.get("hands") or {}), "enabled": True}}
                notches = max(-25, min(25, -round(int(args.get("dy", -120)) / _SCROLL_AMT_PER_NOTCH)))
                if notches == 0 and int(args.get("dy", 0)) != 0:
                    notches = -1 if int(args.get("dy", 0)) > 0 else 1
                hands_mod.scroll(notches, hands_cfg)
                last_scroll_box[0] = (int(args.get("dx", 0)), int(args.get("dy", 0)), time.monotonic())
                return True, f"Scrolled {notches} notches", True
            return False, "Background scroll needs target window in front or Drive mode.", False

        return False, f"Command '{v}' requires Drive mode.", False

    # Drive mode: Real tagged Win32 SendInput + smooth Fitts curve + active human takeover yield
    hands_cfg = {**cfg, "hands": {**(cfg.get("hands") or {}), "enabled": True}}
    _drive_stop = lambda: ks.stopped or ks.took_over
    if v in ("el_press", "el_focus", "el_type", "click_num"):
        el = elements.get(int(cmd.element_n or 0))
        if not el:
            return False, f"Element #{cmd.element_n} missing", False
        # Try fast AX first; if element has center, Drive can click it cleanly
        if v == "el_press":
            res = worker.act_element("press", element=el, hwnd=hwnd, target_app=app_name)
            if res.get("ok"):
                return True, f"Pressed #{cmd.element_n} ({el.get('name') or el.get('role')})", True
        cx, cy = el.get("center") or [0, 0]
        sx, sy = _to_screen_xy(int(cx), int(cy))
        hands_mod.move_human(sx, sy, hands_cfg, should_stop=_drive_stop, settle=True)
        if _drive_stop():
            return False, "Paused: human input detected", False
        hands_mod.click(sx, sy, hands_cfg)
        if v == "el_type":
            txt = str(args.get("text") or "")[:DRIVE_TYPE_MAX_CHARS]
            ok_t = hands_mod.sendinput_unicode_text(txt, pace_s=0.015, should_stop=_drive_stop)
            return ok_t, f"Typed '{txt[:28]}' into #{cmd.element_n}", ok_t
        return True, f"Clicked #{cmd.element_n}", True

    if v in ("click", "double", "move"):
        sx, sy = _to_screen_xy(int(args["x"]), int(args["y"]))
        hands_mod.move_human(sx, sy, hands_cfg, should_stop=_drive_stop, settle=(v != "move"))
        if _drive_stop():
            return False, "Paused: human input detected", False
        if v == "double":
            return True, hands_mod.double_click(sx, sy, hands_cfg), True
        if v == "move":
            return True, f"Mouse ({sx}, {sy}).", False
        if args.get("button") == "right":
            return True, hands_mod.right_click(sx, sy, hands_cfg), True
        return True, hands_mod.click(sx, sy, hands_cfg), True

    if v == "type":
        txt = str(args.get("text") or "")
        if len(txt) > DRIVE_TYPE_MAX_CHARS:
            return False, f"Type line too long ({len(txt)} > {DRIVE_TYPE_MAX_CHARS}) — split into shorter lines.", False
        ok_t = hands_mod.sendinput_unicode_text(txt, pace_s=0.015, should_stop=lambda: ks.stopped or ks.took_over)
        return ok_t, f"Typed {len(txt)} chars" if ok_t else "Typing interrupted", ok_t

    if v == "press":
        keys = [k.strip() for k in str(args.get("keys") or "").split("+") if k.strip()]
        if hands_mod.sendinput_key_combo(keys):
            return True, f"Pressed {'+'.join(keys)}", True
        return True, hands_mod.hotkey(*keys, config=hands_cfg), True

    if v == "scroll":
        notches = max(-25, min(25, -round(int(args.get("dy", -120)) / _SCROLL_AMT_PER_NOTCH)))
        if notches == 0 and int(args.get("dy", 0)) != 0:
            notches = -1 if int(args.get("dy", 0)) > 0 else 1
        sx, sy = _to_screen_xy(int(args.get("x", 0)), int(args.get("y", 0)))
        if sx or sy:
            hands_mod.move(sx, sy, hands_cfg)
        out = hands_mod.scroll(notches, hands_cfg)
        last_scroll_box[0] = (int(args.get("dx", 0)), int(args.get("dy", 0)), time.monotonic())
        return True, out, True

    return False, f"Unsupported command '{v}'", False


class DesktopPilot:
    """Orchestrates live UIA/FrameStream + Instant + Streaming Planner + SafetyGate."""

    def __init__(self) -> None:
        self._gate_change = uia_mod.ChangeGate()
        self._ring = uia_mod.FrameRing()
        self._last_scroll: list[Any] = [None]
        self._numbered_targets: dict[int, dict[str, Any]] = {}
        self._numbered_expires: float = 0.0
        self._numbered_app: str = ""

    def current_elements(self, target_app: str = "") -> dict[str, Any]:
        snap = uia_mod.get_uia_worker().snapshot(target_app=target_app, max_items=80)
        return snap

    def run_task(
        self,
        task_text: str,
        *,
        mode: str = "",
        target_app: str = "",
        config: dict[str, Any] | None = None,
        task_state: policy_mod.TaskState | None = None,
        max_turns: int = 6,
        fake_stream_fn: Callable[[str, str, list[bytes]], Iterator[str]] | None = None,
        worker: uia_mod.PersistentUIAWorker | None = None,
        capture_fn: Callable[[], uia_mod.CapturedFrame | None] | None = None,
    ) -> dict[str, Any]:
        from core import action_cards as cards_mod

        cfg = config or {}
        pilot_mgr = policy_mod.get_pilot_manager()
        cur_cfg = pilot_mgr.get_pilot_mode()
        active_mode = (mode or cur_cfg.get("mode") or "background").strip().lower().replace("-", "_")
        if active_mode not in ("dry_run", "background", "drive"):
            active_mode = "background"
        tgt_app = target_app if target_app else str(cur_cfg.get("targetApp") or "")

        ks = ks_mod.get_killswitch()
        ks.reset()
        if fake_stream_fn is None and worker is None and capture_fn is None:
            ks.ensure_started()
        ks.set_drive_active(active_mode in ("drive", "dry_run"))

        hands_mod.reset_stop()
        st = task_state or pilot_mgr.create_task(task_text, model=f"pilot:{active_mode}", mode=active_mode, target_app=tgt_app)
        tid = st.id
        ui_worker = worker or uia_mod.get_uia_worker()
        gate = sg_mod.PilotSafetyGate(
            confirmations=bool(get(cfg, "pilot.confirmations", True)),
            mode=active_mode,
            config=cfg,
        )

        clocks = PilotClocks()
        t_start = time.perf_counter()
        cards_mod.get_card_store().set_brain_state("thinking", f"{active_mode.upper()} · {task_text[:36]}")
        pilot_mgr.upsert_step(tid, "heard", {"label": f'Heard "{task_text[:60]}"', "status": "done", "durationMs": 1}, activity="Observing screen")

        keep_overlay = False
        try:
            # 1) Instant 0-ms Command Fast-Path using fast ctypes active-window check (zero PowerShell/LLM latency!)
            fg_fast = {}
            try:
                from core import watcher as watcher_mod
                fg_fast = (watcher_mod._active_window_windows() or {}) if os.name == "nt" else {}
            except Exception:
                fg_fast = {}
            active_proc = str(tgt_app or fg_fast.get("app") or "")
            cursor = hands_mod.get_cursor_pos()
            inst = instant_mod.match_instant(
                task_text,
                active_app=active_proc,
                cursor=cursor,
                last_scroll=self._last_scroll[0],
            )
            if inst is not None:
                if inst.kind == "clear":
                    self._numbered_targets.clear()
                    self._numbered_expires = 0.0
                    publish("target_preview", cleared=True, withdrawn=True)
                    rep = "Numbers hidden."
                    clocks.total_ms = (time.perf_counter() - t_start) * 1000.0
                    pilot_mgr.finish_task(tid, status="completed", report=rep, verified=True, model="instant:numbers")
                    return {"ok": True, "taskId": tid, "status": "completed", "report": rep, "steps": 1, "clocks": clocks.to_dict()}

                if inst.kind == "numbers":
                    t_o0 = time.perf_counter()
                    snap_n = ui_worker.snapshot(tgt_app, max_items=80)
                    els_n = snap_n.get("elements") or []
                    win_n = snap_n.get("target") or {}
                    rect_n = win_n.get("rect") or []
                    if len(rect_n) == 4 and int(rect_n[2]) > 40 and int(rect_n[3]) > 40:
                        ox, oy, sw, sh = int(rect_n[0]), int(rect_n[1]), int(rect_n[2]), int(rect_n[3])
                    else:
                        ox, oy, sw, sh = 0, 0, 1920, 1080
                    badges = mg_mod.layout_number_badges(els_n, sw, sh, origin=(ox, oy), max_badges=48)
                    clocks.observe_ms += (time.perf_counter() - t_o0) * 1000.0
                    if not badges:
                        rep = "No interactive controls found to number in active window."
                        pilot_mgr.finish_task(tid, status="failed", report=rep, verified=False)
                        return {"ok": False, "taskId": tid, "status": "failed", "report": rep, "steps": 1, "clocks": clocks.to_dict()}
                    by_raw_n = {int(e["n"]): e for e in els_n if "n" in e}
                    self._numbered_targets = {}
                    for b in badges:
                        orig = by_raw_n.get(int(b.get("element_n") or 0))
                        if orig:
                            self._numbered_targets[int(b["n"])] = orig
                    self._numbered_expires = time.monotonic() + 20.0
                    self._numbered_app = str(win_n.get("process") or tgt_app or "")
                    publish(
                        "target_preview",
                        action="numbers",
                        mode=active_mode,
                        numbers=badges,
                        ttlMs=20000,
                        withdrawn=False,
                    )
                    clocks.total_ms = (time.perf_counter() - t_start) * 1000.0
                    rep = f"Showing {len(badges)} numbered controls. Say 'click 1' or 'hide numbers'."
                    keep_overlay = True
                    pilot_mgr.finish_task(tid, status="completed", report=rep, verified=True, model="instant:numbers")
                    return {"ok": True, "taskId": tid, "status": "completed", "report": rep, "steps": 1, "numbers": badges, "clocks": clocks.to_dict()}

                if inst.kind == "click_num":
                    num_val = int(re.findall(r"\d+", inst.lines[0])[0])
                    if time.monotonic() >= self._numbered_expires or num_val not in self._numbered_targets:
                        self._numbered_targets.clear()
                        publish("target_preview", cleared=True, withdrawn=True)
                        rep = f"Number #{num_val} not active or expired. Say 'show numbers' first."
                        pilot_mgr.finish_task(tid, status="failed", report=rep, verified=False)
                        return {"ok": False, "taskId": tid, "status": "failed", "report": rep, "steps": 1, "clocks": clocks.to_dict()}
                    picked_el = dict(self._numbered_targets[num_val])
                    el_map_n = {num_val: picked_el}
                    picked_app = self._numbered_app or active_proc
                    self._numbered_targets.clear()
                    self._numbered_expires = 0.0
                    publish("target_preview", cleared=True, withdrawn=True)
                    cmd_n = ParsedCommand("el_press", {"n": num_val}, f"el_press #{num_val}", element_n=num_val, point=tuple(picked_el.get("center") or (0, 0)))
                    v_n = gate.assess("el_press", {"n": num_val}, f"click #{num_val}", element=picked_el, app_name=picked_app)
                    v_n = gate.finalize_ordered("el_press", {"n": num_val}, v_n)
                    if v_n.action == "deny":
                        pilot_mgr.finish_task(tid, status="failed", report=f"Blocked: {v_n.reason}", verified=False)
                        return {"ok": False, "taskId": tid, "status": "failed", "report": f"Blocked: {v_n.reason}", "steps": 1, "clocks": clocks.to_dict()}
                    if v_n.action == "confirm":
                        if active_mode == "dry_run":
                            rep = f"Dry-run preview (would confirm): {v_n.reason}"
                            pilot_mgr.finish_task(tid, status="completed", report=rep, verified=True)
                            return {"ok": True, "taskId": tid, "status": "completed", "report": rep, "steps": 1, "clocks": clocks.to_dict()}
                        approved_n, why_n = pilot_mgr.request_approval(tid, "pilot.click_num", v_n.reason, f"Click #{num_val} ({picked_el.get('name') or ''})", timeout_s=30.0)
                        if not approved_n:
                            pilot_mgr.finish_task(tid, status="cancelled", report=f"Cancelled ({why_n}).", verified=False)
                            return {"ok": False, "taskId": tid, "status": "cancelled", "report": f"Cancelled: {v_n.reason}", "steps": 1, "clocks": clocks.to_dict()}
                    fg_win_n = {"target": {"process": picked_app, "hwnd": 0}}
                    ok_cn, det_cn, _ = _execute_command(cmd_n, active_mode, el_map_n, fg_win_n, None, ui_worker, cfg, ks, last_scroll_box=self._last_scroll)
                    clocks.total_ms = (time.perf_counter() - t_start) * 1000.0
                    pilot_mgr.finish_task(tid, status="completed" if ok_cn else "failed", report=det_cn, verified=ok_cn, model="instant:click_num")
                    return {"ok": ok_cn, "taskId": tid, "status": "completed" if ok_cn else "failed", "report": det_cn, "steps": 1, "clocks": clocks.to_dict()}

                t_g0 = time.perf_counter()
                fg_hwnd = 0 if tgt_app else int(fg_fast.get("hwnd") or 0)
                fg_win = {"ok": True, "target": {"process": active_proc, "title": fg_fast.get("title", "") if not tgt_app else "", "hwnd": fg_hwnd, "foreground": not bool(tgt_app)}, "elements": [], "focused": None}
                el_map: dict[int, dict[str, Any]] = {}
                step_reports: list[str] = []
                for line in inst.lines:
                    cmd = parse_command_line(line, elements=el_map)
                    if not cmd:
                        continue
                    _emit_target_preview(cmd, active_mode, el_map, outcome="pending")
                    v = gate.assess(cmd.verb, cmd.args, cmd.raw, app_name=active_proc, focused=fg_win.get("focused"))
                    v = gate.finalize_ordered(cmd.verb, cmd.args, v)
                    clocks.gate_ms += (time.perf_counter() - t_g0) * 1000.0
                    if v.action == "deny":
                        _emit_target_preview(cmd, active_mode, el_map, outcome="block", withdrawn=True)
                        pilot_mgr.finish_task(tid, status="failed", report=f"Blocked: {v.reason}", verified=False)
                        return {"ok": False, "taskId": tid, "status": "failed", "report": f"Blocked: {v.reason}", "steps": 1, "clocks": clocks.to_dict()}
                    if v.action == "confirm":
                        if active_mode == "dry_run":
                            _emit_target_preview(cmd, active_mode, el_map, outcome="confirm", withdrawn=True)
                            lbl = f"Dry-run preview (would confirm): {v.reason}"
                            step_reports.append(lbl)
                            pilot_mgr.upsert_step(tid, f"inst_{cmd.verb}", {"label": lbl, "status": "done", "durationMs": round(clocks.gate_ms, 1)})
                            continue
                        cards_mod.get_card_store().set_brain_state("waiting_approval", f"CONFIRM · {cmd.raw[:36]}")
                        approved, why = pilot_mgr.request_approval(tid, f"pilot.{cmd.verb}", v.reason, cmd.raw, timeout_s=30.0)
                        if not approved:
                            _emit_target_preview(cmd, active_mode, el_map, outcome="block", withdrawn=True)
                            pilot_mgr.finish_task(tid, status="cancelled", report=f"Cancelled ({why}).", verified=False)
                            return {"ok": False, "taskId": tid, "status": "cancelled", "report": f"Cancelled: {v.reason}", "steps": 1, "clocks": clocks.to_dict()}
                    t_d0 = time.perf_counter()
                    ok_e, detail, _ = _execute_command(cmd, active_mode, el_map, fg_win, None, ui_worker, cfg, ks, last_scroll_box=self._last_scroll)
                    clocks.dispatch_ms += (time.perf_counter() - t_d0) * 1000.0
                    _emit_target_preview(cmd, active_mode, el_map, outcome="allow" if ok_e else "block", withdrawn=(active_mode == "dry_run" or not ok_e))
                    step_reports.append(detail)
                    pilot_mgr.upsert_step(tid, f"inst_{cmd.verb}", {"label": detail, "status": "done" if ok_e else "failed", "durationMs": round(clocks.dispatch_ms, 1)}, clocks=clocks.to_dict())
                    if not ok_e:
                        pilot_mgr.finish_task(tid, status="failed", report=detail, verified=False)
                        return {"ok": False, "taskId": tid, "status": "failed", "report": detail, "steps": 1, "clocks": clocks.to_dict()}
                clocks.total_ms = (time.perf_counter() - t_start) * 1000.0
                rep = "; ".join(step_reports) or inst.summary
                if len(step_reports) != 1:
                    pilot_mgr.upsert_step(tid, "done", {"label": rep[:72], "status": "done", "durationMs": round(clocks.total_ms, 1)}, clocks=clocks.to_dict())
                pilot_mgr.finish_task(tid, status="completed", report=rep, verified=True, model="instant:0ms")
                publish("clock_report", taskId=tid, **clocks.to_dict())
                return {"ok": True, "taskId": tid, "status": "completed", "report": rep, "steps": len(st.steps), "clocks": clocks.to_dict()}

            # 2) Streaming Screen + Planner Loop
            feedback: list[str] = []
            extra_images: list[bytes] = []
            spoken_notes: list[str] = []
            final_summary = ""
            total_steps = 0

            for turn in range(1, max_turns + 1):
                if ks.stopped or st.abort_event.is_set():
                    pilot_mgr.finish_task(tid, status="cancelled", report=ks.reason or "Stopped by Esc×2", verified=False)
                    return {"ok": False, "taskId": tid, "status": "cancelled", "report": ks.reason or "Stopped.", "steps": total_steps}
                if active_mode == "drive" and ks.took_over:
                    pilot_mgr.finish_task(tid, status="cancelled", report="Paused: human input detected.", verified=False)
                    return {"ok": False, "taskId": tid, "status": "cancelled", "report": "Paused because you moved mouse/keyboard.", "steps": total_steps}

                t_obs0 = time.perf_counter()
                snap = ui_worker.snapshot(tgt_app, max_items=80)
                pw_rects = snap.get("password_rects") or []
                frame = capture_fn() if capture_fn is not None else uia_mod.capture_screen_frame(self._gate_change, pw_rects, force=True)
                if frame is not None:
                    self._ring.push(frame)
                clocks.observe_ms += (time.perf_counter() - t_obs0) * 1000.0

                el_map = {int(e["n"]): e for e in (snap.get("elements") or []) if "n" in e}
                app_name = str((snap.get("target") or {}).get("process") or "")
                route_vendor, route_model, _, _ = _pick_streaming_route(cfg) if fake_stream_fn is None else ("fake", "pilot", "", "")
                norm1000 = uses_norm1000(route_model, route_vendor)
                sys_p, user_p = _build_planner_prompts(task_text, active_mode, snap, frame, feedback, turn, max_turns, norm1000)

                images = ([frame.jpeg] if frame and frame.jpeg else []) + extra_images[-2:]
                extra_images.clear()

                t_inf0 = time.perf_counter()
                pilot_mgr.upsert_step(tid, f"plan_{turn}", {"label": f"Planning turn {turn}...", "status": "running", "durationMs": 0}, activity=f"Planning · turn {turn}", clocks=clocks.to_dict())
                model_label, delta_iter = stream_planner_deltas(sys_p, user_p, images, cfg, fake_stream_fn=fake_stream_fn)

                buf = ""
                first_token = True
                turn_mutated = False
                done_claimed = False
                fw, fh = (frame.width, frame.height) if frame else (1280, 720)

                def _consume_line(raw_ln: str) -> tuple[bool, bool]:
                    """Process a single parsed line immediately during stream. Returns (continue_loop, finished_done)."""
                    nonlocal total_steps, turn_mutated, done_claimed, final_summary
                    cmd = parse_command_line(raw_ln, frame_w=fw, frame_h=fh, norm1000=norm1000, elements=el_map)
                    if not cmd:
                        return True, False

                    if cmd.verb == "done":
                        final_summary = str(cmd.args.get("text") or "Task completed.")
                        done_claimed = True
                        return False, True

                    total_steps += 1
                    step_id = f"s_{turn}_{total_steps}"
                    _emit_target_preview(cmd, active_mode, el_map, outcome="pending")
                    pilot_mgr.upsert_step(tid, step_id, {"label": cmd.raw[:72], "status": "running", "durationMs": 0}, activity=cmd.raw[:64])

                    t_g0 = time.perf_counter()
                    target_el = el_map.get(int(cmd.element_n or 0)) if cmd.element_n else None
                    verdict = gate.assess(
                        cmd.verb, cmd.args, cmd.raw,
                        element=target_el, app_name=app_name, focused=snap.get("focused"),
                        image_jpeg=frame.jpeg if frame else None,
                    )
                    verdict = gate.finalize_ordered(cmd.verb, cmd.args, verdict)
                    step_gate_ms = (time.perf_counter() - t_g0) * 1000.0
                    clocks.gate_ms += step_gate_ms

                    if verdict.action == "deny":
                        _emit_target_preview(cmd, active_mode, el_map, outcome="block", withdrawn=True)
                        pilot_mgr.upsert_step(tid, step_id, {"label": f"Blocked: {verdict.reason}", "status": "failed", "durationMs": round(step_gate_ms, 1)})
                        feedback.append(f"Refused '{cmd.raw}': {verdict.reason}")
                        return False, False

                    if verdict.action == "confirm":
                        if active_mode == "dry_run":
                            _emit_target_preview(cmd, active_mode, el_map, outcome="confirm", withdrawn=True)
                            lbl = f"Dry-run preview (would confirm): {verdict.reason}"
                            pilot_mgr.upsert_step(tid, step_id, {"label": lbl[:72], "status": "done", "durationMs": round(step_gate_ms, 1)}, clocks=clocks.to_dict())
                            feedback.append(f"OK: {lbl}")
                            return True, False
                        cards_mod.get_card_store().set_brain_state("waiting_approval", f"CONFIRM · {cmd.raw[:34]}")
                        pilot_mgr.upsert_step(tid, step_id, {"label": f"Waiting confirm: {verdict.reason}", "status": "waiting_approval", "durationMs": round(step_gate_ms, 1)})
                        t_w0 = time.perf_counter()
                        approved, why = pilot_mgr.request_approval(tid, f"pilot.{cmd.verb}", verdict.reason, cmd.raw, timeout_s=30.0)
                        clocks.gate_ms += (time.perf_counter() - t_w0) * 1000.0
                        if not approved:
                            _emit_target_preview(cmd, active_mode, el_map, outcome="block", withdrawn=True)
                            pilot_mgr.upsert_step(tid, step_id, {"label": f"Declined ({why})", "status": "failed", "durationMs": round(clocks.gate_ms, 1)})
                            feedback.append(f"User declined '{cmd.raw}' ({why}).")
                            return False, False

                    cards_mod.get_card_store().set_brain_state("executing", f"{active_mode.upper()} · {cmd.raw[:34]}")
                    t_d0 = time.perf_counter()
                    if (
                        active_mode == "drive"
                        and cmd.verb in ("click", "double")
                        and frame is not None
                        and frame.jpeg
                        and capture_fn is None
                        and verdict.action == "confirm"
                    ):
                        chk_frame = uia_mod.capture_screen_frame(None, pw_rects, force=True)
                        if chk_frame and chk_frame.jpeg and cmd.point:
                            sx_p, sy_p = int(cmd.point[0]), int(cmd.point[1])
                            if not mg_mod.patch_matches(
                                frame.jpeg, chk_frame.jpeg, sx_p, sy_p,
                                screen_w=frame.screen_w, screen_h=frame.screen_h, origin=frame.screen_origin,
                            ):
                                _emit_target_preview(cmd, active_mode, el_map, outcome="block", withdrawn=True)
                                feedback.append("Screen shifted near approved target — paused before clicking; re-observe.")
                                return False, False
                    ok_e, detail, mutated = _execute_command(cmd, active_mode, el_map, snap, frame, ui_worker, cfg, ks, last_scroll_box=self._last_scroll)
                    if (
                        ok_e
                        and active_mode == "drive"
                        and cmd.verb in ("click", "double")
                        and frame is not None
                        and frame.jpeg
                        and capture_fn is None
                        and cmd.point
                    ):
                        time.sleep(0.12)
                        post_f = uia_mod.capture_screen_frame(None, pw_rects, force=True)
                        if post_f and post_f.jpeg and mg_mod.patch_matches(
                            frame.jpeg, post_f.jpeg, int(cmd.point[0]), int(cmd.point[1]),
                            screen_w=frame.screen_w, screen_h=frame.screen_h, origin=frame.screen_origin,
                        ):
                            detail = f"{detail} (no visible change near click; do not repeat blindly)"
                    step_disp_ms = (time.perf_counter() - t_d0) * 1000.0
                    clocks.dispatch_ms += step_disp_ms

                    if mutated:
                        turn_mutated = True
                    if cmd.verb == "say" and detail:
                        spoken_notes.append(detail)
                    if cmd.verb == "inspect":
                        crop = _crop_inspect_jpeg(frame, cmd.args)
                        if crop:
                            extra_images.append(crop)

                    _emit_target_preview(cmd, active_mode, el_map, outcome="allow" if ok_e else "block", withdrawn=(active_mode == "dry_run" or not ok_e))
                    pilot_mgr.upsert_step(
                        tid, step_id,
                        {"label": detail[:72], "status": "done" if ok_e else "failed", "durationMs": round(step_disp_ms + step_gate_ms, 1)},
                        clocks=clocks.to_dict(),
                    )
                    feedback.append(("OK: " if ok_e else "FAILED: ") + detail)
                    return ok_e, False

                keep_turn = True
                for chunk in delta_iter:
                    if ks.stopped or st.abort_event.is_set() or (active_mode == "drive" and ks.took_over):
                        keep_turn = False
                        break
                    if first_token:
                        first_token = False
                        t_ttft = (time.perf_counter() - t_inf0) * 1000.0
                        clocks.think_ms += t_ttft
                        pilot_mgr.upsert_step(tid, f"plan_{turn}", {"label": f"Planned turn {turn} ({model_label.split(':')[-1]})", "status": "done", "durationMs": round(t_ttft, 1)})
                    buf += chunk
                    while "\n" in buf:
                        ln, buf = buf.split("\n", 1)
                        cont, _ = _consume_line(ln)
                        if not cont:
                            keep_turn = False
                            break
                    if not keep_turn:
                        break
                if keep_turn and buf.strip():
                    _consume_line(buf)

                if turn_mutated and active_mode != "dry_run":
                    t_a0 = time.perf_counter()
                    time.sleep(0.18)
                    clocks.app_ms += (time.perf_counter() - t_a0) * 1000.0

                if done_claimed:
                    clocks.total_ms = (time.perf_counter() - t_start) * 1000.0
                    pilot_mgr.finish_task(tid, status="completed", report=final_summary, verified=True, model=model_label)
                    publish("clock_report", taskId=tid, **clocks.to_dict())
                    return {
                        "ok": True, "taskId": tid, "status": "completed", "report": final_summary,
                        "spoken": spoken_notes, "steps": total_steps, "clocks": clocks.to_dict(),
                    }

                if not feedback:
                    break

            clocks.total_ms = (time.perf_counter() - t_start) * 1000.0
            out_rep = final_summary or "; ".join(feedback[-3:]) or "Stopped after reaching turn limit."
            ok_final = bool(done_claimed or (feedback and any(f.startswith("OK:") for f in feedback)))
            pilot_mgr.finish_task(tid, status="completed" if ok_final else "failed", report=out_rep, verified=done_claimed, model=model_label if "model_label" in locals() else "pilot")
            publish("clock_report", taskId=tid, **clocks.to_dict())
            return {"ok": ok_final, "taskId": tid, "status": "completed" if ok_final else "failed", "report": out_rep, "steps": total_steps, "clocks": clocks.to_dict()}
        finally:
            ks.set_drive_active(False)
            if not keep_overlay:
                publish("target_preview", cleared=True, withdrawn=True)
            st_cur = cards_mod.get_card_store().get_brain_state().get("state")
            if st_cur not in ("error",):
                cards_mod.get_card_store().set_brain_state("done" if not ks.stopped else "idle", "DONE · READY" if not ks.stopped else "STOPPED")


_PILOT = DesktopPilot()


def get_desktop_pilot() -> DesktopPilot:
    return _PILOT
