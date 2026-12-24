# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""License check wiring for MBA JINN.

Wraps the vendored license SDK (core/_license_sdk.py — vendored from the
MBA JINN License Tool) and the license section of core/config.py:

    config["license"]["server_url"]  e.g. "http://localhost:8761"
    config["license"]["public_key"]  Ed25519 SPKI PEM, or the placeholder
    config["license"]["cache_file"]  JSON cache, e.g. "~/.stonic/license.json"
    config["license"]["required"]    bool: must a license exist to unlock
                                     full features?

Default posture is **community mode**: with no public key configured (the
placeholder), check_license() returns status "none" and full features unless
the user set license.required=True. A real license server + key is optional.

Return shape (ALWAYS):
    {"status": "valid"|"grace"|"invalid"|"none",
     "plan": str,                # token's plan, or "community"
     "features_full": bool,      # may this install use full features?
     "message": str}             # human-readable; never contains secrets

No function here ever raises on network errors, and nothing prints secrets.
"""

from __future__ import annotations

import datetime
import json
import os
from pathlib import Path

try:
    from . import _license_sdk as _sdk
except ImportError:  # allow direct-script import
    import _license_sdk as _sdk  # type: ignore[no-redef]

STONIC_LICENSE_PUBLIC_KEY = "REPLACE_WITH_YOUR_PUBLIC_KEY"  # <-- paste real public key here before shipping
GRACE_DAYS = 7
_VERIFY_TIMEOUT_S = 8
_ACTIVATE_TIMEOUT_S = 15


def _is_placeholder(key: object) -> bool:
    return not key or "REPLACE" in str(key).upper()


def _lic(cfg: dict) -> dict:
    lic = (cfg or {}).get("license")
    return lic if isinstance(lic, dict) else {}


def _load_cache(path: str):
    """Return cached dict or None if missing/unreadable/corrupt."""
    try:
        with open(os.path.expanduser(path), "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict) or not data.get("token"):
            return None
        return data
    except Exception:
        return None


def _write_cache(path: str, token: str, last_server_ok: str | None) -> None:
    """Write the cache JSON with 0600 permissions (best-effort)."""
    p = Path(os.path.expanduser(path))
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
    except Exception:
        return
    try:
        p.write_text(
            json.dumps({"token": token, "last_server_ok": last_server_ok}),
            encoding="utf-8",
        )
        os.chmod(p, 0o600)
    except Exception:
        pass  # best-effort (e.g. Windows has no chmod semantics)


def _post_json(url: str, body: dict, timeout: int):
    """POST JSON; lazy-import requests. Returns (ok, status, body_dict).

    ok=False means the server was not reached at all (network error).
    """
    try:
        import requests
    except ImportError:
        requests = None  # type: ignore[assignment]
    try:
        if requests is not None:
            r = requests.post(url, json=body, timeout=timeout)
            status = r.status_code
            try:
                data = r.json()
            except Exception:
                data = None
            return (True, status, data if isinstance(data, dict) else {})
        # stdlib fallback (zero dependency if requests is absent)
        import urllib.request
        import urllib.error

        req = urllib.request.Request(
            url,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                try:
                    data = json.loads(resp.read().decode("utf-8"))
                except Exception:
                    data = {}
                return (True, resp.status, data if isinstance(data, dict) else {})
        except urllib.error.HTTPError as e:  # reached server, error answer
            try:
                data = json.loads(e.read().decode("utf-8"))
            except Exception:
                data = {}
            return (True, e.code, data if isinstance(data, dict) else {})
    except Exception:
        return (False, 0, {})
    return (False, 0, {})


def _iso_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _grace_ok(last_server_ok: object) -> bool:
    """True if last_server_ok is an ISO timestamp within GRACE_DAYS."""
    if not isinstance(last_server_ok, str) or not last_server_ok:
        return False
    try:
        ts = datetime.datetime.fromisoformat(last_server_ok)
    except Exception:
        return False
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=datetime.timezone.utc)
    now = datetime.datetime.now(datetime.timezone.utc)
    return (now - ts) <= datetime.timedelta(days=GRACE_DAYS)


def check_license(config: dict, public_key: str | None = None) -> dict:
    """Check the MBA JINN license. Never raises; network errors are handled."""
    lic = _lic(config)
    key = public_key or lic.get("public_key")
    required = bool(lic.get("required"))
    server_url = str(lic.get("server_url") or "").rstrip("/")
    cache_file = str(lic.get("cache_file") or "")

    # 1. No public key -> community mode.
    if _is_placeholder(key):
        return {
            "status": "none",
            "plan": "community",
            "features_full": not required,
            "message": "No license key configured — running in community mode.",
        }

    # Install the real key into the vendored SDK for signature checks
    # (this mirrors the SDK README's sanctioned flow: the real public.pem
    # is embedded before shipping).
    try:
        _sdk.PUBLIC_KEY_PEM = str(key)
    except Exception:
        pass

    # 2. Load cached token.
    cache = _load_cache(cache_file) if cache_file else None
    if cache is None:
        return {
            "status": "none",
            "plan": "community",
            "features_full": not required,
            "message": "No license installed.",
        }
    token = cache["token"]

    # 3. Offline cryptographic verify: signature + expiry + HWID binding.
    try:
        hwid = _sdk.get_hwid()
        valid, reason, payload = _sdk.verify_token_local(token, hwid)
    except Exception as exc:
        return {
            "status": "invalid",
            "plan": "community",
            "features_full": False,
            "message": "License check failed: %s" % type(exc).__name__,
        }
    if not valid:
        return {
            "status": "invalid",
            "plan": "community",
            "features_full": False,
            "message": "License invalid: %s." % reason,
        }
    plan = str((payload or {}).get("plan") or "community")

    # 4. Try a server refresh (POST /api/verify per license-server/API.md).
    refresh = {"ok": False, "status": 0, "body": {}}
    if server_url:
        try:
            ok, status, body = _post_json(
                server_url + "/api/verify",
                {"token": token, "hwid_hash": hwid},
                _VERIFY_TIMEOUT_S,
            )
            refresh = {"ok": ok, "status": status, "body": body}
        except Exception:
            refresh = {"ok": False, "status": 0, "body": {}}

    if refresh["ok"]:
        body = refresh["body"]
        if refresh["status"] == 200 and body.get("valid") is True:
            # Fresh online OK -> refresh grace timestamp.
            now_iso = _iso_now()
            _write_cache(cache_file, token, now_iso)
            return {
                "status": "valid",
                "plan": str(body.get("plan") or plan),
                "features_full": True,
                "message": "License valid.",
            }
        # Server reachable but says invalid (revoked/suspended/expired):
        # fail closed — grace never resurrects a dead license.
        return {
            "status": "invalid",
            "plan": "community",
            "features_full": False,
            "message": "License rejected by server: %s." % (
                body.get("reason") or "HTTP_%d" % refresh["status"]
            ),
        }

    # Server unreachable -> offline grace window.
    if _grace_ok(cache.get("last_server_ok")):
        return {
            "status": "grace",
            "plan": plan,
            "features_full": True,
            "message": (
                "Offline grace period: server unreachable, license last "
                "confirmed online within %d days." % GRACE_DAYS
            ),
        }
    return {
        "status": "invalid",
        "plan": "community",
        "features_full": False,
        "message": "Server unreachable and grace expired.",
    }


def activate_license(
    license_key: str, config: dict, public_key: str | None = None
) -> dict:
    """Activate a STN1-… key against the server, store the token, re-check.

    On activation failure returns a dict in the same shape as check_license()
    with status "invalid" and the (non-secret) reason. Never raises.
    """
    lic = _lic(config)
    key = public_key or lic.get("public_key")
    server_url = str(lic.get("server_url") or "").rstrip("/")
    cache_file = str(lic.get("cache_file") or "")
    label = str(lic.get("label") or "")

    if not license_key or not license_key.strip():
        return {
            "status": "invalid",
            "plan": "community",
            "features_full": False,
            "message": "No license key provided.",
        }
    if _is_placeholder(key):
        return {
            "status": "invalid",
            "plan": "community",
            "features_full": False,
            "message": "No license server public key configured.",
        }
    if not server_url or not cache_file:
        return {
            "status": "invalid",
            "plan": "community",
            "features_full": False,
            "message": "License server URL or cache file not configured.",
        }

    try:
        _sdk.PUBLIC_KEY_PEM = str(key)
    except Exception:
        pass

    hwid = _sdk.get_hwid()
    ok, status, body = _post_json(
        server_url + "/api/activate",  # per license-server/API.md
        {
            "license_key": license_key.strip(),
            "hwid_hash": hwid,
            "label": label,
        },
        _ACTIVATE_TIMEOUT_S,
    )
    if not ok:
        return {
            "status": "invalid",
            "plan": "community",
            "features_full": False,
            "message": "Activation failed: license server unreachable.",
        }
    if status != 200 or body.get("error") or not body.get("token"):
        return {
            "status": "invalid",
            "plan": "community",
            "features_full": False,
            "message": "Activation failed: %s." % (
                body.get("error") or "HTTP_%d" % status
            ),
        }

    # Fail closed: never store a token we cannot verify ourselves.
    valid, reason, _payload = _sdk.verify_token_local(body["token"], hwid)
    if not valid:
        return {
            "status": "invalid",
            "plan": "community",
            "features_full": False,
            "message": "Activation failed: server token invalid: %s." % reason,
        }

    _write_cache(cache_file, body["token"], _iso_now())
    return check_license(config, public_key=key)
