# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source.
"""JINN Vision — "aankhein". Screenshot dekh kar samajhna.

- :func:`describe_screen` — screen par kya hai, Roman Urdu me ("ye kya hai?")
- :func:`locate` — kisi cheez ki approx position (0-1000 coords)
- :func:`smart_click` — dhoond kar click (v9 hands ke saath, safety gates ke saath)

Backends (sab OpenAI-compatible chat API, lazy import — ``requests`` stdlib jaisa):
openai (gpt-4o-mini), gemini (free tier), ollama (local moondream/llava),
openrouter (free vision models). Key na ho to clean "not configured".

DEKHNA mehfooz hai (koi gate nahi); CLICK karna v9 hands ke safety gates
se guzarta hai (hands.enabled, confirmation, blocklist).
"""

from __future__ import annotations

import base64
import io
import json
import os
import re
import threading
import time

from core.config import get

_TIMEOUT = 60
_PENDING_CLICK = None
_PENDING_CLICK_LOCK = threading.Lock()
_LAST_SCREEN_SIZE = None
_VISION_COOLDOWN: dict[str, float] = {}

_BACKENDS = {
    "openai": {
        "url": "https://api.openai.com/v1/chat/completions",
        "key_env": "OPENAI_API_KEY",
        "cfg_key": "vision.openai_api_key",
        "model_cfg": "vision.openai_model",
        "default_model": "gpt-4o-mini",
    },
    "gemini": {
        # Gemini ka OpenAI-compatible endpoint
        "url": "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
        "key_env": "GEMINI_API_KEY",
        "cfg_key": "vision.gemini_api_key",
        "model_cfg": "vision.gemini_model",
        "default_model": "gemini-3-flash-preview",
    },
    "openrouter": {
        "url": "https://openrouter.ai/api/v1/chat/completions",
        "key_env": "OPENROUTER_API_KEY",
        "cfg_key": "vision.openrouter_api_key",
        "model_cfg": "vision.openrouter_model",
        "default_model": "qwen/qwen2.5-vl-72b-instruct:free",
    },
    "ollama": {
        "url": "http://localhost:11434/v1/chat/completions",
        "key_env": None,
        "cfg_key": None,
        "model_cfg": "vision.ollama_model",
        "default_model": "moondream",
    },
}


class VisionNotConfigured(RuntimeError):
    """Provider ya key configure nahi — clean message, crash nahi."""


def _key_for_provider(provider: str, config: dict, *, allow_env: bool = True) -> str:
    spec = _BACKENDS[provider]
    if not spec["key_env"]:
        return ""
    k = str(
        get(config, spec["cfg_key"], "")
        or get(config, f"llm.{provider}_api_key", "")
        or ""
    ).strip()
    if not k and allow_env:
        k = str(os.environ.get(spec["key_env"], "") or "").strip()
    return k


def _candidate_backends(config: dict) -> list[tuple[str, dict]]:
    primary = str(get(config, "vision.provider", "gemini") or "gemini").lower()
    if primary not in _BACKENDS:
        raise VisionNotConfigured(
            f"Vision provider '{primary}' unknown hai. "
            f"Options: {', '.join(_BACKENDS)} (config: vision.provider)."
        )
    primary_spec = _BACKENDS[primary]
    primary_key = _key_for_provider(primary, config)
    out: list[tuple[str, dict]] = []
    # When primary provider requires a key and doesn't have one, only allow fallbacks
    # that were explicitly keyed inside `config` (avoid picking ambient env vars for an
    # unconfigured explicit provider like `{"vision": {"provider": "openai"}}`).
    allow_env_fallback = not bool(primary_spec["key_env"] and not primary_key)
    order = [primary] + [p for p in ("gemini", "openrouter", "openai") if p != primary]
    for prov in order:
        spec = _BACKENDS[prov]
        key = _key_for_provider(
            prov,
            config,
            allow_env=(True if prov == primary else allow_env_fallback),
        )
        if spec["key_env"] and not key:
            continue
        model = str(get(config, spec["model_cfg"], spec["default_model"]) or spec["default_model"])
        out.append((
            prov,
            {
                "url": spec["url"],
                "key": key,
                "model": model,
                "extra_headers": {"HTTP-Referer": "https://mba-jinn.local", "X-Title": "MBA JINN"} if prov == "openrouter" else {},
            },
        ))
    if not out:
        raise VisionNotConfigured(
            f"Vision ({primary}) ke liye key nahi mili. "
            f"Config '{primary_spec['cfg_key']}' ya env {primary_spec['key_env']} me dalo."
        )
    return out


