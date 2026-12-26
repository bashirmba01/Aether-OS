# MBA JINN — (c) 2026 Bashir — MIT License.
"""Python client for the MBA JINN WhatsApp bridge (Node.js service).

The bridge exposes a local HTTP API (default http://127.0.0.1:8762).
See ../whatsapp-bridge/README.md for pairing and bridge setup.

Stdlib + requests only.

BAN WARNING (Phase 2): this module talks to the UNOFFICIAL whatsapp-web.js
bridge, which automates a personal WhatsApp account against WhatsApp's
terms — Meta may ban the number. It is kept ONLY as opt-in legacy
(``WHATSAPP_USE_LEGACY_BRIDGE=1``). New setups must use the official
WhatsApp Cloud API in ``core/whatsapp_cloud.py`` instead.
See ``core.whatsapp_cloud.LEGACY_BRIDGE_BAN_WARNING``.
"""

from __future__ import annotations

import requests

from .whatsapp_cloud import LEGACY_BRIDGE_BAN_WARNING  # Phase 2: legacy path warning

DEFAULT_BRIDGE_URL = "http://127.0.0.1:8762"


def _normalize_to(to: str) -> str:
    """Normalize a recipient: bare digits get "@c.us" appended."""
    s = str(to or "").strip()
    if not s:
        return ""
    if "@" not in s:
        digits = "".join(ch for ch in s if ch.isdigit())
        if digits:
            s = digits + "@c.us"
    return s


class WhatsAppClient:
    """Thin HTTP client for the MBA JINN WhatsApp bridge."""

    def __init__(self, base_url: str = DEFAULT_BRIDGE_URL):
        self.base_url = (base_url or DEFAULT_BRIDGE_URL).rstrip("/")

    def get_status(self) -> dict:
        """Return the bridge status dict. Raises RuntimeError if unreachable."""
        url = f"{self.base_url}/status"
        try:
            resp = requests.get(url, timeout=10)
            resp.raise_for_status()
            return resp.json()
        except requests.RequestException as exc:
            raise RuntimeError(
                f"WhatsApp bridge not reachable at {self.base_url}. "
                "Start it: cd whatsapp-bridge && node bridge.js"
            ) from exc

    def is_connected(self) -> bool:
        """True when the bridge reports an active WhatsApp session."""
        try:
            return bool(self.get_status().get("connected"))
        except RuntimeError:
            return False

    def send_message(self, to: str, message: str) -> dict:
        """Send a WhatsApp message via the bridge; returns parsed JSON."""
        chat_id = _normalize_to(to)
        if not chat_id:
            raise ValueError('"to" must be a non-empty phone number or JID.')
        if not message:
            raise ValueError('"message" must be a non-empty string.')
        try:
            resp = requests.post(
                f"{self.base_url}/send",
                json={"to": chat_id, "message": message},
                timeout=30,
            )
            resp.raise_for_status()
        except requests.RequestException as exc:
            raise RuntimeError(
                f"WhatsApp bridge send failed ({self.base_url}): {exc}. "
                "Message was NOT sent."
            ) from exc
        return resp.json()


# ---------------------------------------------------------------------------
# Unified Desktop WhatsApp (`WhatsApp.Root`) + Browser Web + Bridge + Autopilot
# ---------------------------------------------------------------------------

import json
import os
from pathlib import Path
import sys
import time as _time


def _autopilot_cfg_path() -> Path:
    base = Path(os.environ.get("APPDATA") or os.path.expanduser("~")) / "MBACopilotPro"
    base.mkdir(parents=True, exist_ok=True)
    return base / "whatsapp_autopilot.json"


def get_whatsapp_autopilot_config() -> dict:
    p = _autopilot_cfg_path()
    default_rule = "Reply politely in natural Roman Urdu/English as Bashir's assistant. Keep answers helpful, concise, and warm."
    default_cfg = {
        "enabled": False,
        "mode": "desktop_and_bridge",
        "persona_rules": default_rule,
        "persona_prompt": default_rule,
        "reply_groups": False,
        "allowed_contacts": [],
        "ignored_contacts": [],
        "replied_hashes": [],
    }
    if p.is_file():
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                merged = {**default_cfg, **d}
                if d.get("persona_prompt") and not d.get("persona_rules"):
                    merged["persona_rules"] = d["persona_prompt"]
                elif d.get("persona_rules") and not d.get("persona_prompt"):
                    merged["persona_prompt"] = d["persona_rules"]
                return merged
        except Exception:
            pass
    return default_cfg


def set_whatsapp_autopilot_config(
    patch: dict | None = None,
    *,
    enabled: bool | None = None,
    persona_prompt: str | None = None,
    reply_groups: bool | None = None,
    auto_contacts: list | None = None,
) -> dict:
    cfg = get_whatsapp_autopilot_config()
    if isinstance(patch, dict):
        for k in ("enabled", "mode", "persona_rules", "persona_prompt", "reply_groups", "allowed_contacts", "ignored_contacts", "replied_hashes"):
            if k in patch and patch[k] is not None:
                cfg[k] = patch[k]
    if enabled is not None:
        cfg["enabled"] = bool(enabled)
    if persona_prompt is not None and str(persona_prompt).strip():
        cfg["persona_prompt"] = str(persona_prompt).strip()
        cfg["persona_rules"] = str(persona_prompt).strip()
    if reply_groups is not None:
        cfg["reply_groups"] = bool(reply_groups)
    if isinstance(auto_contacts, list):
        cfg["allowed_contacts"] = auto_contacts
    if cfg.get("persona_prompt") and not cfg.get("persona_rules"):
        cfg["persona_rules"] = cfg["persona_prompt"]
    _autopilot_cfg_path().write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
    return {"ok": True, **cfg}


_AUTOPILOT_STATE: dict = {
    "running": False,
    "last_poll_at": 0.0,
    "replied_count": 0,
    "last_reply_to": "",
    "last_error": "",
}
_AUTOPILOT_LOCK = threading.Lock() if "threading" in globals() else __import__("threading").Lock()


def get_whatsapp_autopilot_status() -> dict:
    cfg = get_whatsapp_autopilot_config()
    with _AUTOPILOT_LOCK:
        st = dict(_AUTOPILOT_STATE)
    return {"ok": True, **cfg, "runtime": st}


def _extract_unread_candidates(read_res: dict) -> list[dict]:
    """Parse Bridge messages or WhatsApp Desktop sidebar chats for unread incoming items."""
    out: list[dict] = []
    if not isinstance(read_res, dict) or not read_res.get("ok"):
        return out
    via = str(read_res.get("via") or "")
    if via == "bridge" and isinstance(read_res.get("messages"), list):
        for m in read_res["messages"]:
            if not isinstance(m, dict):
                continue
            sender = str(m.get("from") or m.get("chatId") or m.get("sender") or "").strip()
            body = str(m.get("body") or m.get("text") or "").strip()
            if sender and body and not m.get("fromMe"):
                out.append({
                    "contact": sender,
                    "message": body,
                    "is_group": "@g.us" in sender or bool(m.get("isGroup")),
                    "via": "bridge",
                })
        return out

    import re as _re
    for item in (read_res.get("chats") or []):
        s = str(item or "").strip()
        if not s:
            continue
        low = s.lower()
        if "unread" not in low:
            continue
        parts = [p.strip() for p in _re.split(r"\s{2,}|\|", s) if p.strip()]
        name = parts[0] if parts else s.split(",")[0].strip()
        name = _re.sub(r"\b\d+\s+unread\s+messages?\b", "", name, flags=_re.I).strip(" -:,")
        snippet = " ".join(parts[1:]) if len(parts) > 1 else s
        if name and snippet:
            out.append({
                "contact": name[:60],
                "message": snippet[:400],
                "is_group": ("group" in name.lower()) or (":" in snippet and not snippet.lower().startswith(("http", "you:"))),
                "via": "whatsapp_desktop",
            })
    return out


