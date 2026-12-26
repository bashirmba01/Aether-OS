# MBA JINN / COPILOT PRO — Obscura Ultra-Light Headless Browser Runtime
"""Dual-engine companion browser runtime powered by h4ckf0r0day/obscura (Rust + V8).

Designed for lightweight (~30 MB RAM), high-concurrency multi-task web fetching,
parallel multi-URL scraping, JS-rendered SEO auditing, and multi-worker CDP sessions,
while leaving interactive logins / uploads / WhatsApp Web / Gmail to Chrome/Playwright.
"""
from __future__ import annotations

import atexit
import datetime as _dt
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import urllib.parse
import zipfile
from typing import Any

OBSCURA_VERSION = "v0.2.7"
WIN_DOWNLOAD_URL = (
    "https://github.com/h4ckf0r0day/obscura/releases/download/"
    f"{OBSCURA_VERSION}/obscura-x86_64-windows.zip"
)

_APPDATA_BASE = Path(os.environ.get("APPDATA", "")) if os.environ.get("APPDATA") else Path.home() / ".mba-jinn"
DEFAULT_BIN_DIR = _APPDATA_BASE / "MBACopilotPro" / "bin" / "obscura"
# expanduser(r"~\.mba-jinn\...") does not expand on POSIX (backslash is
# not a separator there) and created a literal "~\.mba-jinn\screenshots"
# directory in the CWD. Build the path portably.
DEFAULT_SCREENSHOT_DIR = Path.home() / ".mba-jinn" / "screenshots"

_ALLOWED_DUMP_MODES = frozenset({"html", "text", "links", "markdown", "assets", "original"})
_ALLOWED_WAIT_UNTIL = frozenset({"load", "domcontentloaded", "networkidle0"})


def _win_no_window_flags() -> int:
    return 0x08000000 if os.name == "nt" else 0


def find_obscura_binary() -> str | None:
    """Locate obscura executable from env override, AppData bin folder, or PATH."""
    env_bin = os.environ.get("MBA_OBSCURA_BIN", "").strip()
    if env_bin and os.path.isfile(env_bin):
        return env_bin

    exe_name = "obscura.exe" if os.name == "nt" else "obscura"
    direct = DEFAULT_BIN_DIR / exe_name
    if direct.is_file():
        return str(direct)

    if DEFAULT_BIN_DIR.is_dir():
        for match in DEFAULT_BIN_DIR.rglob(exe_name):
            if match.is_file():
                return str(match)

    which_hit = shutil.which("obscura")
    return which_hit if which_hit and os.path.isfile(which_hit) else None


def find_worker_binary(obscura_exe: str | None = None) -> str | None:
    """Locate sibling obscura-worker binary required for parallel `scrape` workers."""
    wname = "obscura-worker.exe" if os.name == "nt" else "obscura-worker"
    exe = obscura_exe or find_obscura_binary()
    if exe:
        cand = Path(exe).resolve().parent / wname
        if cand.is_file():
            return str(cand)
    which_hit = shutil.which("obscura-worker")
    return which_hit if which_hit and os.path.isfile(which_hit) else None


def is_installed() -> bool:
    return find_obscura_binary() is not None


def get_obscura_version(bin_path: str | None = None) -> str:
    exe = bin_path or find_obscura_binary()
    if not exe:
        return ""
    try:
        proc = subprocess.run(
            [exe, "--version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            creationflags=_win_no_window_flags(),
        )
        out = (proc.stdout or proc.stderr or "").strip()
        return out.splitlines()[0].strip() if out else ""
    except Exception:
        return ""


def validate_public_url(raw_url: str, *, allow_private: bool = False) -> tuple[bool, str]:
    """Validate HTTP(S) URL and block loopback/private/link-local SSRF targets by default."""
    u = str(raw_url or "").strip()
    if not u:
        return False, "URL khali hai."
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", u):
        u = "https://" + u
    parsed = urllib.parse.urlparse(u)
    if parsed.scheme.lower() not in ("http", "https"):
        return False, f"Sirf http/https URLs allowed hain (mili: {parsed.scheme})."
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return False, "URL mein valid hostname nahi mila."
    if allow_private:
        return True, u

    if host in ("localhost", "localhost.localdomain", "metadata.google.internal") or host.endswith(".local"):
        return False, f"SSRF guard: Private/local host '{host}' default mein blocked hai."
    try:
        ip_obj = ipaddress.ip_address(host)
        if not ip_obj.is_global:
            return False, f"SSRF guard: Non-public IP '{host}' default mein blocked hai."
    except ValueError:
        try:
            infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)
            addrs = [ipaddress.ip_address(str(i[4][0]).split("%")[0]) for i in infos[:4]]
            # Fake-IP DNS (198.18.0.0/15) + configured egress proxy: the
            # proxy resolves the real address, so the fake answer is not
            # an SSRF target. Without a proxy it stays blocked.
            fake_ip_net = ipaddress.ip_network("198.18.0.0/15")
            if addrs and all(a in fake_ip_net for a in addrs) and _env_proxy():
                return True, u
            for addr_ip in addrs:
                if not addr_ip.is_global:
                    return False, f"SSRF guard: '{host}' private IP ({addr_ip}) par resolve hota hai."
        except OSError:
            pass
    return True, u


