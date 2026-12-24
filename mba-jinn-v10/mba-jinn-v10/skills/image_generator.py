# MBA JINN / COPILOT PRO SKILL — Free & BYOK AI Image Generator
"""Generate real PNG/JPEG images from text prompts and save to local Pictures folder.

Priority:
1. User's Gemini API key (native Gemini image generation model) when configured
2. Free zero-key Pollinations image generation endpoint
"""
from __future__ import annotations

import base64
import datetime as _dt
import json
import os
from pathlib import Path
import random
import re
import urllib.parse
from typing import Any

import requests

SKILL_META = {
    "name": "image_generator",
    "description": (
        "Generate real AI images (PNG/JPEG) from a text prompt using Gemini API key or free endpoint "
        "and save locally to Pictures. Actions: 'generate' (prompt, width, height, output_path)."
    ),
    "args": {
        "prompt": "Detailed visual prompt in English describing the image to create",
        "width": "(optional) image width default 1024",
        "height": "(optional) image height default 1024",
        "output_path": "(optional) custom destination file path",
        "provider": "(optional) auto | gemini | pollinations",
    },
}


def _is_valid_image_bytes(data: bytes) -> bool:
    if not data or len(data) < 64:
        return False
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return True
    if data.startswith(b"\xff\xd8\xff"):
        return True
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return True
    return False


def _resolve_gemini_key(cfg: dict | None = None) -> str:
    env_k = str(os.environ.get("GEMINI_API_KEY") or "").strip()
    if env_k:
        return env_k
    if isinstance(cfg, dict):
        vis = cfg.get("vision") or {}
        if vis.get("gemini_api_key"):
            return str(vis["gemini_api_key"]).strip()
    appdata = Path(os.environ.get("APPDATA", ""))
    for kf in (
        appdata / "MBACopilotPro" / "gemini_key.json",
        appdata / "MBACopilotPro" / "Storage" / "gemini_key.json",
        appdata / "Stonic AI" / "gemini_key.json",
    ):
        if kf.is_file():
            try:
                raw = json.loads(kf.read_text(encoding="utf-8", errors="replace"))
                tok = str(raw.get("token") or raw.get("apiKey") or raw.get("key") or "").strip()
                if tok:
                    return tok
            except Exception:
                pass
    return ""


def _generate_via_gemini(prompt: str, api_key: str, timeout_s: int = 35) -> tuple[bytes | None, str]:
    models = (
        "gemini-2.0-flash-exp-image-generation",
        "gemini-2.5-flash-image",
    )
    for model_id in models:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_id}:generateContent?key={urllib.parse.quote(api_key)}"
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseModalities": ["TEXT", "IMAGE"]},
        }
        try:
            resp = requests.post(url, json=payload, timeout=timeout_s)
            if resp.status_code != 200:
                continue
            body = resp.json()
            for cand in body.get("candidates") or []:
                parts = ((cand.get("content") or {}).get("parts")) or []
                for pt in parts:
                    inline = pt.get("inlineData") or pt.get("inline_data") or {}
                    b64 = inline.get("data")
                    if b64:
                        raw = base64.b64decode(b64)
                        if _is_valid_image_bytes(raw):
                            return raw, f"gemini:{model_id}"
        except Exception:
            continue
    return None, ""


def _generate_via_pollinations(prompt: str, width: int, height: int, timeout_s: int = 40) -> tuple[bytes | None, str]:
    seed = random.randint(1, 999999)
    enc = urllib.parse.quote(prompt, safe="")
    url = f"https://image.pollinations.ai/prompt/{enc}?width={width}&height={height}&nologo=true&seed={seed}"
    try:
        resp = requests.get(
            url,
            headers={"User-Agent": "MBA-Copilot-Pro/4.0"},
            timeout=timeout_s,
        )
        if resp.status_code == 200 and _is_valid_image_bytes(resp.content):
            return resp.content, "pollinations-free"
    except Exception:
        pass
    return None, ""