def run_whatsapp_autopilot_once(
    *,
    ask_fn=None,
    bridge_url: str = DEFAULT_BRIDGE_URL,
    force: bool = False,
) -> dict:
    """Single safe cycle of WhatsApp Autopilot across Bridge or Desktop unread chats."""
    import hashlib
    cfg = get_whatsapp_autopilot_config()
    if not force and not cfg.get("enabled"):
        return {"ok": True, "skipped": True, "reason": "Autopilot is disabled."}

    with _AUTOPILOT_LOCK:
        _AUTOPILOT_STATE["last_poll_at"] = _time.time()
        _AUTOPILOT_STATE["last_error"] = ""

    read_res = whatsapp_desktop_read(limit=12, bridge_url=bridge_url, launch_if_closed=False)
    candidates = _extract_unread_candidates(read_res)
    if not candidates:
        return {"ok": True, "replied": 0, "checked": True, "via": read_res.get("via", "")}

    allowed = [str(c).strip().lower() for c in (cfg.get("allowed_contacts") or []) if str(c).strip()]
    ignored = [str(c).strip().lower() for c in (cfg.get("ignored_contacts") or []) if str(c).strip()]
    seen_hashes = list(cfg.get("replied_hashes") or [])
    seen_set = set(seen_hashes)
    reply_groups = bool(cfg.get("reply_groups"))
    persona = str(cfg.get("persona_prompt") or cfg.get("persona_rules") or "").strip()

    replied_items = []
    for cand in candidates[:4]:
        contact = str(cand.get("contact") or "").strip()
        msg_txt = str(cand.get("message") or "").strip()
        if not contact or not msg_txt:
            continue
        clow = contact.lower()
        if any(ig in clow for ig in ignored):
            continue
        if allowed and not any(al in clow for al in allowed):
            continue
        if cand.get("is_group") and not reply_groups:
            continue

        digest = hashlib.sha256(f"{clow}|{msg_txt[:220]}".encode("utf-8", errors="replace")).hexdigest()[:16]
        if digest in seen_set:
            continue

        prompt = (
            f"WhatsApp incoming message from '{contact}': {msg_txt}\n"
            f"Style instruction: {persona}\n"
            "Write ONLY the direct WhatsApp reply text (1-2 natural sentences, no quotes or stage tags)."
        )
        reply_txt = ""
        try:
            if callable(ask_fn):
                reply_txt = str(ask_fn(prompt) or "").strip()
            else:
                import agent_api
                js = agent_api._llm_json_draft(
                    prompt + '\nReturn JSON: {"reply": "..."}',
                    ctx=agent_api.get_agent_context(),
                )
                reply_txt = str(js.get("reply") or "").strip()
        except Exception as exc:
            with _AUTOPILOT_LOCK:
                _AUTOPILOT_STATE["last_error"] = str(exc)[:180]
            continue

        if not reply_txt:
            reply_txt = f"Assalam-o-Alaikum {contact}, aapka message mil gaya hai — thori der mein detailed jawab dete hain."

        send_res = whatsapp_desktop_send(contact, reply_txt, bridge_url=bridge_url)
        if send_res.get("ok"):
            seen_hashes.append(digest)
            seen_set.add(digest)
            replied_items.append({"contact": contact, "incoming": msg_txt[:120], "reply": reply_txt})
            with _AUTOPILOT_LOCK:
                _AUTOPILOT_STATE["replied_count"] = int(_AUTOPILOT_STATE.get("replied_count") or 0) + 1
                _AUTOPILOT_STATE["last_reply_to"] = contact
            try:
                from core import action_cards as cards_mod
                cards_mod.emit_whatsapp_card(
                    contact=contact,
                    message=reply_txt,
                    status="sent",
                    result=f"Auto-replied to '{msg_txt[:60]}'",
                )
            except Exception:
                pass
        else:
            with _AUTOPILOT_LOCK:
                _AUTOPILOT_STATE["last_error"] = str(send_res.get("error") or send_res.get("result") or "send failed")[:180]

    if replied_items:
        set_whatsapp_autopilot_config({"replied_hashes": seen_hashes[-80:]})
    return {"ok": True, "replied": len(replied_items), "items": replied_items}


def start_whatsapp_autopilot_monitor(*, bridge_url: str = DEFAULT_BRIDGE_URL, interval_s: float = 22.0) -> None:
    """Start single background daemon polling Bridge & WhatsApp Desktop when Autopilot is ON."""
    import threading
    with _AUTOPILOT_LOCK:
        if _AUTOPILOT_STATE.get("running"):
            return
        _AUTOPILOT_STATE["running"] = True

    def _loop():
        while True:
            cfg = get_whatsapp_autopilot_config()
            if cfg.get("enabled"):
                try:
                    run_whatsapp_autopilot_once(bridge_url=bridge_url, force=False)
                except Exception as exc:
                    with _AUTOPILOT_LOCK:
                        _AUTOPILOT_STATE["last_error"] = str(exc)[:180]
                _time.sleep(max(12.0, float(interval_s)))
            else:
                _time.sleep(4.0)

    threading.Thread(target=_loop, daemon=True, name="WhatsAppAutopilot").start()


_WA_DESKTOP_CACHE = {"ts": 0.0, "val": False}


def is_whatsapp_desktop_installed() -> bool:
    if os.name != "nt":
        return False
    now = _time.monotonic()
    if now - _WA_DESKTOP_CACHE["ts"] < 60.0:
        return bool(_WA_DESKTOP_CACHE["val"])
    found = False
    try:
        local_app = os.environ.get("LOCALAPPDATA") or ""
        if local_app:
            pkg_dir = Path(local_app) / "Packages"
            if pkg_dir.is_dir():
                for child in pkg_dir.iterdir():
                    if "WhatsAppDesktop" in child.name:
                        found = True
                        break
        if not found:
            from core import desktop_skills
            rc, out, _ = desktop_skills._run_ps(
                "$p = @(Get-Process | Where-Object { $_.ProcessName -match 'WhatsApp' }); if ($p.Count -gt 0) { 'RUNNING' }",
                timeout_s=3.0,
            )
            found = "RUNNING" in out
    except Exception:
        found = False
    _WA_DESKTOP_CACHE["ts"] = now
    _WA_DESKTOP_CACHE["val"] = bool(found)
    return bool(found)


