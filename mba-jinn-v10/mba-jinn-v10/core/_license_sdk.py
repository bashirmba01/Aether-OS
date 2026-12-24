#!/usr/bin/env python3
# Vendored from the Stonic License Tool (client-sdk/python/stonic_license.py);
# attribution header kept as-is. Stonic Core uses it read-only for Ed25519
# token verification and HWID fingerprinting.
# ═══════════════════════════════════════════════════════════════════════════
# stonic_license.py — Stonic License Tool · Client SDK for Python
#
# ZERO third-party dependencies (stdlib only).
#
# TRUST MODEL — the ONLY trust anchor is the server's Ed25519 PUBLIC key
# embedded below. A license token is trusted iff ALL of these hold:
#   1. its Ed25519 signature (over the ASCII bytes of the payload segment)
#      verifies against that public key, AND
#   2. it is not expired, AND
#   3. payload["hwid_hash"] equals this machine's hardware id.
#
# STORAGE HONESTY NOTE: CPython's stdlib has no AES. The token is stored
# obfuscated (SHA-256 keystream XOR) + integrity-protected with HMAC-SHA256
# keyed by the HWID. That is OBFUSCATION, not encryption: anyone who can read
# the file on the same machine can recompute the HWID and deobfuscate it.
# It stops casual copying of license.dat to another PC (integrity check fails
# there) but it is NOT a secret store. For production use DPAPI (Windows),
# the OS keychain / libsecret, or run inside Electron and use safeStorage —
# see README.md.
# ═══════════════════════════════════════════════════════════════════════════

import base64
import hashlib
import hmac
import json
import os
import platform
import re
import subprocess
import sys
import time
import urllib.request
import urllib.error
import uuid
from pathlib import Path

# ───────────────────────────────────────────────────────────────────────────
# # REPLACE WITH YOUR PUBLIC KEY
# Paste the full contents of the license server's `public.pem` here
# (the -----BEGIN PUBLIC KEY----- … -----END PUBLIC KEY----- block).
# Everything else in this file stays exactly the same.
#
# How to do it:  copy license-server/public.pem  →  paste between the
# triple quotes below, replacing the placeholder line.
# ───────────────────────────────────────────────────────────────────────────
PUBLIC_KEY_PEM = """-----BEGIN PUBLIC KEY-----
REPLACE_WITH_YOUR_PUBLIC_KEY_FROM_SERVER_PUBLIC_PEM
-----END PUBLIC KEY-----"""

_PUBLIC_KEY_OVERRIDE = None  # test-only; see _set_test_public_key()


def _set_test_public_key(pem):
    """TEST-ONLY hook — lets the smoke test inject a throwaway keypair's
    public key. NEVER call this in production; the embedded key above is
    the trust anchor."""
    global _PUBLIC_KEY_OVERRIDE
    _PUBLIC_KEY_OVERRIDE = pem


# ───────────────────────────────────────────────────────────────────────────
# Vendored Ed25519 — VERIFY ONLY.
# Based on the public-domain "ed25519.py" by Frank Braun
# (https://github.com/frankbraun/ed25519 — released into the public domain),
# trimmed to verification and renamed with leading underscores.
# Uses hashlib.sha512 from the stdlib; no other dependencies.
# ───────────────────────────────────────────────────────────────────────────

def _H(m):
    return hashlib.sha512(m).digest()


_b = 256
_q = (1 << 255) - 19
_l = 2 ** 252 + 27742317777372353535851937790883648493


def _inv(x):
    return pow(x, _q - 2, _q)


