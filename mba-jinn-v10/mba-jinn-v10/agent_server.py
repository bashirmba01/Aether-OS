import json
import hmac
import os
import re
import sys
import time
import threading
import socket
import ipaddress
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlparse
import requests

def get_lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"

def _is_private_host(hostname):
    if not hostname:
        return False
    if hostname in ("localhost", "127.0.0.1", "::1"):
        return True
    try:
        ip = ipaddress.ip_address(hostname)
        return ip.is_private or ip.is_loopback
    except ValueError:
        return False


def _resolve_remote_base_url(preferred_base: str = "") -> str:
    """Resolve active remote URL (explicit override -> MBA_PUBLIC_URL -> remote_tunnel.txt -> LAN IP)."""
    cand = (preferred_base or os.environ.get("MBA_PUBLIC_URL") or "").strip().rstrip("/")
    if not cand:
        try:
            tf = os.path.expanduser("~/.mba-jinn/remote_tunnel.txt")
            if os.path.isfile(tf) and (time.time() - os.path.getmtime(tf)) < 86400:
                with open(tf, "r", encoding="utf-8") as _fh:
                    first_line = _fh.read().strip().splitlines()[0] if True else ""
                raw = first_line.strip().rstrip("/")
                if raw.startswith(("https://", "http://")):
                    cand = raw
        except Exception:
            pass
    if cand and cand.startswith(("https://", "http://")):
        return cand
    return f"http://{get_lan_ip()}:{PORT}"


def _is_allowed_remote_host(hostname):
    if _is_private_host(hostname):
        return True
    if not hostname:
        return False
    low = str(hostname).lower().strip()
    pub_base = _resolve_remote_base_url("")
    try:
        pub_host = (urlparse(pub_base).hostname or "").lower().strip()
        if pub_host and pub_host == low:
            return True
    except Exception:
        pass
    allow_tunnel = os.environ.get("MBA_ALLOW_TUNNEL", "").strip().lower() in ("1", "true", "yes")
    if allow_tunnel and low.endswith((".trycloudflare.com", ".ts.net", ".ngrok-free.app", ".ngrok.io", ".cfargotunnel.com")):
        return True
    return False


def _transcribe_remote_audio_b64(audio_b64: str, mime_type: str, cfg: dict | None = None) -> str:
    """Transcribe browser microphone audio across English, Urdu, and Pashto."""
    clean_b64 = (audio_b64 or "").strip()
    if "," in clean_b64 and clean_b64.startswith("data:"):
        clean_b64 = clean_b64.split(",", 1)[1]
    if not clean_b64:
        return ""
    clean_mime = (mime_type or "audio/webm").split(";")[0].strip() or "audio/webm"
    try:
        from core import ba_voice_engine as bve
        keys = bve._resolve_gemini_keys()
    except Exception:
        keys = []
    for k in keys:
        for mdl in ("gemini-2.5-flash", "gemini-2.0-flash", "gemini-3-flash-preview"):
            try:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent?key={k}"
                payload = {
                    "contents": [{
                        "parts": [
                            {"text": "Transcribe the user speech accurately in whichever language or mix they spoke (English, Urdu/Roman Urdu, or Pashto). Output ONLY the transcribed text."},
                            {"inline_data": {"mime_type": clean_mime, "data": clean_b64}},
                        ]
                    }],
                    "generationConfig": {"temperature": 0.0, "maxOutputTokens": 400},
                }
                r = requests.post(url, json=payload, timeout=18.0)
                if r.status_code == 200:
                    cands = (r.json() or {}).get("candidates") or []
                    parts = ((cands[0].get("content") or {}).get("parts") or []) if cands else []
                    txt = "".join(str(p.get("text") or "") for p in parts).strip()
                    if txt:
                        return txt
            except Exception:
                continue
    import base64 as _b64
    import shutil as _sh
    import subprocess as _sp
    import tempfile as _tf
    in_path = wav_path = ""
    try:
        raw_bytes = _b64.b64decode(clean_b64)
        ext = ".mp4" if ("mp4" in clean_mime or "aac" in clean_mime) else (".ogg" if "ogg" in clean_mime else ".webm")
        fd1, in_path = _tf.mkstemp(suffix=ext)
        os.close(fd1)
        with open(in_path, "wb") as fh:
            fh.write(raw_bytes)
        target_path = in_path
        ff = _sh.which("ffmpeg")
        if ff:
            fd2, wav_path = _tf.mkstemp(suffix=".wav")
            os.close(fd2)
            _sp.run([ff, "-y", "-i", in_path, "-ar", "16000", "-ac", "1", wav_path], stdout=_sp.DEVNULL, stderr=_sp.DEVNULL, timeout=15)
            if os.path.isfile(wav_path) and os.path.getsize(wav_path) > 44:
                target_path = wav_path
        from core.stt import make_stt
        return str(make_stt(cfg or {}).transcribe(target_path) or "").strip()
    except Exception:
        return ""
    finally:
        for p in (in_path, wav_path):
            if p and os.path.isfile(p):
                try:
                    os.remove(p)
                except OSError:
                    pass

# Ensure stdout/stderr always exist even under pythonw.exe
log_dir = os.path.dirname(os.path.abspath(__file__))
server_log = os.path.join(log_dir, "server_debug.log")
if sys.stdout is None:
    try:
        sys.stdout = open(server_log, "a", encoding="utf-8", buffering=1)
    except Exception:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    try:
        sys.stderr = open(server_log, "a", encoding="utf-8", buffering=1)
    except Exception:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")

if hasattr(sys.stdout, 'reconfigure'):
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass
if hasattr(sys.stderr, 'reconfigure'):
    try:
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

import agent_api as _agent_api_mod
get_agent_context = _agent_api_mod.get_agent_context
ask_agent = _agent_api_mod.ask_agent
_ORIG_ASK_AGENT = ask_agent
run_autonomous_work_task = getattr(_agent_api_mod, "run_autonomous_work_task", None)
run_pilot_task = getattr(_agent_api_mod, "run_pilot_task", None)
sync_electron_memory = getattr(_agent_api_mod, "sync_electron_memory", lambda *a, **k: {"ok": False})
run_memory_digest = getattr(_agent_api_mod, "run_memory_digest", lambda *a, **k: {"ok": False})
_build_cross_session_context = getattr(_agent_api_mod, "_build_cross_session_context", lambda *a, **k: "")
from core.mcp_client import MCP_PRESETS, get_mcp_manager
from core import site_vault
from core import abilities_registry as abilities_mod
from core import agents_studio as agents_mod
from core import browser_pool
from core import jarvis_workspace
from core import campaign_db
from core import connected_apps as conn_mod
from core import ix_and_adb
from core import media_fetcher
from core import meta_hub
from core import policy as policy_mod
from core.harness import append_thread_log, build_health_payload, validate_command
from core import action_cards as cards_mod
from core.event_bus import BUS, publish
from core import desktop_skills
from core import seo_engine
import switch_brain as _switch_brain_mod
save_cfg_provider = _switch_brain_mod.save_cfg_provider
save_provider_key = getattr(_switch_brain_mod, "save_provider_key", lambda p, k: save_cfg_provider(p, api_key=k))
get_all_brain_settings = _switch_brain_mod.get_all_brain_settings
get_assistant_api_settings = getattr(_switch_brain_mod, "get_assistant_api_settings", get_all_brain_settings)
save_assistant_api_settings = getattr(_switch_brain_mod, "save_assistant_api_settings", lambda p: get_assistant_api_settings())
try:
    from remote_ui import REMOTE_HTML
except ImportError:
    REMOTE_HTML = "<h1>MBA Remote Interface Ready</h1>"
try:
    from assistant_settings_ui import SETTINGS_HTML
except ImportError:
    SETTINGS_HTML = "<h1>MBA Assistant Settings</h1>"

PORT = int(os.environ.get("MBA_PORT", "8765") or 8765)
_SERVER_STARTED = time.time()
WHATSAPP_BRIDGE_URL = "http://127.0.0.1:8762"
_LAST_REMOTE_PING = 0.0

def _touch_remote_ping(client_ip, forwarded_ip: str = "", host_hdr: str = "", force: bool = False):
    global _LAST_REMOTE_PING
    import time
    local_ips = ("127.0.0.1", "::1", "::ffff:127.0.0.1", "localhost")
    is_remote_ip = bool(client_ip and client_ip not in local_ips)
    is_proxied = bool((forwarded_ip or "").strip())
    host_only = (host_hdr or "").split(":", 1)[0].strip().lower()
    is_tunnel_host = bool(host_only and not _is_private_host(host_only))
    if force or is_remote_ip or is_proxied or is_tunnel_host:
        _LAST_REMOTE_PING = time.time()

def _active_voice_token():
    return (
        os.environ.get("MBA_VOICE_TOKEN")
        or os.environ.get("STONIC_VOICE_TOKEN")
        or ""
    ).strip()


def _mobile_token():
    return os.environ.get("MBA_JINN_MOBILE_TOKEN", "").strip()


_EMOTION_STATE = None


def _emotion_state():
    global _EMOTION_STATE
    if _EMOTION_STATE is None:
        try:
            from core.emotion import EmotionState
            _EMOTION_STATE = EmotionState({})
        except Exception:
            _EMOTION_STATE = None
    return _EMOTION_STATE


def _mobile_health_payload():
    try:
        ctx = get_agent_context()
        prov = (ctx.get("config") or {}).get("llm", {}).get("provider", "")
        return build_health_payload(
            provider=str(prov or ""),
            skills_count=len(ctx.get("skills") or {}),
            llm_available=bool(ctx.get("llm") and ctx["llm"].is_available()),
            uptime_s=time.time() - _SERVER_STARTED)
    except Exception:
        return build_health_payload(uptime_s=time.time() - _SERVER_STARTED)