def _ps_wa_uia_helpers(launch_if_closed: bool = True) -> str:
    """Shared PowerShell helpers for modern Edge WebView2 WhatsApp.Root & UWP Desktop UIA."""
    launch_block = ""
    if launch_if_closed:
        launch_block = """
if (-not $hw -or $hw -eq [IntPtr]::Zero) {
  try { Start-Process 'whatsapp:' } catch {}
  Start-Sleep -Milliseconds 700
  $hw = Find-WaHwnd
  if (-not $hw -or $hw -eq [IntPtr]::Zero) {
    try { Start-Process 'explorer.exe' 'shell:AppsFolder\\5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App' } catch {}
  }
  for ($wIdx = 0; $wIdx -lt 18 -and (-not $hw -or $hw -eq [IntPtr]::Zero); $wIdx++) {
    Start-Sleep -Milliseconds 350
    $hw = Find-WaHwnd
  }
}"""
    return f"""
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes,System.Windows.Forms
function Find-WaHwnd {{
  $p = Get-Process | Where-Object {{ $_.ProcessName -match 'WhatsApp' -and $_.MainWindowHandle -ne 0 }} | Select-Object -First 1
  if ($p -and $p.MainWindowHandle -ne 0) {{ return [IntPtr]$p.MainWindowHandle }}
  try {{
    $rootEl = [System.Windows.Automation.AutomationElement]::RootElement
    $cWin = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Window)
    foreach ($w in $rootEl.FindAll([System.Windows.Automation.TreeScope]::Children, $cWin)) {{
      $wn = ([string]$w.Current.Name).Trim()
      if ($wn -match '^WhatsApp') {{
        $nh = [IntPtr]$w.Current.NativeWindowHandle
        if ($nh -ne [IntPtr]::Zero) {{ return $nh }}
      }}
    }}
  }} catch {{}}
  return [IntPtr]::Zero
}}

function Get-WaNodeText($node) {{
  if (-not $node) {{ return '' }}
  $direct = ([string]$node.Current.Name).Trim()
  $parts = @()
  if ($direct) {{ $parts += $direct }}
  try {{
    $cTxt = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Text)
    foreach ($tx in $node.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cTxt)) {{
      $tv = ([string]$tx.Current.Name).Trim()
      if ($tv -and ($parts -notcontains $tv)) {{ $parts += $tv }}
      if ($parts.Count -ge 6) {{ break }}
    }}
  }} catch {{}}
  return (($parts -join ' ') -replace '\\s+',' ').Trim()
}}

function Focus-WaForeground([IntPtr]$hwnd) {{
  if (-not $hwnd -or $hwnd -eq [IntPtr]::Zero) {{ return }}
  [MbaWin]::AttachAndFocus($hwnd)
}}

function Send-WaUnicode([string]$txt) {{
  if (-not $txt) {{ return $true }}
  if ([MbaWin]::TypeUnicode($txt)) {{ return $true }}
  # STA thread clipboard paste fallback when UIPI/SendInput rejects
  $done = $false
  $th = [System.Threading.Thread]::new([System.Threading.ThreadStart]{{
    try {{ [System.Windows.Forms.Clipboard]::SetText($txt) }} catch {{}}
  }})
  $th.SetApartmentState([System.Threading.ApartmentState]::STA)
  $th.Start()
  $th.Join(1200) | Out-Null
  [MbaWin]::SendKeyChord(0x11, 0x56)
  return $true
}}

function Select-WaContact($el, [IntPtr]$hwnd, [string]$rec) {{
  $selected = $false
  $headerMatched = $false
  $matchedName = ''
  if (-not $el -or -not $rec) {{
    return [PSCustomObject]@{{ selected=$false; headerMatched=$false; matchedName='' }}
  }}
  $wRect = $el.Current.BoundingRectangle
  $lowRec = ($rec.ToLower() -replace '\\s+',' ').Trim()
  $cTxt = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Text)

  # Fast check: is the desired chat ALREADY open in the right-pane header? Return immediately!
  foreach ($tx in $el.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cTxt)) {{
    $tr = $tx.Current.BoundingRectangle
    if (-not $tr.IsEmpty -and $tr.Left -gt ($wRect.Left + $wRect.Width * 0.28) -and $tr.Top -lt ($wRect.Top + 150)) {{
      $hn = ([string]$tx.Current.Name).Trim()
      if ($hn -and $hn.ToLower().Contains($lowRec)) {{
        return [PSCustomObject]@{{ selected=$true; headerMatched=$true; matchedName=$hn }}
      }}
    }}
  }}

  # Focus left-pane contact Search box cleanly via DPI-aware ClickAt + SendInput Unicode (no MTA clipboard crash!)
  $focusedSearch = $false
  $cOr = New-Object System.Windows.Automation.OrCondition(
    (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Edit)),
    (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Document))
  )
  foreach ($ed in $el.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cOr)) {{
    $en = ([string]$ed.Current.Name + ' ' + [string]$ed.Current.AutomationId).ToLower()
    $r = $ed.Current.BoundingRectangle
    if ($r.IsEmpty -or $r.Width -lt 40 -or $r.Height -lt 10 -or $r.Height -gt 130) {{ continue }}
    $inLeftTop = ($r.Left -lt ($wRect.Left + $wRect.Width * 0.45) -and $r.Top -lt ($wRect.Top + 260))
    if (($en -match 'search|start a new chat|new chat|find' -and $en -notmatch 'within chat|in chat') -or $inLeftTop) {{
      Focus-WaForeground $hwnd
      [MbaWin]::ClickAt([int]($r.Left + [Math]::Min($r.Width * 0.5, 120)), [int]($r.Top + $r.Height * 0.5))
      Start-Sleep -Milliseconds 60
      try {{ $ed.SetFocus() }} catch {{}}
      $focusedSearch = $true
      break
    }}
  }}
  if (-not $focusedSearch) {{
    Focus-WaForeground $hwnd
    [MbaWin]::SendKeyChord(0x11, 0x46)
    Start-Sleep -Milliseconds 220
  }}
  Focus-WaForeground $hwnd
  [MbaWin]::SendKeyChord(0x11, 0x41)
  Start-Sleep -Milliseconds 60
  [MbaWin]::SendVirtualKey(0x08)
  Start-Sleep -Milliseconds 70
  [void](Send-WaUnicode $rec)
  Start-Sleep -Milliseconds 900

  $elNow = [System.Windows.Automation.AutomationElement]::FromHandle($hwnd)
  if (-not $elNow) {{ $elNow = $el }}
  $cItem = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::ListItem)
  $candidates = @()
  foreach ($it in $elNow.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cItem)) {{
    $candidates += $it
  }}
  if ($candidates.Count -eq 0) {{
    $cGrp = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Group)
    foreach ($gp in $elNow.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cGrp)) {{
      $gr = $gp.Current.BoundingRectangle
      if (-not $gr.IsEmpty -and $gr.Left -lt ($wRect.Left + $wRect.Width * 0.45) -and $gr.Top -gt ($wRect.Top + 120) -and $gr.Height -gt 34 -and $gr.Height -lt 130) {{
        $candidates += $gp
      }}
    }}
  }}
  foreach ($it in $candidates) {{
    $nm = Get-WaNodeText $it
    if ($nm -and $nm.ToLower().Contains($lowRec)) {{
      $matchedName = $nm
      $sel = $null; $inv = $null
      if ($it.TryGetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern, [ref]$sel)) {{
        try {{ $sel.Select(); $selected = $true }} catch {{}}
      }}
      if (-not $selected -and $it.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$inv)) {{
        try {{ $inv.Invoke(); $selected = $true }} catch {{}}
      }}
      $r = $it.Current.BoundingRectangle
      if (-not $r.IsEmpty -and $r.Width -gt 8 -and $r.Height -gt 8) {{
        Focus-WaForeground $hwnd
        [MbaWin]::ClickAt([int]($r.Left + $r.Width * 0.45), [int]($r.Top + $r.Height * 0.5))
        $selected = $true
      }}
      if ($selected) {{ break }}
    }}
  }}
  if (-not $selected) {{
    # One clean DOWN+ENTER attempt inside search dropdown, then verify header below
    Focus-WaForeground $hwnd
    [MbaWin]::SendVirtualKey(0x28)
    Start-Sleep -Milliseconds 160
    [MbaWin]::SendVirtualKey(0x0D)
    Start-Sleep -Milliseconds 480
  }} else {{
    Start-Sleep -Milliseconds 500
  }}

  $elHdr = [System.Windows.Automation.AutomationElement]::FromHandle($hwnd)
  if (-not $elHdr) {{ $elHdr = $elNow }}
  $headerMatched = $false
  foreach ($tx in $elHdr.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cTxt)) {{
    $tr = $tx.Current.BoundingRectangle
    if (-not $tr.IsEmpty -and $tr.Left -gt ($wRect.Left + $wRect.Width * 0.30) -and $tr.Top -lt ($wRect.Top + 150)) {{
      $hn = ([string]$tx.Current.Name).Trim()
      if ($hn -and $hn.ToLower().Contains($lowRec)) {{
        $headerMatched = $true
        if (-not $matchedName) {{ $matchedName = $hn }}
        break
      }}
    }}
  }}
  return [PSCustomObject]@{{ selected=$selected; headerMatched=$headerMatched; matchedName=$matchedName }}
}}

$hw = Find-WaHwnd
{launch_block}
if (-not $hw -or $hw -eq [IntPtr]::Zero) {{ 'ERR:WHATSAPP_WINDOW_NOT_FOUND'; exit 0 }}
Focus-WaForeground $hw
Start-Sleep -Milliseconds 350
$el = [System.Windows.Automation.AutomationElement]::FromHandle($hw)
if (-not $el) {{ 'ERR:WHATSAPP_UIA_UNAVAILABLE'; exit 0 }}
$wRect = $el.Current.BoundingRectangle
"""