_d = (-121665 * _inv(121666)) % _q
_I = pow(2, (_q - 1) // 4, _q)


def _xrecover(y):
    xx = (y * y - 1) * _inv(_d * y * y + 1) % _q
    x = pow(xx, (_q + 3) // 8, _q)
    if (x * x - xx) % _q != 0:
        x = (x * _I) % _q
    if x & 1:
        x = _q - x
    return x


_By = (4 * _inv(5)) % _q
_Bx = _xrecover(_By)
_B = (_Bx, _By)  # base point


def _edwards(P, Q):
    # Twisted-Edwards addition for a*x^2 + y^2 = 1 + d*x^2*y^2 with a = -1:
    #   x3 = (x1*y2 + x2*y1) / (1 + d*x1*x2*y1*y2)
    #   y3 = (y1*y2 - a*x1*x2) / (1 - d*x1*x2*y1*y2)
    #      = (y1*y2 + x1*x2) / (1 - d*x1*x2*y1*y2)   <-- plus, because a = -1
    x1, y1 = P
    x2, y2 = Q
    x3 = (x1 * y2 + x2 * y1) * _inv(1 + _d * x1 * x2 * y1 * y2) % _q
    y3 = (y1 * y2 + x1 * x2) * _inv(1 - _d * x1 * x2 * y1 * y2) % _q
    return (x3, y3)


def _scalarmult(P, e):
    if e == 0:
        return (0, 1)
    Q = _scalarmult(P, e // 2)
    Q = _edwards(Q, Q)
    if e & 1:
        Q = _edwards(Q, P)
    return Q


def _encodepoint(P):
    x, y = P
    bits = [(y >> i) & 1 for i in range(_b - 1)] + [x & 1]
    return bytes(
        sum(bits[i * 8 + j] << j for j in range(8)) for i in range(_b // 8)
    )


def _bit(h, i):
    return (h[i >> 3] >> (i & 7)) & 1


def _decodepoint(s):
    y = sum(2 ** i * _bit(s, i) for i in range(_b - 1))
    x = _xrecover(y)
    if (x & 1) != _bit(s, _b - 1):
        x = _q - x
    return (x, y)


def _isoncurve(P):
    x, y = P
    return (-x * x + y * y - 1 - _d * x * x * y * y) % _q == 0


def _hint(m):
    h = _H(m)
    return sum(2 ** i * _bit(h, i) for i in range(2 * _b))


def _ed25519_checkvalid(sig, msg, pk):
    """Return True iff 64-byte sig is a valid Ed25519 signature of msg
    under 32-byte public key pk. Never raises on hostile input."""
    try:
        if len(sig) != 64 or len(pk) != 32:
            return False
        R = _decodepoint(sig[:32])
        A = _decodepoint(pk)
        if not _isoncurve(R) or not _isoncurve(A):
            return False
        S = int.from_bytes(sig[32:], "little")
        if S >= _l:
            return False
        h = _hint(sig[:32] + pk + msg)
        return _scalarmult(_B, S) == _edwards(R, _scalarmult(A, h))
    except Exception:
        return False


# ── constants ──────────────────────────────────────────────────────────────

class Reasons:
    OK = "OK"
    NO_LICENSE = "NO_LICENSE"
    BAD_SIGNATURE = "BAD_SIGNATURE"
    EXPIRED = "EXPIRED"
    HWID_MISMATCH = "HWID_MISMATCH"
    SUSPENDED = "SUSPENDED"
    REVOKED = "REVOKED"
    CLOCK_ROLLBACK = "CLOCK_ROLLBACK"
    GRACE_PERIOD = "GRACE_PERIOD"
    SERVER_UNREACHABLE = "SERVER_UNREACHABLE"


GRACE_SECONDS = 7 * 24 * 3600  # offline grace after last successful online check
CLOCK_SKEW_TOL = 300           # seconds of tolerated clock skew
HTTP_TIMEOUT = 10


def _now():
    return int(time.time())


# ── base64url (no padding, per the shared token contract) ──────────────────

def _b64url_encode(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode("ascii")


def _b64url_decode(s):
    s = s.encode("ascii") if isinstance(s, str) else s
    return base64.urlsafe_b64decode(s + b"=" * (-len(s) % 4))


# ── public key handling ────────────────────────────────────────────────────

_ED25519_SPKI_PREFIX = bytes.fromhex("302a300506032b6570032100")


def _public_key_raw():
    """Parse the embedded (SPKI) PEM into the raw 32-byte Ed25519 key."""
    pem = _PUBLIC_KEY_OVERRIDE or PUBLIC_KEY_PEM
    b64 = "".join(
        line.strip()
        for line in pem.splitlines()
        if line.strip() and "BEGIN" not in line and "END" not in line
    )
    try:
        der = base64.b64decode(b64)
    except Exception as e:
        raise ValueError("PUBLIC_KEY_PEM is not valid base64: %s" % e)
    if len(der) != 44 or not der.startswith(_ED25519_SPKI_PREFIX):
        raise ValueError(
            "PUBLIC_KEY_PEM is not an Ed25519 SPKI public key "
            "(paste the server's public.pem)"
        )
    return der[12:]


# ── hardware id ────────────────────────────────────────────────────────────
# get_hwid() — stable per-machine identifier, SHA-256 hex of components
# joined with "|". Best-effort on all three desktop platforms:
#
#   Windows: wmic csproduct get uuid · wmic diskdrive get serialnumber ·
#            wmic baseboard get serialnumber (each tolerated on failure) + MACs.
#   Linux:   /etc/machine-id + /sys/class/dmi/id/product_uuid + MACs.
#   macOS:   ioreg -d2 -c IOPlatformExpertDevice → IOPlatformUUID + MACs.
#
# MACs come from uuid.getnode() (stdlib). NOTE: uuid.getnode() may fall back
# to a random value when no MAC is discoverable — it is extra entropy, not the
# primary signal.

def _run(cmd):
    try:
        out = subprocess.run(
            cmd, capture_output=True, text=True, timeout=8
        ).stdout.strip()
        return out
    except Exception:
        return ""  # tolerate: missing binary, permission denied, timeout…


def _read_file(p):
    try:
        return Path(p).read_text(encoding="utf-8", errors="ignore").strip()
    except Exception:
        return ""


def _parse_wmic(out):
    return [
        line.strip()
        for line in out.splitlines()
        if line.strip() and line.strip().lower() not in ("uuid", "serialnumber", "node")
    ]


def get_hwid():
    parts = []
    system = platform.system()  # "Windows" | "Linux" | "Darwin" | …

    if system == "Windows":
        for args in (
            ["wmic", "csproduct", "get", "uuid"],
            ["wmic", "diskdrive", "get", "serialnumber"],
            ["wmic", "baseboard", "get", "serialnumber"],
        ):
            vals = _parse_wmic(_run(args))
            if vals:
                parts.append(",".join(vals))
    elif system == "Darwin":
        # ioreg -d2 -c IOPlatformExpertDevice → "IOPlatformUUID" = "<uuid>"
        out = _run(["ioreg", "-d2", "-c", "IOPlatformExpertDevice"])
        m = re.search(r'"IOPlatformUUID"\s*=\s*"([^"]+)"', out)
        if m:
            parts.append(m.group(1))
    else:
        # Linux and other Unix-likes.
        mid = _read_file("/etc/machine-id")
        if mid:
            parts.append(mid)
        duuid = _read_file("/sys/class/dmi/id/product_uuid")
        if duuid:
            parts.append(duuid)

    try:
        node = uuid.getnode()
        parts.append("mac:%012x" % (node & 0xFFFFFFFFFFFF))
    except Exception:
        pass

    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


# ── store (obfuscation + integrity — NOT encryption, see module docstring) ──
# Location: %APPDATA%/stonic-license/license.dat        (Windows)
#           ~/.config/stonic-license/license.dat        (macOS / Linux)
#           $STONIC_LICENSE_DIR/license.dat             (override, tests/dev)
# File mode 0o600. Contents: JSON { v, backend, ct, mac }.

_STORE_OBFUSCATION_INFO = (
    "OBFUSCATION ONLY — not encryption. "
    "Anyone on this machine can recompute the HWID. "
    "Use DPAPI / OS keychain / Electron safeStorage in production."
)


def _store_dir():
    override = os.environ.get("STONIC_LICENSE_DIR")
    if override:
        return Path(override)
    if platform.system() == "Windows":
        appdata = os.environ.get("APPDATA") or str(
            Path.home() / "AppData" / "Roaming"
        )
        return Path(appdata) / "stonic-license"
    return Path.home() / ".config" / "stonic-license"


def _store_file():
    return _store_dir() / "license.dat"


def _obfuscation_key(hwid):
    # Domain-separated HMAC key derived from the HWID. The HWID is NOT a
    # secret — it is computable on this machine — so this only binds the
    # file to the machine; it does not hide the token from local inspection.
    return hmac.new(
        b"stonic-license-store-v1", hwid.encode("utf-8"), hashlib.sha256
    ).digest()


def _protect(plain: bytes, hwid: str) -> dict:
    key = _obfuscation_key(hwid)
    ks = b""
    counter = 0
    while len(ks) < len(plain):
        ks += hashlib.sha256(key + counter.to_bytes(4, "big")).digest()
        counter += 1
    ct = bytes(a ^ b for a, b in zip(plain, ks))
    mac = hmac.new(key, ct, hashlib.sha256).hexdigest()
    return {"v": 1, "backend": "obfuscated-hmac-sha256",
            "note": _STORE_OBFUSCATION_INFO,
            "ct": ct.hex(), "mac": mac}


def _unprotect(rec: dict, hwid: str):
    try:
        if rec.get("backend") != "obfuscated-hmac-sha256":
            return None
        key = _obfuscation_key(hwid)
        ct = bytes.fromhex(rec["ct"])
        if not hmac.compare_digest(
            hmac.new(key, ct, hashlib.sha256).hexdigest(), rec["mac"]
        ):
            return None  # tampered or copied from another machine
        ks = b""
        counter = 0
        while len(ks) < len(ct):
            ks += hashlib.sha256(key + counter.to_bytes(4, "big")).digest()
            counter += 1
        return bytes(a ^ b for a, b in zip(ct, ks))
    except Exception:
        return None


def _save_store(token, last_seen_ts, cache):
    hwid = get_hwid()
    plain = json.dumps(
        {"token": token, "lastSeenTs": last_seen_ts, "cache": cache}
    ).encode("utf-8")
    rec = _protect(plain, hwid)
    d = _store_dir()
    d.mkdir(parents=True, exist_ok=True)
    f = _store_file()
    f.write_text(json.dumps(rec), encoding="utf-8")
    try:
        os.chmod(f, 0o600)
    except Exception:
        pass  # Windows: best-effort


def _load_store():
    """Return (token, last_seen_ts, cache) or None if missing/corrupt."""
    try:
        rec = json.loads(_store_file().read_text(encoding="utf-8"))
    except Exception:
        return None
    plain = _unprotect(rec, get_hwid())
    if plain is None:
        return None
    try:
        o = json.loads(plain.decode("utf-8"))
        if not isinstance(o.get("token"), str) or not isinstance(
            o.get("lastSeenTs"), int
        ):
            return None
        return (o["token"], o["lastSeenTs"], o.get("cache"))
    except Exception:
        return None


# ── token verification (offline, cryptographic) ────────────────────────────
# Token contract: base64url(utf8 JSON payload) + "." +
#                 base64url(Ed25519 signature over ASCII bytes of 1st segment)
# Payload: { lic_id, hwid_hash, plan, features, iat, exp } — unix seconds.

def verify_token_local(token, hwid):
    """Pure offline check: structure → signature → expiry → hwid binding.
    Returns (valid, reason, payload_or_None)."""
    if not isinstance(token, str):
        return (False, Reasons.BAD_SIGNATURE, None)
    segs = token.split(".")
    if len(segs) != 2 or not segs[0] or not segs[1]:
        return (False, Reasons.BAD_SIGNATURE, None)
    payload_b64, sig_b64 = segs

    try:
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
    except Exception:
        return (False, Reasons.BAD_SIGNATURE, None)
    if (
        not isinstance(payload, dict)
        or not isinstance(payload.get("lic_id"), str)
        or not isinstance(payload.get("hwid_hash"), str)
        or not isinstance(payload.get("exp"), int)
    ):
        return (False, Reasons.BAD_SIGNATURE, None)

    try:
        sig = _b64url_decode(sig_b64)
        pk = _public_key_raw()
        sig_ok = _ed25519_checkvalid(sig, payload_b64.encode("ascii"), pk)
    except Exception:
        sig_ok = False
    if not sig_ok:
        return (False, Reasons.BAD_SIGNATURE, None)

    if _now() > payload["exp"]:
        return (False, Reasons.EXPIRED, payload)
    if payload["hwid_hash"] != hwid:
        return (False, Reasons.HWID_MISMATCH, payload)
    return (True, Reasons.OK, payload)


# ── HTTP helpers ───────────────────────────────────────────────────────────

def _post_json(url, body):
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as r:
            try:
                data = json.loads(r.read().decode("utf-8"))
            except Exception:
                data = None
            return (True, r.status, data)
    except urllib.error.HTTPError as e:
        try:
            data = json.loads(e.read().decode("utf-8"))
        except Exception:
            data = None
        return (True, e.code, data)  # reached server, it answered with error
    except Exception:
        return (False, 0, None)  # network unreachable


def _api(server_url, p):
    return server_url.rstrip("/") + p


# ── public API ─────────────────────────────────────────────────────────────

def activate(server_url, license_key, label=""):
    """Activate a license key against the server.

    On success the token is stored (obfuscated + HMAC-bound to this
    machine — see module docstring) and a dict
    {"ok": True, "lic_id":…, "plan":…, "features":[…]} is returned.
    On failure: {"ok": False, "error": <reason>}.
    """
    if not server_url or not license_key:
        return {"ok": False, "error": "MISSING_ARGS"}
    hwid = get_hwid()
    ok, status, body = _post_json(
        _api(server_url, "/api/activate"),
        {"license_key": license_key, "hwid_hash": hwid, "label": label},
    )
    if not ok:
        return {"ok": False, "error": "NETWORK_ERROR"}
    body = body or {}
    if status != 200 or body.get("error") or not body.get("token"):
        return {"ok": False, "error": body.get("error") or "HTTP_%d" % status}
    # Never store a token we cannot verify ourselves (fail closed).
    valid, reason, payload = verify_token_local(body["token"], hwid)
    if not valid:
        return {"ok": False, "error": reason}
    _save_store(body["token"], _now(), None)
    return {
        "ok": True,
        "lic_id": payload["lic_id"],
        "plan": payload.get("plan"),
        "features": payload.get("features") or [],
    }


def _online_verify(server_url, token, hwid):
    ok, status, body = _post_json(
        _api(server_url, "/api/verify"), {"token": token, "hwid_hash": hwid}
    )
    if not ok or status != 200:
        return {"reachable": False}
    body = body or {}
    return {
        "reachable": True,
        "valid": body.get("valid") is True,
        "reason": body.get("reason")
        or (Reasons.OK if body.get("valid") else Reasons.REVOKED),
        "plan": body.get("plan"),
        "features": body.get("features"),
        "lic_id": body.get("lic_id"),
    }


def verify(server_url=None):
    """Verify the stored license.

    Steps: load+deobfuscate → signature → expiry → hwid binding →
    clock-rollback check → optional online re-check (cached 7-day
    offline grace).

    Returns {"valid": bool, "reason": str, optionally lic_id/plan/features}.
    Reasons: OK, NO_LICENSE, BAD_SIGNATURE, EXPIRED, HWID_MISMATCH,
    SUSPENDED, REVOKED, CLOCK_ROLLBACK, GRACE_PERIOD, SERVER_UNREACHABLE.
    """
    stored = _load_store()
    if stored is None:
        return {"valid": False, "reason": Reasons.NO_LICENSE}
    token, last_seen_ts, cache = stored

    hwid = get_hwid()
    valid, reason, payload = verify_token_local(token, hwid)
    if not valid:
        return {"valid": False, "reason": reason,
                "lic_id": payload["lic_id"] if payload else None}
    base = {
        "lic_id": payload["lic_id"],
        "plan": payload.get("plan"),
        "features": payload.get("features") or [],
    }

    now = _now()

    # Clock-rollback detection: the store remembers the newest timestamp ever
    # seen. If the clock now reads older than that (beyond tolerance), someone
    # is trying to rewind past expiry → refuse, and do NOT move lastSeenTs back.
    if now < last_seen_ts - CLOCK_SKEW_TOL:
        return {"valid": False, "reason": Reasons.CLOCK_ROLLBACK, **base}

    result = {"valid": True, "reason": Reasons.OK, **base}

    if server_url:
        online = _online_verify(server_url, token, hwid)
        if online["reachable"]:
            cache = {
                "valid": online["valid"],
                "reason": online["reason"],
                "plan": online["plan"] if online["plan"] is not None else payload.get("plan"),
                "features": online["features"] if online["features"] is not None else (payload.get("features") or []),
                "lic_id": online["lic_id"] or payload["lic_id"],
                "ts": now,
            }
            if online["valid"]:
                result = {"valid": True, "reason": Reasons.OK,
                          "lic_id": cache["lic_id"], "plan": cache["plan"],
                          "features": cache["features"]}
            else:
                result = {"valid": False, "reason": cache["reason"],
                          "lic_id": cache["lic_id"], "plan": cache["plan"],
                          "features": cache["features"]}
        elif cache and now - cache["ts"] <= GRACE_SECONDS:
            # Offline but we have a fresh online check → grace period.
            # A cached INVALID status (revoked/suspended) stays terminal:
            # grace only extends working licenses, never resurrects dead ones.
            if cache["valid"]:
                result = {"valid": True, "reason": Reasons.GRACE_PERIOD,
                          "lic_id": cache["lic_id"], "plan": cache["plan"],
                          "features": cache["features"]}
            else:
                result = {"valid": False, "reason": cache["reason"],
                          "lic_id": cache["lic_id"], "plan": cache["plan"],
                          "features": cache["features"]}
        else:
            result = {"valid": False, "reason": Reasons.SERVER_UNREACHABLE, **base}

    # Persist newest-seen timestamp (monotonic) and any refreshed cache.
    _save_store(token, max(now, last_seen_ts), cache)
    return result


def get_status():
    """Read-only status snapshot. Never touches the network, never raises."""
    try:
        stored = _load_store()
        if stored is None:
            return {"installed": False}
        token, last_seen_ts, cache = stored
        hwid = get_hwid()
        valid, reason, payload = verify_token_local(token, hwid)
        payload = payload or {}
        exp = payload.get("exp")
        return {
            "installed": True,
            "localValid": valid,
            "localReason": reason,
            "lic_id": payload.get("lic_id"),
            "plan": payload.get("plan"),
            "features": payload.get("features") or [],
            "expiresInSec": (exp - _now()) if isinstance(exp, int) else None,
            "hwidMatch": payload.get("hwid_hash") == hwid,
            "lastSeenTs": last_seen_ts,
            "lastOnlineCheckTs": cache["ts"] if cache else None,
            "cachedOnlineValid": cache["valid"] if cache else None,
        }
    except Exception as e:
        return {"installed": False, "error": str(e)}


if __name__ == "__main__":
    print(json.dumps(get_status(), indent=2))
