# MBA JINN skill — media_info
"""Inspect video, audio, and image metadata (dimensions, duration, codecs)."""

import os
import subprocess
import json

SKILL_META = {
    "name": "media_info",
    "description": (
        "Inspect video, audio, or image files to get duration, resolution, codec, and size. "
        "Misal: 'video ki resolution aur duration check karo', 'image dimensions dekho'. "
        "Args: path (absolute path to media file)."
    ),
    "args": {
        "path": "Absolute path to media file (.mp4, .mkv, .mp3, .png, .jpg)."
    }
}

def _run(args=None):
    args = args or {}
    path = (args.get("path") or "").strip().strip('"').strip("'")
    
    if not path:
        return "Media file ka path batayein."
        
    if not os.path.exists(path):
        return f"File nahi mili: {path}"
        
    sz_mb = round(os.path.getsize(path) / (1024 * 1024), 2)
    ext = os.path.splitext(path)[1].lower()
    
    # Try ffprobe if available
    try:
        cmd = [
            "ffprobe", "-v", "quiet", "-print_format", "json",
            "-show_format", "-show_streams", path
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
        if res.returncode == 0:
            info = json.loads(res.stdout)
            fmt = info.get("format", {})
            duration = round(float(fmt.get("duration", 0)), 1)
            streams = info.get("streams", [])
            v_streams = [s for s in streams if s.get("codec_type") == "video"]
            a_streams = [s for s in streams if s.get("codec_type") == "audio"]
            
            lines = [f"🎬 [Media Metadata: {os.path.basename(path)}]"]
            lines.append(f"• File Size: {sz_mb} MB")
            lines.append(f"• Duration: {duration} seconds ({round(duration/60, 2)} min)")
            
            if v_streams:
                v = v_streams[0]
                lines.append(f"• Video Codec: {v.get('codec_name', 'N/A')}")
                lines.append(f"• Resolution: {v.get('width')}x{v.get('height')}")
                lines.append(f"• Framerate: {v.get('avg_frame_rate', 'N/A')} fps")
            if a_streams:
                a = a_streams[0]
                lines.append(f"• Audio Codec: {a.get('codec_name', 'N/A')} ({a.get('sample_rate')} Hz)")
                
            return "\n".join(lines)
    except Exception:
        pass
        
    # Image inspection fallback via PIL if installed
    try:
        from PIL import Image
        with Image.open(path) as img:
            return (
                f"🖼️ [Image Metadata: {os.path.basename(path)}]:\n"
                f"• Dimensions: {img.width}x{img.height} px\n"
                f"• Format: {img.format}\n"
                f"• Color Mode: {img.mode}\n"
                f"• File Size: {sz_mb} MB"
            )
    except Exception:
        pass
        
    return (
        f"📁 [File Basic Properties]:\n"
        f"• Name: {os.path.basename(path)}\n"
        f"• Size: {sz_mb} MB\n"
        f"• Format: {ext}\n"
        f"(Install 'ffmpeg/ffprobe' for full audio/video stream inspection)."
    )

def register():
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run
    }


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'media_info',
    'description': "Inspect video, audio, or image files to get duration, resolution, codec, and size. Misal: 'video ki resolution aur duration check karo', 'image dim...",
    'color': '#0891B2',
    'emoji': '🖼️',
    'vibe': 'helpful, direct, plain-English',
    "services": ['path'],
}