def _resolve_backend(config: dict) -> tuple[str, dict]:
    return _candidate_backends(config)[0]


def _capture() -> bytes:
    """Capture the same display surface the mouse controller uses when possible."""
    global _LAST_SCREEN_SIZE
    img = None
    last_exc: Exception | None = None
    try:
        import mss  # type: ignore
        from PIL import Image  # type: ignore
        with mss.mss() as sct:
            mon = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
            raw_im = sct.grab(mon)
            img = Image.frombytes("RGB", raw_im.size, raw_im.bgra, "raw", "BGRX")
    except Exception as exc1:
        last_exc = exc1
    if img is None:
        try:
            import pyautogui  # type: ignore
            img = pyautogui.screenshot()
        except Exception as exc2:
            last_exc = exc2
    if img is None:
        try:
            from PIL import ImageGrab  # type: ignore
            img = ImageGrab.grab()
        except Exception as exc3:
            last_exc = exc3
    if img is None:
        raise RuntimeError(
            f"Screenshot nahi le saka ({last_exc or 'Pillow/pyautogui/mss unavailable'})."
        ) from last_exc
    _LAST_SCREEN_SIZE = tuple(img.size)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _guess_image_mime(raw: bytes) -> str:
    if raw.startswith(b"\xff\xd8"):
        return "image/jpeg"
    if raw.startswith(b"GIF8"):
        return "image/gif"
    if raw.startswith(b"RIFF") and b"WEBP" in raw[:16]:
        return "image/webp"
    return "image/png"


def _ask_vision(prompt: str, image_png: bytes, config: dict,
               max_tokens: int = 500) -> str:
    import requests

    candidates = _candidate_backends(config)
    allow_cloud = bool(get(config, "vision.allow_cloud_screen_capture", False))
    usable = [(p, b) for p, b in candidates if p == "ollama" or allow_cloud]
    if not usable:
        raise VisionNotConfigured(
            "Cloud screen analysis is off. Use a local Ollama vision model, or explicitly "
            "set vision.allow_cloud_screen_capture: true after reviewing the privacy trade-off."
        )
    b64 = base64.b64encode(image_png).decode("ascii")
    mime = _guess_image_mime(image_png)
    now = time.monotonic()
    active_list = [(p, b) for p, b in usable if _VISION_COOLDOWN.get(p, 0.0) <= now]
    ordered = active_list + [(p, b) for p, b in usable if (p, b) not in active_list]
    errors: list[str] = []
    for provider, b in ordered:
        headers = {"Content-Type": "application/json", **b["extra_headers"]}
        if b["key"]:
            headers["Authorization"] = f"Bearer {b['key']}"
        payload = {
            "model": b["model"],
            "max_tokens": max_tokens,
            "messages": [{
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url",
                     "image_url": {"url": f"data:{mime};base64,{b64}"}},
                ],
            }],
        }
        try:
            resp = requests.post(b["url"], headers=headers, json=payload, timeout=_TIMEOUT)
        except Exception as exc:
            errors.append(f"{provider}: {exc}")
            continue
        if resp.status_code >= 400:
            if resp.status_code in (401, 402, 403, 404, 422, 429):
                _VISION_COOLDOWN[provider] = time.monotonic() + 300.0
            errors.append(f"{provider} HTTP {resp.status_code}: {resp.text[:140]}")
            continue
        try:
            content = resp.json()["choices"][0]["message"]["content"]
            if content is not None:
                _VISION_COOLDOWN.pop(provider, None)
                return str(content)
        except (KeyError, IndexError, ValueError):
            errors.append(f"{provider}: unexpected JSON shape")
            continue
    raise RuntimeError(f"Vision API error ({' | '.join(errors) or 'no backend succeeded'})")


def describe_screen(config: dict | None = None) -> str:
    """Screen par kya hai — Roman Urdu khulasa. Trigger: 'ye kya hai', 'screen dekho'."""
    config = config or {}
    img = _capture()
    prompt = (
        "Is screenshot ko Roman Urdu me mukhtasar bayan karo: kaunsi app khuli hai, "
        "main cheezein kya nazar aa rahi hain, aur agar koi error/dialog ho to wo bhi batao. "
        "2-4 jumlay, seedhi Roman Urdu."
    )
    try:
        return _ask_vision(prompt, img, config)
    except VisionNotConfigured as exc:
        return str(exc)