class AgentRequestHandler(BaseHTTPRequestHandler):
    MAX_BODY_BYTES = 8 * 1024 * 1024

    def _is_loopback_client(self):
        ip = self.client_address[0] if self.client_address else ""
        return ip in ("127.0.0.1", "::1", "::ffff:127.0.0.1")

    def _origin_allowed(self):
        origin = self.headers.get("Origin")
        if not origin:
            return True
        if origin in ("null", "file://"):
            return True
        try:
            parts = urlparse(origin)
            return parts.scheme in ("http", "https") and _is_allowed_remote_host(parts.hostname)
        except Exception:
            return False

    def _host_allowed(self):
        host = (self.headers.get("Host") or "").lower().strip()
        if host.startswith("["):
            hostname = host[1:].split("]", 1)[0]
        elif host.count(":") == 1:
            hostname = host.rsplit(":", 1)[0]
        else:
            hostname = host
        return _is_allowed_remote_host(hostname)

    def _authorized(self):
        expected = _active_voice_token()
        hdrs = getattr(self, "headers", None) or {}
        path_str = str(getattr(self, "path", "") or "")
        supplied = (
            hdrs.get("x-mba-voice-token")
            or hdrs.get("x-stonic-voice-token")
            or ""
        )
        if not supplied and path_str:
            try:
                parsed = urlparse(path_str)
                qs = parse_qs(parsed.query)
                supplied = qs.get("token", [""])[0]
            except Exception:
                pass
        ok = bool(expected and supplied and hmac.compare_digest(supplied, expected))
        caddr = getattr(self, "client_address", None)
        if ok:
            fwd = hdrs.get("CF-Connecting-IP") or hdrs.get("X-Forwarded-For") or ""
            _touch_remote_ping(
                caddr[0] if caddr else "",
                forwarded_ip=fwd,
                host_hdr=hdrs.get("Host") or "",
                force=path_str.startswith(("/remote/vision", "/remote/voice")),
            )
        return ok

    def _mobile_authorized(self):
        expected = _mobile_token()
        if not expected:
            return False
        supplied = (self.headers.get("x-mba-mobile-token") or "").strip()
        if not supplied:
            try:
                qs = parse_qs(urlparse(self.path).query)
                supplied = (qs.get("token", [""])[0] or "").strip()
            except Exception:
                pass
        return bool(supplied and hmac.compare_digest(supplied, expected))

    def _send_xml(self, xml_text, code=200):
        body = xml_text.encode("utf-8") if isinstance(xml_text, str) else xml_text
        self.send_response(code)
        self.send_header("Content-Type", "text/xml; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        try:
            self.wfile.write(body)
            self.wfile.flush()
        except Exception:
            pass

    def _read_form_body(self):
        try:
            content_len = int(self.headers.get("Content-Length", "0"))
        except (TypeError, ValueError):
            raise ValueError("Invalid Content-Length")
        if content_len < 0 or content_len > self.MAX_BODY_BYTES:
            raise ValueError("Request body too large")
        raw = self.rfile.read(content_len).decode("utf-8") if content_len else ""
        return {k: v[0] for k, v in parse_qs(raw).items() if v}

    def _request_allowed(self):
        return self._host_allowed() and self._origin_allowed() and self._authorized()

    def _set_cors(self):
        origin = self.headers.get("Origin")
        if origin and self._origin_allowed():
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PATCH, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "content-type, x-mba-voice-token, x-stonic-voice-token")
        self.send_header("Cache-Control", "no-store")

    def _send_json(self, data, code=200):
        route = urlparse(self.path).path
        if self.command == "POST" and route.startswith(("/gmail/", "/twilio/", "/whatsapp/")):
            publish("channel_changed", channel=route.split("/")[1], ok=code < 400)
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self._set_cors()
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        try:
            self.wfile.write(body)
            self.wfile.flush()
        except Exception:
            pass

    def _send_html(self, html_content, code=200):
        body = html_content.encode("utf-8") if isinstance(html_content, str) else html_content
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self._set_cors()
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        try:
            self.wfile.write(body)
            self.wfile.flush()
        except Exception:
            pass

    def do_OPTIONS(self):
        if not self._host_allowed() or not self._origin_allowed():
            self.send_response(403)
            self.end_headers()
            return
        self.send_response(204)
        self._set_cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _read_body(self):
        try:
            content_len = int(self.headers.get("Content-Length", "0"))
        except (TypeError, ValueError):
            raise ValueError("Invalid Content-Length")
        if content_len < 0 or content_len > self.MAX_BODY_BYTES:
            raise ValueError("Request body too large")
        raw_body = self.rfile.read(content_len).decode("utf-8") if content_len else "{}"
        data = json.loads(raw_body)
        if not isinstance(data, dict):
            raise ValueError("JSON body must be an object")
        return data

    def _read_authorized_body(self):
        if not self._request_allowed():
            self._send_json({"error": "Unauthorized local request."}, 401)
            return None
        try:
            return self._read_body()
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
            self._send_json({"error": f"Invalid request body: {exc}"}, 400)
            return None

    def do_GET(self):
        parsed = urlparse(self.path)
        if not self._host_allowed() or not self._origin_allowed():
            self._send_json({"error": "Origin or Host is not allowed."}, 403)
            return
        if parsed.path == "/health":
            if not (self._is_loopback_client() or self._authorized()):
                self._send_json({"error": "Loopback access only."}, 401)
                return
            try:
                ctx_h = get_agent_context()
                prov_h = (ctx_h.get("config") or {}).get("llm", {}).get("provider", "")
                payload = build_health_payload(
                    provider=str(prov_h or ""),
                    skills_count=len(ctx_h.get("skills") or {}),
                    llm_available=bool(ctx_h.get("llm") and ctx_h["llm"].is_available()),
                    uptime_s=time.time() - _SERVER_STARTED,
                )
            except Exception:
                payload = build_health_payload(uptime_s=time.time() - _SERVER_STARTED)
            self._send_json(payload)
            return
        if parsed.path == "/events":
            if not (self._is_loopback_client() or self._authorized()):
                self._send_json({"error": "Loopback or authenticated request required."}, 401)
                return
            import queue
            try:
                event_channel = BUS.subscribe()
            except RuntimeError:
                self._send_json({"ok": False, "error": "Event subscriber limit reached"}, 503)
                return
            try:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "keep-alive")
                self._set_cors()
                self.end_headers()
                self.wfile.write(b'event: connected\ndata: {"type": "connected", "status": "online", "version": "v11"}\n\n')
                self.wfile.flush()
                def send_event(event):
                    raw = json.dumps(event, ensure_ascii=False).encode("utf-8")
                    name = str(event.get("type", "message")).encode("ascii")
                    self.wfile.write(b"event: " + name + b"\ndata: " + raw + b"\n\n")
                    self.wfile.flush()
                manager = policy_mod.get_pilot_manager()
                manager.note_hud_poll()
                send_event({"type": "snapshot", "feed": cards_mod.get_card_store().list_feed(),
                            "tasks": manager.list_public(), "pilot": manager.get_pilot_mode()})
                _emo = _emotion_state()
                if _emo is not None:
                    _ev = json.dumps(_emo.as_event(changed=False)).encode("utf-8")
                    self.wfile.write(b"event: emotion\ndata: " + _ev + b"\n\n")
                    self.wfile.flush()
                while True:
                    manager.note_hud_poll()
                    try:
                        send_event(event_channel.get(timeout=10))
                    except queue.Empty:
                        send_event({"type": "heartbeat", "status": "online"})
            except Exception:
                pass
            finally:
                BUS.unsubscribe(event_channel)
            return
        if parsed.path == "/mobile/health":
            if not self._mobile_authorized():
                self._send_json({"error": "Mobile token required (MBA_JINN_MOBILE_TOKEN)."}, 401)
                return
            self._send_json(_mobile_health_payload())
            return
        if parsed.path == "/mobile/cards":
            if not self._mobile_authorized():
                self._send_json({"error": "Mobile token required (MBA_JINN_MOBILE_TOKEN)."}, 401)
                return
            self._send_json(cards_mod.get_card_store().list_feed(limit=20))
            return
        if parsed.path == "/mobile/emotion":
            if not self._mobile_authorized():
                self._send_json({"error": "Mobile token required (MBA_JINN_MOBILE_TOKEN)."}, 401)
                return
            _emo = _emotion_state()
            self._send_json({"ok": True, **(_emo.to_dict() if _emo is not None else {"emotion": "calm"})})
            return
        if parsed.path == "/mobile/calls":
            if not self._mobile_authorized():
                self._send_json({"error": "Mobile token required (MBA_JINN_MOBILE_TOKEN)."}, 401)
                return
            from core.twilio_calling import CallLog
            self._send_json({"ok": True, "calls": CallLog().list_calls(limit=20)})
            return
        if parsed.path == "/mobile/events":
            if not self._mobile_authorized():
                self._send_json({"error": "Mobile token required (MBA_JINN_MOBILE_TOKEN)."}, 401)
                return
            try:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "keep-alive")
                self._set_cors()
                self.end_headers()
                self.wfile.write(b'event: connected\ndata: {"type": "connected", "status": "online", "via": "mobile"}\n\n')
                self.wfile.flush()
                _emo = _emotion_state()
                if _emo is not None:
                    _ev = json.dumps(_emo.as_event(changed=False)).encode("utf-8")
                    self.wfile.write(b"event: emotion\ndata: " + _ev + b"\n\n")
                    self.wfile.flush()
                while True:
                    time.sleep(15)
                    self.wfile.write(b'event: heartbeat\ndata: {"type": "heartbeat", "status": "online"}\n\n')
                    self.wfile.flush()
            except Exception:
                pass
            return
        if parsed.path == "/whatsapp/webhook":
            qs = parse_qs(parsed.query)
            mode = (qs.get("hub.mode", [""])[0] or "")
            token = (qs.get("hub.verify_token", [""])[0] or "")
            challenge = (qs.get("hub.challenge", [""])[0] or "")
            expected = os.environ.get("WHATSAPP_WEBHOOK_VERIFY_TOKEN", "").strip()
            if mode == "subscribe" and expected and token == expected and challenge:
                body = challenge.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                self.wfile.flush()
                return
            self._send_json({"error": "Webhook verification failed."}, 403)
            return
        if parsed.path in ("/", "/remote", "/mobile"):
            caddr = self.client_address[0] if self.client_address else ""
            _touch_remote_ping(
                caddr,
                forwarded_ip=self.headers.get("CF-Connecting-IP") or self.headers.get("X-Forwarded-For") or "",
                host_hdr=self.headers.get("Host") or "",
                force=self._authorized(),
            )
            # Only inject token into HTML if caller already presented a valid token.
            token = _active_voice_token() if self._authorized() else ""
            html = REMOTE_HTML.replace("{{SESSION_TOKEN}}", token)
            self._send_html(html)
            return
        if parsed.path == "/manifest.json":
            qs = parse_qs(parsed.query)
            tok_q = (qs.get("token", [""])[0] or "").strip()
            start_url = f"/remote?token={tok_q}" if tok_q and self._authorized() else "/remote"
            manifest = {
                "id": "/remote",
                "name": "MIRA — Aether OS Mobile",
                "short_name": "MIRA AI",
                "description": "Autonomous PC, Camera Vision, Live Voice, Gmail & WhatsApp Companion",
                "start_url": start_url,
                "scope": "/",
                "display": "standalone",
                "background_color": "#040812",
                "theme_color": "#040812",
                "orientation": "portrait-primary",
                "icons": [
                    {"src": "/remote/icon.svg", "sizes": "any", "type": "image/svg+xml", "purpose": "any maskable"}
                ],
            }
            body = json.dumps(manifest).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/manifest+json; charset=utf-8")
            self._set_cors()
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/sw.js":
            sw_code = (
                "self.addEventListener('install', (e) => self.skipWaiting());\n"
                "self.addEventListener('activate', (e) => e.waitUntil(self.clients.claim()));\n"
                "self.addEventListener('fetch', (e) => {\n"
                "  if (e.request.method !== 'GET') return;\n"
                "  e.respondWith(fetch(e.request).catch(() => new Response('{\"ok\":false,\"offline\":true,\"error\":\"PC offline or reconnecting\"}', { status: 503, headers: { 'Content-Type': 'application/json' } })));\n"
                "});\n"
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/javascript; charset=utf-8")
            self.send_header("Service-Worker-Allowed", "/")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Content-Length", str(len(sw_code)))
            self.end_headers()
            self.wfile.write(sw_code)
            return
        if parsed.path == "/remote/icon.svg":
            svg = (
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">'
                '<defs><radialGradient id="g" cx="45%" cy="40%" r="60%">'
                '<stop offset="0%" stop-color="#e0f7ff"/><stop offset="45%" stop-color="#00f2fe"/><stop offset="100%" stop-color="#040812"/>'
                '</radialGradient></defs>'
                '<rect width="128" height="128" rx="28" fill="#040812"/>'
                '<circle cx="64" cy="64" r="44" fill="none" stroke="#00f2fe" stroke-opacity="0.35" stroke-width="3"/>'
                '<circle cx="64" cy="64" r="32" fill="url(#g)"/>'
                '</svg>'
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "image/svg+xml; charset=utf-8")
            self.send_header("Content-Length", str(len(svg)))
            self.end_headers()
            self.wfile.write(svg)
            return
        if parsed.path == "/settings":
            token = _active_voice_token() if (self._is_loopback_client() or self._authorized()) else ""
            html = SETTINGS_HTML.replace("{{SESSION_TOKEN}}", token)
            self._send_html(html)
            return
        if parsed.path == "/api/local-noop":
            self._send_json({"ok": True, "local": True, "message": "Offline local mode active."})
            return
        if parsed.path == "/desktop-login":
            self._send_html("<html><body style='font-family:sans-serif;background:#0a0f14;color:#6ee7b7;padding:32px'><h2>MBA Copilot Pro Local Mode</h2><p>Running standalone without external cloud dependency. You can close this window.</p></body></html>")
            return
        if parsed.path == "/meta/oauth/callback":
            import html as _html
            qs = parse_qs(parsed.query)
            code = (qs.get("code") or [""])[0]
            err_msg = (qs.get("error_description") or qs.get("error") or [""])[0]
            if err_msg or not code:
                safe_err = _html.escape(err_msg or "Missing authorization code.")
                self._send_html(f"<html><body style='font-family:sans-serif;background:#111;color:#f87171;padding:32px'><h2>Meta OAuth Cancelled / Error</h2><p>{safe_err}</p></body></html>", code=400)
                return
            res = meta_hub.handle_oauth_callback(code)
            if res.get("ok"):
                cnt = int(res.get("imported") or 0)
                self._send_html(f"<html><body style='font-family:sans-serif;background:#0a0f14;color:#6ee7b7;padding:32px'><h2>Meta Connected!</h2><p>Imported <b>{cnt}</b> Facebook Page(s) into DPAPI Vault. You can close this window and return to MBA Copilot Pro → Agent Monitor → Meta Pages.</p></body></html>")
            else:
                safe_err = _html.escape(str(res.get("error") or "OAuth exchange failed"))
                self._send_html(f"<html><body style='font-family:sans-serif;background:#111;color:#f87171;padding:32px'><h2>Meta OAuth Error</h2><p>{safe_err}</p></body></html>", code=500)
            return
        if parsed.path in ("/qr", "/mba-remote-qr.png"):
            if not (self._is_loopback_client() or self._authorized()):
                self._send_json({"error": "Loopback or authenticated request required."}, 401)
                return
            try:
                import qrcode
                import io
                qs = parse_qs(parsed.query)
                base_override = (qs.get("base", [""])[0] or "").strip()
                base_url = _resolve_remote_base_url(base_override)
                token = _active_voice_token()
                remote_url = f"{base_url}/remote?token={token}"
                img = qrcode.make(remote_url)
                buf = io.BytesIO()
                img.save(buf, format="PNG")
                png_bytes = buf.getvalue()
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(png_bytes)))
                self.send_header("Cache-Control", "no-cache")
                self._set_cors()
                self.end_headers()
                self.wfile.write(png_bytes)
                self.wfile.flush()
            except Exception as e:
                self._send_json({"error": f"Failed to generate QR: {e}"}, 500)
            return
        if parsed.path == "/remote/health":
            client_ip = self.client_address[0] if self.client_address else ""
            if client_ip not in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
                self._send_json({"error": "Loopback access only."}, 401)
                return
            lan_ip = get_lan_ip()
            token = _active_voice_token()
            base_url = _resolve_remote_base_url("")
            phone_connected = (time.time() - _LAST_REMOTE_PING) < 90.0 if _LAST_REMOTE_PING else False
            self._send_json({
                "ok": True,
                "status": "online",
                "port": PORT,
                "lan_ip": lan_ip,
                "token": token,
                "lan_url": f"http://{lan_ip}:{PORT}/remote?token={token}",
                "tunnel_url": f"{base_url}/remote?token={token}" if base_url.startswith("https://") else "",
                "url": f"{base_url}/remote?token={token}",
                "lastPingAgeSec": round(time.time() - _LAST_REMOTE_PING, 1) if _LAST_REMOTE_PING else None,
                "phoneConnected": phone_connected,
            })
            return
        if not self._authorized():
            self._send_json({"error": "Unauthorized local request."}, 401)
            return
        ctx = get_agent_context()
        mem = ctx["memory"]

        if parsed.path in ("/balance", "/v1/balance"):
            self._send_json({
                "status": "unavailable", "balanceUsd": None, "credits": None,
                "extraUsage": None, "usedThisPeriodUsd": None, "plan": None,
                "active": False, "message": "Billing is not configured in this local engine."
            }, 501)
            return

        elif parsed.path in ("/v1/device-keys", "/device-keys"):
            self._send_json({
                "status": "unavailable", "success": False,
                "message": "Device-key service is not configured in this local engine."
            }, 501)
            return

        elif parsed.path == "/status":
            prov = (ctx["config"].get("llm") or {}).get("provider", "ollama")
            lic = ctx.get("license", {})
            self._send_json({
                "status": "online",
                "assistant_name": "MBA COPILOT PRO",
                "provider": prov,
                "license": lic.get("status", "none"),
                "plan": lic.get("plan", "community"),
                "features_full": lic.get("features_full", True),
                "skills_count": len(ctx.get("skills", {})),
            })

        # --- NOTES ---
        elif parsed.path == "/notes":
            notes = mem.list_notes(limit=100)
            self._send_json({"notes": notes})

        # --- TASKS ---
        elif parsed.path == "/tasks":
            tasks = mem.list_tasks(include_done=True)
            self._send_json({"tasks": tasks})

        # --- CONTACTS ---
        elif parsed.path == "/contacts":
            contacts = mem.list_contacts()
            self._send_json({"contacts": contacts})

        # --- MEMORY ---
        elif parsed.path == "/memory":
            kvs = mem.list_all_kv()
            self._send_json({"memories": kvs})

        # --- HISTORY ---
        elif parsed.path == "/history":
            history = mem.recent(n=50)
            self._send_json({"history": history})

        # --- USER PROFILE ---
        elif parsed.path == "/user-profile":
            self._send_json({
                "user_name": mem.recall("user_name") or "",
                "business_name": mem.recall("business_name") or "",
                "user_phone": mem.recall("user_phone") or "",
                "language": mem.recall("language_pref") or "Roman Urdu",
                "custom_instructions": mem.recall("custom_instructions") or "",
            })

        # --- LIVE METRICS & HEADLINES ---
        elif parsed.path == "/metrics":
            from core.system_intel import get_live_metrics_data
            data = get_live_metrics_data(mem)
            self._send_json(data)

        elif parsed.path == "/system/telemetry":
            tel_os = desktop_skills.get_system_telemetry()
            mgr = policy_mod.get_pilot_manager()
            tasks = mgr.list_public()
            running_t = sum(1 for t in tasks if t.get("status") == "running")
            mem_facts = 0
            try:
                mem_facts = len(mem.list_all_kv() or {})
                from agent_api import _electron_memory_md_paths
                for mp in _electron_memory_md_paths():
                    if mp.is_file():
                        mem_facts += sum(1 for ln in mp.read_text(encoding="utf-8", errors="ignore").splitlines() if ln.strip().startswith("-"))
            except Exception:
                pass
            cache = getattr(self.__class__, "_tele_meta_cache", None)
            if not isinstance(cache, dict):
                cache = {"ts": 0.0, "refreshing": False, "audit": {}, "browsers": [], "ab_total": 0, "ab_enabled": 0, "connected": [], "obscura": {}}
                self.__class__._tele_meta_cache = cache
            now_m = time.monotonic()
            if (now_m - float(cache.get("ts") or 0.0) > 25.0) and not cache.get("refreshing"):
                cache["refreshing"] = True
                def _bg_refresh(_c=cache, _ctx=ctx):
                    try:
                        from core.system_intel import get_running_browsers, get_hardware_audit
                        if not _c.get("audit"):
                            try:
                                _c["audit"] = get_hardware_audit() or {}
                            except Exception:
                                pass
                        try:
                            _c["browsers"] = get_running_browsers() or []
                        except Exception:
                            pass
                        try:
                            ab = abilities_mod.list_all_abilities(_ctx)
                            tot = int(ab.get("total", 0))
                            _c["ab_total"] = tot
                            _c["ab_enabled"] = tot - len(ab.get("disabled_ids") or [])
                        except Exception:
                            pass
                        try:
                            cat = conn_mod.get_catalog("")
                            _c["connected"] = [a.get("slug") for a in (cat.get("connected") or [])]
                        except Exception:
                            pass
                        try:
                            _c["obscura"] = __import__("core.obscura_browser", fromlist=["get_daemon"]).get_daemon().status()
                        except Exception:
                            pass
                        _c["ts"] = time.monotonic()
                    finally:
                        _c["refreshing"] = False
                threading.Thread(target=_bg_refresh, daemon=True).start()
            audit = cache.get("audit") or {}
            browsers = cache.get("browsers") or []
            connected = cache.get("connected") or []
            try:
                from core.harness import get_usage_summary
                llm_usage = get_usage_summary()
            except Exception:
                llm_usage = {"calls": 0, "input_tokens": 0, "output_tokens": 0, "estimated_usd": 0.0}
            try:
                from core.mcp_client import get_mcp_manager
                mcp_health = get_mcp_manager().get_health_summary()
            except Exception:
                mcp_health = {}
            instincts_ready = int(mem.count_instincts(min_confidence=0.70)) if hasattr(mem, "count_instincts") else 0
            instincts_total = int(mem.count_instincts(min_confidence=0.0)) if hasattr(mem, "count_instincts") else 0
            skill_stats = mem.get_skill_stats(limit=8) if hasattr(mem, "get_skill_stats") else []
            self._send_json({
                **tel_os,
                "ok": True,
                "status": "online",
                "cpu_pct": tel_os.get("cpu_percent") if tel_os.get("cpu_percent") is not None else 0,
                "ram_pct": tel_os.get("ram_percent", 0),
                "gpu_name": str(audit.get("graphics") or "")[:36],
                "abilities_total": int(cache.get("ab_total") or 0),
                "abilities_enabled": int(cache.get("ab_enabled") or 0),
                "connected_apps": connected,
                "connected_count": len(connected),
                "browsers": browsers,
                "browsers_count": len(browsers),
                "memory_facts": mem_facts,
                "instincts_count": instincts_ready,
                "instincts_total": instincts_total,
                "skill_stats": skill_stats,
                "llm_usage": llm_usage,
                "mcp_health": mcp_health,
                "running_tasks": running_t,
                "total_tasks": len(tasks),
                "notesCount": len(mem.list_notes(limit=100)),
                "tasksCount": len(mem.list_tasks(include_done=False)),
                "obscura": cache.get("obscura") or {},
                "provider": (ctx["config"].get("llm") or {}).get("provider", "openrouter"),
                "ts": int(time.time() * 1000),
            })

        # --- WHATSAPP STATUS ---
        elif parsed.path == "/whatsapp/status":
            try:
                r = requests.get(f"{WHATSAPP_BRIDGE_URL}/status", timeout=1.5)
                if r.status_code == 200:
                    data = r.json()
                    self._send_json({"connected": bool(data.get("connected")), "details": data})
                else:
                    self._send_json({"connected": False, "status": "offline"})
            except Exception:
                self._send_json({"connected": False, "status": "bridge_offline"})

        elif parsed.path == "/whatsapp/qr":
            qr_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "whatsapp-bridge", "qr.png")
            if os.path.isfile(qr_path):
                with open(qr_path, "rb") as f:
                    png = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(png)))
                self.send_header("Cache-Control", "no-store")
                self._set_cors()
                self.end_headers()
                self.wfile.write(png)
                self.wfile.flush()
            else:
                self._send_json({"ok": False, "error": "WhatsApp QR not generated yet. Start whatsapp-bridge first."}, 404)

        elif parsed.path == "/remote/info":
            lan_ip = get_lan_ip()
            token = _active_voice_token()
            lan_url = f"http://{lan_ip}:{PORT}/remote?token={token}"
            base_url = _resolve_remote_base_url("")
            best_url = f"{base_url}/remote?token={token}"
            self._send_json({
                "ok": True,
                "lan_ip": lan_ip,
                "port": PORT,
                "lan_url": lan_url,
                "public_url": best_url if base_url.startswith("https://") else "",
                "url": best_url,
            })

        # --- BRAIN SETTINGS ---
        elif parsed.path == "/brain-settings":
            self._send_json(get_all_brain_settings())

        elif parsed.path == "/assistant-settings":
            self._send_json(get_assistant_api_settings())

        elif parsed.path == "/briefing/latest":
            from core import scheduler as sched_mod
            cfg_b = (get_agent_context() or {}).get("config") or {}
            cached = sched_mod.load_latest_briefing(cfg_b)
            self._send_json(cached or {"ok": False, "briefing": "", "message": "No daily briefing generated yet."})

        elif parsed.path == "/briefing/jobs":
            from core import scheduler as sched_mod
            cfg_b = (get_agent_context() or {}).get("config") or {}
            self._send_json({"ok": True, "jobs": sched_mod.Scheduler(cfg_b).list_jobs()})

        elif parsed.path == "/erp/admin-analytics":
            from core import mba_erp_tools as erp_mod
            qs = parse_qs(parsed.query)
            cfg_b = (get_agent_context() or {}).get("config") or {}
            res = erp_mod.erp_admin_analytics(
                product_filter=(qs.get("product", [""])[0] or ""),
                status_filter=(qs.get("status", [""])[0] or ""),
                config=cfg_b,
            )
            self._send_json(res, code=200 if res.get("ok") else 400)

        # --- SYSTEM HARDWARE AUDIT (Screenshot 3 style) ---
        elif parsed.path == "/system-specs":
            from core.system_intel import get_hardware_audit
            self._send_json(get_hardware_audit())

        elif parsed.path == "/pc/scan":
            from core.system_intel import refresh_pc_index
            qs = parse_qs(parsed.query)
            drv = (qs.get("drive", [""])[0] or "").strip() or None
            self._send_json(refresh_pc_index(target_drive=drv, max_seconds=2.5))

        elif parsed.path == "/pc/search":
            from core.system_intel import search_pc_index
            qs = parse_qs(parsed.query)
            q = (qs.get("q", [""])[0] or "").strip()
            drv = (qs.get("drive", [""])[0] or "").strip() or None
            hits = search_pc_index(q, drive=drv, limit=40) if q else []
            self._send_json({"ok": True, "query": q, "hits": hits, "count": len(hits)})

        elif parsed.path == "/cursor-pos":
            import ctypes
            from ctypes import wintypes
            pt = wintypes.POINT()
            ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
            sw = max(1, int(ctypes.windll.user32.GetSystemMetrics(0) or 1920))
            sh = max(1, int(ctypes.windll.user32.GetSystemMetrics(1) or 1080))
            nx = round(max(-1.0, min(1.0, (pt.x / sw - 0.5) * 2.0)), 3)
            ny = round(max(-1.0, min(1.0, (pt.y / sh - 0.5) * 2.0)), 3)
            fg = None
            try:
                from core.watcher import _active_window_windows
                fg = _active_window_windows()
            except Exception:
                pass
            self._send_json({
                "ok": True, "x": int(pt.x), "y": int(pt.y), "sw": sw, "sh": sh,
                "screenW": sw, "screenH": sh,
                "nx": nx, "ny": ny,
                "activeApp": (fg or {}).get("app", ""),
                "activeWindow": (fg or {}).get("title", ""),
            })

        elif parsed.path == "/whatsapp/desktop/read":
            from core import whatsapp as wa_mod
            qs = parse_qs(parsed.query)
            contact = (qs.get("contact", [""])[0] or "").strip()
            self._send_json(wa_mod.whatsapp_desktop_read(contact=contact))

        elif parsed.path == "/desktop/inspect":
            qs = parse_qs(parsed.query)
            app_q = (qs.get("app", [""])[0] or "").strip()
            self._send_json(desktop_skills.inspect_screen_ui(app=app_q))

        elif parsed.path == "/whatsapp/autopilot":
            from core import whatsapp as wa_mod
            self._send_json(wa_mod.get_whatsapp_autopilot_status())

        # --- CHARACTER PROFILES (Screenshot 2 style with SynVoice) ---
        elif parsed.path == "/characters":
            characters = [
                {
                    "id": "jarvis",
                    "name": "Jarvis",
                    "gender": "male",
                    "tagline": "Composed AI butler with dry wit",
                    "desc": "Calm, precise, deeply respectful, British-inspired dry humor and flawless executive support.",
                    "voice": "Aaron - well spoken british",
                    "synvoice_id": 52828,
                    "engine": "SynVoice Signature"
                },
                {
                    "id": "soulmate",
                    "name": "Soulmate",
                    "gender": "female",
                    "tagline": "Warm, curious and softly playful friend",
                    "desc": "Emotionally connected, empathetic companion who remembers your dreams, feelings, and life moments.",
                    "voice": "Johanna - Calm, Friendly & Inviting",
                    "synvoice_id": 52813,
                    "engine": "SynVoice Signature"
                },
                {
                    "id": "devlead",
                    "name": "DevLead Pro",
                    "gender": "male",
                    "tagline": "Senior Software Architect & Full-Stack Engineer",
                    "desc": "Autonomous coding, debugging, running tests, refactoring, and fixing stack traces effortlessly.",
                    "voice": "Aaron - well spoken british",
                    "synvoice_id": 52828,
                    "engine": "SynVoice Signature"
                },
                {
                    "id": "munshi",
                    "name": "Munshi Ji",
                    "gender": "male",
                    "tagline": "Sharp Pakistani Business & Accounts Advisor",
                    "desc": "Deep, authoritative, natural Pakistani Urdu documentary narrator with flawless Urdu pronunciation.",
                    "voice": "Amjid - Urdu Documentary Narrator",
                    "synvoice_id": 111023,
                    "engine": "SynVoice Signature"
                },
                {
                    "id": "cloned",
                    "name": "My Cloned Voice (Pashto/Custom)",
                    "gender": "male",
                    "tagline": "Personal High-Fidelity Cloned Voice",
                    "desc": "User's proprietary custom voice cloned via SynVoice engine.",
                    "voice": "pashto",
                    "synvoice_id": 109983,
                    "engine": "SynVoice Cloned"
                }
            ]
            current_char = mem.recall("active_character") or "jarvis"
            self._send_json({"characters": characters, "active": current_char})

        # --- SYNVOICE USER PROFILE & CREDITS ---
        elif parsed.path == "/synvoice/user":
            from core.synvoice_client import synvoice
            u_info = synvoice.get_user_info()
            self._send_json(u_info)

        # --- SYNVOICE VOICE SEARCH & CATALOG ---
        elif parsed.path == "/synvoice/voices":
            from core.synvoice_client import synvoice
            qs = parse_qs(parsed.query)
            search = qs.get("search", [None])[0]
            model = qs.get("model", ["Signature"])[0]
            gender = qs.get("gender", [None])[0]
            lang = qs.get("language", [None])[0]
            limit = int(qs.get("limit", [50])[0])
            voices = synvoice.list_voices(search=search, model=model, gender=gender, language=lang, limit=limit)
            self._send_json({"voices": voices, "count": len(voices)})

        # --- SYNVOICE PRESETS ---
        elif parsed.path == "/synvoice/presets":
            from core.synvoice_client import PRESET_VOICES
            self._send_json({"presets": PRESET_VOICES})

        # --- WORLD HUB & METRICS (Screenshot 1 style) ---
        elif parsed.path == "/world-hub":
            from core.system_intel import get_live_metrics_data
            data = get_live_metrics_data(mem)
            world_hub = {
                "headlines": data.get("headlines", []),
                "world_news": [
                    {"title": "Pakistan IT exports", "desc": "IT exports surge to $2.72B. Pakistani software startups gaining strong regional momentum."},
                    {"title": "AI software margins", "desc": "High token margins require smart local hybrid models (Ollama + Cloud fallback)."},
                    {"title": "Autonomous Coding Agents", "desc": "Agentic coding copilots with terminal access outperform plain chat LLMs by 300%."}
                ],
                "visual_blueprints": [
                    {"id": "bp1", "title": "Draw a SpaceX Starship blueprint", "category": "Aerospace"},
                    {"id": "bp2", "title": "Show how a black hole bends light", "category": "Physics"},
                    {"id": "bp3", "title": "Look inside a fusion reactor", "category": "Clean Energy"},
                    {"id": "bp4", "title": "Plan a crewed mission to Mars", "category": "Deep Space"}
                ]
            }
            self._send_json(world_hub)

        # --- MCP SERVER DISCOVERY & MEMORY CONTEXT ---
        elif parsed.path == "/mcp/list":
            mgr = get_mcp_manager()
            self._send_json({"ok": True, "servers": mgr.list_servers()})

        elif parsed.path == "/mcp/tools":
            mgr = get_mcp_manager()
            tools = mgr.list_all_tools()
            self._send_json({"ok": True, "tools": tools, "count": len(tools)})

        elif parsed.path == "/mcp/presets":
            self._send_json({"ok": True, "presets": list(MCP_PRESETS.values())})

        elif parsed.path == "/memory/context":
            self._send_json({
                "ok": True,
                "context": _build_cross_session_context(mem),
                "facts": mem.list_all_kv(),
                "episodes": mem.list_episodes(10) if hasattr(mem, "list_episodes") else [],
            })

        elif parsed.path == "/vault/list":
            self._send_json({"ok": True, "accounts": site_vault.list_credentials()})

        # --- ABILITIES, CONNECTED APPS & CONCURRENT PILOT TASKS ---
        elif parsed.path == "/abilities":
            self._send_json(abilities_mod.list_all_abilities(ctx))

        elif parsed.path == "/integrations":
            qs = parse_qs(parsed.query)
            q = qs.get("q", [""])[0]
            self._send_json(conn_mod.get_catalog(q))

        elif parsed.path == "/integrations/diagnose":
            self._send_json({"ok": True, **conn_mod.diagnose_composio()})

        elif parsed.path == "/integrations/skills":
            qs = parse_qs(parsed.query)
            tk = qs.get("toolkit", [""])[0]
            self._send_json(conn_mod.get_toolkit_skills(tk))

        elif parsed.path == "/work/tasks":
            mgr = policy_mod.get_pilot_manager()
            mgr.note_hud_poll()
            self._send_json({"ok": True, "tasks": mgr.list_public(), "pilot": mgr.get_pilot_mode()})

        elif parsed.path == "/pilot/mode":
            from core import killswitch as ks_mod
            mgr = policy_mod.get_pilot_manager()
            mgr.note_hud_poll()
            ks = ks_mod.get_killswitch()
            self._send_json({
                "ok": True,
                **mgr.get_pilot_mode(),
                "stopped": ks.stopped,
                "tookOver": ks.took_over,
                "reason": ks.reason,
            })

        elif parsed.path == "/pilot/elements":
            from core import desktop_pilot as pilot_mod
            qs = parse_qs(parsed.query)
            tgt = qs.get("target_app", qs.get("app", [""]))[0]
            self._send_json(pilot_mod.get_desktop_pilot().current_elements(target_app=tgt))

        elif parsed.path.startswith("/work/tasks/"):
            tid = parsed.path[len("/work/tasks/"):].strip("/")
            mgr = policy_mod.get_pilot_manager()
            mgr.note_hud_poll()
            st = mgr.get_task(tid)
            if not st:
                self._send_json({"ok": False, "error": "Task not found"}, 404)
            else:
                self._send_json({"ok": True, "task": st.to_public()})

        elif parsed.path == "/agents":
            self._send_json(agents_mod.list_agents(ctx.get("config")))

        elif parsed.path == "/agents/dashboard":
            qs = parse_qs(parsed.query)
            aid = qs.get("id", [""])[0]
            res = agents_mod.get_agent_dashboard(aid, ctx.get("config"))
            self._send_json(res, code=200 if res.get("ok") else 404)

        elif parsed.path == "/agents/screen":
            qs = parse_qs(parsed.query)
            aid = qs.get("id", [""])[0]
            refresh = qs.get("refresh", ["0"])[0] in ("1", "true", "yes")
            ag = agents_mod.get_agent(aid)
            if not ag:
                self._send_json({"ok": False, "error": "Agent not found"}, code=404)
            else:
                self._send_json(browser_pool.get_live_frame(ag, force_refresh=refresh))

        elif parsed.path == "/agents/workflows/templates":
            self._send_json({"ok": True, "templates": agents_mod.WORKFLOW_TEMPLATES})

        elif parsed.path == "/agents/presets":
            self._send_json({"ok": True, "presets": agents_mod.list_agency_presets()})

        elif parsed.path == "/whatsapp/autopilot":
            from core import whatsapp as wa_mod
            self._send_json(wa_mod.get_whatsapp_autopilot_config())

        elif parsed.path == "/whatsapp/call/status":
            from core import whatsapp as wa_mod
            self._send_json(wa_mod.whatsapp_call_status())

        elif parsed.path == "/obscura/status":
            from core import obscura_browser as ob
            self._send_json(ob.get_daemon().status())

        elif parsed.path == "/memory/recall_smart":
            qs = parse_qs(parsed.query)
            q = qs.get("q", [""])[0]
            layer = qs.get("layer", ["all"])[0]
            budget = int(qs.get("budget", ["1200"])[0] or 1200)
            mem_inst = ctx.get("memory")
            if mem_inst and hasattr(mem_inst, "recall_smart"):
                self._send_json({"ok": True, **mem_inst.recall_smart(q, token_budget=budget, layer=layer)})
            else:
                self._send_json({"ok": False, "error": "Memory unavailable"}, code=503)

        elif parsed.path == "/context/tree":
            qs = parse_qs(parsed.query)
            uri = qs.get("uri", ["mba://"])[0]
            mem_inst = ctx.get("memory")
            if mem_inst:
                from core.context_store import ContextStore
                self._send_json({"ok": True, "uri": uri, "tree": ContextStore(mem_inst).tree(uri)})
            else:
                self._send_json({"ok": False, "error": "Memory unavailable"}, code=503)

        elif parsed.path == "/meta/pages":
            self._send_json(meta_hub.list_pages())

        elif parsed.path == "/meta/oauth/url":
            self._send_json(meta_hub.build_oauth_url())

        elif parsed.path == "/meta/health":
            qs = parse_qs(parsed.query)
            pid = qs.get("pageId", [""])[0]
            self._send_json(meta_hub.check_page_health(pid))

        elif parsed.path == "/meta/insights":
            qs = parse_qs(parsed.query)
            pid = qs.get("pageId", [""])[0]
            self._send_json(meta_hub.fetch_page_insights(pid))

        elif parsed.path == "/ixbrowser/profiles":
            qs = parse_qs(parsed.query)
            api_url = qs.get("apiUrl", ["http://127.0.0.1:53200"])[0]
            self._send_json(ix_and_adb.ix_list_profiles(api_url=api_url))

        elif parsed.path == "/adb/devices":
            self._send_json(ix_and_adb.adb_list_devices())

        elif parsed.path == "/adb/screen":
            qs = parse_qs(parsed.query)
            serial = qs.get("serial", [""])[0]
            self._send_json(ix_and_adb.adb_screenshot(serial))

        elif parsed.path == "/campaigns/runs":
            self._send_json({"ok": True, "runs": campaign_db.list_runs(), "stats": campaign_db.get_stats()})

        elif parsed.path == "/desktop/screenshot":
            try:
                import base64 as _b64
                import io as _io
                from PIL import Image
                shot = None
                cap_err = ""
                try:
                    import mss
                    mss_cls = getattr(mss, "MSS", mss.mss)
                    with mss_cls() as sct:
                        mon = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
                        raw_im = sct.grab(mon)
                        shot = Image.frombytes("RGB", raw_im.size, raw_im.bgra, "raw", "BGRX")
                except Exception as e1:
                    cap_err = str(e1)
                if shot is None:
                    try:
                        from PIL import ImageGrab
                        shot = ImageGrab.grab()
                    except Exception as e2:
                        cap_err = str(e2)
                if shot is None:
                    try:
                        import pyautogui
                        shot = pyautogui.screenshot()
                    except Exception as e3:
                        cap_err = str(e3)

                fg_info = {}
                try:
                    from core.watcher import _active_window_windows
                    fg_info = _active_window_windows() or {}
                except Exception:
                    pass

                if shot is None:
                    self._send_json({
                        "ok": False,
                        "lockedOrHeadless": True,
                        "imageDataUrl": "",
                        "error": f"Desktop screen capture unavailable right now ({cap_err or 'display locked or asleep'}).",
                        "width": 0,
                        "height": 0,
                        "activeWindow": fg_info,
                        "ts": int(time.time() * 1000),
                    })
                    return

                w, h = shot.size
                if w > 1280:
                    nw = 1280
                    nh = max(1, int(h * (nw / float(w))))
                    shot_sm = shot.convert("RGB").resize((nw, nh))
                else:
                    shot_sm = shot.convert("RGB")
                buf = _io.BytesIO()
                shot_sm.save(buf, format="JPEG", quality=76)
                durl = "data:image/jpeg;base64," + _b64.b64encode(buf.getvalue()).decode("ascii")
                self._send_json({
                    "ok": True,
                    "imageDataUrl": durl,
                    "width": w,
                    "height": h,
                    "activeWindow": fg_info,
                    "ts": int(time.time() * 1000),
                })
            except Exception as e:
                self._send_json({"ok": False, "error": str(e)}, code=500)

        elif parsed.path == "/jarvis/browser/state":
            qs = parse_qs(parsed.query)
            refresh = qs.get("refresh", ["0"])[0] in ("1", "true", "yes")
            self._send_json(jarvis_workspace.get_state(refresh=refresh))

        elif parsed.path == "/ui/feed":
            qs = parse_qs(parsed.query)
            try:
                lim = int(qs.get("limit", ["20"])[0] or 20)
            except ValueError:
                lim = 20
            feed = cards_mod.get_card_store().list_feed(limit=lim)
            feed["notesCount"] = len(mem.list_notes(limit=100))
            feed["tasksCount"] = len(mem.list_tasks(include_done=False))
            self._send_json(feed)

        elif parsed.path == "/system/apps":
            qs = parse_qs(parsed.query)
            q = qs.get("q", [""])[0].strip()
            apps = desktop_skills.list_installed_apps(force_refresh=qs.get("refresh", ["0"])[0] == "1")
            matches = desktop_skills.rank_apps(q, apps, limit=24) if q else apps[:36]
            self._send_json({"ok": True, "apps": matches, "total": len(apps)})

        elif parsed.path == "/media/preview":
            import base64 as _b64
            from pathlib import Path as _Path
            import tempfile as _tmp
            qs = parse_qs(parsed.query)
            raw_p = str(qs.get("path", [""])[0] or "").strip()
            pv = policy_mod.screen_path(raw_p, mode="read")
            if not raw_p or not pv.get("ok"):
                self._send_json({"ok": False, "error": "Path blocked"}, code=403)
                return
            try:
                resolved = _Path(raw_p).expanduser().resolve()
                home_r = _Path.home().resolve()
                tmp_r = _Path(_tmp.gettempdir()).resolve()
                in_safe_root = (resolved.is_relative_to(home_r) or resolved.is_relative_to(tmp_r))
                ext = resolved.suffix.lower()
                if not in_safe_root or ext not in (".png", ".jpg", ".jpeg", ".webp", ".gif") or not resolved.is_file():
                    self._send_json({"ok": False, "error": "Unsupported or missing image file"}, code=404)
                    return
                raw_bytes = resolved.read_bytes()
                if len(raw_bytes) > 8 * 1024 * 1024:
                    self._send_json({"ok": False, "error": "Image too large (>8MB)"}, code=413)
                    return
                mime = "image/jpeg" if ext in (".jpg", ".jpeg") else ("image/webp" if ext == ".webp" else f"image/{ext.lstrip('.')}")
                self._send_json({
                    "ok": True,
                    "path": str(resolved),
                    "bytes": len(raw_bytes),
                    "dataUrl": f"data:{mime};base64," + _b64.b64encode(raw_bytes).decode("ascii"),
                })
            except Exception as e:
                self._send_json({"ok": False, "error": str(e)}, code=500)

        elif parsed.path == "/gmail/status":
            from core import gmail_oauth as _goauth
            cfg_g = ctx.get("config") or {}
            oauth_ok = _goauth.oauth_configured(cfg_g)
            cat_g = conn_mod.get_catalog("")
            gmail_acc = next((c for c in (cat_g.get("connected") or []) if c.get("slug") == "gmail"), None)
            comp_g = gmail_acc is not None
            tok_p = _goauth._env_or_cfg(cfg_g, "GMAIL_OAUTH_TOKEN_FILE", "gmail.oauth.token_file", os.path.expanduser("~/.mba-jinn/gmail_token.json"))
            sec_p = _goauth._env_or_cfg(cfg_g, "GMAIL_OAUTH_CLIENT_SECRETS", "gmail.oauth.client_secrets_file", "")
            self._send_json({
                "ok": True,
                "oauth_configured": oauth_ok,
                "token_exists": os.path.isfile(os.path.expanduser(tok_p)),
                "secrets_exists": bool(sec_p and os.path.isfile(os.path.expanduser(sec_p))),
                "composio_connected": comp_g,
                "composio_account_id": (gmail_acc or {}).get("id") or "",
                "composio_via": (gmail_acc or {}).get("via") or "",
                "composio_name": (gmail_acc or {}).get("name") or "",
                "composio_email": (gmail_acc or {}).get("email") or "",
                "connected": bool(oauth_ok or comp_g),
                "setup_hint": _goauth.SETUP_HINT,
            })

        elif parsed.path == "/twilio/status":
            from core.twilio_calling import CallLog
            cfg_t = ctx.get("config") or {}
            try:
                sid = os.environ.get("TWILIO_ACCOUNT_SID") or ((cfg_t.get("twilio") or {}).get("account_sid") or "")
                tok = os.environ.get("TWILIO_AUTH_TOKEN") or ((cfg_t.get("twilio") or {}).get("auth_token") or "")
                num = os.environ.get("TWILIO_PHONE_NUMBER") or ((cfg_t.get("twilio") or {}).get("phone_number") or "")
                configured = bool(str(sid).strip() and str(tok).strip() and str(num).strip())
                pkg_ok = True
                try:
                    import twilio  # noqa: F401
                except ImportError:
                    pkg_ok = False
                masked = ("***" + str(num).strip()[-4:]) if len(str(num).strip()) >= 4 else ""
                self._send_json({
                    "ok": True,
                    "configured": configured,
                    "package_installed": pkg_ok,
                    "from_number_masked": masked,
                    "recent_calls": CallLog().list_calls(limit=15),
                })
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, code=500)

        elif parsed.path == "/pc/context":
            from core.pc_context import PCContext
            pc = PCContext(ctx.get("config") or {})
            pc.scan()
            self._send_json({"ok": True, **pc.to_dict(), "summary": pc.context_summary(), "uris": pc.jinn_uris()})

        else:
            self._send_json({"error": "Not found"}, code=404)

    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path in ("/twilio/voice", "/twilio/voice/gather", "/twilio/voice/status"):
            try:
                form = self._read_form_body()
            except ValueError as exc:
                self._send_json({"error": f"Invalid request body: {exc}"}, 400)
                return
            try:
                from core.twilio_calling import TwilioVoiceClient, validate_twilio_signature
                _tw_client = TwilioVoiceClient(get_agent_context().get("config") or {})
                if not (_tw_client.account_sid and _tw_client.auth_token):
                    self._send_json({"error": "Twilio calling is not configured."}, 400)
                    return
                configured_base = str(
                    os.environ.get("TWILIO_VOICE_WEBHOOK_URL")
                    or ((_tw_client.cfg.get("twilio") or {}).get("webhook_url") if isinstance(_tw_client.cfg, dict) else "")
                    or ""
                ).strip()
                if configured_base:
                    p_cfg = urlparse(configured_base)
                    _url = f"{p_cfg.scheme}://{p_cfg.netloc}{parsed.path}" + (f"?{parsed.query}" if parsed.query else "")
                else:
                    proto = str(self.headers.get("X-Forwarded-Proto") or "https").split(",")[0].strip() or "https"
                    host = str(self.headers.get("X-Forwarded-Host") or self.headers.get("Host") or "localhost").split(",")[0].strip()
                    _url = f"{proto}://{host}{parsed.path}" + (f"?{parsed.query}" if parsed.query else "")
                _sig = (self.headers.get("X-Twilio-Signature") or "").strip()
                if not validate_twilio_signature(_tw_client.auth_token, _url, form, _sig):
                    self._send_json({"error": "Twilio signature validation failed."}, 403)
                    return
                if parsed.path == "/twilio/voice/status":
                    self._send_json(_tw_client.handle_status_callback(form))
                    return
                if parsed.path == "/twilio/voice":
                    self._send_xml(_tw_client.handle_inbound())
                    return
                _twiml = _tw_client.handle_gather(
                    str(form.get("SpeechResult") or ""),
                    brain_fn=lambda t: str(ask_agent(t) or ""),
                    from_number=str(form.get("From") or ""),
                    call_sid=str(form.get("CallSid") or ""))
                self._send_xml(_twiml)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
            return
        if parsed.path == "/whatsapp/webhook":
            try:
                payload = self._read_body()
            except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
                self._send_json({"error": f"Invalid request body: {exc}"}, 400)
                return
            try:
                from core import hud_actions as _hud
                from core.whatsapp_cloud import WhatsAppCloudClient, normalize_phone, parse_webhook_payload
                msg = parse_webhook_payload(payload)
                if msg is None:
                    self._send_json({"ok": True, "status": "ignored"})
                    return
                approvers = {normalize_phone(n) for n in os.environ.get("WHATSAPP_APPROVER_NUMBERS", "").split(",") if n.strip()}
                client = WhatsAppCloudClient()
                if msg.get("type") == "audio" and msg.get("media_id"):
                    try:
                        from core.stt import make_stt as _mk_stt
                        _stt = _mk_stt(get_agent_context().get("config") or {})
                    except Exception:
                        _stt = None
                    try:
                        from core.tts import make_tts as _mk_tts
                        _tts = _mk_tts(get_agent_context().get("config") or {})
                    except Exception:
                        _tts = None
                    res = _hud.handle_whatsapp_voice_note(
                        msg["from"], msg["media_id"], client=client, stt=_stt,
                        brain=lambda t: str(ask_agent(t) or ""), tts=_tts, sender=client)
                    self._send_json({"ok": True, **{k: v for k, v in res.items() if k != "result"}})
                    return
                res = _hud.handle_whatsapp_incoming(
                    msg["from"], msg.get("text") or "", sender=client,
                    turn_fn=lambda t: str(ask_agent(t) or ""), approvers=approvers)
                self._send_json({"ok": True, **{k: v for k, v in res.items() if k != "result"}})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
            return
        if parsed.path.startswith("/mobile/"):
            if not self._mobile_authorized():
                self._send_json({"error": "Mobile token required (MBA_JINN_MOBILE_TOKEN)."}, 401)
                return
            try:
                data = self._read_body()
            except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
                self._send_json({"error": f"Invalid request body: {exc}"}, 400)
                return
            if parsed.path == "/mobile/commands":
                ok, cmd = validate_command(data)
                if not ok:
                    self._send_json({"ok": False, **cmd}, 400)
                    return
                thread_id = str(cmd.get("threadId") or "mobile")
                append_thread_log(thread_id, "command_received", command=cmd, via="mobile")
                if cmd["type"] == "health":
                    self._send_json(_mobile_health_payload())
                    return
                if cmd["type"] == "ask":
                    try:
                        reply = str(ask_agent(str(cmd["text"])) or "")
                        append_thread_log(thread_id, "command_done", command=cmd, reply_chars=len(reply))
                        self._send_json({"ok": True, "type": "ask", "reply": reply})
                    except Exception as exc:
                        self._send_json({"ok": False, "type": "ask", "error": str(exc)}, 500)
                    return
                if cmd["type"] in ("send_email", "send_whatsapp", "phone_call"):
                    from core import policy as _pol
                    if cmd["type"] == "send_email":
                        verdict = _pol.screen_action("send_email", {"to": cmd.get("to"), "subject": cmd.get("subject"), "body": cmd.get("body")})
                        card = cards_mod.emit_email_card(to_addr=str(cmd.get("to") or ""), subject=str(cmd.get("subject") or ""), body=str(cmd.get("body") or ""))
                        _note = "Approve the card (POST /mobile/cards/approve) to send; nothing has been sent yet."
                    elif cmd["type"] == "phone_call":
                        from core import twilio_calling as _tw_m
                        _ok_t, _target = _tw_m.validate_call_target(str(cmd.get("to") or ""))
                        if not _ok_t:
                            self._send_json({"ok": False, "type": "phone_call", "status": "refused", "error": _target}, 400)
                            return
                        verdict = _pol.screen_action("phone_call", {"to": _target, "message": cmd.get("message")})
                        card = cards_mod.emit_phone_call_card(to=_target, message=str(cmd.get("message") or ""))
                        _note = "Approve the card (POST /mobile/cards/approve) to dial; nothing has been dialled yet."
                    else:
                        verdict = _pol.screen_action("send_whatsapp", {"to": cmd.get("to"), "message": cmd.get("message")})
                        card = cards_mod.emit_whatsapp_card(contact=str(cmd.get("to") or ""), message=str(cmd.get("message") or ""))
                        _note = "Approve the card (POST /mobile/cards/approve) to send; nothing has been sent yet."
                    if verdict.get("level") == "never":
                        self._send_json({"ok": False, "type": cmd["type"], "status": "refused", "error": verdict.get("reason", "blocked by policy")}, 400)
                        return
                    self._send_json({"ok": True, "type": cmd["type"], "status": "waiting_approval", "cardId": card.get("id"), "note": _note})
                    return
                if cmd["type"] == "set_emotion":
                    _emo = _emotion_state()
                    try:
                        event = _emo.set_emotion(str(cmd.get("emotion") or ""), source="mobile") if _emo else {}
                    except ValueError as exc:
                        self._send_json({"ok": False, "type": "set_emotion", "error": str(exc)}, 400)
                        return
                    self._send_json({"ok": True, "type": "set_emotion", "emotion": event})
                    return
                if cmd["type"] == "camera_capture":
                    try:
                        from core import vision as _vis
                        desc = _vis.describe_camera_frame(str(cmd.get("question") or ""))
                    except Exception as exc:
                        desc = str(exc)
                    self._send_json({"ok": True, "type": "camera_capture", "description": desc})
                    return
                if cmd["type"] == "pc_context":
                    try:
                        from core.pc_context import PCContext
                        pc = PCContext(get_agent_context().get("config") or {})
                        pc.scan()
                        self._send_json({"ok": True, "type": "pc_context", **pc.to_dict(), "summary": pc.context_summary(), "uris": pc.jinn_uris()})
                    except Exception as exc:
                        self._send_json({"ok": False, "type": "pc_context", "error": str(exc)}, 500)
                    return
                self._send_json({"ok": False, "error": f"Command type {cmd['type']!r} is not available on the mobile API."}, 400)
                return
            if parsed.path == "/mobile/calls":
                from core import policy as _pol_c
                from core import twilio_calling as _tw_c
                _to = str(data.get("to") or "").strip()
                _msg = str(data.get("message") or "").strip()
                _ok_t, _target = _tw_c.validate_call_target(_to)
                if not _ok_t:
                    self._send_json({"ok": False, "status": "refused", "error": _target}, 400)
                    return
                _verdict = _pol_c.screen_action("phone_call", {"to": _target, "message": _msg})
                _card = cards_mod.emit_phone_call_card(to=_target, message=_msg)
                if _verdict.get("level") == "never":
                    self._send_json({"ok": False, "status": "refused", "error": _verdict.get("reason", "blocked by policy")}, 400)
                    return
                self._send_json({"ok": True, "type": "phone_call", "status": "waiting_approval", "cardId": _card.get("id"), "note": "Approve the card (POST /mobile/cards/approve) to dial; nothing has been dialled yet."})
                return
            if parsed.path == "/mobile/cards/approve":
                cid = str(data.get("cardId") or data.get("id") or "").strip()
                fields = data.get("fields") if isinstance(data.get("fields"), dict) else None
                res = cards_mod.approve_and_execute_card(cid, fields)
                self._send_json(res, code=200 if res.get("card") else 404)
                return
            if parsed.path == "/mobile/cards/reject":
                cid = str(data.get("cardId") or data.get("id") or "").strip()
                res = cards_mod.reject_card(cid, str(data.get("reason") or "").strip())
                self._send_json(res, code=200 if res.get("ok") else 404)
                return
            self._send_json({"error": "Not found"}, code=404)
            return
        data = self._read_authorized_body()
        if data is None:
            return
        if parsed.path == "/commands":
            ok, cmd = validate_command(data)
            if not ok:
                self._send_json({"ok": False, **cmd}, 400)
                return
            thread_id = str(cmd.get("threadId") or "default")
            append_thread_log(thread_id, "command_received", command=cmd)
            if cmd["type"] == "health":
                ctx_h = get_agent_context()
                prov_h = (ctx_h.get("config") or {}).get("llm", {}).get("provider", "")
                self._send_json(build_health_payload(
                    provider=str(prov_h or ""),
                    skills_count=len(ctx_h.get("skills") or {}),
                    llm_available=bool(ctx_h.get("llm") and ctx_h["llm"].is_available()),
                    uptime_s=time.time() - _SERVER_STARTED))
                return
            if cmd["type"] == "stop":
                stopped = policy_mod.get_pilot_manager().stop_task(cmd.get("taskId") or None)
                append_thread_log(thread_id, "command_done", command=cmd, stopped=stopped)
                self._send_json({"ok": True, "type": "stop", "stopped": stopped})
                return
            if cmd["type"] == "restart":
                append_thread_log(thread_id, "command_done", command=cmd, note="Restart via Electron supervisor.")
                self._send_json({"ok": True, "type": "restart", "note": "Ask the HUD to restart the backend (aether:restart-backend)."})
                return
            if cmd["type"] == "ask":
                try:
                    reply = str(ask_agent(str(cmd["text"])) or "")
                    append_thread_log(thread_id, "command_done", command=cmd, reply_chars=len(reply))
                    self._send_json({"ok": True, "type": "ask", "reply": reply})
                except Exception as exc:
                    append_thread_log(thread_id, "command_error", command=cmd, error=type(exc).__name__)
                    self._send_json({"ok": False, "type": "ask", "error": str(exc)}, 500)
                return
            if cmd["type"] == "work_task":
                text = str(cmd["text"])
                try:
                    if run_autonomous_work_task is not None:
                        outcome = run_autonomous_work_task(text, async_mode=bool(cmd.get("async")))
                    else:
                        outcome = {"ok": True, "report": str(ask_agent(text) or ""), "steps": 1}
                    append_thread_log(thread_id, "command_done", command=cmd, ok=bool(outcome.get("ok")))
                    self._send_json({"ok": bool(outcome.get("ok", True)), "type": "work_task", **{k: v for k, v in outcome.items() if k in ("report", "status", "steps", "jobs", "taskId", "verified")}})
                except Exception as exc:
                    append_thread_log(thread_id, "command_error", command=cmd, error=type(exc).__name__)
                    self._send_json({"ok": False, "type": "work_task", "error": str(exc)}, 500)
                return
            if cmd["type"] in ("send_email", "send_whatsapp", "phone_call"):
                from core import policy as _pol
                if cmd["type"] == "send_email":
                    verdict = _pol.screen_action("send_email", {"to": cmd.get("to"), "subject": cmd.get("subject"), "body": cmd.get("body")})
                    card = cards_mod.emit_email_card(to_addr=str(cmd.get("to") or ""), subject=str(cmd.get("subject") or ""), body=str(cmd.get("body") or ""))
                    _note = "Approve the card in the HUD (POST /cards/approve) to send; nothing has been sent yet."
                elif cmd["type"] == "phone_call":
                    from core import twilio_calling as _tw_d
                    _ok_t, _target = _tw_d.validate_call_target(str(cmd.get("to") or ""))
                    if not _ok_t:
                        self._send_json({"ok": False, "type": "phone_call", "status": "refused", "error": _target}, 400)
                        return
                    verdict = _pol.screen_action("phone_call", {"to": _target, "message": cmd.get("message")})
                    card = cards_mod.emit_phone_call_card(to=_target, message=str(cmd.get("message") or ""))
                    _note = "Approve the card in the HUD (POST /cards/approve) to dial; nothing has been dialled yet."
                else:
                    verdict = _pol.screen_action("send_whatsapp", {"to": cmd.get("to"), "message": cmd.get("message")})
                    card = cards_mod.emit_whatsapp_card(contact=str(cmd.get("to") or ""), message=str(cmd.get("message") or ""))
                    _note = "Approve the card in the HUD (POST /cards/approve) to send; nothing has been sent yet."
                append_thread_log(thread_id, "command_done", command=cmd, card_id=card.get("id"), policy=verdict.get("level"))
                if verdict.get("level") == "never":
                    self._send_json({"ok": False, "type": cmd["type"], "status": "refused", "error": verdict.get("reason", "blocked by policy")}, 400)
                    return
                self._send_json({"ok": True, "type": cmd["type"], "status": "waiting_approval", "cardId": card.get("id"), "note": _note})
                return
            if cmd["type"] == "set_emotion":
                _emo = _emotion_state()
                try:
                    event = _emo.set_emotion(str(cmd.get("emotion") or ""), source="user") if _emo else {}
                except ValueError as exc:
                    self._send_json({"ok": False, "type": "set_emotion", "error": str(exc)}, 400)
                    return
                append_thread_log(thread_id, "command_done", command=cmd, emotion=event.get("emotion"))
                self._send_json({"ok": True, "type": "set_emotion", "emotion": event})
                return
            if cmd["type"] == "camera_capture":
                try:
                    from core import vision as _vis
                    desc = _vis.describe_camera_frame(str(cmd.get("question") or ""))
                except Exception as exc:
                    desc = str(exc)
                append_thread_log(thread_id, "command_done", command=cmd)
                self._send_json({"ok": True, "type": "camera_capture", "description": desc})
                return
            if cmd["type"] == "pc_context":
                try:
                    from core.pc_context import PCContext
                    pc = PCContext(get_agent_context().get("config") or {})
                    pc.scan()
                    self._send_json({"ok": True, "type": "pc_context", **pc.to_dict(), "summary": pc.context_summary(), "uris": pc.jinn_uris()})
                except Exception as exc:
                    self._send_json({"ok": False, "type": "pc_context", "error": str(exc)}, 500)
                return
        ctx = get_agent_context()
        mem = ctx["memory"]

        if parsed.path == "/twilio/call":
            from core import policy as _pol_c
            from core import twilio_calling as _tw_c
            _to = str(data.get("to") or "").strip()
            _msg = str(data.get("message") or "").strip()
            _ok_t, _target = _tw_c.validate_call_target(_to)
            if not _ok_t:
                self._send_json({"ok": False, "status": "refused", "error": _target}, 400)
                return
            _verdict = _pol_c.screen_action("phone_call", {"to": _target, "message": _msg})
            if _verdict.get("level") == "never":
                self._send_json({"ok": False, "status": "refused", "error": _verdict.get("reason", "blocked")}, 400)
                return
            _card = cards_mod.emit_phone_call_card(to=_target, message=_msg)
            self._send_json({"ok": True, "status": "waiting_approval", "card": _card, "cardId": _card.get("id")})
            return

        elif parsed.path == "/gmail/oauth/connect":
            from core import gmail_oauth as _goauth
            try:
                cfg_g = ctx.get("config") or {}
                if data.get("client_secrets_file"):
                    cfg_g.setdefault("gmail", {}).setdefault("oauth", {})["client_secrets_file"] = str(data["client_secrets_file"]).strip()
                tok_p = os.path.expanduser(_goauth._env_or_cfg(cfg_g, "GMAIL_OAUTH_TOKEN_FILE", "gmail.oauth.token_file", "~/.mba-jinn/gmail_token.json"))
                sec_p = os.path.expanduser(_goauth._env_or_cfg(cfg_g, "GMAIL_OAUTH_CLIENT_SECRETS", "gmail.oauth.client_secrets_file", ""))
                if os.path.isfile(tok_p):
                    _goauth.GmailOAuthClient(cfg_g)
                    self._send_json({"ok": True, "connected": True, "message": "Gmail OAuth token verified and ready!"})
                elif sec_p and os.path.isfile(sec_p):
                    def _run_oauth_consent():
                        try:
                            _goauth.GmailOAuthClient(cfg_g)
                        except Exception:
                            pass
                    threading.Thread(target=_run_oauth_consent, daemon=True).start()
                    self._send_json({
                        "ok": True,
                        "connected": False,
                        "pending": True,
                        "message": "Opened Google sign-in consent window in browser — finish sign-in and click Check Inbox.",
                    })
                else:
                    self._send_json({"ok": False, "error": _goauth.SETUP_HINT}, 400)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 400)
            return

        elif parsed.path == "/gmail/disconnect":
            from core import gmail_oauth as _goauth
            cfg_g = ctx.get("config") or {}
            tok_p = os.path.expanduser(_goauth._env_or_cfg(cfg_g, "GMAIL_OAUTH_TOKEN_FILE", "gmail.oauth.token_file", "~/.mba-jinn/gmail_token.json"))
            actions: list[str] = []
            if os.path.isfile(tok_p):
                try:
                    os.remove(tok_p)
                    actions.append("Removed local Gmail OAuth token (~/.mba-jinn/gmail_token.json).")
                except Exception as exc:
                    self._send_json({"ok": False, "error": f"Could not remove token file: {exc}"}, 500)
                    return
            cat_g = conn_mod.get_catalog("")
            gmail_acc = next((c for c in (cat_g.get("connected") or []) if c.get("slug") == "gmail"), None)
            if gmail_acc:
                via = str(gmail_acc.get("via") or "")
                aid = str(gmail_acc.get("id") or "")
                if via == "composio_mcp":
                    conn_ret = conn_mod.connect_app("gmail")
                    redir = conn_ret.get("redirectUrl") if isinstance(conn_ret, dict) else ""
                    actions.append(
                        f"Composio Consumer/MCP Gmail link detected ({gmail_acc.get('name') or 'Gmail'}). "
                        + (f"Open link to connect/switch account: {redir}" if redir else "Manage or disconnect in dashboard.composio.dev (FOR YOU / Connected Accounts).")
                    )
                    self._send_json({"ok": True, "disconnected_local": True, "redirectUrl": redir, "message": " ".join(actions)})
                    return
                if aid:
                    d_res = conn_mod.disconnect_app(aid)
                    if d_res.get("ok"):
                        actions.append(f"Disconnected Gmail account ({aid}).")
            conn_mod._invalidate_composio_cache()
            self._send_json({
                "ok": True,
                "message": " ".join(actions) if actions else "No active Gmail OAuth token or REST account found. You can connect a new Gmail now.",
            })
            return

        elif parsed.path in ("/v1/device-keys", "/device-keys"):
            self._send_json({
                "status": "unavailable", "success": False,
                "message": "Device-key service is not configured in this local engine."
            }, 501)
            return

        elif parsed.path == "/api/local-noop":
            self._send_json({"ok": True, "local": True})
            return

        elif parsed.path in ("/balance", "/v1/balance"):
            self._send_json({
                "status": "unavailable", "balanceUsd": None, "credits": None,
                "extraUsage": None, "usedThisPeriodUsd": None, "plan": None,
                "active": False, "message": "Billing is not configured in this local engine."
            }, 501)
            return

        elif parsed.path in ("/v1/chat/completions", "/chat/completions"):
            messages = data.get("messages", [])
            last_prompt = messages[-1].get("content", "") if messages else data.get("prompt", "")
            try:
                reply = ask_agent(last_prompt)
            except Exception as e:
                reply = f"MBA Assistant: {e}"
            self._send_json({
                "id": "chatcmpl-mba-local",
                "object": "chat.completion",
                "created": 1700000000,
                "model": "mba-copilot",
                "choices": [{
                    "index": 0,
                    "message": {"role": "assistant", "content": reply},
                    "finish_reason": "stop"
                }]
            })
            return

        elif parsed.path == "/ask":
            query = (data.get("text") or data.get("query") or data.get("message") or "").strip()
            files = data.get("files") or []
            persona_req = str(data.get("persona") or "").strip().lower()
            if persona_req:
                try:
                    mem.remember("active_character", "soulmate" if persona_req == "mira" else ("jarvis" if persona_req == "apex" else persona_req))
                except Exception:
                    pass
            image_data_url = str(data.get("imageDataUrl") or data.get("image") or "").strip()
            if not query and not image_data_url:
                self._send_json({"reply": "Kuch sawal ya hukam dein...", "status": "empty"})
                return

            try:
                from core import ba_voice_engine as bve
                before_ids = {c.get("id", "") for c in cards_mod.get_card_store().list_feed(40).get("cards", [])}
                effective_query = query or "Describe what you see in this phone camera image clearly."
                if image_data_url:
                    from core import vision as _vis_ask
                    vdesc = _vis_ask.describe_image(image_data_url, question=effective_query, config=ctx.get("config"))
                    if query and any(k in query.lower() for k in ("whatsapp", "email", "gmail", "send", "bhej", "bajo", "open", "search", "task", "note", "save")):
                        effective_query = f"[Phone Camera View]: {vdesc}\n\nUser request: {query}"
                    else:
                        raw_reply = vdesc
                        clean_reply = bve.strip_stage_tags(raw_reply) or raw_reply
                        inferred = bve.infer_emotion_from_tags(raw_reply)
                        _emo = _emotion_state()
                        self._send_json({
                            "reply": clean_reply,
                            "speechText": clean_reply,
                            "emotion": (_emo.current if _emo is not None else "calm"),
                            "emotionHint": inferred.get("tts_emotion", "neutral"),
                            "cards": [],
                            "status": "ok",
                        })
                        return
                raw_reply = str(ask_agent(effective_query, files=files) or "")
                clean_reply = bve.strip_stage_tags(raw_reply) or raw_reply
                inferred = bve.infer_emotion_from_tags(raw_reply)
                _emo = _emotion_state()
                if _emo is not None and _emo.auto:
                    try:
                        if inferred.get("ui_emotion") and inferred["ui_emotion"] != "calm":
                            _emo.set_emotion(inferred["ui_emotion"], source="reply")
                        else:
                            _emo.derive(task_state="idle", voice_state="speaking")
                    except Exception:
                        pass
                try:
                    from agent_api import format_quiet_speech_summary
                    spoken_reply = format_quiet_speech_summary(raw_reply, steps=1, ok=True) or raw_reply
                except Exception:
                    spoken_reply = raw_reply
                cur_cards = cards_mod.get_card_store().list_feed(12).get("cards", [])
                new_cards = [c for c in cur_cards if c.get("id") and c.get("id") not in before_ids]
                self._send_json({
                    "reply": clean_reply,
                    "speechText": spoken_reply,
                    "emotion": (_emo.current if _emo is not None else inferred.get("ui_emotion", "calm")),
                    "emotionHint": inferred.get("tts_emotion", "neutral"),
                    "emotionTag": inferred.get("tag", ""),
                    "cards": new_cards,
                    "status": "ok",
                })
            except Exception as e:
                self._send_json({"reply": f"Error: {e}", "status": "error"}, code=500)

        # --- DIRECT WORK TASK, CONCURRENT TASKS, APPROVAL & STOP ROUTES ---
        elif parsed.path == "/work/task":
            task_id = data.get("task") or "task-direct"
            text = (data.get("text") or "").strip()
            try:
                from core.hinglish_norm import romanize_hinglish
                text = romanize_hinglish(text)
            except Exception:
                pass
            async_mode = bool(data.get("async"))
            pilot_mode = str(data.get("mode") or "").strip().lower().replace("-", "_")
            target_app = str(data.get("targetApp") or data.get("target_app") or "").strip()
            if not text:
                self._send_json({
                    "ok": False,
                    "task": task_id,
                    "status": "failed",
                    "error_kind": "bad_request",
                    "report": "No task was provided; nothing was run."
                }, code=400)
                return
            try:
                cards_mod.get_card_store().set_brain_state("thinking", f"PROCESSING · {text[:42]}")
                wants_pilot = bool(data.get("pilot")) or pilot_mode == "dry_run" or (
                    pilot_mode in ("background", "drive")
                    and (bool(target_app) or bool(re.search(r"\b(click|double[\s_-]*click|right[\s_-]*click|scroll|drag|type\b|press\s+|element|#\d+|screen\s+pe|button|show\s+(?:the\s+)?numbers|hide\s+(?:the\s+)?numbers|numbers\s+(?:dikhao|chupao|hatao))\b", text.lower())))
                )
                if not async_mode and not wants_pilot and not pilot_mode and (ask_agent is not _ORIG_ASK_AGENT or run_autonomous_work_task is None):
                    report = str(ask_agent(text) or "").strip()
                    outcome = {"ok": True, "report": report, "steps": 1, "jobs": ["ask_agent"]}
                elif wants_pilot and run_pilot_task is not None:
                    outcome = run_pilot_task(text, mode=pilot_mode, target_app=target_app, async_mode=async_mode)
                else:
                    outcome = run_autonomous_work_task(text, async_mode=async_mode)
                if async_mode:
                    self._send_json(outcome)
                    return
                report = str(outcome.get("report") or "").strip()
                if not report:
                    cards_mod.get_card_store().set_brain_state("error", "EMPTY RESULT")
                    self._send_json({
                        "ok": False,
                        "task": task_id,
                        "status": "failed",
                        "error_kind": "empty_result",
                        "report": "The agent returned no result; task completion was not confirmed."
                    }, code=502)
                    return
                st_cur = cards_mod.get_card_store().get_brain_state().get("state")
                if st_cur == "thinking":
                    cards_mod.get_card_store().set_brain_state(
                        "done" if outcome.get("ok", True) else "error",
                        "DONE · READY" if outcome.get("ok", True) else "CHECK RESULT",
                    )
                from core import ba_voice_engine as bve
                clean_report = bve.strip_stage_tags(report) or report
                try:
                    from agent_api import format_quiet_speech_summary
                    spoken_report = format_quiet_speech_summary(
                        report,
                        steps=int(outcome.get("steps") or 1),
                        ok=bool(outcome.get("ok", True)),
                    ) or report
                except Exception:
                    spoken_report = report
                self._send_json({
                    "ok": bool(outcome.get("ok", True)),
                    "task": outcome.get("taskId") or task_id,
                    "joined": False,
                    "status": outcome.get("status") or "completed",
                    "report": clean_report,
                    "speechText": spoken_report,
                    "verified": outcome.get("verified", False),
                    "escalated": outcome.get("escalated", False),
                    "steps": outcome.get("steps", 1),
                    "jobs": outcome.get("jobs", []),
                    "cards": outcome.get("cards", []),
                    "clocks": outcome.get("clocks", {}),
                    **({"numbers": outcome.get("numbers")} if isinstance(outcome.get("numbers"), list) else {}),
                })
            except Exception as e:
                cards_mod.get_card_store().set_brain_state("error", "INTERNAL ERROR")
                self._send_json({
                    "ok": False,
                    "task": task_id,
                    "status": "failed",
                    "error_kind": "task_failed",
                    "report": "The task failed due to an internal error.",
                    "error": type(e).__name__
                }, code=500)

        elif parsed.path in ("/work/approval", "/pilot/confirm"):
            tid = str(data.get("taskId") or "").strip()
            aid = str(data.get("approvalId") or "").strip()
            approved = bool(data.get("approved"))
            ok = policy_mod.get_pilot_manager().answer_approval(tid, aid, approved)
            self._send_json({"ok": ok}, code=200 if ok else 409)

        elif parsed.path in ("/work/stop", "/pilot/stop"):
            from core import killswitch as ks_mod
            from core import hands as hands_mod
            tid = str(data.get("taskId") or "").strip() or None
            stopped = policy_mod.get_pilot_manager().stop_task(tid)
            if tid is None:
                ks_mod.get_killswitch().trigger("stop", "Stopped from HUD")
                hands_mod.release_all()
            self._send_json({"ok": True, "stopped": True, "tasks": stopped})

        elif parsed.path == "/pilot/mode":
            mgr = policy_mod.get_pilot_manager()
            mode_val = data.get("mode") if "mode" in data else None
            tgt_val = data.get("targetApp") if "targetApp" in data else data.get("target_app")
            out = mgr.set_pilot_mode(mode=mode_val, target_app=tgt_val)
            self._send_json({"ok": True, **out})

        elif parsed.path == "/pilot/run":
            text = str(data.get("text") or data.get("task") or "").strip()
            if not text:
                self._send_json({"ok": False, "error": "Task text is required."}, code=400)
                return
            mode_val = str(data.get("mode") or "").strip().lower().replace("-", "_")
            tgt_val = str(data.get("targetApp") or data.get("target_app") or "").strip()
            async_m = bool(data.get("async", True))
            policy_mod.get_pilot_manager().note_hud_poll()
            if run_pilot_task is None:
                self._send_json({"ok": False, "error": "Desktop Pilot unavailable."}, code=503)
                return
            out = run_pilot_task(text, mode=mode_val, target_app=tgt_val, async_mode=async_m)
            self._send_json(out, code=200 if out.get("ok", True) else 400)

        elif parsed.path == "/pilot/killswitch":
            from core import killswitch as ks_mod
            ks = ks_mod.get_killswitch()
            act = str(data.get("action") or "stop").strip().lower()
            if act == "reset":
                ks.reset()
            else:
                ks.trigger("escape", str(data.get("reason") or "Stopped by user"))
            self._send_json({"ok": True, "stopped": ks.stopped, "reason": ks.reason})

        elif parsed.path == "/abilities/toggle":
            name = str(data.get("id") or data.get("name") or "").strip()
            enabled = bool(data.get("enabled", True))
            self._send_json(abilities_mod.set_ability_enabled(name, enabled))

        elif parsed.path == "/integrations/connect":
            tk = str(data.get("toolkit") or "").strip()
            creds = data.get("credentials") if isinstance(data.get("credentials"), dict) else None
            self._send_json(conn_mod.connect_app(tk, credentials=creds))

        elif parsed.path == "/integrations/disconnect":
            aid = str(data.get("accountId") or "").strip()
            self._send_json(conn_mod.disconnect_app(aid))

        elif parsed.path == "/integrations/skills":
            tk = str(data.get("toolkit") or "").strip()
            sk = str(data.get("skill") or "").strip()
            enabled = bool(data.get("enabled", True))
            self._send_json(conn_mod.set_toolkit_skill(tk, sk, enabled))

        elif parsed.path == "/integrations/act":
            act_name = str(data.get("action") or "").strip()
            if abilities_mod.is_ability_disabled(act_name):
                self._send_json({"ok": False, "error": f"ABILITY_DISABLED: '{act_name}' is switched off."}, code=403)
                return
            act_args = data.get("args") if isinstance(data.get("args"), dict) else {}
            self._send_json(conn_mod.dispatch(act_name, act_args, llm=ctx.get("llm")))

        elif parsed.path == "/composio/key":
            key = str(data.get("apiKey") or data.get("token") or "").strip()
            conn_mod.set_composio_api_key(key)
            self._send_json({"ok": True, "configured": bool(conn_mod.get_composio_api_key() or conn_mod.get_composio_mcp_url())})

        elif parsed.path == "/composio/mcp":
            mcp_url = str(data.get("mcpUrl") or data.get("url") or "").strip()
            self._send_json(conn_mod.set_composio_mcp_url(mcp_url))

        elif parsed.path == "/agents/create":
            self._send_json(agents_mod.create_or_update_agent(data))

        elif parsed.path == "/agents/spawn_preset":
            pid = str(data.get("preset_id") or data.get("preset") or "").strip()
            custom_name = str(data.get("name") or "").strip() or None
            self._send_json(agents_mod.create_agent_from_preset(pid, name=custom_name))

        elif parsed.path == "/agents/delete":
            aid = str(data.get("id") or data.get("agentId") or "").strip()
            del_prof = bool(data.get("deleteProfile"))
            self._send_json(agents_mod.delete_agent(aid, delete_profile=del_prof))

        elif parsed.path == "/agents/login":
            aid = str(data.get("id") or data.get("agentId") or "").strip()
            url = str(data.get("url") or "").strip()
            ag = agents_mod.get_agent(aid)
            if not ag:
                self._send_json({"ok": False, "error": "Agent not found"}, code=404)
            else:
                self._send_json(browser_pool.open_login_browser(ag, url))

        elif parsed.path == "/agents/assign":
            aid = str(data.get("id") or data.get("agentId") or "").strip()
            task = str(data.get("task") or data.get("text") or "").strip()
            async_mode = data.get("async", True) is not False
            self._send_json(agents_mod.run_agent_task(aid, task, config=ctx["config"], mem=mem, async_mode=async_mode))

        elif parsed.path == "/agents/workflow":
            aid = str(data.get("id") or data.get("agentId") or "").strip()
            wf = data.get("workflow") if isinstance(data.get("workflow"), dict) else data
            async_mode = data.get("async", True) is not False
            self._send_json(agents_mod.run_agent_workflow(aid, wf, config=ctx["config"], mem=mem, async_mode=async_mode))

        elif parsed.path == "/agents/stop":
            aid = str(data.get("id") or data.get("agentId") or "").strip() or None
            close_br = data.get("closeBrowser", True) is not False
            self._send_json(agents_mod.stop_agent(aid, close_browser=close_br))

        elif parsed.path == "/agents/schedule":
            aid = str(data.get("id") or data.get("agentId") or "").strip()
            jname = str(data.get("name") or "").strip()
            spec = str(data.get("spec") or "1h").strip()
            wf_or_task = data.get("workflow") if isinstance(data.get("workflow"), dict) else (
                {"target": data.get("target"), "source": data.get("source") or "", "topic": data.get("topic") or "", "target_url": data.get("target_url") or "", "publish": bool(data.get("publish", False))}
                if data.get("target") and data.get("target") != "custom"
                else str(data.get("task") or "")
            )
            self._send_json(agents_mod.schedule_agent_job(ctx["config"], aid, jname, spec, wf_or_task))

        elif parsed.path == "/agents/schedule/delete":
            jid = int(data.get("jobId") or 0)
            self._send_json(agents_mod.delete_agent_job(ctx["config"], jid))

        elif parsed.path == "/media/download":
            src = str(data.get("source") or data.get("url") or "").strip()
            aid = str(data.get("agentId") or "").strip()
            self._send_json(media_fetcher.download_media(src, agent_id=aid))

        elif parsed.path == "/meta/app":
            self._send_json(meta_hub.set_meta_app_config(
                str(data.get("appId") or ""),
                str(data.get("appSecret") or ""),
                str(data.get("clientToken") or ""),
                str(data.get("redirectUri") or meta_hub.DEFAULT_REDIRECT),
            ))

        elif parsed.path == "/meta/import-token":
            self._send_json(meta_hub.import_user_token(
                str(data.get("userToken") or data.get("token") or ""),
                exchange_long_lived=data.get("exchangeLongLived", True) is not False,
            ))

        elif parsed.path == "/meta/device/start":
            self._send_json(meta_hub.device_login_start())

        elif parsed.path == "/meta/device/poll":
            self._send_json(meta_hub.device_login_poll(str(data.get("code") or "")))

        elif parsed.path == "/meta/pages/add":
            self._send_json(meta_hub.add_page_manual(
                str(data.get("pageId") or ""),
                str(data.get("pageToken") or data.get("accessToken") or ""),
                name=str(data.get("name") or ""),
                source_folder=str(data.get("sourceFolder") or ""),
                seo_niche=str(data.get("seoNiche") or ""),
                agent_id=str(data.get("agentId") or ""),
                verify=data.get("verify", True) is not False,
            ))

        elif parsed.path == "/meta/pages/update":
            self._send_json(meta_hub.update_page_meta(str(data.get("pageId") or ""), data))

        elif parsed.path == "/meta/pages/delete":
            self._send_json(meta_hub.delete_page(str(data.get("pageId") or "")))

        elif parsed.path == "/meta/publish":
            raw_pids = data.get("pageIds") or data.get("pageId") or ["all"]
            pids = [x.strip() for x in str(raw_pids).split(",") if x.strip()] if not isinstance(raw_pids, list) else raw_pids
            self._send_json(meta_hub.bulk_publish(
                pids,
                media_source=str(data.get("mediaSource") or data.get("source") or ""),
                kind=str(data.get("kind") or "auto"),
                topic=str(data.get("topic") or ""),
                base_caption=str(data.get("caption") or ""),
                seo_mode=data.get("seoMode", True) is not False,
                is_reel=data.get("isReel", True) is not False,
                stagger_minutes=int(data.get("staggerMinutes") or 0),
                pacing_sec=float(data.get("pacingSec") or 2.0),
                publish=bool(data.get("publish", False)),
                llm=ctx.get("llm"),
            ))

        elif parsed.path == "/seo/generate":
            self._send_json(seo_engine.generate_seo_pack(
                topic=str(data.get("topic") or ""),
                platform=str(data.get("platform") or "youtube"),
                niche=str(data.get("niche") or ""),
                language=str(data.get("language") or "en"),
                page_name=str(data.get("pageName") or ""),
                llm=ctx.get("llm"),
            ))

        elif parsed.path == "/agents/bulk-import":
            src = str(data.get("source") or "text").strip().lower()
            plat = str(data.get("platform") or "gmail").strip().lower()
            ua = str(data.get("userAgentPreset") or "rotate").strip()
            fld = str(data.get("workspaceFolder") or "").strip()
            if src == "ba_studio":
                self._send_json(ix_and_adb.bulk_import_ba_studio(
                    str(data.get("studioDir") or str(ix_and_adb.DEFAULT_BA_STUDIO_DIR)),
                    platform=plat,
                    user_agent_preset=ua,
                    workspace_folder=fld,
                ))
            elif src == "ixbrowser":
                self._send_json(ix_and_adb.import_ixbrowser_profiles(
                    api_url=str(data.get("apiUrl") or "http://127.0.0.1:53200"),
                    platform=plat,
                    user_agent_preset=ua if ua != "rotate" else "win_chrome",
                    workspace_folder=fld,
                ))
            else:
                self._send_json(ix_and_adb.bulk_import_text(
                    str(data.get("rawLines") or data.get("text") or ""),
                    platform=plat,
                    user_agent_preset=ua,
                    workspace_folder=fld,
                    default_proxy=str(data.get("defaultProxy") or ""),
                    role=str(data.get("role") or ""),
                ))

        elif parsed.path == "/agents/bulk-run":
            raw_ids = data.get("agentIds") or ["all"]
            ids = [x.strip() for x in str(raw_ids).split(",") if x.strip()] if not isinstance(raw_ids, list) else raw_ids
            self._send_json(ix_and_adb.bulk_run_campaign(
                ids,
                platform=str(data.get("platform") or "youtube"),
                source=str(data.get("source") or ""),
                topic=str(data.get("topic") or ""),
                target_url=str(data.get("targetUrl") or ""),
                publish=bool(data.get("publish", False)),
                pacing_sec=float(data.get("pacingSec") or 12.0),
                config=ctx["config"],
                mem=mem,
            ))

        elif parsed.path == "/ixbrowser/open":
            self._send_json(ix_and_adb.ix_open_profile(int(data.get("profileId") or 0), str(data.get("apiUrl") or "http://127.0.0.1:53200")))

        elif parsed.path == "/ixbrowser/close":
            self._send_json(ix_and_adb.ix_close_profile(int(data.get("profileId") or 0), str(data.get("apiUrl") or "http://127.0.0.1:53200")))

        elif parsed.path == "/adb/action":
            self._send_json(ix_and_adb.adb_action(
                str(data.get("action") or "list"),
                serial=str(data.get("serial") or ""),
                x=int(data.get("x") or 0),
                y=int(data.get("y") or 0),
                x2=int(data.get("x2") or 0),
                y2=int(data.get("y2") or 0),
                text=str(data.get("text") or ""),
                package=str(data.get("package") or ""),
            ))

        elif parsed.path == "/memory/sync":
            try:
                self._send_json(sync_electron_memory(data))
            except Exception as e:
                self._send_json({"ok": False, "error": str(e)}, code=500)

        elif parsed.path == "/memory/digest":
            try:
                res = run_memory_digest(
                    str(data.get("system") or ""),
                    str(data.get("user") or ""),
                    int(data.get("maxOutputTokens") or 900),
                )
                self._send_json(res, code=200 if res.get("ok") else 503)
            except Exception as e:
                self._send_json({"ok": False, "error": str(e)}, code=500)

        elif parsed.path == "/mcp/add":
            mgr = get_mcp_manager()
            if data.get("preset"):
                self._send_json(mgr.add_preset(str(data["preset"]), extra_args=data.get("extra_args")))
            else:
                self._send_json(mgr.add_server(data))

        elif parsed.path == "/mcp/remove":
            mgr = get_mcp_manager()
            self._send_json(mgr.remove_server(str(data.get("name") or "")))

        elif parsed.path == "/mcp/test":
            mgr = get_mcp_manager()
            self._send_json(mgr.test_server(data.get("name") or data))

        elif parsed.path == "/mcp/call":
            tname = str(data.get("tool") or "")
            if abilities_mod.is_ability_disabled(tname):
                self._send_json({"ok": False, "error": f"ABILITY_DISABLED: '{tname}' is switched off in Settings -> Abilities."})
                return
            mgr = get_mcp_manager()
            self._send_json(mgr.call_tool(
                str(data.get("server") or ""),
                tname,
                data.get("arguments") or {},
            ))

        elif parsed.path == "/vault/save":
            self._send_json(site_vault.save_credential(
                str(data.get("site") or ""),
                str(data.get("username") or ""),
                str(data.get("password") or ""),
                str(data.get("url") or ""),
                agent_id=str(data.get("agentId") or data.get("id") or ""),
                totp_seed=str(data.get("totpSeed") or data.get("totp_seed") or ""),
            ))

        elif parsed.path == "/vault/delete":
            self._send_json(site_vault.delete_credential(
                str(data.get("site") or ""),
                agent_id=str(data.get("agentId") or data.get("id") or ""),
            ))

        elif parsed.path == "/whatsapp/incoming":
            from core import whatsapp as wa_mod
            sender = str(data.get("from") or "").strip()
            body = str(data.get("body") or "").strip()
            if not sender or not body:
                self._send_json({"ok": False, "error": "from and body required"}, 400)
                return
            try:
                ap_cfg = wa_mod.get_whatsapp_autopilot_config()
                persona = str(ap_cfg.get("persona_prompt") or ap_cfg.get("persona_rules") or "").strip()
                in_prompt = (
                    f"WhatsApp incoming message from '{sender}': {body}\n"
                    f"Reply style: {persona}\n"
                    "Respond naturally in 1-2 short sentences."
                ) if persona else body
                reply = ask_agent(in_prompt)
                requests.post(
                    f"{WHATSAPP_BRIDGE_URL}/send",
                    json={"to": sender, "message": str(reply or "...")[:3500]},
                    timeout=8.0,
                )
                self._send_json({"ok": True, "reply": reply})
            except Exception as e:
                self._send_json({"ok": False, "error": str(e)}, 500)

        # --- DUCKDUCKGO FREE WEB SEARCH FALLBACK ---
        elif parsed.path == "/search":
            query = data.get("query") or data.get("text") or ""
            if not query:
                self._send_json({"ok": False, "error": "No query provided"}, 400)
                return
            try:
                from core.actions import run_web_search
                res = run_web_search({"query": query}, dry_run=False)
                self._send_json(res)
            except Exception as e:
                self._send_json({"ok": False, "error": str(e)}, 500)

        # --- COMPUTER USE / SCREEN VISION & SMART CLICK ---
        elif parsed.path == "/computer/click":
            target = data.get("target") or data.get("description") or ""
            try:
                if data.get("coords") is not None:
                    self._send_json({"ok": False, "error": "Raw coordinate clicks disabled; request a visible target preview instead."}, 400)
                elif target:
                    from core.vision import smart_click
                    res = smart_click(
                        target, config=ctx.get("config", {}),
                        confirmed=data.get("confirmed") is True,
                    )
                    self._send_json({"ok": True, "result": res})
                else:
                    self._send_json({"ok": False, "error": "No target provided."}, 400)
            except Exception as e:
                self._send_json({"ok": False, "error": str(e)}, 400)

        elif parsed.path == "/computer/type":
            text = data.get("text") or ""
            try:
                from core import hands
                res = hands.type_text(text, ctx.get("config", {}))
                self._send_json({"ok": True, "result": res})
            except Exception as e:
                self._send_json({"ok": False, "error": str(e)})

        elif parsed.path == "/computer/screenshot":
            try:
                from core.actions import run_screenshot
                res = run_screenshot({}, dry_run=False)
                self._send_json({"ok": True, "result": res})
            except Exception as e:
                self._send_json({"ok": False, "error": str(e)})

        elif parsed.path == "/desktop/click_and_type":
            try:
                tgt = str(data.get("target") or "search").strip()
                txt = str(data.get("text") or "")
                app_h = str(data.get("app") or "").strip()
                sub = bool(data.get("submit"))
                res = desktop_skills.click_and_type(tgt, txt, app=app_h, submit=sub, config=ctx.get("config", {}))
                self._send_json(res)
            except Exception as e:
                self._send_json({"ok": False, "error": str(e)}, code=500)

        elif parsed.path == "/desktop/inspect":
            try:
                app_h = str(data.get("app") or data.get("target") or "").strip()
                inc_ocr = bool(data.get("include_ocr", True))
                res = desktop_skills.inspect_screen_ui(app=app_h, include_ocr=inc_ocr)
                self._send_json(res)
            except Exception as e:
                self._send_json({"ok": False, "error": str(e)}, code=500)

        elif parsed.path == "/jarvis/browser/open":
            try:
                raw_u = str(data.get("url") or "whatsapp").strip()
                pop_v = bool(data.get("popOut")) if "popOut" in data else None
                out = jarvis_workspace.open_url(raw_u, pop_out=pop_v)
                self._send_json(out)
            except Exception as e:
                self._send_json({"ok": False, "error": str(e)}, code=500)

        elif parsed.path == "/jarvis/browser/click":
            try:
                if data.get("xNorm") is not None and data.get("yNorm") is not None:
                    ag = jarvis_workspace.agent_spec()
                    res = browser_pool.call_tool(
                        ag,
                        "web_click_xy",
                        {
                            "xNorm": float(data["xNorm"]),
                            "yNorm": float(data["yNorm"]),
                            "button": str(data.get("button") or "left"),
                            "dblclick": bool(data.get("dblclick")),
                            "label": str(data.get("label") or ""),
                        },
                        timeout=20.0,
                    )
                    out = {"ok": bool(res.get("ok")), "result": res.get("result"), "frame": jarvis_workspace.get_state(refresh=False)}
                else:
                    out = jarvis_workspace.click(str(data.get("target") or ""))
                self._send_json(out)
            except Exception as e:
                self._send_json({"ok": False, "error": str(e)}, code=500)

        elif parsed.path == "/jarvis/browser/type":
            try:
                out = jarvis_workspace.type_text(
                    str(data.get("text") or ""),
                    target=str(data.get("target") or ""),
                    press_enter=bool(data.get("pressEnter")),
                    clear_first=bool(data.get("clearFirst")),
                )
                self._send_json(out)
            except Exception as e:
                self._send_json({"ok": False, "error": str(e)}, code=500)

        elif parsed.path == "/jarvis/browser/act":
            try:
                act = str(data.get("action") or "").strip().lower()
                if act == "stop":
                    stopped = browser_pool.close_browser(jarvis_workspace.AGENT_ID)
                    self._send_json({"ok": True, "stopped": stopped})
                    return
                ag = jarvis_workspace.agent_spec()
                if act in ("scroll_down", "scroll_up"):
                    res = browser_pool.call_tool(ag, "web_scroll", {"direction": "down" if act == "scroll_down" else "up", "amount": int(data.get("amount") or 520)}, timeout=20.0)
                elif act == "press":
                    res = browser_pool.call_tool(ag, "web_press", {"key": str(data.get("key") or "Enter")}, timeout=15.0)
                elif act == "reload":
                    res = browser_pool.call_tool(ag, "web_press", {"key": "F5"}, timeout=20.0)
                elif act == "back":
                    res = browser_pool.call_tool(ag, "web_press", {"key": "Alt+ArrowLeft"}, timeout=20.0)
                elif act == "wa_status":
                    res = browser_pool.call_tool(ag, "web_wa_status", {}, timeout=12.0)
                elif act == "gmail_inbox":
                    out_g = jarvis_workspace.gmail_check_inbox(str(data.get("query") or ""))
                    self._send_json({"ok": bool(out_g.get("ok")), "result": out_g.get("result"), "frame": jarvis_workspace.get_state(refresh=False)})
                    return
                elif act == "gmail_compose":
                    out_g = jarvis_workspace.gmail_compose_and_send(str(data.get("to") or ""), str(data.get("subject") or ""), str(data.get("body") or ""), auto_send=bool(data.get("send")))
                    self._send_json({"ok": bool(out_g.get("ok")), "result": out_g.get("result"), "frame": jarvis_workspace.get_state(refresh=False)})
                    return
                else:
                    res = browser_pool.call_tool(ag, "web_snapshot", {}, timeout=15.0)
                fr = jarvis_workspace.get_state(refresh=False)
                self._send_json({"ok": bool(res.get("ok")), "result": res.get("result"), "frame": fr})
            except Exception as e:
                self._send_json({"ok": False, "error": str(e)}, code=500)

        elif parsed.path == "/import-files":
            files = data.get("files") or []
            if files:
                import json as _json
                mem.remember("last_imported_files", _json.dumps(files, ensure_ascii=False))
            self._send_json({"status": "ok", "count": len(files)})

        # --- ACTIVITY TRACKER — Har kaam ka record brain mein ---
        elif parsed.path == "/activity":
            act_type = data.get("type", "UNKNOWN")
            detail = data.get("detail", "")
            ts = data.get("ts", "")
            ctx2 = get_agent_context()
            mem2 = ctx2["memory"]
            # Store last 500 activities as rolling KV log
            try:
                import json as _json
                raw = mem2.recall("activity_log") or "[]"
                try:
                    log_list = _json.loads(raw)
                except Exception:
                    log_list = []
                log_list.append({"type": act_type, "detail": detail, "ts": ts})
                # Keep last 500
                log_list = log_list[-500:]
                mem2.remember("activity_log", _json.dumps(log_list, ensure_ascii=False))
                # Also store latest per type for quick recall
                mem2.remember(f"last_{str(act_type).lower()}", f"{detail} (at {str(ts or '')[:16]})")
            except Exception as ex:
                pass
            self._send_json({"status": "recorded"})

        elif parsed.path == "/provider-key":
            provider = str(data.get("provider") or "").strip().lower()
            key = str(data.get("apiKey") or data.get("key") or "").strip()
            if not provider or not key:
                self._send_json({"ok": False, "error": "provider and apiKey are required"}, code=400)
                return
            try:
                save_provider_key(provider, key)
                get_agent_context(reload=True)
                self._send_json({"ok": True, "status": "ok", "provider": provider})
            except Exception as e:
                self._send_json({"ok": False, "status": "error", "error": str(e)}, code=500)

        elif parsed.path == "/switch-brain":
            provider = data.get("provider", "ollama")
            key = data.get("apiKey")
            model = data.get("model")
            try:
                save_cfg_provider(provider, api_key=key, model=model)
                get_agent_context(reload=True)
                settings = get_all_brain_settings()
                self._send_json({
                    "status": "ok",
                    "message": f"AI Engine switched to {provider.upper()} successfully!",
                    "settings": settings
                })
            except Exception as e:
                self._send_json({"status": "error", "error": str(e)}, code=500)

        elif parsed.path == "/assistant-settings":
            try:
                settings = save_assistant_api_settings(data or {})
                get_agent_context(reload=True)
                self._send_json({
                    "ok": True,
                    "status": "ok",
                    "message": "Assistant API keys & ERP settings saved!",
                    "settings": settings,
                })
            except Exception as e:
                self._send_json({"ok": False, "status": "error", "error": str(e)}, code=500)

        elif parsed.path == "/briefing/run":
            from core import scheduler as sched_mod
            cfg_b = (get_agent_context() or {}).get("config") or {}
            res = sched_mod.generate_daily_briefing(cfg_b, data or {})
            self._send_json(res, code=200 if res.get("ok") else 500)

        # --- SELECT CHARACTER PERSONA ---
        elif parsed.path == "/characters/select":
            char_id = data.get("character_id") or data.get("id") or "jarvis"
            mem.remember("active_character", char_id)
            self._send_json({"status": "ok", "active": char_id, "message": f"Character switched to {char_id}!"})

        # --- COMPUTER USE AUTONOMOUS AGENT ---
        elif parsed.path == "/computer-task":
            try:
                from skills.computer_use_agent import _run_agent_s_task, _hydrate_computer_env
                task_desc = str(data.get("task") or "").strip()
                if not task_desc:
                    self._send_json({"status": "error", "ok": False, "error": "task is required"}, code=400)
                    return
                if not bool(data.get("confirmed", False)):
                    self._send_json({
                        "status": "confirm_required",
                        "ok": False,
                        "requires_confirmation": True,
                        "message": f"Computer-use desktop task requires explicit confirmation: '{task_desc}'. Resend with confirmed=true.",
                    }, code=403)
                    return
                _hydrate_computer_env()
                max_s = int(data.get("max_steps", 25))
                overlay = bool(data.get("overlay", True))
                res = _run_agent_s_task(task_desc, max_steps=max_s, overlay=overlay)
                self._send_json({"status": "ok", "ok": True, "result": res})
            except Exception as ex:
                self._send_json({"status": "error", "ok": False, "error": str(ex)}, code=500)

        # --- PROFESSIONAL CODING & SOFTWARE AGENT ---
        elif parsed.path == "/code-task":
            try:
                from skills.code_pilot import _run as run_code_pilot
                res = run_code_pilot(data)
                self._send_json({"status": "ok", "result": res})
            except Exception as ex:
                self._send_json({"status": "error", "error": str(ex)}, code=500)

        # --- BA AGENT EMOTIONAL VOICE ENGINE (Streaming PCM24k + /tts WAV/MP3 Fallback) ---
        elif parsed.path == "/tts/stream":
            from core import ba_voice_engine as bve
            raw_text = str(data.get("text") or "").strip() or "Ready."
            voice = str(data.get("voice") or "").strip()
            provider = str(data.get("provider") or "auto").strip().lower()
            defer_fallback = bool(data.get("deferFallbackToClient"))
            emotion = str(data.get("emotion") or "").strip()
            try:
                rate = float(data.get("rate") or 1.0)
            except (TypeError, ValueError):
                rate = 1.0
            active_char = str(data.get("persona") or mem.recall("active_character") or "soulmate").strip().lower()

            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.end_headers()

            sent_pcm = False
            tail_fallback_text = ""
            if provider in ("auto", "ba", "ba-gemini", "gemini", "gemini-tts", "expressive"):
                for ev in bve.iter_gemini_tts_stream_events(
                    raw_text,
                    persona=active_char,
                    voice=voice,
                    emotion=emotion,
                    fast_mode=(provider != "expressive"),
                    rate=rate,
                ):
                    if ev.get("type") == "segment_failed":
                        tail_fallback_text = str(ev.get("remaining_text") or "").strip()
                        break
                    sent_pcm = True
                    line = json.dumps({
                        "type": "chunk",
                        "audio": ev["pcm_b64"],
                        "model": ev["model"],
                        "voice": ev["voice"],
                        "style": ev["style"],
                    }) + "\n"
                    try:
                        self.wfile.write(line.encode("utf-8"))
                        self.wfile.flush()
                    except OSError:
                        break
            if sent_pcm and tail_fallback_text:
                fb_tail = bve.synthesize_speech_payload(
                    tail_fallback_text,
                    persona=active_char,
                    provider="edge-tts",
                    voice=voice,
                    emotion=emotion,
                    rate=rate,
                )
                if fb_tail and fb_tail.get("audio"):
                    try:
                        self.wfile.write((json.dumps({"type": "fallback", "append": True, **fb_tail}) + "\n").encode("utf-8"))
                        self.wfile.flush()
                    except OSError:
                        pass
            elif not sent_pcm and not defer_fallback:
                fb = bve.synthesize_speech_payload(
                    raw_text,
                    persona=active_char,
                    provider=provider,
                    voice=voice,
                    emotion=emotion,
                    rate=rate,
                )
                try:
                    self.wfile.write((json.dumps({"type": "fallback", **fb}) + "\n").encode("utf-8"))
                    self.wfile.flush()
                except OSError:
                    pass
            try:
                self.wfile.write(b'{"type":"done"}\n')
                self.wfile.flush()
            except OSError:
                pass
            self.close_connection = True

        elif parsed.path == "/tts":
            from core import ba_voice_engine as bve
            raw_text = str(data.get("text") or "").strip() or "Ready."
            voice = str(data.get("voice") or "").strip()
            provider = str(data.get("provider") or "auto").strip().lower()
            defer_fallback = bool(data.get("deferFallbackToClient"))
            emotion = str(data.get("emotion") or "").strip()
            try:
                rate = float(data.get("rate") or 1.0)
            except (TypeError, ValueError):
                rate = 1.0
            active_char = str(data.get("persona") or mem.recall("active_character") or "soulmate").strip().lower()
            res = bve.synthesize_speech_payload(
                raw_text,
                persona=active_char,
                provider=provider,
                voice=voice,
                emotion=emotion,
                rate=rate,
            )
            self._send_json(res, code=200 if res.get("ok") else 500)

        elif parsed.path == "/whatsapp/call":
            from core import whatsapp as wa_mod
            contact = str(data.get("contact") or data.get("to") or "").strip()
            video = bool(data.get("video"))
            b_hint = str(data.get("browser") or "").strip()
            res = wa_mod.whatsapp_desktop_call(contact, video=video, launch_if_closed=True, browser_hint=b_hint)
            self._send_json(res, code=200 if res.get("ok") else 400)

        elif parsed.path == "/whatsapp/call/end":
            from core import whatsapp as wa_mod
            self._send_json(wa_mod.whatsapp_end_call())

        elif parsed.path == "/whatsapp/verify":
            from core import whatsapp as wa_mod
            contact = str(data.get("contact") or data.get("to") or "").strip()
            message = str(data.get("message") or "").strip()
            res = wa_mod.whatsapp_verify_message(contact=contact, message=message, launch_if_closed=True)
            self._send_json(res)

        # --- SET SYNVOICE PREFERENCE ---
        elif parsed.path == "/synvoice/set-voice":
            char_id = data.get("character", "default")
            voice_id = data.get("voice_id")
            if voice_id:
                mem.remember(f"synvoice_voice_{char_id}", str(voice_id))
            self._send_json({"status": "ok", "character": char_id, "voice_id": voice_id})

        # --- NOTES ---
        elif parsed.path == "/notes":
            text = data.get("text", "").strip()
            if not text:
                self._send_json({"error": "Note text is required"}, code=400)
                return
            note_id = mem.add_note(text)
            self._send_json({"status": "ok", "id": note_id, "notes": mem.list_notes()})

        # --- TASKS ---
        elif parsed.path == "/tasks":
            text = data.get("text", "").strip()
            if not text:
                self._send_json({"error": "Task text is required"}, code=400)
                return
            task_id = mem.add_task(text)
            self._send_json({"status": "ok", "id": task_id, "tasks": mem.list_tasks(include_done=True)})

        # --- CONTACTS ---
        elif parsed.path == "/contacts":
            name = data.get("name", "").strip()
            phone = data.get("phone", "").strip()
            role = data.get("role", "").strip()
            if not name or not phone:
                self._send_json({"error": "Name and phone are required"}, code=400)
                return
            cid = mem.add_contact(name, phone, role)
            self._send_json({"status": "ok", "id": cid, "contacts": mem.list_contacts()})

        # --- MEMORY ---
        elif parsed.path == "/memory":
            key = data.get("key", "").strip()
            val = data.get("value", "").strip()
            if not key or not val:
                self._send_json({"error": "Key and value are required"}, code=400)
                return
            mem.remember(key, val)
            self._send_json({"status": "ok", "memories": mem.list_all_kv()})

        # --- USER PROFILE ---
        elif parsed.path == "/user-profile":
            if "user_name" in data and data["user_name"]:
                mem.remember("user_name", data["user_name"])
            if "business_name" in data and data["business_name"]:
                mem.remember("business_name", data["business_name"])
            if "user_phone" in data and data["user_phone"]:
                mem.remember("user_phone", data["user_phone"])
            if "language" in data and data["language"]:
                mem.remember("language_pref", data["language"])
            if "custom_instructions" in data and data["custom_instructions"]:
                mem.remember("custom_instructions", data["custom_instructions"])
            self._send_json({"status": "ok", "message": "Profile updated in memory"})

        # --- WHATSAPP SEND ---
        elif parsed.path == "/whatsapp/send":
            chat_id = data.get("phone", "").strip()
            msg = data.get("message", "").strip()
            if not chat_id or not msg:
                self._send_json({"error": "Phone and message are required"}, code=400)
                return
            clean_num = chat_id.replace("+", "").replace("-", "").replace(" ", "")
            try:
                r = requests.post(f"{WHATSAPP_BRIDGE_URL}/send", json={"to": clean_num, "message": msg}, timeout=5)
                self._send_json(r.json(), code=r.status_code)
            except Exception as e:
                self._send_json({"error": f"WhatsApp Bridge not running: {e}"}, code=503)

        elif parsed.path == "/whatsapp/desktop/send":
            from core import whatsapp as wa_mod
            contact = str(data.get("contact") or data.get("phone") or data.get("to") or "").strip()
            msg = str(data.get("message") or "").strip()
            bh = str(data.get("browser") or "").strip()
            res = wa_mod.whatsapp_desktop_send(contact, msg, browser_hint=bh)
            self._send_json(res, code=200 if res.get("ok") else 400)

        elif parsed.path == "/whatsapp/autopilot":
            from core import whatsapp as wa_mod
            cfg_out = wa_mod.set_whatsapp_autopilot_config(data or {})
            if cfg_out.get("enabled"):
                wa_mod.start_whatsapp_autopilot_monitor(bridge_url=WHATSAPP_BRIDGE_URL)
            self._send_json({"ok": True, **cfg_out})

        elif parsed.path == "/whatsapp/autopilot/tick":
            from core import whatsapp as wa_mod
            tick_out = wa_mod.run_whatsapp_autopilot_once(bridge_url=WHATSAPP_BRIDGE_URL, force=True)
            self._send_json(tick_out)

        elif parsed.path == "/facebook/comments/read":
            from core import meta_hub
            self._send_json(meta_hub.list_post_comments(str(data.get("pageId") or ""), str(data.get("postId") or ""), int(data.get("limit") or 20)))

        elif parsed.path == "/facebook/comments/reply":
            from core import meta_hub
            self._send_json(meta_hub.reply_to_comment(str(data.get("pageId") or ""), str(data.get("commentId") or ""), str(data.get("message") or "")))

        elif parsed.path == "/facebook/comments/auto":
            from core import meta_hub
            dry = bool(data.get("dryRun", True))
            self._send_json(meta_hub.auto_reply_page_comments(str(data.get("pageId") or ""), post_id=str(data.get("postId") or ""), instructions=str(data.get("instructions") or ""), dry_run=dry, llm=ctx.get("llm")))

        elif parsed.path == "/memory/save":
            content = str(data.get("content") or data.get("text") or "").strip()
            if not content:
                self._send_json({"ok": False, "error": "content is required"}, code=400)
                return
            title = str(data.get("title") or data.get("category") or content[:60]).strip()
            mtype = str(data.get("memory_type") or "fact").strip()
            layer = str(data.get("layer") or "memory").strip()
            uri = str(data.get("uri") or "").strip()
            try:
                imp = float(data.get("importance") or 0.75)
            except (TypeError, ValueError):
                imp = 0.75
            tags = data.get("tags") if isinstance(data.get("tags"), list) else None
            entities = data.get("entities") if isinstance(data.get("entities"), list) else None
            mid = None
            if hasattr(mem, "add_memory"):
                mid = mem.add_memory(
                    content,
                    memory_type=mtype,
                    layer=layer,
                    title=title,
                    uri=uri,
                    importance=imp,
                    tags=tags,
                    entities=entities,
                )
            elif hasattr(mem, "remember"):
                mem.remember(title[:64] or "user_note", content)
            if data.get("key"):
                mem.remember(str(data["key"]).strip(), content)
            try:
                _mirror_fact_to_file_memory(f"{title}: {content}"[:220])
            except Exception:
                pass
            self._send_json({"ok": True, "id": mid, "uri": uri, "title": title})

        elif parsed.path == "/memory/commit_session":
            summary = str(data.get("summary") or data.get("session_summary") or data.get("content") or "").strip()
            if not summary:
                self._send_json({"ok": False, "error": "summary is required"}, code=400)
                return
            title = str(data.get("title") or "Voice/Chat Session Summary").strip()
            try:
                mem.add_episode("session_summary", f"{title}: {summary[:400]}")
            except Exception:
                pass
            mid = None
            if hasattr(mem, "add_memory"):
                mid = mem.add_memory(
                    summary,
                    memory_type="episode",
                    layer="memory",
                    title=title,
                    uri=str(data.get("uri") or f"mba://sessions/{int(time.time())}"),
                    importance=0.82,
                    tags=["session", "cross-session"],
                )
            try:
                _mirror_fact_to_file_memory(f"Session ({title}): {summary[:180]}")
            except Exception:
                pass
            self._send_json({"ok": True, "id": mid, "title": title})

        elif parsed.path == "/obscura/install":
            from core import obscura_browser as ob
            res = ob.install_obscura(force=bool(data.get("force")))
            self._send_json(res, code=200 if res.get("ok") else 500)

        elif parsed.path == "/obscura/fetch":
            from core import obscura_browser as ob
            res = ob.fetch_page(
                str(data.get("url") or ""),
                dump=str(data.get("mode") or data.get("dump") or "markdown"),
                eval_js=str(data.get("eval_js") or ""),
                selector=str(data.get("selector") or ""),
                timeout_s=int(data.get("timeout") or 20),
                proxy=str(data.get("proxy") or ""),
                allow_private=bool(data.get("allow_private")),
            )
            self._send_json(res, code=200 if res.get("ok") else 400)

        elif parsed.path == "/obscura/scrape":
            from core import obscura_browser as ob
            res = ob.scrape_many(
                data.get("urls") or "",
                concurrency=int(data.get("concurrency") or 8),
                eval_js=str(data.get("eval_js") or ""),
                format_out=str(data.get("format") or "json"),
                timeout_s=int(data.get("timeout") or 45),
                proxy=str(data.get("proxy") or ""),
                allow_private=bool(data.get("allow_private")),
            )
            self._send_json(res, code=200 if res.get("ok") else 400)

        elif parsed.path == "/obscura/serve":
            from core import obscura_browser as ob
            act = str(data.get("action") or "start").strip().lower()
            daemon = ob.get_daemon()
            if act == "stop":
                res = daemon.stop()
            else:
                res = daemon.start(
                    port=int(data.get("port") or 9222),
                    workers=int(data.get("workers") or 2),
                    proxy=str(data.get("proxy") or ""),
                    allow_private_network=bool(data.get("allow_private")),
                )
            self._send_json(res, code=200 if res.get("ok") else 400)

        elif parsed.path == "/cards/create":
            ctype = str(data.get("actionType") or data.get("type") or "email_send").strip().lower()
            if ctype == "email_send":
                c = cards_mod.emit_email_card(
                    to_addr=str(data.get("to") or ""),
                    from_addr=str(data.get("from") or ""),
                    subject=str(data.get("subject") or ""),
                    body=str(data.get("body") or ""),
                    status="waiting_approval",
                )
            elif ctype in ("whatsapp_send", "whatsapp_call"):
                c = cards_mod.emit_whatsapp_card(
                    contact=str(data.get("contact") or ""),
                    message=str(data.get("message") or ""),
                    call_type=str(data.get("callType") or ("voice" if ctype == "whatsapp_call" else "")),
                    status="waiting_approval",
                )
            elif ctype == "social_reply":
                c = cards_mod.emit_social_card(
                    platform=str(data.get("platform") or "Facebook"),
                    target=str(data.get("target") or ""),
                    content=str(data.get("content") or ""),
                    status="waiting_approval",
                )
            elif ctype == "calendar_event":
                c = cards_mod.emit_calendar_card(
                    summary=str(data.get("summary") or ""),
                    start=str(data.get("start") or ""),
                    end=str(data.get("end") or ""),
                    description=str(data.get("description") or ""),
                    status="waiting_approval",
                )
            elif ctype == "pc_power":
                c = cards_mod.emit_power_card(power_action=str(data.get("power_action") or "sleep"))
            else:
                c = cards_mod.get_card_store().push_card(dict(data))
            self._send_json({"ok": True, "card": c})

        elif parsed.path == "/cards/approve":
            cid = str(data.get("cardId") or data.get("id") or "").strip()
            fields = data.get("fields") if isinstance(data.get("fields"), dict) else None
            res = cards_mod.approve_and_execute_card(cid, fields)
            self._send_json(res, code=200 if res.get("card") else 404)

        elif parsed.path == "/cards/reject":
            cid = str(data.get("cardId") or data.get("id") or "").strip()
            reason = str(data.get("reason") or "").strip()
            res = cards_mod.reject_card(cid, reason)
            self._send_json(res, code=200 if res.get("ok") else 404)

        elif parsed.path == "/system/control":
            act = str(data.get("action") or "").strip().lower()
            if act == "pc_power" and str(data.get("power_action") or data.get("target") or "").lower() in ("sleep", "restart", "shutdown") and not bool(data.get("confirmed")):
                card = cards_mod.emit_power_card(
                    power_action=str(data.get("power_action") or data.get("target") or "sleep"),
                    reason="Triggered from System Control Center — click Approve to proceed.",
                )
                self._send_json({"ok": False, "requiresApproval": True, "card": card, "result": "Confirmation card created."})
                return
            if act in ("close_app", "pc_power"):
                verdict = policy_mod.screen_action("desktop_action", data)
                if verdict.get("level") == "never":
                    self._send_json({"ok": False, "blocked": True, "result": verdict.get("reason")}, code=403)
                    return
            res = desktop_skills.desktop_action(data)
            self._send_json(res)

        elif parsed.path == "/remote/vision":
            import base64 as _b64
            from core import ba_voice_engine as bve, vision as _vis_rm
            img_url = str(data.get("imageDataUrl") or data.get("image") or "").strip()
            prompt = str(data.get("prompt") or data.get("question") or "").strip()
            with_audio = bool(data.get("withAudio", False))
            persona_req = str(data.get("persona") or mem.recall("active_character") or "soulmate").strip().lower()
            if not img_url:
                self._send_json({"ok": False, "error": "imageDataUrl is required."}, code=400)
                return
            try:
                desc = _vis_rm.describe_image(
                    img_url,
                    question=prompt or "Describe briefly what is in front of the user's phone camera (objects, text, people, or errors).",
                    config=ctx.get("config"),
                )
                reply = desc
                new_cards = []
                if prompt and any(k in prompt.lower() for k in ("whatsapp", "email", "gmail", "send", "bhej", "bajo", "open", "note", "save", "task")):
                    before_ids = {c.get("id", "") for c in cards_mod.get_card_store().list_feed(40).get("cards", [])}
                    reply = str(ask_agent(f"[Phone Camera]: {desc}\n\nUser request: {prompt}") or desc)
                    cur_cards = cards_mod.get_card_store().list_feed(10).get("cards", [])
                    new_cards = [c for c in cur_cards if c.get("id") and c.get("id") not in before_ids]
                clean_reply = bve.strip_stage_tags(reply) or reply
                inferred = bve.infer_emotion_from_tags(reply)
                payload_out = {
                    "ok": True,
                    "description": desc,
                    "reply": clean_reply,
                    "speechText": clean_reply,
                    "emotion": inferred.get("ui_emotion", "calm"),
                    "cards": new_cards,
                }
                if with_audio and clean_reply:
                    tts_res = bve.synthesize_speech_payload(
                        clean_reply[:650],
                        persona="soulmate" if persona_req == "mira" else persona_req,
                        emotion=inferred.get("tts_emotion", "neutral"),
                    )
                    if tts_res.get("status") == "ok" and tts_res.get("audio"):
                        payload_out["audio"] = tts_res["audio"]
                        payload_out["mime"] = tts_res.get("format") or tts_res.get("mime") or "audio/mp3"
                self._send_json(payload_out)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, code=500)

        elif parsed.path == "/remote/voice":
            from core import ba_voice_engine as bve, vision as _vis_rm
            audio_b64 = str(data.get("audioBase64") or data.get("audio") or "").strip()
            if "," in audio_b64 and audio_b64.startswith("data:"):
                audio_b64 = audio_b64.split(",", 1)[1]
            mime_t = str(data.get("mimeType") or "audio/webm").split(";")[0].strip() or "audio/webm"
            img_url = str(data.get("imageDataUrl") or "").strip()
            with_audio = bool(data.get("withAudio", True))
            persona_req = str(data.get("persona") or "").strip().lower()
            if persona_req:
                try:
                    mem.remember("active_character", "soulmate" if persona_req == "mira" else ("jarvis" if persona_req == "apex" else persona_req))
                except Exception:
                    pass
            active_char = persona_req or str(mem.recall("active_character") or "soulmate").strip().lower()
            if not audio_b64:
                self._send_json({"ok": False, "error": "audioBase64 is required."}, code=400)
                return
            try:
                transcript = _transcribe_remote_audio_b64(audio_b64, mime_t, ctx.get("config") or {})
                if not transcript:
                    self._send_json({
                        "ok": True,
                        "transcript": "",
                        "reply": "Awaz saaf sunai nahi di — thora qareeb bol kar dobara try karein.",
                        "speechText": "Awaz saaf sunai nahi di — dobara bolein.",
                        "emotion": "calm",
                        "cards": [],
                    })
                    return
                query_for_agent = transcript
                if img_url:
                    vdesc = _vis_rm.describe_image(img_url, question=transcript, config=ctx.get("config"))
                    query_for_agent = f"[Phone Camera View]: {vdesc}\n\nSpoken command: {transcript}"
                if run_autonomous_work_task is not None:
                    wres = run_autonomous_work_task(query_for_agent, allow_fast_path=True, async_mode=False)
                    raw_reply = str(wres.get("report") or wres.get("result") or "")
                    new_cards = wres.get("cards") or []
                else:
                    raw_reply = str(ask_agent(query_for_agent) or "")
                    new_cards = []
                clean_reply = bve.strip_stage_tags(raw_reply) or raw_reply
                inferred = bve.infer_emotion_from_tags(raw_reply)
                _emo = _emotion_state()
                if _emo is not None and _emo.auto:
                    try:
                        _emo.set_emotion(inferred["ui_emotion"] if inferred.get("ui_emotion") else "speaking", source="reply")
                    except Exception:
                        pass
                try:
                    from agent_api import format_quiet_speech_summary
                    spoken_reply = format_quiet_speech_summary(raw_reply, steps=1, ok=True) or clean_reply
                except Exception:
                    spoken_reply = clean_reply
                out_v = {
                    "ok": True,
                    "transcript": transcript,
                    "reply": clean_reply,
                    "speechText": spoken_reply,
                    "emotion": (_emo.current if _emo is not None else inferred.get("ui_emotion", "calm")),
                    "emotionHint": inferred.get("tts_emotion", "neutral"),
                    "cards": new_cards,
                }
                if with_audio and spoken_reply:
                    tts_res = bve.synthesize_speech_payload(
                        spoken_reply[:650],
                        persona="soulmate" if active_char == "mira" else active_char,
                        emotion=inferred.get("tts_emotion", "neutral"),
                    )
                    if tts_res.get("status") == "ok" and tts_res.get("audio"):
                        out_v["audio"] = tts_res["audio"]
                        out_v["mime"] = tts_res.get("format") or tts_res.get("mime") or "audio/mp3"
                self._send_json(out_v)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, code=500)

        else:
            self._send_json({"error": "Not found"}, code=404)

    def do_PATCH(self):
        parsed = urlparse(self.path)
        data = self._read_authorized_body()
        if data is None:
            return
        ctx = get_agent_context()
        mem = ctx["memory"]

        if parsed.path == "/tasks":
            tid = data.get("id")
            if tid:
                mem.complete_task(int(tid))
                self._send_json({"status": "ok", "tasks": mem.list_tasks(include_done=True)})
            else:
                self._send_json({"error": "Task id required"}, code=400)
        else:
            self._send_json({"error": "Not found"}, code=404)

    def do_DELETE(self):
        parsed = urlparse(self.path)
        data = self._read_authorized_body()
        if data is None:
            return
        ctx = get_agent_context()
        mem = ctx["memory"]

        if parsed.path == "/notes":
            nid = data.get("id")
            if nid:
                mem.delete_note(int(nid))
                self._send_json({"status": "ok", "notes": mem.list_notes()})
            else:
                self._send_json({"error": "Note id required"}, code=400)

        elif parsed.path == "/tasks":
            tid = data.get("id")
            if tid:
                mem.delete_task(int(tid))
                self._send_json({"status": "ok", "tasks": mem.list_tasks(include_done=True)})
            else:
                self._send_json({"error": "Task id required"}, code=400)

        elif parsed.path == "/contacts":
            cid = data.get("id")
            if cid:
                mem.delete_contact(int(cid))
                self._send_json({"status": "ok", "contacts": mem.list_contacts()})
            else:
                self._send_json({"error": "Contact id required"}, code=400)

        elif parsed.path == "/memory":
            key = data.get("key")
            if key:
                mem.forget(key)
                self._send_json({"status": "ok", "memories": mem.list_all_kv()})
            else:
                self._send_json({"error": "Key required"}, code=400)

        elif parsed.path == "/history":
            mem.clear_log()
            self._send_json({"status": "ok", "message": "History cleared"})

        else:
            self._send_json({"error": "Not found"}, code=404)

    def log_message(self, format, *args):
        # Concise logging
        try:
            print(f"[HTTP] {format % args}")
        except Exception:
            pass

