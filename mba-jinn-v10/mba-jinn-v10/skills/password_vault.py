# MBA JINN skill — password_vault
"""Generate high-entropy cryptographically secure passwords & passphrases."""

import secrets
import string

SKILL_META = {
    "name": "password_vault",
    "description": (
        "Generate cryptographically secure passwords, PINs, or memorable passphrases. "
        "Misal: 'strong password generate karo', '16 digit secure pin banao'. "
        "Args: length (default 16), type ('complex', 'alphanumeric', 'pin', 'passphrase')."
    ),
    "args": {
        "length": "Password length in characters (default 16).",
        "type": "'complex' (letters+numbers+symbols), 'alphanumeric', 'pin', or 'passphrase'."
    }
}

WORDS = [
    "galaxy", "falcon", "nexus", "quantum", "shadow", "cyber", "phoenix",
    "starlight", "matrix", "horizon", "aurora", "beacon", "crypto", "vortex",
    "titan", "blaze", "safari", "pulse", "cosmic", "solstice", "zenith"
]

def _run(args=None):
    args = args or {}
    try:
        length = int(args.get("length") or 16)
    except Exception:
        length = 16
        
    p_type = (args.get("type") or "complex").lower().strip()
    
    if p_type == "pin":
        pin = "".join(secrets.choice(string.digits) for _ in range(max(4, min(32, length))))
        return f"🔒 [Secure PIN Generated]:\n`{pin}`"
        
    elif p_type == "passphrase":
        num_words = max(3, min(8, length // 4))
        chosen = [secrets.choice(WORDS) for _ in range(num_words)]
        phrase = "-".join(chosen) + str(secrets.randbelow(90) + 10)
        return f"🔑 [Memorable Passphrase Generated]:\n`{phrase}`"
        
    elif p_type == "alphanumeric":
        chars = string.ascii_letters + string.digits
        pwd = "".join(secrets.choice(chars) for _ in range(length))
        return f"🔐 [Alphanumeric Password Generated]:\n`{pwd}`"
        
    else:  # complex
        chars = string.ascii_letters + string.digits + "!@#$%^&*()-_=+[]"
        # Ensure at least 1 upper, 1 lower, 1 digit, 1 special
        pwd_chars = [
            secrets.choice(string.ascii_uppercase),
            secrets.choice(string.ascii_lowercase),
            secrets.choice(string.digits),
            secrets.choice("!@#$%^&*")
        ]
        pwd_chars += [secrets.choice(chars) for _ in range(length - 4)]
        secrets.SystemRandom().shuffle(pwd_chars)
        pwd = "".join(pwd_chars)
        return (
            f"🛡️ [Ultra-Secure Password Generated]:\n"
            f"`{pwd}`\n"
            f"• Length: {length} chars\n"
            f"• Entropy: High (Letters + Numbers + Symbols)"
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
    'name': 'password_vault',
    'description': "Generate cryptographically secure passwords, PINs, or memorable passphrases. Misal: 'strong password generate karo', '16 digit secure pin banao'. A...",
    'color': '#059669',
    'emoji': '🛡️',
    'vibe': 'helpful, direct, plain-English',
    "services": ['length', 'type', 'generate'],
}