def locate_in_png(image_png: bytes, description: str, config: dict | None = None, *, allow_cloud: bool | None = None) -> dict:
    """Locate a visual UI target inside supplied PNG screenshot bytes (`{found, x, y}` in 0-1000 coords)."""
    cfg = dict(config or {})
    if allow_cloud:
        vis = dict(cfg.get("vision") or {})
        vis["allow_cloud_screen_capture"] = True
        cfg["vision"] = vis
    description = (description or "").strip()
    if not description or not image_png:
        return {"found": False, "reason": "Screenshot ya description missing hai."}
    prompt = (
        f'Is screenshot me "{description}" dhoondo. Sirf JSON jawab do, koi aur text nahi:\n'
        '{"found": true, "x": <0-1000>, "y": <0-1000>}  (x=left se %, y=top se %)\n'
        'Agar na mile to: {"found": false, "reason": "..."}\n'
        "Sirf valid JSON."
    )
    try:
        raw = _ask_vision(prompt, image_png, cfg, max_tokens=160)
    except Exception as exc:
        return {"found": False, "reason": str(exc)}
    m = re.search(r"\{[^{}]*\}", raw, re.S)
    if not m:
        return {"found": False, "reason": "Vision model se JSON nahi mila."}
    try:
        data = json.loads(m.group(0))
    except ValueError:
        return {"found": False, "reason": "Vision JSON parse nahi hua."}
    if data.get("found") is not True:
        return {"found": False, "reason": str(data.get("reason", "nahi mila"))}
    try:
        raw_x, raw_y = data["x"], data["y"]
        if isinstance(raw_x, bool) or isinstance(raw_y, bool):
            raise ValueError("boolean coords")
        x, y = int(raw_x), int(raw_y)
        if not (0 <= x <= 1000 and 0 <= y <= 1000):
            raise ValueError("out of range")
    except (KeyError, TypeError, ValueError, OverflowError):
        return {"found": False, "reason": "Invalid vision coordinates."}
    return {"found": True, "x": x, "y": y}


def locate(description: str, config: dict | None = None) -> dict:
    """`description` wali cheez ki approx position dhoondo.

    Returns ``{"found": True, "x": 0-1000, "y": 0-1000}`` ya
    ``{"found": False, "reason": ...}``. Coords APPROX hain — README dekho.
    """
    config = config or {}
    description = (description or "").strip()
    if not description:
        return {"found": False, "reason": "Kya dhoondna hai, bataya nahi."}
    img = _capture()
    return locate_in_png(img, description, config)


def _coords_to_pixels(x1000: int, y1000: int) -> tuple[int, int]:
    """Map normalized vision coordinates to PyAutoGUI's actual screen size."""
    from core.hands import _load_pyautogui
    pg = _load_pyautogui()
    control_w, control_h = pg.size()
    capture_size = _LAST_SCREEN_SIZE
    if capture_size and tuple(capture_size) != (control_w, control_h):
        raise RuntimeError("Screenshot aur mouse screen size match nahi karte; click roka gaya.")
    w, h = capture_size or (control_w, control_h)
    if w <= 0 or h <= 0:
        raise RuntimeError("Screen size verify nahi ho saka.")
    x = round((int(x1000) / 1000) * (w - 1))
    y = round((int(y1000) / 1000) * (h - 1))
    return max(0, min(w - 1, x)), max(0, min(h - 1, y))


def preview_click(description: str, config: dict | None = None) -> dict:
    """Locate a target and save a short-lived target preview without clicking."""
    global _PENDING_CLICK
    config = config or {}
    try:
        found = locate(description, config)
    except Exception as exc:
        found = {"found": False, "reason": str(exc)}
    with _PENDING_CLICK_LOCK:
        if found.get("found"):
            _PENDING_CLICK = {
                "description": str(description).strip().casefold(),
                "expires": time.monotonic() + 45,
            }
        else:
            _PENDING_CLICK = None
    return found