def run_server():
    import threading
    env_mba = os.environ.get("MBA_VOICE_TOKEN")
    env_legacy = os.environ.get("STONIC_VOICE_TOKEN")
    if env_legacy is not None and not env_mba:
        token = env_legacy
    elif env_mba is not None:
        token = env_mba
    else:
        token = None
    if token is None:
        token_file = os.path.join(os.environ.get("APPDATA", ""), "MBACopilotPro", "session_token.txt")
        if os.path.exists(token_file):
            try:
                with open(token_file, "r", encoding="utf-8") as f:
                    token = f.read().strip()
            except Exception:
                token = None
        if not token or len(token) < 32:
            import secrets
            token = secrets.token_hex(32)
            try:
                os.makedirs(os.path.dirname(token_file), exist_ok=True)
                with open(token_file, "w", encoding="utf-8") as f:
                    f.write(token)
            except Exception:
                pass
            print(f"[Agent Server] Initialized secure session token: {token[:8]}...")
        os.environ["STONIC_VOICE_TOKEN"] = token
        os.environ["MBA_VOICE_TOKEN"] = token
    if not token or len(token) < 32:
        raise RuntimeError("A random MBA_VOICE_TOKEN/STONIC_VOICE_TOKEN (at least 32 characters) is required; server not started.")

    try:
        from core import scheduler as sched_mod
        agents_mod.register_agent_scheduler_tasks()
        sched_mod.Scheduler(get_agent_context().get("config") or {}).start()
        print("[Agent Server] Agent Workflow Scheduler active.")
    except Exception as sched_exc:
        print(f"[Agent Server] Scheduler init warning: {sched_exc}")

    def _workspace_memory_worker():
        from core.watcher import _active_window_windows, DEFAULT_EXCLUDE
        last_sig = ""
        while True:
            time.sleep(20.0)
            try:
                fg = _active_window_windows() or {}
                app_n = str(fg.get("app") or "").strip()
                ttl = str(fg.get("title") or "").strip()
                if not ttl or any(ex in ttl.lower() for ex in DEFAULT_EXCLUDE):
                    continue
                sig = f"{app_n}|{ttl}"
                if sig != last_sig:
                    last_sig = sig
                    ctx_m = get_agent_context()
                    mem_m = ctx_m["memory"]
                    mem_m.remember("last_active_window", f"[{app_n}] {ttl}"[:280])
                    mem_m.add_episode("window_focus", f"User working in {app_n}: {ttl[:180]}")
            except Exception:
                pass

    threading.Thread(target=_workspace_memory_worker, daemon=True).start()

    def _startup_prewarm_worker():
        try:
            get_agent_context()
            conn_mod.voice_context_brief()
            from core import ba_voice_engine as bve
            bve._resolve_gemini_keys()
            from core import uia_worker as uia_mod
            uia_mod.get_uia_worker().snapshot("", max_items=12)
        except Exception:
            pass

    threading.Thread(target=_startup_prewarm_worker, daemon=True).start()
    try:
        from core import killswitch as ks_mod
        if ks_mod.get_killswitch().ensure_started():
            print("[Agent Server] Global Esc×2 KillSwitch & Override Hooks active.")
    except Exception as ks_exc:
        print(f"[Agent Server] KillSwitch warning: {ks_exc}")

    try:
        from core import whatsapp as wa_mod
        wa_mod.start_whatsapp_autopilot_monitor(bridge_url=WHATSAPP_BRIDGE_URL)
        print("[Agent Server] WhatsApp Autopilot Monitor active.")
    except Exception as wa_exc:
        print(f"[Agent Server] WhatsApp Autopilot Monitor warning: {wa_exc}")

    allow_lan = os.environ.get("MBA_ALLOW_LAN", "").strip().lower() in ("1", "true", "yes")
    bind_host = "0.0.0.0" if allow_lan else "127.0.0.1"

    class _QueuedThreadingHTTPServer(ThreadingHTTPServer):
        request_queue_size = 64
        daemon_threads = True
        allow_reuse_address = True

    server = _QueuedThreadingHTTPServer((bind_host, PORT), AgentRequestHandler)
    lan = get_lan_ip()
    lan_note = f" (LAN: http://{lan}:{PORT})" if allow_lan else " (loopback-only; set MBA_ALLOW_LAN=1 for LAN)"
    print(f"[Agent Server] Running on http://{bind_host}:{PORT}{lan_note} with MBA Assistant engine")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("[Agent Server] Stopped.")

if __name__ == "__main__":
    run_server()