def whatsapp_desktop_read(
    contact: str = "",
    limit: int = 12,
    bridge_url: str = DEFAULT_BRIDGE_URL,
    launch_if_closed: bool = False,
) -> dict:
    """Read recent WhatsApp chats or bottom-up messages from Bridge or Windows Desktop WhatsApp UIA."""
    installed = is_whatsapp_desktop_installed()
    autopilot = get_whatsapp_autopilot_config()
    try:
        cli = WhatsAppClient(bridge_url)
        if cli.is_connected():
            r = requests.get(f"{cli.base_url}/messages", timeout=4.0)
            if r.status_code == 200:
                return {
                    "ok": True,
                    "verified": True,
                    "via": "bridge",
                    "desktopInstalled": installed,
                    "bridgeConnected": True,
                    "autopilot": autopilot,
                    "messages": r.json(),
                }
    except Exception:
        pass

    from core import desktop_skills
    q_contact = str(contact or "").strip()
    ps_contact = desktop_skills._ps_quote(q_contact)
    ps = f"""{desktop_skills._WIN_USER32_PRELUDE}
{_ps_wa_uia_helpers(launch_if_closed=launch_if_closed)}
$targetContact = {ps_contact}
$selRes = $null
if ($targetContact) {{
  $selRes = Select-WaContact $el $hw $targetContact
  $el = [System.Windows.Automation.AutomationElement]::FromHandle($hw)
  if ($el) {{ $wRect = $el.Current.BoundingRectangle }}
}}
$cTxt = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Text)
$cItem = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::ListItem)

$allTexts = @()
$chatPaneTexts = @()
foreach ($t in $el.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cTxt)) {{
  $v = ([string]$t.Current.Name).Trim()
  if (-not $v -or $v.Length -le 1) {{ continue }}
  $tr = $t.Current.BoundingRectangle
  if (-not $tr.IsEmpty -and $tr.Left -gt ($wRect.Left + $wRect.Width * 0.30) -and $tr.Top -gt ($wRect.Top + 125) -and $tr.Top -lt ($wRect.Top + $wRect.Height * 0.88)) {{
    $chatPaneTexts += $v
  }}
  $allTexts += $v
}}
# Keep bottom-most (newest) chat pane lines cleanly deduplicated from the tail
$chatTail = @()
$seenPane = @{{}}
for ($i = $chatPaneTexts.Count - 1; $i -ge 0 -and $chatTail.Count -lt 35; $i--) {{
  $ln = $chatPaneTexts[$i]
  if (-not $seenPane.ContainsKey($ln)) {{
    $seenPane[$ln] = $true
    $chatTail = @($ln) + $chatTail
  }}
}}
$texts = if ($chatTail.Count -gt 0) {{ $chatTail }} else {{
  $seenAll = @{{}}; $tailAll = @()
  for ($i = $allTexts.Count - 1; $i -ge 0 -and $tailAll.Count -lt 40; $i--) {{
    $ln = $allTexts[$i]
    if (-not $seenAll.ContainsKey($ln)) {{ $seenAll[$ln] = $true; $tailAll = @($ln) + $tailAll }}
  }}
  $tailAll
}}
$listItems = @()
foreach ($li in $el.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cItem)) {{
  $lv = Get-WaNodeText $li
  if ($lv) {{
    $listItems += $lv
    if ($listItems.Count -ge 20) {{ break }}
  }}
}}
$winTitle = ''
try {{ $winTitle = [string]$el.Current.Name }} catch {{}}
[PSCustomObject]@{{
  ok = $true
  window = $winTitle
  contactMatched = if ($selRes) {{ [bool]($selRes.selected -or $selRes.headerMatched) }} else {{ $false }}
  matchedContact = if ($selRes) {{ [string]$selRes.matchedName }} else {{ '' }}
  chats = $listItems
  texts = $texts
}} | ConvertTo-Json -Depth 4 -Compress
"""
    rc, out, err = desktop_skills._run_ps(ps, timeout_s=22.0)
    if "ERR:WHATSAPP_WINDOW_NOT_FOUND" in out or "ERR:WHATSAPP_UIA_UNAVAILABLE" in out:
        return {
            "ok": False if launch_if_closed else True,
            "verified": False,
            "via": "desktop_status",
            "desktopInstalled": installed,
            "bridgeConnected": False,
            "autopilot": autopilot,
            "messages": [],
            "note": "WhatsApp Desktop window nahi mili (minimize/closed ya tray mein hai).",
        }
    if rc == 0:
        for line in reversed(out.splitlines()):
            line_s = line.strip()
            if line_s.startswith("{"):
                try:
                    data = json.loads(line_s)
                    chats = (data.get("chats") or [])[:limit]
                    texts = (data.get("texts") or [])[:max(limit * 2, 20)]
                    c_matched = bool(data.get("contactMatched"))
                    m_name = str(data.get("matchedContact") or q_contact)
                    summary_lines = [f"WhatsApp Desktop snapshot (contact_matched={c_matched}, matched='{m_name}'):"]
                    if chats and not q_contact:
                        summary_lines.append("Visible Chats / Entries:\n- " + "\n- ".join(str(x)[:140] for x in chats[:limit]))
                    if texts:
                        summary_lines.append("Visible Chat Texts:\n- " + "\n- ".join(str(x)[:180] for x in texts[-limit:]))
                    return {
                        "ok": True,
                        "verified": bool(texts and (not q_contact or c_matched)),
                        "via": "whatsapp_desktop",
                        "desktopInstalled": installed,
                        "bridgeConnected": False,
                        "autopilot": autopilot,
                        "contactMatched": c_matched,
                        "matchedContact": m_name,
                        "chats": chats,
                        "texts": texts,
                        "messages": [{"text": str(t)} for t in texts[-limit:]],
                        "summary": "\n".join(summary_lines),
                        "result": "\n".join(summary_lines),
                    }
                except Exception:
                    pass
    return {
        "ok": False,
        "verified": False,
        "via": "whatsapp_desktop",
        "desktopInstalled": installed,
        "bridgeConnected": False,
        "autopilot": autopilot,
        "result": f"WhatsApp read error: {err or out}",
    }


def whatsapp_verify_message(
    contact: str = "",
    message: str = "",
    *,
    browser_hint: str = "",
    launch_if_closed: bool = True,
    bridge_url: str = DEFAULT_BRIDGE_URL,
) -> dict:
    """Honesty-first verification: check visible chat messages for `contact` to see if `message` appears."""
    c_clean = str(contact or "").strip().strip("'\",.")
    m_clean = str(message or "").strip().strip("'\"")
    if not c_clean and not m_clean:
        return {"ok": False, "verified": False, "result": "Verify karne ke liye contact aur/ya message text batayein."}

    r_res = whatsapp_desktop_read(
        contact=c_clean,
        limit=25,
        bridge_url=bridge_url,
        launch_if_closed=launch_if_closed,
    )
    if not r_res.get("ok"):
        return {
            "ok": False,
            "verified": False,
            "contact": c_clean,
            "message": m_clean,
            "result": str(r_res.get("note") or r_res.get("result") or "WhatsApp window verify karne ke liye open nahi ho saki."),
        }

    texts = [str(x) for x in (r_res.get("texts") or [])]
    if not texts and isinstance(r_res.get("messages"), list):
        texts = [str(m.get("body") or m.get("text") or "") for m in r_res["messages"] if isinstance(m, dict)]
    norm = lambda s: " ".join(str(s or "").lower().split())
    target_norm = norm(m_clean)
    found = bool(target_norm and any(target_norm in norm(t) for t in texts))
    c_matched = bool(r_res.get("contactMatched") or (r_res.get("via") == "bridge"))
    recent_tail = [t for t in texts[-6:] if t.strip()]
    if found and (c_matched or not c_clean):
        return {
            "ok": True,
            "verified": True,
            "contactMatched": c_matched,
            "matchedContact": r_res.get("matchedContact") or c_clean,
            "recentMessages": recent_tail,
            "result": f"Verified: '{c_clean or 'active chat'}' ke WhatsApp chat mein message '{m_clean}' mojood hai.\nRecent lines: {recent_tail}",
        }
    if c_clean and not c_matched:
        return {
            "ok": True,
            "verified": False,
            "contactMatched": False,
            "matchedContact": r_res.get("matchedContact") or "",
            "recentMessages": recent_tail,
            "result": f"Not verified: WhatsApp mein contact '{c_clean}' ki chat open/match nahi mili, is liye message '{m_clean}' ki tasdeeq nahi ho saki.",
        }
    return {
        "ok": True,
        "verified": False,
        "contactMatched": c_matched,
        "matchedContact": r_res.get("matchedContact") or c_clean,
        "recentMessages": recent_tail,
        "result": (
            f"Not sent / not found: '{c_clean or 'active chat'}' ki visible WhatsApp chat mein '{m_clean}' nazar nahi aaya.\n"
            f"Last visible lines: {recent_tail}"
        ),
    }