def install_obscura(*, force: bool = False, timeout_s: int = 90) -> dict[str, Any]:
    """Download and verify the official Windows x86_64 release binary (no stealth build)."""
    existing = find_obscura_binary()
    if existing and not force:
        return {
            "ok": True,
            "already_installed": True,
            "binary": existing,
            "worker": find_worker_binary(existing) or "",
            "version": get_obscura_version(existing),
        }
    if os.name != "nt":
        return {
            "ok": False,
            "error": "Auto-installer currently targets Windows x86_64; install `obscura` onto PATH on this OS.",
        }

    import requests

    DEFAULT_BIN_DIR.mkdir(parents=True, exist_ok=True)
    fd, tmp_zip = tempfile.mkstemp(prefix="obscura_", suffix=".zip", dir=str(DEFAULT_BIN_DIR))
    os.close(fd)
    try:
        downloaded = False
        curl_exe = shutil.which("curl.exe") or shutil.which("curl")
        if curl_exe:
            cproc = subprocess.run(
                [curl_exe, "-fSL", "--retry", "3", "--retry-delay", "2", "--connect-timeout", "20", "-o", tmp_zip, WIN_DOWNLOAD_URL],
                capture_output=True,
                text=True,
                timeout=max(timeout_s, 180),
                creationflags=_win_no_window_flags(),
            )
            downloaded = cproc.returncode == 0 and os.path.isfile(tmp_zip) and os.path.getsize(tmp_zip) > 100_000
        if not downloaded:
            with requests.get(WIN_DOWNLOAD_URL, stream=True, timeout=timeout_s) as resp:
                resp.raise_for_status()
                with open(tmp_zip, "wb") as f:
                    for chunk in resp.iter_content(chunk_size=131072):
                        if chunk:
                            f.write(chunk)

        dest_root = DEFAULT_BIN_DIR.resolve()
        with zipfile.ZipFile(tmp_zip, "r") as zf:
            for member in zf.infolist():
                if member.is_dir():
                    continue
                rel = Path(member.filename.replace("\\", "/"))
                if rel.is_absolute() or ".." in rel.parts:
                    continue
                target = (dest_root / rel.name).resolve()
                if not str(target).startswith(str(dest_root)):
                    continue
                with zf.open(member, "r") as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)
    except Exception as exc:
        return {"ok": False, "error": f"Obscura download/extract failed: {exc}"}
    finally:
        try:
            if os.path.exists(tmp_zip):
                os.remove(tmp_zip)
        except OSError:
            pass

    exe = find_obscura_binary()
    if not exe:
        return {"ok": False, "error": "Archive extracted but obscura.exe was not found."}
    ver = get_obscura_version(exe)
    try:
        from core.mcp_client import get_mcp_manager
        get_mcp_manager().refresh_obscura_server()
    except Exception:
        pass
    return {
        "ok": True,
        "installed": True,
        "binary": exe,
        "worker": find_worker_binary(exe) or "",
        "version": ver or OBSCURA_VERSION,
    }


def _env_proxy() -> str:
    for var in ("https_proxy", "HTTPS_PROXY", "http_proxy", "HTTP_PROXY",
                "all_proxy", "ALL_PROXY"):
        val = (os.environ.get(var) or "").strip()
        if val:
            return val
    return ""


def _build_global_flags(proxy: str = "", allow_private: bool = False) -> list[str]:
    flags: list[str] = []
    px = str(proxy or "").strip() or _env_proxy()
    if px:
        flags.extend(["--proxy", px])
    if allow_private:
        flags.append("--allow-private-network")
    return flags