def smart_click(description: str, config: dict | None = None,
                confirmed: bool = False, dry_run: bool = False) -> str:
    """Preview first; a second confirmed call must match the recent preview."""
    global _PENDING_CLICK
    config = config or {}
    if dry_run or not confirmed:
        found = preview_click(description, config)
        if not found.get("found"):
            prefix = "Dry-run: " if dry_run else ""
            return f"{prefix}'{description}' nahi mila — {found.get('reason')}"
        prefix = "Dry-run: " if dry_run else ""
        return (f"{prefix}'{description}' mila at ({found['x']}, {found['y']}). "
                "Abhi click nahi kiya. Agar ye sahi target hai to 'haan dabao' keh kar isi target ki tasdeeq karein.")

    requested = str(description or "").strip().casefold()
    with _PENDING_CLICK_LOCK:
        pending = _PENDING_CLICK
        _PENDING_CLICK = None
    if (not pending or time.monotonic() > pending["expires"]
            or pending["description"] != requested):
        return "Pehle isi target ka fresh preview dikhayein; abhi koi click nahi hua."

    # Re-check the screen after confirmation; never reuse stale coordinates.
    found = locate(description, config)
    if not found.get("found"):
        return f"'{description}' ab screen par nahi mila; click nahi hua. {found.get('reason', '')}".strip()
    try:
        x, y = _coords_to_pixels(found["x"], found["y"])
        from core import hands
        return hands.click(x, y, config)
    except Exception as exc:
        return f"Click nahi ho saka: {exc}"


def _load_image_bytes(source) -> bytes:
    """Load image bytes from a path, raw bytes, or a data: URL."""
    if isinstance(source, (bytes, bytearray)):
        raw = bytes(source)
    elif isinstance(source, str) and source.startswith("data:image/"):
        try:
            raw = base64.b64decode(source.split(",", 1)[1])
        except Exception as exc:
            raise ValueError("Invalid data-URL image.") from exc
    elif isinstance(source, (str, os.PathLike)):
        path = os.path.expanduser(str(source))
        if not os.path.isfile(path):
            raise ValueError(f"Image file not found: {path}")
        if os.path.splitext(path)[1].lower() not in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
            raise ValueError("Unsupported image type (use png/jpg/webp/gif).")
        with open(path, "rb") as fh:
            raw = fh.read()
    else:
        raise ValueError("describe_image needs a file path, bytes, or data-URL image.")
    if not raw:
        raise ValueError("Empty image.")
    if len(raw) > 8 * 1024 * 1024:
        raise ValueError("Image too large (>8MB).")
    return raw


def describe_image(source, question: str = "", config: dict | None = None) -> str:
    """Describe an explicitly user-supplied image or camera frame."""
    cfg = dict(config or {})
    vis = dict(cfg.get("vision") or {})
    vis["allow_cloud_screen_capture"] = True
    cfg["vision"] = vis
    try:
        img = _load_image_bytes(source)
    except ValueError as exc:
        return str(exc)
    prompt = (
        "Describe this image briefly and plainly (2-4 sentences): what it shows, "
        "any text, people, objects, or errors visible."
    )
    if (question or "").strip():
        prompt += f"\nFocus on this question: {(question or '').strip()}"
    try:
        return _ask_vision(prompt, img, cfg)
    except VisionNotConfigured as exc:
        return str(exc)


def camera_capture(*, capture_fn=None, config: dict | None = None) -> bytes:
    """Capture ONE camera frame on explicit user action only."""
    if capture_fn is not None:
        return bytes(capture_fn())
    try:
        import cv2  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            "Camera capture needs OpenCV (pip install opencv-python) — "
            "it is not installed here, and the camera was not started."
        ) from exc
    cap = cv2.VideoCapture(0)
    try:
        if not cap.isOpened():
            raise RuntimeError("Camera could not be opened (no camera / in use by another app?).")
        ok, frame = cap.read()
        if not ok or frame is None:
            raise RuntimeError("Camera returned no frame.")
        ok, buf = cv2.imencode(".jpg", frame)
        if not ok:
            raise RuntimeError("Could not encode the camera frame.")
        return bytes(buf.tobytes())
    finally:
        cap.release()


def describe_camera_frame(question: str = "", config: dict | None = None, *, capture_fn=None) -> str:
    """Capture and describe a single explicit camera frame."""
    try:
        frame = camera_capture(capture_fn=capture_fn, config=config)
    except RuntimeError as exc:
        return str(exc)
    return describe_image(frame, question, config)


def vision_status(config: dict | None = None) -> str:
    """Kaunsa vision provider configured hai — API doctor jaisa khulasa."""
    config = config or {}
    try:
        provider, b = _resolve_backend(config)
    except VisionNotConfigured as exc:
        return f"Vision: ⚪ not configured — {exc}"
    return f"Vision: ✅ provider={provider}, model={b['model']}"
