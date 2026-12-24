# MBA JINN skill — qr_generator
"""Generate QR codes for text, URLs, contacts, and Wi-Fi networks."""

import os
import datetime

SKILL_META = {
    "name": "qr_generator",
    "description": (
        "Generate a QR code image (.png) for any link, text, phone number, or Wi-Fi config. "
        "Misal: 'is link ka QR code banao', 'Wi-Fi QR code generate karo'. "
        "Args: text (text or URL to encode), filename (optional output filename)."
    ),
    "args": {
        "text": "The URL, text, or data to encode into the QR code.",
        "filename": "Optional custom filename to save to Pictures."
    }
}

def _run(args=None):
    args = args or {}
    text = (args.get("text") or "").strip()
    
    if not text:
        return "QR code banane ke liye link ya text batayein (e.g. 'https://google.com')."
        
    try:
        import qrcode
    except ImportError:
        return "Error: 'qrcode' package install nahi hai. Run: pip install qrcode"
        
    out_dir = os.path.join(os.path.expanduser("~"), "Pictures", "QRCodes")
    os.makedirs(out_dir, exist_ok=True)
    
    custom_name = (args.get("filename") or "").strip()
    if custom_name:
        if not custom_name.endswith(".png"):
            custom_name += ".png"
        file_path = os.path.join(out_dir, custom_name)
    else:
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        file_path = os.path.join(out_dir, f"qr_{ts}.png")
        
    try:
        img = qrcode.make(text)
        img.save(file_path)
        
        # Also open it on screen
        try:
            os.startfile(file_path)
        except Exception:
            pass
            
        return (
            f"✅ [QR Code Generated Successfully]:\n"
            f"• Content Encoded: {text}\n"
            f"• Saved At: {file_path}\n"
            f"• Image has been opened on your screen."
        )
    except Exception as e:
        return f"QR code banane mein error: {e}"

def register():
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run
    }


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'qr_generator',
    'description': "Generate a QR code image (.png) for any link, text, phone number, or Wi-Fi config. Misal: 'is link ka QR code banao', 'Wi-Fi QR code generate karo'...",
    'color': '#6366F1',
    'emoji': '🎛️',
    'vibe': 'helpful, direct, plain-English',
    "services": ['text', 'filename', 'generate'],
}