def fetch_page(
    url: str,
    *,
    dump: str = "markdown",
    eval_js: str = "",
    selector: str = "",
    wait_until: str = "load",
    timeout_s: int = 20,
    proxy: str = "",
    allow_private: bool = False,
    screenshot_path: str = "",
) -> dict[str, Any]:
    """Render and fetch a single page via Obscura (~30 MB RAM, full V8 JS execution)."""
    ok_u, clean_url = validate_public_url(url, allow_private=allow_private)
    if not ok_u:
        return {"ok": False, "error": clean_url}
    exe = find_obscura_binary()
    if not exe:
        return {"ok": False, "error": "Obscura binary installed nahi hai (run install_obscura)."}

    dump_mode = dump if dump in _ALLOWED_DUMP_MODES else "markdown"
    wait_mode = wait_until if wait_until in _ALLOWED_WAIT_UNTIL else "load"
    t_sec = max(5, min(90, int(timeout_s or 20)))

    cmd = [exe, *_build_global_flags(proxy, allow_private), "fetch", clean_url, "--quiet", "--timeout", str(t_sec), "--wait-until", wait_mode]
    if eval_js.strip():
        cmd.extend(["--eval", eval_js.strip()])
    else:
        cmd.extend(["--dump", dump_mode])
    if selector.strip():
        cmd.extend(["--selector", selector.strip()])
    if screenshot_path.strip():
        cmd.extend(["--screenshot", screenshot_path.strip()])

    t0 = time.monotonic()
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=t_sec + 8,
            creationflags=_win_no_window_flags(),
        )
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or f"exit code {proc.returncode}").strip()
            return {"ok": False, "url": clean_url, "error": err[:600], "elapsed_ms": elapsed_ms}
        content = (proc.stdout or "").strip()
        return {
            "ok": True,
            "engine": "obscura",
            "url": clean_url,
            "mode": "eval" if eval_js.strip() else dump_mode,
            "content": content,
            "screenshot": screenshot_path.strip() if screenshot_path.strip() else "",
            "elapsed_ms": elapsed_ms,
        }
    except subprocess.TimeoutExpired:
        return {"ok": False, "url": clean_url, "error": f"Obscura fetch timed out after {t_sec}s"}
    except Exception as exc:
        return {"ok": False, "url": clean_url, "error": str(exc)}


def scrape_many(
    urls: list[str] | str,
    *,
    concurrency: int = 8,
    eval_js: str = "",
    format_out: str = "json",
    timeout_s: int = 45,
    proxy: str = "",
    allow_private: bool = False,
) -> dict[str, Any]:
    """Scrape multiple URLs concurrently using parallel Obscura workers."""
    if isinstance(urls, str):
        raw_list = [u.strip() for u in re.split(r"[\s,;\n]+", urls) if u.strip()]
    else:
        raw_list = [str(u).strip() for u in (urls or []) if str(u).strip()]

    clean_urls: list[str] = []
    rejected: list[str] = []
    for raw in raw_list[:30]:
        ok_u, norm = validate_public_url(raw, allow_private=allow_private)
        if ok_u:
            if norm not in clean_urls:
                clean_urls.append(norm)
        else:
            rejected.append(f"{raw}: {norm}")

    if not clean_urls:
        return {"ok": False, "error": rejected[0] if rejected else "Kam az kam ek valid http/https URL dein."}

    exe = find_obscura_binary()
    if not exe:
        return {"ok": False, "error": "Obscura binary installed nahi hai."}

    conc = max(1, min(25, int(concurrency or 8)))
    fmt = "json" if str(format_out).lower() == "json" else "text"
    t_sec = max(8, min(120, int(timeout_s or 45)))
    cmd = [
        exe,
        *_build_global_flags(proxy, allow_private),
        "scrape",
        *clean_urls,
        "--concurrency", str(conc),
        "--format", fmt,
        "--quiet",
    ]
    if eval_js.strip():
        cmd.extend(["--eval", eval_js.strip()])

    t0 = time.monotonic()
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=t_sec,
            creationflags=_win_no_window_flags(),
        )
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        raw_out = (proc.stdout or "").strip()
        if proc.returncode != 0 and not raw_out:
            return {
                "ok": False,
                "error": (proc.stderr or f"Obscura scrape exited with {proc.returncode}").strip()[:600],
                "elapsed_ms": elapsed_ms,
            }

        items: list[Any] = []
        if fmt == "json" and raw_out:
            try:
                parsed = json.loads(raw_out)
                if isinstance(parsed, list):
                    items = parsed
                elif isinstance(parsed, dict) and isinstance(parsed.get("results"), list):
                    items = parsed["results"]
                else:
                    items = [parsed]
            except Exception:
                for ln in raw_out.splitlines():
                    ln = ln.strip()
                    if not ln:
                        continue
                    try:
                        items.append(json.loads(ln))
                    except Exception:
                        items.append({"raw": ln})
        elif raw_out:
            items = [{"text": raw_out}]

        return {
            "ok": True,
            "engine": "obscura",
            "urls": clean_urls,
            "rejected": rejected,
            "concurrency": conc,
            "count": len(items) or len(clean_urls),
            "items": items,
            "raw": raw_out[:12000],
            "elapsed_ms": elapsed_ms,
        }
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"Parallel scrape timed out after {t_sec}s"}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def screenshot_url(url: str, out_path: str = "", *, timeout_s: int = 25, proxy: str = "", allow_private: bool = False) -> dict[str, Any]:
    """Capture a headless PNG screenshot using Obscura's built-in Rust raster engine."""
    if not out_path.strip():
        DEFAULT_SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
        out_path = str(DEFAULT_SCREENSHOT_DIR / f"obscura_{_dt.datetime.now().strftime('%Y%m%d_%H%M%S')}.png")
    else:
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    res = fetch_page(
        url,
        dump="text",
        timeout_s=timeout_s,
        proxy=proxy,
        allow_private=allow_private,
        screenshot_path=out_path,
    )
    if res.get("ok"):
        res["screenshot_exists"] = os.path.isfile(out_path)
    return res