def whatsapp_desktop_search(
    query: str,
    *,
    browser_hint: str = "",
    open_chat: bool = True,
    bridge_url: str = DEFAULT_BRIDGE_URL,
) -> dict:
    """Locate the WhatsApp search box (Jarvis Browser -> Browser Web -> Desktop App), search query, and optionally open matching chat."""
    q = str(query or "").strip().strip("\"'")
    if not q:
        return {"ok": False, "verified": False, "result": "WhatsApp search ke liye contact naam ya keyword batayein."}

    b_hint = str(browser_hint or "").strip().lower()

    # 1) Embedded Jarvis Browser (`jarvis_browser`) if already running WhatsApp Web & logged in
    if not b_hint or b_hint in ("jarvis", "jarvis_browser", "visual hub", "embedded"):
        try:
            from core import browser_pool
            if browser_pool.is_browser_running("jarvis_browser"):
                fr = browser_pool.get_live_frame({"id": "jarvis_browser"}, force_refresh=True)
                if "whatsapp" in (fr.get("url") or "").lower():
                    res_t = browser_pool.call_tool(
                        {"id": "jarvis_browser"},
                        "web_type",
                        {"target": "Search or start a new chat", "text": q, "press_enter": bool(open_chat)},
                        timeout=20.0,
                    )
                    if res_t.get("ok"):
                        return {
                            "ok": True,
                            "verified": True,
                            "via": "jarvis_browser",
                            "query": q,
                            "result": f"Jarvis Browser WhatsApp Web par '{q}' search karke open kar diya gaya hai.\n{str(res_t.get('result') or '')[:500]}",
                        }
        except Exception:
            pass

    from core import desktop_skills

    # 2) Resolve target window: explicit browser OR WhatsApp Desktop OR any open WhatsApp Web browser tab
    target_mode = "desktop"
    fg_title = ""
    if b_hint and b_hint not in ("desktop", "app", "whatsapp"):
        target_mode = "browser"
        tab_sw = desktop_skills.control_browser_tab("whatsapp", action="switch", browser=b_hint)
        if tab_sw.get("ok"):
            fg_title = desktop_skills._focus_target_window(b_hint)
        else:
            fg_title = desktop_skills._focus_target_window(b_hint)
    else:
        fg_title = desktop_skills._focus_target_window("whatsapp")
        if "whatsapp" not in fg_title.lower():
            # Try open WhatsApp Web tab in user browsers if Desktop app isn't focused
            for cand_b in ("comet", "chrome", "msedge", "brave"):
                tab_sw = desktop_skills.control_browser_tab("whatsapp", action="switch", browser=cand_b)
                if tab_sw.get("ok"):
                    b_hint = cand_b
                    target_mode = "browser"
                    fg_title = desktop_skills._focus_target_window(cand_b)
                    break

    # 3) Focus Search Bar using UIA (Edit/Document/ComboBox) -> Multi-token OCR -> Cloud Vision -> Ctrl+F
    clk_res = desktop_skills.click_button(
        "Search or start a new chat",
        app=b_hint if target_mode == "browser" else "whatsapp",
    )
    if not clk_res.get("ok"):
        # Launch Windows WhatsApp if neither desktop nor browser tab was open
        if target_mode == "desktop" and "whatsapp" not in (fg_title or "").lower() and is_whatsapp_desktop_installed():
            import subprocess
            subprocess.Popen(
                ["cmd", "/c", "start", "", r"shell:AppsFolder\5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            _time.sleep(2.2)
            fg_title = desktop_skills._focus_target_window("whatsapp")
            clk_res = desktop_skills.click_button("Search or start a new chat", app="whatsapp")

    if not clk_res.get("ok"):
        desktop_skills.press_hotkey("ctrl+f", app=b_hint if target_mode == "browser" else "whatsapp")
        _time.sleep(0.25)

    ps_q = desktop_skills._ps_quote(q)
    enter_snippet = ""
    if target_mode == "desktop" and open_chat:
        enter_snippet = """
$cItem = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::ListItem)
$lowQ = $qTxt.ToLower()
foreach ($it in $el.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cItem)) {
  $nm = ([string]$it.Current.Name).Trim()
  if ($nm -and $nm.ToLower().Contains($lowQ)) {
    $matchedName = $nm
    $sel = $null; $inv = $null
    if ($it.TryGetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern, [ref]$sel)) {
      $sel.Select(); $selected = $true; break
    } elseif ($it.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$inv)) {
      $inv.Invoke(); $selected = $true; break
    } else {
      $r = $it.Current.BoundingRectangle
      if ($r.Width -gt 5 -and $r.Height -gt 5) {
        [MbaWin]::ClickAt([int]($r.Left + $r.Width * 0.4), [int]($r.Top + $r.Height * 0.5))
        $selected = $true; break
      }
    }
  }
}
if (-not $selected) {
  [MbaWin]::SendVirtualKey(0x28)
  Start-Sleep -Milliseconds 150
  [MbaWin]::SendVirtualKey(0x0D)
}"""
    elif open_chat:
        enter_snippet = """
Start-Sleep -Milliseconds 300
[MbaWin]::SendVirtualKey(0x0D)"""

    ps_search = f"""{desktop_skills._WIN_USER32_PRELUDE}
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes,System.Windows.Forms
$qTxt = {ps_q}
$fg = [MbaWin]::GetForegroundWindow()
$el = if ($fg -ne [IntPtr]::Zero) {{ [System.Windows.Automation.AutomationElement]::FromHandle($fg) }} else {{ $null }}
[MbaWin]::SendKeyChord(0x11, 0x41)
Start-Sleep -Milliseconds 80
[MbaWin]::SendVirtualKey(0x08)
Start-Sleep -Milliseconds 60
[void][MbaWin]::TypeUnicode($qTxt)
Start-Sleep -Milliseconds 850
$matchedName = ''
$selected = $false
if ($el) {{
{enter_snippet}
}}
"SEARCH_DONE:$selected|$matchedName"
"""
    rc, out, err = desktop_skills._run_ps(ps_search, timeout_s=15.0)
    ok_s = "SEARCH_DONE:" in out
    sel_ok = False
    matched_nm = q
    if ok_s:
        tail = out.split("SEARCH_DONE:", 1)[1].splitlines()[0].strip()
        parts = tail.split("|")
        sel_ok = len(parts) > 0 and parts[0].lower() == "true"
        if len(parts) > 1 and parts[1].strip():
            matched_nm = parts[1].strip()
    return {
        "ok": bool(ok_s or clk_res.get("ok")),
        "verified": bool(clk_res.get("verified") or sel_ok),
        "via": f"browser:{b_hint}" if target_mode == "browser" else "whatsapp_desktop",
        "matched_contact": matched_nm,
        "method": clk_res.get("method") or "ctrl+f",
        "result": (
            f"WhatsApp ({target_mode}{':' + b_hint if b_hint else ''}) mein '{q}' search karke chat select kiya "
            f"(focus_via={clk_res.get('method', 'ctrl+f')}, matched='{matched_nm}', uia_selected={sel_ok})."
            if ok_s else f"WhatsApp search fail: {err or out}"
        ),
    }


def whatsapp_desktop_send(
    contact_or_phone: str = "",
    message: str = "",
    *,
    to: str = "",
    browser_hint: str = "",
    browser: str = "",
    bridge_url: str = DEFAULT_BRIDGE_URL,
) -> dict:
    """Send WhatsApp message via Bridge -> WhatsApp Desktop (WhatsApp.Root) -> Browser WhatsApp Web tab."""
    recipient = str(to or contact_or_phone or "").strip()
    body = str(message or "").strip()
    b_hint = str(browser or browser_hint or "").strip()
    if not recipient or not body:
        return {"ok": False, "verified": False, "result": "WhatsApp bhejne ke liye contact/number aur message dono zaroori hain."}

    # 1. Headless Bridge if paired & no explicit browser preference
    if not b_hint:
        try:
            cli = WhatsAppClient(bridge_url)
            if cli.is_connected():
                out = cli.send_message(recipient, body)
                return {
                    "ok": True,
                    "verified": True,
                    "via": "bridge",
                    "result": f"WhatsApp Bridge se '{recipient}' ko message bhej diya: {body}",
                    "data": out,
                }
        except Exception:
            pass

    from core import desktop_skills

    # 2. Explicit browser WhatsApp Web (e.g. Comet / Perplexity / Chrome / Edge)
    if b_hint:
        browser_hint = b_hint
        tab_res = desktop_skills.control_browser_tab("whatsapp", action="switch", browser=browser_hint)
        if not tab_res.get("ok"):
            desktop_skills.focus_app(browser_hint)
        clk_search = desktop_skills.click_button("Search or start a new chat", app=browser_hint)
        if not clk_search.get("ok"):
            clk_search = desktop_skills.click_button("Search input textbox", app=browser_hint)
        if not clk_search.get("ok"):
            # WhatsApp Web official search shortcut is Ctrl+Alt+/ (never browser Ctrl+F which steals focus into browser Find bar)
            desktop_skills.press_hotkey("ctrl+alt+/", app=browser_hint)
        ps_rec = desktop_skills._ps_quote(recipient)
        ps_step1 = f"""{desktop_skills._WIN_USER32_PRELUDE}
Start-Sleep -Milliseconds 250
[MbaWin]::SendKeyChord(0x11, 0x41)
Start-Sleep -Milliseconds 80
[MbaWin]::TypeUnicode({ps_rec})
Start-Sleep -Milliseconds 900
[MbaWin]::SendVirtualKey(0x0D)
Start-Sleep -Milliseconds 500
'WEB_CHAT_SELECTED'
"""
        rc_sel, out_sel, err_sel = desktop_skills._run_ps(ps_step1, timeout_s=12.0)
        if "WEB_CHAT_SELECTED" not in out_sel:
            return {"ok": False, "verified": False, "via": f"browser:{browser_hint}", "result": f"Browser WhatsApp chat select fail: {err_sel or out_sel}"}
        # Verify recipient chat appears on screen before typing & sending message
        snap_chat = desktop_skills.inspect_screen_ui(app=browser_hint, include_ocr=True, max_items=30)
        ocr_blob = " ".join(str(o.get("text") or "") for o in (snap_chat.get("ocrLines") or [])).lower()
        title_blob = str(snap_chat.get("targetTitle") or "").lower()
        rec_low = recipient.lower()
        chat_matched = bool(rec_low and (rec_low in ocr_blob or rec_low in title_blob))
        if not chat_matched:
            return {
                "ok": False,
                "verified": False,
                "via": f"browser:{browser_hint}",
                "result": f"Browser WhatsApp Web par '{recipient}' chat header verify nahi hua — message nahi bheja gaya.",
            }
        ps_msg = desktop_skills._ps_quote(body)
        ps_send = f"""{desktop_skills._WIN_USER32_PRELUDE}
Start-Sleep -Milliseconds 180
[MbaWin]::TypeUnicode({ps_msg})
Start-Sleep -Milliseconds 260
[MbaWin]::SendVirtualKey(0x0D)
'WEB_WHATSAPP_SENT'
"""
        rc_w, out_w, err_w = desktop_skills._run_ps(ps_send, timeout_s=12.0)
        ok_w = "WEB_WHATSAPP_SENT" in out_w
        snap_after = desktop_skills.inspect_screen_ui(app=browser_hint, include_ocr=True, max_items=25) if ok_w else {}
        after_blob = " ".join(str(o.get("text") or "") for o in (snap_after.get("ocrLines") or [])).lower()
        msg_verified = bool(ok_w and body.lower()[:20] in after_blob)
        return {
            "ok": ok_w,
            "verified": bool(msg_verified),
            "via": f"browser:{browser_hint}",
            "result": (
                f"{browser_hint.title()} browser mein WhatsApp Web par '{recipient}' ko '{body}' bhej diya"
                + (" aur verify ho gaya." if msg_verified else f" ({tab_res.get('result', '')}).")
                if ok_w else f"Browser WhatsApp fail: {err_w or out_w}"
            ),
        }

    # 3. Native Windows Desktop WhatsApp (`WhatsApp.Root` Edge WebView2 / WinUI3) UIA + OCR + SendInput Unicode
    ps_rec = desktop_skills._ps_quote(recipient)
    ps_msg = desktop_skills._ps_quote(body)
    ps_desk = f"""{desktop_skills._WIN_USER32_PRELUDE}
{_ps_wa_uia_helpers(launch_if_closed=True)}
$rec = {ps_rec}
$msgRaw = {ps_msg}
$selRes = Select-WaContact $el $hw $rec
$selected = [bool]$selRes.selected
$headerMatched = [bool]$selRes.headerMatched
$matchedName = [string]$selRes.matchedName
if (-not ($selected -or $headerMatched)) {{
  "ERR:CONTACT_NOT_MATCHED|$matchedName"
  exit 0
}}

$el = [System.Windows.Automation.AutomationElement]::FromHandle($hw)
if (-not $el) {{ 'ERR:WHATSAPP_UIA_UNAVAILABLE'; exit 0 }}
$wRect = $el.Current.BoundingRectangle

# Score ALL non-offscreen candidate composer elements (never break on large chat container!)
$ctProp = [System.Windows.Automation.AutomationElement]::ControlTypeProperty
$notOff = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::IsOffscreenProperty, $false)
$cArr = [System.Windows.Automation.Condition[]]@(
  (New-Object System.Windows.Automation.PropertyCondition($ctProp, [System.Windows.Automation.ControlType]::Edit)),
  (New-Object System.Windows.Automation.PropertyCondition($ctProp, [System.Windows.Automation.ControlType]::Document)),
  (New-Object System.Windows.Automation.PropertyCondition($ctProp, [System.Windows.Automation.ControlType]::Custom)),
  (New-Object System.Windows.Automation.PropertyCondition($ctProp, [System.Windows.Automation.ControlType]::Group)),
  (New-Object System.Windows.Automation.PropertyCondition($ctProp, [System.Windows.Automation.ControlType]::Text))
)
$cCond = New-Object System.Windows.Automation.AndCondition((New-Object System.Windows.Automation.OrCondition(,$cArr)), $notOff)
$compEl = $null
$compScore = 0
foreach ($ed in $el.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cCond)) {{
  try {{
    $en = ([string]$ed.Current.Name).ToLower()
    $ht = ''
    try {{ $ht = ([string]$ed.Current.HelpText).ToLower() }} catch {{}}
    $aid = ([string]$ed.Current.AutomationId).ToLower()
    $blob = ($en + ' ' + $ht + ' ' + $aid)
    $er = $ed.Current.BoundingRectangle
    if ($er.IsEmpty -or $er.Width -lt 65 -or $er.Height -lt 14 -or $er.Height -gt 145) {{ continue }}
    if ($er.Left -lt ($wRect.Left + $wRect.Width * 0.26)) {{ continue }}
    if (($blob -match 'search|filter|find') -and -not ($blob -match 'type a message|type to')) {{ continue }}
    $sc = 0
    if ($blob -match 'type a message|write a message|type to|type here|likhein') {{ $sc += 240 }}
    elseif ($blob -match 'inputbar|composer|message|textbox|chatinput') {{ $sc += 160 }}
    if ($er.Top -ge ($wRect.Top + $wRect.Height * 0.72)) {{ $sc += 110 }}
    if ($ed.Current.ControlType -eq [System.Windows.Automation.ControlType]::Edit) {{ $sc += 70 }}
    elseif ($ed.Current.ControlType -eq [System.Windows.Automation.ControlType]::Document) {{ $sc += 45 }}
    if ($ed.Current.IsKeyboardFocusable) {{ $sc += 30 }}
    if ($sc -gt $compScore) {{ $compScore = $sc; $compEl = $ed }}
  }} catch {{}}
}}

$compX = [int][Math]::Round($wRect.Left + $wRect.Width * 0.62)
$compY = [int][Math]::Round($wRect.Top + $wRect.Height - 40)
if ($compEl) {{
  $cr = $compEl.Current.BoundingRectangle
  if (-not $cr.IsEmpty -and $cr.Width -gt 20) {{
    $compX = [int][Math]::Round($cr.Left + [Math]::Min($cr.Width * 0.42, 160))
    $compY = [int][Math]::Round($cr.Top + $cr.Height * 0.5)
  }}
}}

# Strategy 1: Focus + click composer + Win32 SendInput Unicode typing
Focus-WaForeground $hw
[MbaWin]::ClickAt($compX, $compY)
Start-Sleep -Milliseconds 130
if ($compEl) {{ try {{ $compEl.SetFocus() }} catch {{}} }}
Start-Sleep -Milliseconds 90
[void](Send-WaUnicode $msgRaw)
Start-Sleep -Milliseconds 320

function Test-WaComposerHasText([string]$needle) {{
  $elNow = [System.Windows.Automation.AutomationElement]::FromHandle($hw)
  if (-not $elNow) {{ return $false }}
  $lowN = ($needle.ToLower() -replace '\\s+',' ').Trim()
  $sub = if ($lowN.Length -gt 12) {{ $lowN.Substring(0, 12) }} else {{ $lowN }}
  foreach ($cand in $elNow.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cCond)) {{
    try {{
      $r = $cand.Current.BoundingRectangle
      if ($r.IsEmpty -or $r.Top -lt ($wRect.Top + $wRect.Height * 0.72) -or $r.Left -lt ($wRect.Left + $wRect.Width * 0.26)) {{ continue }}
      $vp = $null
      if ($cand.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$vp)) {{
        $v = (([string]$vp.Current.Value).ToLower() -replace '\\s+',' ').Trim()
        if ($v -and $v.Contains($sub)) {{ return $true }}
      }}
      $tp = $null
      if ($cand.TryGetCurrentPattern([System.Windows.Automation.TextPattern]::Pattern, [ref]$tp)) {{
        $tv = (([string]$tp.DocumentRange.GetText(300)).ToLower() -replace '\\s+',' ').Trim()
        if ($tv -and $tv.Contains($sub)) {{ return $true }}
      }}
      $nm = (([string]$cand.Current.Name).ToLower() -replace '\\s+',' ').Trim()
      if ($nm -and $nm.Contains($sub)) {{ return $true }}
    }} catch {{}}
  }}
  return $false
}}

$typedConfirmed = Test-WaComposerHasText $msgRaw
if (-not $typedConfirmed) {{
  # Retry on explicit bottom-center WhatsApp composer coordinate + STA clipboard Ctrl+V
  $fbX = [int][Math]::Round($wRect.Left + $wRect.Width * 0.62)
  $fbY = [int][Math]::Round($wRect.Top + $wRect.Height - 40)
  Focus-WaForeground $hw
  [MbaWin]::ClickAt($fbX, $fbY)
  Start-Sleep -Milliseconds 140
  $th = [System.Threading.Thread]::new([System.Threading.ThreadStart]{{
    try {{ [System.Windows.Forms.Clipboard]::SetText($msgRaw) }} catch {{}}
  }})
  $th.SetApartmentState([System.Threading.ApartmentState]::STA)
  $th.Start()
  $th.Join(1200) | Out-Null
  [MbaWin]::SendKeyChord(0x11, 0x56)
  Start-Sleep -Milliseconds 300
  $typedConfirmed = Test-WaComposerHasText $msgRaw
  if ($typedConfirmed) {{ $compY = $fbY }}
}}

# Trigger Send via dedicated Send button OR Enter, then retry click near Send arrow if text lingers
$sentClick = $false
$elBtn = [System.Windows.Automation.AutomationElement]::FromHandle($hw)
if ($elBtn) {{
  $cBtn = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Button)
  foreach ($bt in $elBtn.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cBtn)) {{
    $bn = ([string]$bt.Current.Name + ' ' + [string]$bt.Current.AutomationId).Trim().ToLower()
    $br = $bt.Current.BoundingRectangle
    if ($bn -match '^send$|send message|bhej' -and $bn -notmatch 'voice|audio|record|mic' -and -not $br.IsEmpty -and $br.Top -gt ($wRect.Top + $wRect.Height * 0.72) -and $br.Left -gt ($wRect.Left + $wRect.Width * 0.55)) {{
      $invS = $null
      if ($bt.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$invS)) {{
        try {{ $invS.Invoke(); $sentClick = $true; break }} catch {{}}
      }}
      [MbaWin]::ClickAt([int]($br.Left + $br.Width * 0.5), [int]($br.Top + $br.Height * 0.5))
      $sentClick = $true
      break
    }}
  }}
}}
if (-not $sentClick) {{
  Focus-WaForeground $hw
  [MbaWin]::SendVirtualKey(0x0D)
}}
Start-Sleep -Milliseconds 650

# Confirm message text appears inside visible right-side chat transcript (above composer)
$elCheck = [System.Windows.Automation.AutomationElement]::FromHandle($hw)
$cTxt = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Text)
$msgClean = ($msgRaw.ToLower() -replace '\\s+',' ').Trim()
$delivered = $false
if ($elCheck) {{
  foreach ($tx in $elCheck.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cTxt)) {{
    $tr = $tx.Current.BoundingRectangle
    if (-not $tr.IsEmpty -and $tr.Left -gt ($wRect.Left + $wRect.Width * 0.28) -and $tr.Top -gt ($wRect.Top + 125) -and $tr.Top -lt ($wRect.Top + $wRect.Height * 0.85)) {{
      $tv = (([string]$tx.Current.Name).Trim().ToLower() -replace '\\s+',' ')
      if ($tv -and $tv.Contains($msgClean)) {{ $delivered = $true; break }}
    }}
  }}
}}
if (-not $delivered -and $typedConfirmed -and (Test-WaComposerHasText $msgRaw)) {{
  # Only click Send arrow spot beside composer when confirmed unsent text is still sitting inside composer (never hit mic icon when empty)
  [MbaWin]::ClickAt([int]($wRect.Left + $wRect.Width - 36), $compY)
  Start-Sleep -Milliseconds 550
  $elCheck2 = [System.Windows.Automation.AutomationElement]::FromHandle($hw)
  if ($elCheck2) {{
    foreach ($tx in $elCheck2.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cTxt)) {{
      $tr = $tx.Current.BoundingRectangle
      if (-not $tr.IsEmpty -and $tr.Left -gt ($wRect.Left + $wRect.Width * 0.28) -and $tr.Top -gt ($wRect.Top + 125) -and $tr.Top -lt ($wRect.Top + $wRect.Height * 0.85)) {{
        $tv = (([string]$tx.Current.Name).Trim().ToLower() -replace '\\s+',' ')
        if ($tv -and $tv.Contains($msgClean)) {{ $delivered = $true; break }}
      }}
    }}
  }}
}}
$composerCleared = ($typedConfirmed -and -not (Test-WaComposerHasText $msgRaw))
"SENT:$($selected -or $headerMatched)|$delivered|$typedConfirmed|$composerCleared|$matchedName"
"""
    rc, out, err = desktop_skills._run_ps(ps_desk, timeout_s=24.0)
    if "ERR:WHATSAPP_WINDOW_NOT_FOUND" in out or "ERR:WHATSAPP_UIA_UNAVAILABLE" in out:
        return {"ok": False, "verified": False, "error": "WhatsApp Desktop window nahi mili.", "result": "WhatsApp Desktop window nahi mili. WhatsApp open karein ya Browser specify karein."}
    if "ERR:CONTACT_NOT_MATCHED" in out:
        return {"ok": False, "verified": False, "error": f"Contact '{recipient}' nahi mila.", "result": f"WhatsApp mein contact '{recipient}' match/open nahi hua — message nahi bheja gaya."}
    if "SENT:" in out:
        tail = out.split("SENT:", 1)[1].splitlines()[0].strip()
        parts = tail.split("|")
        sel_ok = len(parts) > 0 and parts[0].lower() == "true"
        deliv_ok = len(parts) > 1 and parts[1].lower() == "true"
        typed_ok = len(parts) > 2 and parts[2].lower() == "true"
        cleared_ok = len(parts) > 3 and parts[3].lower() == "true"
        cname = parts[4] if len(parts) > 4 and parts[4] else recipient
        if not sel_ok:
            return {"ok": False, "verified": False, "error": f"Contact '{recipient}' confirm nahi hua.", "result": f"WhatsApp mein '{recipient}' chat confirm nahi ho saki."}
        honest_ok = bool(deliv_ok or (typed_ok and cleared_ok))
        return {
            "ok": honest_ok,
            "verified": bool(deliv_ok),
            "typed": bool(typed_ok),
            "via": "whatsapp_desktop",
            "matched_contact": cname,
            "result": (
                f"WhatsApp Desktop par '{cname}' ko message '{body}' bhej diya gaya aur chat mein verify ho gaya."
                if deliv_ok
                else (
                    f"WhatsApp Desktop par '{cname}' chat mein '{body}' type aur send kar diya gaya."
                    if honest_ok
                    else f"WhatsApp par '{cname}' chat to khul gayi, lekin message box mein '{body}' type/send confirm nahi ho saka (typed={typed_ok}, delivered={deliv_ok})."
                )
            ),
        }
    return {"ok": False, "verified": False, "result": f"WhatsApp Desktop send fail: {err or out}"}


def whatsapp_desktop_call(
    contact: str,
    *,
    video: bool = False,
    launch_if_closed: bool = True,
    browser_hint: str = "",
) -> dict:
    """Start a real WhatsApp voice or video call on Windows Desktop via UI Automation."""
    target = str(contact or "").strip().strip("'\",.")
    if not target:
        return {
            "ok": False,
            "verified": False,
            "result": "Kis contact ko WhatsApp call karni hai? Contact ka naam ya number bata dein.",
        }
    call_type = "video" if video else "voice"
    from core import desktop_skills

    # Browser hint requested for WhatsApp Web tab focus (Web calling requires opening the chat first)
    b_hint = (browser_hint or "").strip().lower()
    if b_hint in ("comet", "perplexity"):
        b_hint = "comet"
    elif b_hint in ("edge", "adge", "msedge"):
        b_hint = "msedge"

    if sys.platform != "win32":
        return {"ok": False, "verified": False, "result": "WhatsApp Desktop calling sirf Windows par supported hai."}

    ps_rec = desktop_skills._ps_quote(target)
    want_video = "$true" if video else "$false"
    ps_call = f"""{desktop_skills._WIN_USER32_PRELUDE}
{_ps_wa_uia_helpers(launch_if_closed=bool(launch_if_closed))}
$rec = {ps_rec}
$selRes = Select-WaContact $el $hw $rec
$selected = [bool]($selRes.selected -or $selRes.headerMatched)
$matchedName = [string]$selRes.matchedName
if (-not $selected) {{
  "ERR:CONTACT_NOT_MATCHED|$matchedName"
  exit 0
}}

$elCall = [System.Windows.Automation.AutomationElement]::FromHandle($hw)
$wantVid = {want_video}
$callTriggered = $false
$btnFoundName = ''
if ($elCall) {{
  $cBtn = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Button)
  foreach ($bt in $elCall.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cBtn)) {{
    $bn = ([string]$bt.Current.Name).Trim()
    $ba = ([string]$bt.Current.AutomationId).Trim()
    $blob = ($bn + ' ' + $ba).ToLower()
    $isMatch = $false
    if ($wantVid) {{
      $isMatch = ($blob -match 'video call|start video|videocall|video')
    }} else {{
      $isMatch = (($blob -match 'voice call|audio call|start voice|audiocall|^call$') -and ($blob -notmatch 'video'))
    }}
    if ($isMatch) {{
      $rb = $bt.Current.BoundingRectangle
      if (-not $rb.IsEmpty -and $rb.Top -gt ($wRect.Top + 170)) {{ continue }}
      $btnFoundName = if ($bn) {{ $bn }} else {{ $ba }}
      Focus-WaForeground $hw
      $invB = $null
      if ($bt.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$invB)) {{
        $invB.Invoke(); $callTriggered = $true; break
      }} elseif (-not $rb.IsEmpty -and $rb.Width -gt 5 -and $rb.Height -gt 5) {{
        [void][MbaWin]::SetCursorPos([int]($rb.Left + $rb.Width / 2), [int]($rb.Top + $rb.Height / 2))
        Start-Sleep -Milliseconds 40
        [MbaWin]::mouse_event(2, 0, 0, 0, [UIntPtr]::Zero); Start-Sleep -Milliseconds 25
        [MbaWin]::mouse_event(4, 0, 0, 0, [UIntPtr]::Zero)
        $callTriggered = $true; break
      }}
    }}
  }}
}}
"CALLED:$selected|$callTriggered|$matchedName|$btnFoundName"
"""
    rc, out, err = desktop_skills._run_ps(ps_call, timeout_s=24.0)
    if "ERR:WHATSAPP_WINDOW_NOT_FOUND" in out or "ERR:WHATSAPP_UIA_UNAVAILABLE" in out:
        if b_hint:
            desktop_skills.focus_app(b_hint)
        return {
            "ok": False,
            "verified": False,
            "call_type": call_type,
            "result": "WhatsApp Desktop window nahi mili. WhatsApp Desktop open/sign-in karein (WhatsApp Web voice/video call Desktop app ke baghair limited hoti hai).",
        }
    if "ERR:CONTACT_NOT_MATCHED" in out:
        return {
            "ok": False,
            "verified": False,
            "call_type": call_type,
            "result": f"WhatsApp mein contact '{target}' match/open nahi hua, is liye call shuru nahi ki gayi.",
        }
    if "CALLED:" in out:
        tail = out.split("CALLED:", 1)[1].splitlines()[0].strip()
        parts = tail.split("|")
        sel_ok = len(parts) > 0 and parts[0].lower() == "true"
        trig_ok = len(parts) > 1 and parts[1].lower() == "true"
        cname = (parts[2] if len(parts) > 2 and parts[2] else target)
        bname = (parts[3] if len(parts) > 3 else "")
        if trig_ok:
            return {
                "ok": True,
                "verified": True,
                "via": "whatsapp_desktop",
                "call_type": call_type,
                "matched_contact": cname,
                "button": bname,
                "result": f"WhatsApp Desktop par '{cname}' ko {call_type} call shuru kar di gayi (button='{bname}', contact_matched={sel_ok}).",
            }
        return {
            "ok": False,
            "verified": False,
            "via": "whatsapp_desktop",
            "call_type": call_type,
            "matched_contact": cname,
            "result": f"WhatsApp chat '{cname}' open hui (matched={sel_ok}), lekin {call_type} call button UI mein nahi mila.",
        }
    return {"ok": False, "verified": False, "call_type": call_type, "result": f"WhatsApp call fail: {err or out}"}


def whatsapp_call_status() -> dict:
    """Inspect active WhatsApp Desktop window(s) for ongoing or incoming call controls via UIA."""
    if sys.platform != "win32":
        return {"ok": False, "in_call": False, "result": "WhatsApp call status sirf Windows par supported hai."}
    from core import desktop_skills
    ps = f"""{desktop_skills._WIN_USER32_PRELUDE}
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
$rootEl = [System.Windows.Automation.AutomationElement]::RootElement
$cWin = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Window)
$cBtn = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Button)
$inCall = $false; $incoming = $false; $muted = $false; $btns = @(); $titles = @()
foreach ($w in $rootEl.FindAll([System.Windows.Automation.TreeScope]::Children, $cWin)) {{
  $wn = ([string]$w.Current.Name).Trim()
  if ($wn -match 'WhatsApp') {{
    $titles += $wn
    foreach ($bt in $w.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cBtn)) {{
      $bn = ([string]$bt.Current.Name).Trim()
      $ba = ([string]$bt.Current.AutomationId).Trim()
      $blob = ($bn + ' ' + $ba).ToLower()
      if ($blob -match 'end call|hang up|leave call|end_call|decline|accept call|mute microphone|unmute microphone|speaker|camera') {{
        $btns += ($bn + ':' + $ba)
        if ($blob -match 'end call|hang up|leave call|end_call') {{ $inCall = $true }}
        if ($blob -match 'accept call|answer|incoming') {{ $incoming = $true }}
        if ($blob -match 'unmute') {{ $muted = $true }}
      }}
    }}
  }}
}}
[PSCustomObject]@{{ ok=$true; in_call=$inCall; incoming=$incoming; muted=$muted; titles=$titles; buttons=$btns }} | ConvertTo-Json -Compress -Depth 3
"""
    rc, out, err = desktop_skills._run_ps(ps, timeout_s=8.0)
    for line in reversed((out or "").splitlines()):
        s = line.strip()
        if s.startswith("{"):
            try:
                return json.loads(s)
            except Exception:
                pass
    return {"ok": False, "in_call": False, "result": err or out or "WhatsApp window unavailable"}


def whatsapp_end_call() -> dict:
    """Terminate an active WhatsApp voice/video call via UI Automation."""
    if sys.platform != "win32":
        return {"ok": False, "result": "WhatsApp call control sirf Windows par supported hai."}
    from core import desktop_skills
    ps = f"""{desktop_skills._WIN_USER32_PRELUDE}
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
$rootEl = [System.Windows.Automation.AutomationElement]::RootElement
$cWin = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Window)
$cBtn = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Button)
$ended = $false; $btnName = ''
foreach ($w in $rootEl.FindAll([System.Windows.Automation.TreeScope]::Children, $cWin)) {{
  $wn = ([string]$w.Current.Name).Trim()
  if ($wn -match 'WhatsApp') {{
    foreach ($bt in $w.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cBtn)) {{
      $bn = ([string]$bt.Current.Name).Trim()
      $ba = ([string]$bt.Current.AutomationId).Trim()
      $blob = ($bn + ' ' + $ba).ToLower()
      if ($blob -match 'end call|hang up|leave call|end_call|decline') {{
        $btnName = if ($bn) {{ $bn }} else {{ $ba }}
        $inv = $null
        if ($bt.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$inv)) {{
          try {{ $inv.Invoke(); $ended = $true; break }} catch {{}}
        }}
        $rb = $bt.Current.BoundingRectangle
        if (-not $rb.IsEmpty -and $rb.Width -gt 4) {{
          [void][MbaWin]::SetCursorPos([int]($rb.Left + $rb.Width * 0.5), [int]($rb.Top + $rb.Height * 0.5))
          Start-Sleep -Milliseconds 30
          [MbaWin]::mouse_event(2, 0, 0, 0, [UIntPtr]::Zero); Start-Sleep -Milliseconds 20
          [MbaWin]::mouse_event(4, 0, 0, 0, [UIntPtr]::Zero)
          $ended = $true; break
        }}
      }}
    }}
  }}
  if ($ended) {{ break }}
}}
"END_CALL:$ended|$btnName"
"""
    rc, out, err = desktop_skills._run_ps(ps, timeout_s=10.0)
    if "END_CALL:True" in out or "END_CALL:true" in out:
        return {"ok": True, "ended": True, "result": "Active WhatsApp call end kar di gayi hai."}
    return {"ok": False, "ended": False, "result": f"Koi active WhatsApp call button nahi mila ({err or out})."}