def generate_image(
    prompt: str,
    *,
    width: int = 1024,
    height: int = 1024,
    output_path: str = "",
    provider: str = "auto",
    open_preview: bool = False,
    cfg: dict | None = None,
) -> dict[str, Any]:
    clean_prompt = str(prompt or "").strip()
    if not clean_prompt:
        return {"ok": False, "error": "Image banane ke liye prompt dein (e.g. 'modern SaaS studio hero banner')."}

    w = max(256, min(1536, int(width or 1024)))
    h = max(256, min(1536, int(height or 1024)))
    prov_pref = str(provider or "auto").strip().lower()

    img_bytes: bytes | None = None
    used_provider = ""

    if prov_pref in ("auto", "gemini"):
        g_key = _resolve_gemini_key(cfg)
        if g_key:
            img_bytes, used_provider = _generate_via_gemini(clean_prompt, g_key)

    if img_bytes is None and prov_pref in ("auto", "pollinations", "free"):
        img_bytes, used_provider = _generate_via_pollinations(clean_prompt, w, h)

    if img_bytes is None:
        return {
            "ok": False,
            "error": (
                "Free image generation endpoint abhi reachable nahi ya quota limit par hai. "
                "Internet check karein ya Gemini billing-enabled image key use karein."
            ),
        }

    ext = ".jpg" if img_bytes.startswith(b"\xff\xd8\xff") else (".webp" if img_bytes.startswith(b"RIFF") else ".png")
    if output_path and str(output_path).strip():
        dest = Path(os.path.expanduser(str(output_path).strip()))
    else:
        pic_dir = Path.home() / "Pictures" / "MBA_Generated"
        stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        slug = re.sub(r"[^a-z0-9]+", "_", clean_prompt.lower()[:28]).strip("_") or "image"
        dest = pic_dir / f"{slug}_{stamp}{ext}"

    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(img_bytes)

    try:
        from core import action_cards as cards_mod
        cards_mod.emit_image_card(
            path=str(dest),
            prompt=clean_prompt,
            provider=used_provider,
            width=w,
            height=h,
            bytes_len=len(img_bytes),
        )
    except Exception:
        pass

    if open_preview and os.name == "nt":
        try:
            os.startfile(str(dest))  # type: ignore[attr-defined]
        except Exception:
            pass

    return {
        "ok": True,
        "path": str(dest),
        "provider": used_provider,
        "bytes": len(img_bytes),
        "width": w,
        "height": h,
        "prompt": clean_prompt,
    }


def _run(args: dict) -> str:
    args = args or {}
    prompt = str(args.get("prompt") or args.get("description") or args.get("text") or "").strip()
    try:
        w = int(args.get("width") or 1024)
    except (TypeError, ValueError):
        w = 1024
    try:
        h = int(args.get("height") or 1024)
    except (TypeError, ValueError):
        h = 1024
    res = generate_image(
        prompt,
        width=w,
        height=h,
        output_path=str(args.get("output_path") or ""),
        provider=str(args.get("provider") or "auto"),
        open_preview=bool(args.get("open_preview", True)),
    )
    if not res.get("ok"):
        return f"Image generation failed: {res.get('error')}"
    return (
        f"Image generate ho gayi aur PC par save kar di hai ({res['provider']}, {res['bytes']:,} bytes):\n"
        f"File: `{res['path']}`\nPrompt: {res['prompt']}"
    )


def register():
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run,
    }


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'image_generator',
    'description': "Generate real AI images (PNG/JPEG) from a text prompt using Gemini API key or free endpoint and save locally to Pictures. Actions: 'generate' (prom...",
    'color': '#0891B2',
    'emoji': '🖼️',
    'vibe': 'helpful, direct, plain-English',
    "services": ['prompt', 'width', 'height', 'output_path', 'provider', 'generate'],
}