class ObscuraDaemonManager:
    """Lifecycle manager for multi-worker `obscura serve` CDP WebSocket daemon."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._port: int = 9222
        self._workers: int = 2
        self._proxy: str = ""
        self._allow_private: bool = False
        self._started_at: float = 0.0

    def is_running(self) -> bool:
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    def _port_open(self, port: int) -> bool:
        try:
            with socket.create_connection(("127.0.0.1", int(port)), timeout=0.35):
                return True
        except OSError:
            return False

    def start(
        self,
        *,
        port: int = 9222,
        workers: int = 2,
        proxy: str = "",
        allow_private_network: bool = False,
    ) -> dict[str, Any]:
        exe = find_obscura_binary()
        if not exe:
            return {"ok": False, "error": "Obscura binary installed nahi hai."}

        target_port = max(1024, min(65535, int(port or 9222)))
        target_workers = max(1, min(16, int(workers or 2)))

        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                if self._port == target_port:
                    return self.status()
                self._stop_locked()

            if self._port_open(target_port):
                # Re-use already listening CDP endpoint on requested port
                return {
                    "ok": True,
                    "running": True,
                    "external": True,
                    "port": target_port,
                    "cdp_http": f"http://127.0.0.1:{target_port}",
                    "cdp_ws": f"ws://127.0.0.1:{target_port}/devtools/browser",
                }

            cmd = [
                exe,
                *_build_global_flags(proxy, allow_private_network),
                "serve",
                "--port", str(target_port),
                "--workers", str(target_workers),
            ]
            self._proc = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                creationflags=_win_no_window_flags(),
                close_fds=True,
            )
            self._port = target_port
            self._workers = target_workers
            self._proxy = str(proxy or "").strip()
            self._allow_private = bool(allow_private_network)
            self._started_at = time.time()

        deadline = time.monotonic() + 6.0
        while time.monotonic() < deadline:
            if self._proc.poll() is not None:
                err_msg = ""
                try:
                    if self._proc.stderr:
                        err_msg = self._proc.stderr.read().decode("utf-8", errors="replace")[:400]
                except Exception:
                    pass
                return {"ok": False, "error": f"obscura serve exited prematurely: {err_msg}"}
            if self._port_open(target_port):
                return self.status()
            time.sleep(0.15)
        return self.status()

    def _stop_locked(self) -> None:
        if self._proc is not None:
            try:
                self._proc.terminate()
                self._proc.wait(timeout=2.5)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
            self._proc = None

    def stop(self) -> dict[str, Any]:
        with self._lock:
            was_running = self._proc is not None and self._proc.poll() is None
            self._stop_locked()
        return {"ok": True, "stopped": was_running}

    def status(self) -> dict[str, Any]:
        exe = find_obscura_binary()
        running = self.is_running()
        return {
            "ok": True,
            "installed": exe is not None,
            "binary": exe or "",
            "worker_binary": find_worker_binary(exe) or "",
            "version": get_obscura_version(exe) if exe else "",
            "running": running,
            "pid": self._proc.pid if (running and self._proc) else None,
            "port": self._port if running else None,
            "workers": self._workers if running else 0,
            "cdp_http": f"http://127.0.0.1:{self._port}" if running else "",
            "cdp_ws": f"ws://127.0.0.1:{self._port}/devtools/browser" if running else "",
            "uptime_sec": int(time.time() - self._started_at) if (running and self._started_at) else 0,
        }


_DAEMON: ObscuraDaemonManager | None = None
_DAEMON_LOCK = threading.Lock()


def get_daemon() -> ObscuraDaemonManager:
    global _DAEMON
    with _DAEMON_LOCK:
        if _DAEMON is None:
            _DAEMON = ObscuraDaemonManager()
            atexit.register(_DAEMON.stop)
        return _DAEMON
