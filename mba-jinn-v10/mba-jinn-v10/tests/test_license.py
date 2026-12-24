# Tests for core/license_check.py
#
# Includes a TRUE Ed25519 crypto round-trip: the vendored SDK
# (core/_license_sdk.py) is verify-only, so signing is implemented here
# with the SDK's own internals (_H, _hint, _scalarmult, _encodepoint,
# _B, _l) using the standard Ed25519 signing algorithm over a throwaway
# test keypair. No network is ever touched (server_url is left empty so
# check_license() skips the refresh attempt entirely).
import base64
import datetime
import json
import os
import tempfile
import time
import unittest

from core import _license_sdk as sdk
from core import license_check

# Save the real embedded key so we can restore it after each test.
_REAL_PUBLIC_KEY_PEM = sdk.PUBLIC_KEY_PEM


# ---------------------------------------------------------------------------
# test-only Ed25519 signing (standard algorithm, SDK internals)
# ---------------------------------------------------------------------------

def _test_keypair():
    """Return (seed32, raw_public32) for a fixed throwaway keypair."""
    seed = bytes(range(32))  # deterministic; never leaves this test
    h = sdk._H(seed)
    a = (1 << 254) + sum(2 ** i * sdk._bit(h, i) for i in range(3, 253))
    A = sdk._encodepoint(sdk._scalarmult(sdk._B, a))
    return seed, A


def _test_sign(seed: bytes, msg: bytes) -> bytes:
    """Standard Ed25519 sign; returns the 64-byte signature."""
    h = sdk._H(seed)
    a = (1 << 254) + sum(2 ** i * sdk._bit(h, i) for i in range(3, 253))
    A = sdk._encodepoint(sdk._scalarmult(sdk._B, a))
    r = sdk._hint(h[32:] + msg)
    R = sdk._encodepoint(sdk._scalarmult(sdk._B, r))
    S = (r + sdk._hint(R + A + msg) * a) % sdk._l
    return R + S.to_bytes(32, "little")


def _spki_pem(raw32: bytes) -> str:
    der = bytes.fromhex("302a300506032b6570032100") + raw32
    b64 = base64.b64encode(der).decode("ascii")
    body = "\n".join(b64[i:i + 64] for i in range(0, len(b64), 64))
    return "-----BEGIN PUBLIC KEY-----\n%s\n-----END PUBLIC KEY-----\n" % body


def _make_token(seed: bytes, hwid: str, exp: int, plan: str = "pro") -> str:
    payload = {"lic_id": "test-lic-1", "hwid_hash": hwid,
               "exp": exp, "plan": plan}
    payload_b64 = sdk._b64url_encode(
        json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    sig = _test_sign(seed, payload_b64.encode("ascii"))
    return payload_b64 + "." + sdk._b64url_encode(sig)


def _write_cache(token: str, last_server_ok):
    fd, path = tempfile.mkstemp(suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump({"token": token, "last_server_ok": last_server_ok}, fh)
    return path


def _iso_now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


class TestLicense(unittest.TestCase):
    def setUp(self):
        self._cache_paths = []

    def tearDown(self):
        # Restore the SDK's real embedded key (check_license mutates it).
        sdk.PUBLIC_KEY_PEM = _REAL_PUBLIC_KEY_PEM
        sdk._set_test_public_key(None)
        for p in self._cache_paths:
            try:
                os.unlink(p)
            except OSError:
                pass

    def _cfg(self, public_key, cache_file, required=False):
        return {"license": {"server_url": "",  # "" => no network attempt
                            "public_key": public_key,
                            "cache_file": cache_file,
                            "required": required}}

    # -- placeholder / community -------------------------------------------
    def test_placeholder_key_gives_none_no_crash(self):
        cfg = self._cfg("REPLACE_WITH_YOUR_PUBLIC_KEY", "/no/such/cache.json")
        res = license_check.check_license(cfg)
        self.assertEqual(res["status"], "none")
        self.assertEqual(res["plan"], "community")
        self.assertTrue(res["features_full"])  # required=False

    def test_placeholder_key_required_limits_features(self):
        cfg = self._cfg("REPLACE_WITH_YOUR_PUBLIC_KEY", "/no/such/cache.json",
                        required=True)
        res = license_check.check_license(cfg)
        self.assertEqual(res["status"], "none")
        self.assertFalse(res["features_full"])

    # -- garbage token ------------------------------------------------------
    def test_garbage_token_is_invalid(self):
        seed, pub = _test_keypair()
        cache = _write_cache("garbage-not-a-token", None)
        self._cache_paths.append(cache)
        res = license_check.check_license(self._cfg(_spki_pem(pub), cache))
        self.assertEqual(res["status"], "invalid")
        self.assertFalse(res["features_full"])

    # -- real crypto round-trip ---------------------------------------------
    def test_signed_token_offline_verify_ok(self):
        seed, pub = _test_keypair()
        pem = _spki_pem(pub)
        sdk._set_test_public_key(pem)
        hwid = sdk.get_hwid()
        token = _make_token(seed, hwid, int(time.time()) + 3600)
        valid, reason, payload = sdk.verify_token_local(token, hwid)
        self.assertTrue(valid, reason)
        self.assertEqual(payload["plan"], "pro")

    def test_signed_token_fresh_grace_is_valid(self):
        seed, pub = _test_keypair()
        hwid = sdk.get_hwid()
        token = _make_token(seed, hwid, int(time.time()) + 3600, plan="pro")
        cache = _write_cache(token, _iso_now())  # server "seen" just now
        self._cache_paths.append(cache)
        res = license_check.check_license(self._cfg(_spki_pem(pub), cache))
        self.assertEqual(res["status"], "grace")
        self.assertEqual(res["plan"], "pro")
        self.assertTrue(res["features_full"])

    def test_signed_token_stale_grace_is_invalid(self):
        seed, pub = _test_keypair()
        hwid = sdk.get_hwid()
        token = _make_token(seed, hwid, int(time.time()) + 3600)
        stale = (datetime.datetime.now(datetime.timezone.utc)
                 - datetime.timedelta(days=8)).isoformat()
        cache = _write_cache(token, stale)
        self._cache_paths.append(cache)
        res = license_check.check_license(self._cfg(_spki_pem(pub), cache))
        self.assertEqual(res["status"], "invalid")
        self.assertFalse(res["features_full"])

    def test_signed_but_expired_token_is_invalid(self):
        seed, pub = _test_keypair()
        hwid = sdk.get_hwid()
        token = _make_token(seed, hwid, int(time.time()) - 10)
        cache = _write_cache(token, _iso_now())
        self._cache_paths.append(cache)
        res = license_check.check_license(self._cfg(_spki_pem(pub), cache))
        self.assertEqual(res["status"], "invalid")


if __name__ == "__main__":
    unittest.main()
