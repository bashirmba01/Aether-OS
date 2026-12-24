#!/usr/bin/env python3
"""
MBA JINN — Test License Minter
==============================
Is PC ke liye 1 saal ka TEST license banata hai aur MBA JINN me install karta hai.

Chalane ka tareeqa (apne PC par, mba-jinn-v10 folder ke ANDAR ye 3 files rakho):
    1. pip install cryptography
    2. python mint-test-license.py

Ye script:
  - private.pem se Ed25519 signature karta hai (wahi format jo license server use karta hai)
  - HWID MBA JINN ke apne SDK se nikalta hai (core/_license_sdk.py) — 100% same, mismatch impossible
  - token ko test-license.txt me save karta hai
  - token ko ~/.stonic/license.json me install karta hai (MBA JINN yahin se parhta hai)
  - foran verify karke batata hai: VALID ya wajah

Note: ye SIRF test ke liye hai. Asal customers ke licenses license-server ke
admin panel se banenge (wahi proper flow hai).
"""
import base64
import json
import sys
import time
from pathlib import Path

if hasattr(sys.stdout, 'reconfigure'):
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))  # taake `core` import ho sake

try:
    from cryptography.hazmat.primitives.serialization import load_pem_private_key
except ImportError:
    sys.exit("ERROR: pehle ye chalao:  pip install cryptography")

try:
    from core import _license_sdk as sdk
except ImportError:
    sys.exit("ERROR: ye script mba-jinn-v10 folder ke andar rakho (jahan 'core' folder ho).")

PRIV = HERE / "private.pem"
PUB = HERE / "public.pem"
if not PRIV.exists() or not PUB.exists():
    sys.exit("ERROR: private.pem / public.pem isi folder me honi chahiye.")

# 1. HWID — MBA JINN ke apne SDK se (exact same jo verify karega)
hwid = sdk.get_hwid()
print("HWID:", hwid[:16] + "...")

# 2. Payload (wahi format jo license server use karta hai)
now = int(time.time())
payload = {
    "lic_id": "TEST-001",
    "hwid_hash": hwid,
    "plan": "pro",
    "features": ["all"],
    "iat": now,
    "exp": now + 365 * 86400,  # 1 saal
}

# 3. Sign — base64url(JSON) + "." + base64url(Ed25519 signature), no padding
priv = load_pem_private_key(PRIV.read_bytes(), password=None)
seg = base64.urlsafe_b64encode(
    json.dumps(payload, separators=(",", ":")).encode("utf-8")
).rstrip(b"=").decode("ascii")
sig = priv.sign(seg.encode("ascii"))
token = seg + "." + base64.urlsafe_b64encode(sig).rstrip(b"=").decode("ascii")

(HERE / "test-license.txt").write_text(token, encoding="utf-8")
print("Token saved: test-license.txt")

# 4. Install — MBA JINN yahin se license parhta hai
sdk.PUBLIC_KEY_PEM = PUB.read_text(encoding="utf-8")  # verify isi run me
import datetime
cache = Path.home() / ".stonic" / "license.json"
cache.parent.mkdir(parents=True, exist_ok=True)
# NOTE (imandari se): ye TEST license server ke baghair banaya gaya hai.
# Asal flow me pehli activation server se hoti hai (activate_license) jo
# last_server_ok set karta hai. Yahan hum usi ko simulate kar rahe hain
# taake offline crypto + HWID + expiry test ho sake — 7 din ki grace.
now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
cache.write_text(json.dumps({"token": token, "last_server_ok": now_iso}), encoding="utf-8")
try:
    import os
    os.chmod(cache, 0o600)
except Exception:
    pass
print("Installed:", cache)

# 5. Foran verify
valid, reason, _ = sdk.verify_token_local(token, hwid)
if valid:
    print("\n✅ LICENSE VALID — plan: pro, 1 saal. MBA JINN chalao aur check karo.")
else:
    print(f"\n❌ FAILED: {reason}")
    sys.exit(1)
