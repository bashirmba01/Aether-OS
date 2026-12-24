"""Standalone MIRA Mobile PWA Bridge (fallback when not using Aether OS auto-bridge)."""
from __future__ import annotations

import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.request

BASE_DIR = Path(__file__).resolve().parent
PORT = int(os.environ.get("MBA_PORT", "8765") or 8765)
TUNNEL_FILE = Path.home() / ".mba-jinn" / "remote_tunnel.txt"
QR_OUT_FILE = Path.home() / ".mba-jinn" / "remote_qr.png"


def _resolve_or_create_token() -> str:
    env_tok = (os.environ.get("MBA_VOICE_TOKEN") or os.environ.get("STONIC_VOICE_TOKEN") or "").strip()
    if len(env_tok) >= 32:
        return env_tok
    appdata = Path(os.environ.get("APPDATA", ""))
    for p in (
        appdata / "MBACopilotPro" / "session_token.txt",
        appdata / "aether-os" / "session_token.txt",
        appdata / "AetherOS" / "session_token.txt",
    ):
        try:
            if p.is_file():
                val = p.read_text(encoding="utf-8").strip()
                if len(val) >= 32:
                    return val
        except Exception:
            pass
    tok = secrets.token_hex(32)
    try:
        dest = appdata / "MBACopilotPro" / "session_token.txt"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(tok, encoding="utf-8")
    except Exception:
        pass
    return tok


def _health_ok() -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=2.0) as r:
            return r.status == 200
    except Exception:
        return False


def _find_cloudflared() -> str:
    found = shutil.which("cloudflared")
    if found:
        return found
    for cand in (
        r"C:\Program Files (x86)\cloudflared\cloudflared.EXE",
        r"C:\Program Files\cloudflared\cloudflared.EXE",
        os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Links\cloudflared.exe"),
    ):
        if os.path.isfile(cand):
            return cand
    return ""


def _spawn_backend(token: str):
    py_exe = BASE_DIR / "venv" / "Scripts" / "python.exe"
    py_bin = str(py_exe) if py_exe.is_file() else sys.executable
    env = os.environ.copy()
    env["MBA_VOICE_TOKEN"] = token
    env["STONIC_VOICE_TOKEN"] = token
    env["MBA_ALLOW_LAN"] = "1"
    env["MBA_ALLOW_TUNNEL"] = "1"
    return subprocess.Popen([py_bin, str(BASE_DIR / "agent_server.py")], cwd=str(BASE_DIR), env=env)


def main() -> int:
    token = _resolve_or_create_token()
    server_proc = None
    tunnel_proc = None
    stop_event = threading.Event()

    if _health_ok():
        print(f"[Remote] Existing backend active on port {PORT} (watchdog enabled).")
    else:
        print(f"[Remote] Starting MBA / MIRA Backend on port {PORT}...")
        server_proc = _spawn_backend(token)
        for _ in range(30):
            if _health_ok():
                break
            time.sleep(0.4)
        if not _health_ok():
            print("[Remote] ERROR: Backend failed to respond on /health.")
            return 1

    def _keep_backend_alive():
        nonlocal server_proc
        while not stop_event.wait(4.0):
            if not _health_ok():
                if server_proc is None or server_proc.poll() is not None:
                    print("[Remote] Backend stopped — restarting agent_server.py so phone stays connected...")
                    try:
                        server_proc = _spawn_backend(token)
                        for _ in range(25):
                            if _health_ok():
                                break
                            time.sleep(0.4)
                    except Exception as exc:
                        print(f"[Remote] Restart error: {exc}")

    threading.Thread(target=_keep_backend_alive, daemon=True).start()

    cf_exe = _find_cloudflared()
    if not cf_exe:
        print("[Remote] cloudflared not found. LAN-only URL:")
        print(f"   http://127.0.0.1:{PORT}/remote?token={token}")
        return 0

    print("[Remote] Opening Cloudflare HTTPS Tunnel...")
    tunnel_proc = subprocess.Popen(
        [cf_exe, "tunnel", "--url", f"http://127.0.0.1:{PORT}", "--no-autoupdate"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )

    public_base = ""
    try:
        assert tunnel_proc.stdout is not None
        for line in tunnel_proc.stdout:
            m = re.search(r"(https://[a-zA-Z0-9-]+\.trycloudflare\.com)", line)
            if m and not public_base:
                public_base = m.group(1).strip().rstrip("/")
                TUNNEL_FILE.parent.mkdir(parents=True, exist_ok=True)
                TUNNEL_FILE.write_text(public_base, encoding="utf-8")
                full_url = f"{public_base}/remote?token={token}"
                print("\n" + "=" * 68)
                print("  MIRA MOBILE PWA IS LIVE (CAMERA + LIVE CALL + PC CONTROL)")
                print(f"  Phone Link: {full_url}")
                print("=" * 68 + "\n")
                try:
                    import qrcode
                    qr = qrcode.QRCode(border=1)
                    qr.add_data(full_url)
                    qr.make(fit=True)
                    qr.make_image(fill_color="black", back_color="white").save(str(QR_OUT_FILE))
                    os.startfile(str(QR_OUT_FILE))  # type: ignore[attr-defined]
                except Exception:
                    pass
        tunnel_proc.wait()
    except KeyboardInterrupt:
        pass
    finally:
        stop_event.set()
        try:
            if TUNNEL_FILE.is_file():
                TUNNEL_FILE.unlink()
        except Exception:
            pass
        for p in (tunnel_proc, server_proc):
            if p is not None and p.poll() is None:
                try:
                    p.terminate()
                    p.wait(timeout=3)
                except Exception:
                    try:
                        p.kill()
                    except Exception:
                        pass
    return 0


if __name__ == "__main__":
    signal.signal(signal.SIGINT, lambda *_: sys.exit(0))
    raise SystemExit(main())
