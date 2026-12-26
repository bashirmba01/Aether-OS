"""Deterministic, verified Windows OS skills & stateful-CWD PowerShell runner.

Inspired by Jarvis V5's Skills Engine (`actions.ts` / `WIN_USER32` / `WIN_AUDIO`)
and stateful session CWD wrapper (`inSession` / `__JARVIS_CWD__`), giving the
agent reliable Win32 window/app/audio control with post-action verification before
ever resorting to visual clicking (`computer_use`).
"""
from __future__ import annotations

import difflib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
from typing import Any

_CWD_MARK = "__MBA_CWD__"
_SESSION_CWDS: dict[str, str] = {}
_CWD_LOCK = threading.Lock()


def _is_confirmed(value: Any) -> bool:
    from core.policy import is_confirmed
    return is_confirmed(value)
_APPS_CACHE: tuple[float, list[dict[str, str]]] | None = None

_WIN_USER32_PRELUDE = r"""
if (-not ('MbaWin' -as [type])) {
Add-Type @"
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Text;
public class MbaWin {
  public delegate bool EnumWindowsProc(IntPtr hWnd, IntPtr lParam);
  [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
  [DllImport("user32.dll")] public static extern bool SetProcessDpiAwarenessContext(IntPtr value);
  [DllImport("user32.dll")] public static extern bool MoveWindow(IntPtr h, int x, int y, int w, int hh, bool r);
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int c);
  [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern bool BringWindowToTop(IntPtr h);
  [DllImport("user32.dll")] public static extern void SwitchToThisWindow(IntPtr h, bool fAltTab);
  [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
  [DllImport("user32.dll")] public static extern bool AttachThreadInput(uint idAttach, uint idAttachTo, bool fAttach);
  [DllImport("kernel32.dll")] public static extern uint GetCurrentThreadId();
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetWindowText(IntPtr h, StringBuilder sb, int maxCount);
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetWindowTextLength(IntPtr h);
  [DllImport("user32.dll")] public static extern bool EnumWindows(EnumWindowsProc lpEnumFunc, IntPtr lParam);
  [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr hWnd, uint Msg, IntPtr wParam, IntPtr lParam);
  [DllImport("user32.dll")] public static extern void keybd_event(byte vk, byte scan, uint flags, UIntPtr extra);
  [DllImport("user32.dll")] public static extern bool SetCursorPos(int X, int Y);
  [DllImport("user32.dll")] public static extern void mouse_event(uint dwFlags, int dx, int dy, uint dwData, UIntPtr dwExtraInfo);
  [DllImport("user32.dll")] public static extern int GetSystemMetrics(int nIndex);
  [DllImport("user32.dll", SetLastError=true)] public static extern uint SendInput(uint nInputs, INPUT[] pInputs, int cbSize);

  [StructLayout(LayoutKind.Sequential)]
  public struct MOUSEINPUT { public int dx, dy; public uint mouseData, dwFlags, time; public UIntPtr dwExtraInfo; }
  [StructLayout(LayoutKind.Sequential)]
  public struct KEYBDINPUT { public ushort wVk, wScan; public uint dwFlags, time; public UIntPtr dwExtraInfo; }
  [StructLayout(LayoutKind.Explicit)]
  public struct INPUTUNION { [FieldOffset(0)] public MOUSEINPUT mi; [FieldOffset(0)] public KEYBDINPUT ki; }
  [StructLayout(LayoutKind.Sequential)]
  public struct INPUT { public uint type; public INPUTUNION U; }
  public struct RECT { public int Left, Top, Right, Bottom; }

  public static void EnableDpiV2() {
    try { SetProcessDpiAwarenessContext(new IntPtr(-4)); }
    catch { try { SetProcessDPIAware(); } catch {} }
  }

  public static void AttachAndFocus(IntPtr hwnd) {
    if (hwnd == IntPtr.Zero) return;
    if (IsIconic(hwnd)) ShowWindow(hwnd, 9);
    else ShowWindow(hwnd, 5);
    IntPtr fg = GetForegroundWindow();
    uint pidDummy = 0;
    uint curTid = GetCurrentThreadId();
    uint fgTid = (fg != IntPtr.Zero) ? GetWindowThreadProcessId(fg, out pidDummy) : 0;
    uint tgtTid = GetWindowThreadProcessId(hwnd, out pidDummy);
    if (fgTid != 0 && fgTid != curTid) AttachThreadInput(curTid, fgTid, true);
    if (tgtTid != 0 && tgtTid != curTid) AttachThreadInput(curTid, tgtTid, true);
    keybd_event(0x12, 0, 0, UIntPtr.Zero);
    keybd_event(0x12, 0, 2, UIntPtr.Zero);
    BringWindowToTop(hwnd);
    SetForegroundWindow(hwnd);
    SwitchToThisWindow(hwnd, true);
    if (fgTid != 0 && fgTid != curTid) AttachThreadInput(curTid, fgTid, false);
    if (tgtTid != 0 && tgtTid != curTid) AttachThreadInput(curTid, tgtTid, false);
  }

  public static void ClickAt(int x, int y) {
    int vx = GetSystemMetrics(76), vy = GetSystemMetrics(77);
    int vw = Math.Max(2, GetSystemMetrics(78) > 0 ? GetSystemMetrics(78) : GetSystemMetrics(0));
    int vh = Math.Max(2, GetSystemMetrics(79) > 0 ? GetSystemMetrics(79) : GetSystemMetrics(1));
    int ax = Math.Max(0, Math.Min(65535, (int)Math.Round((x - vx) * 65535.0 / (vw - 1))));
    int ay = Math.Max(0, Math.Min(65535, (int)Math.Round((y - vy) * 65535.0 / (vh - 1))));
    uint mv = 0x0001 | 0x8000 | 0x4000;
    INPUT[] evs = new INPUT[3];
    evs[0].type = 0; evs[0].U.mi = new MOUSEINPUT { dx = ax, dy = ay, dwFlags = mv };
    evs[1].type = 0; evs[1].U.mi = new MOUSEINPUT { dx = ax, dy = ay, dwFlags = mv | 0x0002 };
    evs[2].type = 0; evs[2].U.mi = new MOUSEINPUT { dx = ax, dy = ay, dwFlags = mv | 0x0004 };
    if (SendInput(3, evs, Marshal.SizeOf(typeof(INPUT))) == 0) {
      SetCursorPos(x, y);
      mouse_event(0x0002, 0, 0, 0, UIntPtr.Zero);
      mouse_event(0x0004, 0, 0, 0, UIntPtr.Zero);
    }
  }

  public static void SendVirtualKey(ushort vk) {
    INPUT[] evs = new INPUT[2];
    evs[0].type = 1; evs[0].U.ki = new KEYBDINPUT { wVk = vk, dwFlags = 0 };
    evs[1].type = 1; evs[1].U.ki = new KEYBDINPUT { wVk = vk, dwFlags = 0x0002 };
    SendInput(2, evs, Marshal.SizeOf(typeof(INPUT)));
  }

  public static void SendKeyChord(ushort vkMod, ushort vkKey) {
    if (vkMod == 0) { SendVirtualKey(vkKey); return; }
    INPUT[] evs = new INPUT[4];
    evs[0].type = 1; evs[0].U.ki = new KEYBDINPUT { wVk = vkMod, dwFlags = 0 };
    evs[1].type = 1; evs[1].U.ki = new KEYBDINPUT { wVk = vkKey, dwFlags = 0 };
    evs[2].type = 1; evs[2].U.ki = new KEYBDINPUT { wVk = vkKey, dwFlags = 0x0002 };
    evs[3].type = 1; evs[3].U.ki = new KEYBDINPUT { wVk = vkMod, dwFlags = 0x0002 };
    SendInput(4, evs, Marshal.SizeOf(typeof(INPUT)));
  }

  public static bool TypeUnicode(string text) {
    if (string.IsNullOrEmpty(text)) return true;
    var list = new List<INPUT>();
    for (int i = 0; i < text.Length; i++) {
      char ch = text[i];
      if (ch == '\r') continue;
      if (ch == '\n') {
        list.Add(new INPUT { type = 1, U = new INPUTUNION { ki = new KEYBDINPUT { wVk = 0x0D, dwFlags = 0 } } });
        list.Add(new INPUT { type = 1, U = new INPUTUNION { ki = new KEYBDINPUT { wVk = 0x0D, dwFlags = 0x0002 } } });
      } else {
        ushort sc = (ushort)ch;
        list.Add(new INPUT { type = 1, U = new INPUTUNION { ki = new KEYBDINPUT { wVk = 0, wScan = sc, dwFlags = 0x0004 } } });
        list.Add(new INPUT { type = 1, U = new INPUTUNION { ki = new KEYBDINPUT { wVk = 0, wScan = sc, dwFlags = 0x0004 | 0x0002 } } });
      }
    }
    if (list.Count == 0) return true;
    int cb = Marshal.SizeOf(typeof(INPUT));
    for (int off = 0; off < list.Count; off += 64) {
      int n = Math.Min(64, list.Count - off);
      INPUT[] slice = list.GetRange(off, n).ToArray();
      if (SendInput((uint)n, slice, cb) == 0) return false;
    }
    return true;
  }

  public static List<object[]> ListTopWindows() {
    var list = new List<object[]>();
    EnumWindows((h, lp) => {
      if (!IsWindowVisible(h)) return true;
      int len = GetWindowTextLength(h);
      if (len <= 0) return true;
      var sb = new StringBuilder(len + 1);
      GetWindowText(h, sb, sb.Capacity);
      string t = sb.ToString().Trim();
      if (string.IsNullOrEmpty(t)) return true;
      uint pid = 0;
      GetWindowThreadProcessId(h, out pid);
      list.Add(new object[] { (long)h, (int)pid, t });
      return true;
    }, IntPtr.Zero);
    return list;
  }
}
"@
}
[MbaWin]::EnableDpiV2()
Add-Type -AssemblyName System.Windows.Forms
function Find-MbaWindow([string]$needle) {
  Get-Process | Where-Object {
    $_.MainWindowHandle -ne 0 -and
    (($_.ProcessName + $_.MainWindowTitle).ToLower() -replace '[^a-z0-9]','').Contains($needle)
  } | Select-Object -First 1
}
function Get-MbaScreens {
  [System.Windows.Forms.Screen]::AllScreens | ForEach-Object {
    $a = $_.WorkingArea
    @{ x = $a.X; y = $a.Y; w = $a.Width; h = $a.Height; primary = $_.Primary }
  }
}
"""

_WIN_AUDIO_PRELUDE = r"""
if (-not ('MbaAudio' -as [type])) {
Add-Type @"
using System;
using System.Runtime.InteropServices;
[Guid("5CDF2C82-841E-4546-9722-0CF74078229A"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IAudioEndpointVolume {
  int f(); int g(); int h(); int i();
  int SetMasterVolumeLevelScalar(float fLevel, Guid pguidEventContext);
  int j();
  int GetMasterVolumeLevelScalar(out float pfLevel);
  int k(); int l(); int m(); int n();
  int SetMute([MarshalAs(UnmanagedType.Bool)] bool bMute, Guid pguidEventContext);
  int GetMute(out bool pbMute);
}
[Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IMMDevice { int Activate(ref Guid id, int clsCtx, int activationParams, out IAudioEndpointVolume aev); }
[Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IMMDeviceEnumerator { int f(); int GetDefaultAudioEndpoint(int dataFlow, int role, out IMMDevice endpoint); }
[ComImport, Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")] class MMDeviceEnumeratorComObject { }
public class MbaAudio {
  static IAudioEndpointVolume Vol() {
    var e = new MMDeviceEnumeratorComObject() as IMMDeviceEnumerator;
    IMMDevice dev = null;
    Marshal.ThrowExceptionForHR(e.GetDefaultAudioEndpoint(0, 1, out dev));
    IAudioEndpointVolume v = null;
    var id = typeof(IAudioEndpointVolume).GUID;
    Marshal.ThrowExceptionForHR(dev.Activate(ref id, 23, 0, out v));
    return v;
  }
  public static float Get() { float v = -1; Marshal.ThrowExceptionForHR(Vol().GetMasterVolumeLevelScalar(out v)); return v; }
  public static void Set(float v) {
    var a = Vol();
    Marshal.ThrowExceptionForHR(a.SetMute(false, Guid.Empty));
    Marshal.ThrowExceptionForHR(a.SetMasterVolumeLevelScalar(v, Guid.Empty));
  }
  public static bool GetMute() { bool m = false; Marshal.ThrowExceptionForHR(Vol().GetMute(out m)); return m; }
  public static void SetMute(bool m) { Marshal.ThrowExceptionForHR(Vol().SetMute(m, Guid.Empty)); }
}
"@
}
"""


def _ps_quote(val: str) -> str:
    return "'" + str(val or "").replace("'", "''") + "'"


def _squash(val: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (val or "").lower())


_PS_AST_RUNNER = (
    "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;"
    "$__e=$null;"
    "$__ast=[System.Management.Automation.Language.Parser]::ParseInput("
    "$env:MBA_OS_EXEC_SCRIPT,[ref]$null,[ref]$__e);"
    "if($__e -and $__e.Count -gt 0){"
    "[Console]::Error.WriteLine(('__MBA_PS_PARSE__:'+$__e[0].Message));"
    "exit 199"
    "};"
    "& $__ast.GetScriptBlock() | Out-Default;"
    "if($LASTEXITCODE){exit $LASTEXITCODE}"
)


def _run_ps(script: str, timeout_s: float = 20.0) -> tuple[int, str, str]:
    """Run PowerShell script via env-var + AST parser + Out-Default so quotes & GUI children don't hang."""
    if os.name != "nt":
        return 1, "", ("Windows-only feature: PowerShell/UIA desktop control is not "
                       "available on this Linux machine.")
    try:
        env = dict(os.environ)
        env["MBA_OS_EXEC_SCRIPT"] = str(script or "")
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", _PS_AST_RUNNER],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            timeout=timeout_s,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except subprocess.TimeoutExpired:
        return 124, "", f"PowerShell timed out after {timeout_s}s"
    except Exception as exc:
        return 1, "", str(exc)


def list_installed_apps(force_refresh: bool = False) -> list[dict[str, str]]:
    """Index Start Menu apps (Get-StartApps), Start Menu .lnk shortcuts, LocalAppData Programs, and App Paths."""
    global _APPS_CACHE
    if _APPS_CACHE and not force_refresh and (time.monotonic() - _APPS_CACHE[0]) < 180.0:
        return _APPS_CACHE[1]

    ps = r"""
$items = @()
try {
  Get-StartApps | ForEach-Object {
    $items += @{ name = $_.Name; target = $_.AppID; kind = 'appx' }
  }
} catch {}
foreach ($root in @('HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\*', 'HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\*')) {
  Get-ItemProperty $root -ErrorAction SilentlyContinue | ForEach-Object {
    $exe = $_.'(default)'
    if ($exe) {
      $items += @{ name = [System.IO.Path]::GetFileNameWithoutExtension($_.PSChildName); target = $exe; kind = 'exe' }
    }
  }
}
try {
  $ws = New-Object -ComObject WScript.Shell
  $menuRoots = @(
    [Environment]::GetFolderPath('Programs'),
    (Join-Path $env:ProgramData 'Microsoft\Windows\Start Menu\Programs'),
    [Environment]::GetFolderPath('Desktop')
  ) | Where-Object { $_ -and (Test-Path $_) }
  foreach ($mr in $menuRoots) {
    Get-ChildItem -Path $mr -Filter *.lnk -Recurse -ErrorAction SilentlyContinue | ForEach-Object {
      try {
        $sc = $ws.CreateShortcut($_.FullName)
        $tgt = if ($sc.TargetPath -and (Test-Path $sc.TargetPath)) { $sc.TargetPath } else { $_.FullName }
        $nm = [System.IO.Path]::GetFileNameWithoutExtension($_.Name)
        if ($nm -and $nm -notmatch '(?i)uninstall|readme|help|website') {
          $items += @{ name = $nm; target = $tgt; kind = 'exe' }
        }
      } catch {}
    }
  }
} catch {}
try {
  $localProg = Join-Path $env:LOCALAPPDATA 'Programs'
  if (Test-Path $localProg) {
    Get-ChildItem -Path $localProg -Filter *.exe -Recurse -Depth 2 -ErrorAction SilentlyContinue | ForEach-Object {
      $nm = [System.IO.Path]::GetFileNameWithoutExtension($_.Name)
      if ($nm -and $nm -notmatch '(?i)^unins|update|squirrel|crashpad|elevate|helper') {
        $items += @{ name = $nm; target = $_.FullName; kind = 'exe' }
      }
    }
  }
} catch {}
$items | ConvertTo-Json -Compress
"""
    rc, out, _ = _run_ps(ps, timeout_s=15.0)
    parsed: list[dict[str, str]] = []
    if rc == 0 and out:
        try:
            data = json.loads(out)
            if isinstance(data, dict):
                data = [data]
            for row in data or []:
                if isinstance(row, dict) and row.get("name") and row.get("target"):
                    parsed.append({
                        "name": str(row["name"]).strip(),
                        "target": str(row["target"]).strip().strip('"'),
                        "kind": str(row.get("kind") or "appx"),
                    })
        except Exception:
            pass
    _APPS_CACHE = (time.monotonic(), parsed)
    return parsed


def rank_apps(query: str, apps: list[dict[str, str]], limit: int = 6) -> list[dict[str, Any]]:
    q = (query or "").strip().lower()
    qs = _squash(q)
    scored: list[tuple[float, dict[str, str]]] = []
    for app in apps:
        nm = app["name"].lower()
        ns = _squash(nm)
        if not ns:
            continue
        if q == nm or qs == ns:
            score = 1.0
        elif nm.startswith(q) or ns.startswith(qs):
            score = 0.92
        elif q in nm or qs in ns:
            score = 0.84
        else:
            score = difflib.SequenceMatcher(None, qs, ns).ratio()
        if score >= 0.45:
            kind_pri = 2 if app.get("kind") == "exe" else (1 if "!" in str(app.get("target") or "") else 0)
            scored.append((round(score, 3), kind_pri, app))
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [{**item, "score": sc} for sc, _pri, item in scored[:limit]]


_APP_LAUNCH_ALIASES = {
    "google chrome": "chrome",
    "chrome browser": "chrome",
    "browser": "chrome",
    "microsoft edge": "msedge",
    "edge browser": "msedge",
    "edge": "msedge",
    "brave browser": "brave",
    "comet browser": "comet",
    "clip studio paint": "clip studio",
    "vs code": "visual studio code",
    "vscode": "visual studio code",
    "file explorer": "explorer",
    "task manager": "taskmgr",
    "calculator": "calc",
    "notepad": "notepad",
    "paint": "mspaint",
}

_PROTECTED_CLOSE_PROCS = {
    "explorer", "svchost", "csrss", "smss", "services", "lsass",
    "winlogon", "dwm", "system", "registry", "idle",
    "stonic ai", "mbacopilotpro", "agent_server", "antigravity",
}


def _clean_app_query(name: str) -> str:
    raw = str(name or "").strip().strip("\"'")
    cleaned = re.sub(
        r"\b(?:the|please|kindly|completely|fully|all|of|open|running|windows?|instances?|app(?:lication)?s?|programs?|software|browsers?)\b",
        " ",
        raw,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"\s+", " ", cleaned).strip().lower()
    return _APP_LAUNCH_ALIASES.get(cleaned, cleaned) or raw.lower()


def _needle(app_name: str) -> str:
    q = _clean_app_query(app_name)
    return _squash(q)[:6] or _squash(q) or _squash(app_name)[:6] or _squash(app_name)


def _multi_needles(name: str) -> list[str]:
    """Extract one or multiple process needles from phrases like 'Microsoft Edge and Google Chrome'."""
    raw_l = str(name or "").strip().lower()
    known_map = [
        ("microsoft edge", "msedge"),
        ("edge", "msedge"),
        ("google chrome", "chrome"),
        ("chrome", "chrome"),
        ("comet", "comet"),
        ("brave", "brave"),
        ("firefox", "firefox"),
        ("notepad", "notepad"),
        ("calculator", "calc"),
        ("whatsapp", "whatsapp"),
        ("yt saver", "ytsaver"),
        ("clip studio", "clipstudio"),
        ("vs code", "code"),
        ("vscode", "code"),
    ]
    matched: list[str] = []
    # Check multi-target separators ('and', 'aur', ',', '&') or multiple known apps
    parts = [p.strip() for p in re.split(r"\s*(?:,|\&|\band\b|\baur\b)\s*", raw_l) if p.strip()]
    for kw, proc in known_map:
        if re.search(rf"(?<!\w){re.escape(kw)}(?!\w)", raw_l) and proc not in matched:
            matched.append(proc)
    if len(parts) > 1:
        for part in parts:
            nd = _needle(part)
            if nd and len(nd) >= 3 and nd not in matched:
                # Skip junk tokens that only match noise
                if nd not in ("window", "app", "browse"):
                    matched.append(nd)
    if matched:
        return matched
    q_clean = _clean_app_query(name)
    if q_clean in ("browser", "web browser", "internet browser"):
        return ["chrome", "msedge", "brave", "comet", "firefox"]
    nd = _needle(q_clean)
    return [nd] if nd else []


def launch_app(name: str) -> dict[str, Any]:
    q_clean = _clean_app_query(name) or name
    apps = list_installed_apps()
    matches = rank_apps(q_clean, apps, limit=3)
    if not matches or matches[0]["score"] < 0.58:
        apps = list_installed_apps(force_refresh=True)
        matches = rank_apps(q_clean, apps, limit=3)
    if not matches or matches[0]["score"] < 0.58:
        # Try direct shell executable name / Windows alias and verify visible window
        direct_target = _APP_LAUNCH_ALIASES.get(q_clean, q_clean)
        exe_rc, _, exe_err = _run_ps(f"Start-Process {_ps_quote(direct_target)}", timeout_s=10.0)
        if exe_rc == 0:
            time.sleep(0.9)
            direct_needle = _needle(direct_target.removesuffix(".exe"))
            verify_ps = f"{_WIN_USER32_PRELUDE}\n$p = Find-MbaWindow {_ps_quote(direct_needle)}\nif ($p) {{ 'RUNNING:' + $p.ProcessName }} else {{ 'NOT_SEEN' }}"
            _, vout, _ = _run_ps(verify_ps, timeout_s=8.0)
            verified = "RUNNING:" in vout
            return {
                "ok": True,
                "verified": verified,
                "app": direct_target,
                "method": "direct_name",
                "result": f"Opened '{direct_target}' (verified={verified}).",
            }
        return {"ok": False, "verified": False, "result": f"No installed app matched '{name}'. {exe_err}".strip()}

    best = matches[0]
    for cand in matches:
        if cand["score"] >= best["score"] - 0.01 and cand.get("kind") == "exe" and os.path.exists(str(cand.get("target") or "")):
            best = cand
            break
    target = best["target"]
    needle = _needle(best["name"])

    if best["kind"] == "appx":
        launch_cmd = f"explorer.exe {_ps_quote('shell:AppsFolder\\' + target)}; Start-Sleep -Milliseconds 900"
    else:
        launch_cmd = f"Start-Process -FilePath {_ps_quote(target)}; Start-Sleep -Milliseconds 900"
    rc, _, err = _run_ps(launch_cmd, timeout_s=15.0)
    if rc != 0 and best["kind"] == "exe":
        rc, _, err = _run_ps(f"explorer.exe {_ps_quote(target)}", timeout_s=12.0)

    verify_ps = f"{_WIN_USER32_PRELUDE}\n$p = Find-MbaWindow {_ps_quote(needle)}\nif ($p) {{ 'RUNNING:' + $p.ProcessName }} else {{ 'NOT_SEEN' }}"
    _, vout, _ = _run_ps(verify_ps, timeout_s=10.0)
    verified = "RUNNING:" in vout
    if rc == 0 or verified:
        return {
            "ok": True,
            "verified": verified,
            "app": best["name"],
            "method": best["kind"],
            "result": f"Opened '{best['name']}' (verified={verified}).",
        }
    return {"ok": False, "verified": False, "result": f"Failed to launch '{best['name']}': {err}"}


def focus_app(name: str) -> dict[str, Any]:
    needle = _needle(name)
    ps = f"""{_WIN_USER32_PRELUDE}
$p = Find-MbaWindow {_ps_quote(needle)}
if (-not $p) {{ 'NOT_RUNNING'; exit 0 }}
$h = $p.MainWindowHandle
if ([MbaWin]::IsIconic($h)) {{ [void][MbaWin]::ShowWindow($h, 9) }}
[MbaWin]::keybd_event(0x12, 0, 0, [UIntPtr]::Zero)
[MbaWin]::keybd_event(0x12, 0, 2, [UIntPtr]::Zero)
[void][MbaWin]::SetForegroundWindow($h)
Start-Sleep -Milliseconds 250
$fg = [MbaWin]::GetForegroundWindow()
if ($fg -eq $h) {{ 'FOCUSED:' + $p.ProcessName }} else {{ 'ATTEMPTED:' + $p.ProcessName }}
"""
    rc, out, err = _run_ps(ps, timeout_s=12.0)
    if "NOT_RUNNING" in out:
        return {"ok": False, "verified": False, "result": f"'{name}' has no visible open window."}
    verified = "FOCUSED:" in out
    if rc == 0 and out:
        return {"ok": True, "verified": verified, "result": f"Focused window ({out})."}
    return {"ok": False, "verified": False, "result": f"Focus failed: {err}"}


def close_app(name: str, force: bool = True) -> dict[str, Any]:
    q_clean = _clean_app_query(name)
    if any(p in _squash(q_clean) for p in ("svchost", "csrss", "lsass", "winlogon", "services", "system", "explorer")):
        return {"ok": False, "verified": False, "result": f"Security guard: '{name}' cannot be terminated."}

    needles = _multi_needles(name)
    if not needles:
        return {"ok": False, "verified": False, "result": "Please specify which app or browser to close."}

    ps_needles = "@(" + ",".join(_ps_quote(n) for n in needles) + ")"
    ps_prot = "@('svchost','csrss','smss','services','lsass','winlogon','dwm','system','idle','registry','explorer','msedgewebview2','webview2','chrome_proxy','stonic ai','mbacopilotpro','antigravity')"
    force_flag = "$true" if force else "$false"
    ps = f"""{_WIN_USER32_PRELUDE}
$needles = {ps_needles}
$prot = {ps_prot}
function Test-Match($p) {{
  $pn = ([string]$p.ProcessName).ToLower() -replace '[^a-z0-9]',''
  $tl = ([string]$p.MainWindowTitle).ToLower() -replace '[^a-z0-9]',''
  $rawPn = ([string]$p.ProcessName).ToLower()
  if ($prot -contains $rawPn -or $pn.Contains('webview2')) {{ return $false }}
  foreach ($n in $needles) {{
    if ($n -and ($pn -eq $n -or $pn.Contains($n) -or ($n.Length -ge 4 -and $tl.Contains($n)))) {{
      try {{ if ($p.HasExited) {{ return $false }} }} catch {{}}
      return $true
    }}
  }}
  return $false
}}
$procs = @(Get-Process | Where-Object {{ Test-Match $_ }})
if ($procs.Count -eq 0) {{ 'NOT_RUNNING'; exit 0 }}
$names = @($procs | Select-Object -ExpandProperty ProcessName -Unique) -join ','
$procs | Where-Object {{ $_.MainWindowHandle -ne 0 }} | ForEach-Object {{ [void]$_.CloseMainWindow() }}
$procs | ForEach-Object {{ try {{ $_.Dispose() }} catch {{}} }}
Start-Sleep -Milliseconds 500
$left = @(Get-Process | Where-Object {{ Test-Match $_ }})
if ($left.Count -gt 0 -and {force_flag}) {{
  for ($try = 0; $try -lt 5 -and $left.Count -gt 0; $try++) {{
    $left | Stop-Process -Force -ErrorAction SilentlyContinue
    foreach ($lp in $left) {{
      try {{ & taskkill.exe /F /T /PID $lp.Id 2>$null | Out-Null }} catch {{}}
    }}
    $left | ForEach-Object {{ try {{ $_.Dispose() }} catch {{}} }}
    Start-Sleep -Milliseconds 350
    $left = @(Get-Process | Where-Object {{ Test-Match $_ }})
  }}
}}
$leftCount = $left.Count
$left | ForEach-Object {{ try {{ $_.Dispose() }} catch {{}} }}
if ($leftCount -eq 0) {{ "CLOSED:$names" }} else {{ "STILL_OPEN:$names|$leftCount" }}
"""
    rc, out, err = _run_ps(ps, timeout_s=18.0)
    if "NOT_RUNNING" in out:
        return {"ok": False, "not_running": True, "verified": True, "result": f"No open window or running process found for '{name}'."}
    verified = "CLOSED:" in out
    if verified:
        closed_names = out.split("CLOSED:", 1)[1].splitlines()[0].strip()
        return {"ok": True, "verified": True, "result": f"Successfully closed {q_clean or name} ({closed_names})."}
    if "STILL_OPEN:" in out:
        return {"ok": False, "verified": False, "result": f"Attempted to close '{name}' ({out.strip()}), some processes resisted."}
    return {"ok": False, "verified": False, "result": f"Close failed for '{name}': {err or out}"}


def arrange_windows(left_app: str, right_app: str) -> dict[str, Any]:
    nl = _needle(left_app)
    nr = _needle(right_app)
    ps = f"""{_WIN_USER32_PRELUDE}
$s = [System.Windows.Forms.Screen]::PrimaryScreen.WorkingArea
$half = [math]::Floor($s.Width / 2)
$targets = @({_ps_quote(nl)}, {_ps_quote(nr)})
$res = @()
for ($i = 0; $i -lt 2; $i++) {{
  $p = Find-MbaWindow $targets[$i]
  if (-not $p) {{ throw ("No open window for " + $targets[$i]) }}
  [void][MbaWin]::ShowWindow($p.MainWindowHandle, 9)
  [void][MbaWin]::MoveWindow($p.MainWindowHandle, $s.X + $i * $half, $s.Y, $half, $s.Height, $true)
  $res += $p.ProcessName
}}
'TILED:' + ($res -join '|')
"""
    rc, out, err = _run_ps(ps, timeout_s=15.0)
    if rc == 0 and "TILED:" in out:
        return {"ok": True, "verified": True, "result": f"Tiled side-by-side: {out}."}
    return {"ok": False, "verified": False, "result": f"Arrange windows failed: {err or out}"}


def move_to_display(app: str, display: str = "next") -> dict[str, Any]:
    needle = _needle(app)
    want = (display or "next").strip().lower()
    want = {"main": "primary", "first": "1", "second": "2", "other": "next"}.get(want, want)
    ps = f"""{_WIN_USER32_PRELUDE}
$p = Find-MbaWindow {_ps_quote(needle)}
if (-not $p) {{ throw 'Window not found' }}
$h = $p.MainWindowHandle
[void][MbaWin]::ShowWindow($h, 9)
$r = New-Object MbaWin+RECT; [void][MbaWin]::GetWindowRect($h, [ref]$r)
$cx = ($r.Left + $r.Right) / 2; $cy = ($r.Top + $r.Bottom) / 2
$screens = @(Get-MbaScreens)
if ($screens.Length -lt 2 -and {_ps_quote(want)} -eq 'next') {{ 'SINGLE_DISPLAY'; exit 0 }}
$all = [System.Windows.Forms.Screen]::AllScreens
$cur = 0
for ($i = 0; $i -lt $all.Length; $i++) {{
  $b = $all[$i].Bounds
  if ($cx -ge $b.Left -and $cx -lt $b.Right -and $cy -ge $b.Top -and $cy -lt $b.Bottom) {{ $cur = $i }}
}}
$want = {_ps_quote(want)}
$target = if ($want -eq 'next') {{ ($cur + 1) % $screens.Length }} elseif ($want -eq 'primary') {{ 0 }} else {{ [int]$want - 1 }}
if ($target -lt 0 -or $target -ge $screens.Length) {{ throw "Invalid display: $want" }}
$s = $screens[$target]
$w = [math]::Min(($r.Right - $r.Left), $s.w); $hh = [math]::Min(($r.Bottom - $r.Top), $s.h)
[void][MbaWin]::MoveWindow($h, $s.x + [math]::Floor(($s.w - $w)/2), $s.y + [math]::Floor(($s.h - $hh)/2), $w, $hh, $true)
"MOVED:$cur->$target"
"""
    rc, out, err = _run_ps(ps, timeout_s=15.0)
    if "SINGLE_DISPLAY" in out:
        return {"ok": True, "verified": True, "result": "Only 1 monitor is connected."}
    if rc == 0 and "MOVED:" in out:
        return {"ok": True, "verified": True, "result": f"Moved '{app}' window ({out})."}
    return {"ok": False, "verified": False, "result": f"Move display failed: {err or out}"}


def set_volume(level: int) -> dict[str, Any]:
    lvl = max(0, min(100, int(level)))
    scalar = round(lvl / 100.0, 3)
    ps = f"""{_WIN_AUDIO_PRELUDE}
[MbaAudio]::Set([float]{scalar})
[math]::Round([MbaAudio]::Get() * 100)
"""
    rc, out, err = _run_ps(ps, timeout_s=15.0)
    if rc == 0 and out:
        last_line = out.splitlines()[-1].strip()
        try:
            actual = int(float(last_line))
            return {"ok": True, "verified": abs(actual - lvl) <= 2, "result": f"Volume set to {actual}% (requested {lvl}%)."}
        except Exception:
            pass
    return {"ok": False, "verified": False, "result": f"Failed to set volume: {err or out}"}


def get_audio_state() -> dict[str, Any]:
    ps = f"""{_WIN_AUDIO_PRELUDE}
@{{ level = [math]::Round([MbaAudio]::Get() * 100); muted = [bool][MbaAudio]::GetMute() }} | ConvertTo-Json -Compress
"""
    rc, out, err = _run_ps(ps, timeout_s=10.0)
    if rc == 0 and out:
        try:
            d = json.loads(out.splitlines()[-1])
            return {"ok": True, "level": int(d.get("level", 0)), "muted": bool(d.get("muted", False))}
        except Exception:
            pass
    return {"ok": False, "level": None, "muted": False, "result": err or out or "Audio state unavailable"}


def set_mute(muted: bool = True) -> dict[str, Any]:
    flag = "$true" if muted else "$false"
    ps = f"""{_WIN_AUDIO_PRELUDE}
[MbaAudio]::SetMute({flag})
@{{ level = [math]::Round([MbaAudio]::Get() * 100); muted = [bool][MbaAudio]::GetMute() }} | ConvertTo-Json -Compress
"""
    rc, out, err = _run_ps(ps, timeout_s=10.0)
    if rc == 0 and out:
        try:
            d = json.loads(out.splitlines()[-1])
            m = bool(d.get("muted", muted))
            return {"ok": True, "verified": m == bool(muted), "muted": m, "level": int(d.get("level", 0)),
                    "result": f"Audio {'muted' if m else 'unmuted'} (volume {d.get('level', 0)}%)."}
        except Exception:
            pass
    return {"ok": False, "verified": False, "result": f"Mute failed: {err or out}"}


def get_brightness() -> dict[str, Any]:
    ps = "try { $b = Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness -ErrorAction Stop | Select-Object -First 1; @{ ok=$true; level=[int]$b.CurrentBrightness } | ConvertTo-Json -Compress } catch { @{ ok=$false; level=$null } | ConvertTo-Json -Compress }"
    rc, out, _ = _run_ps(ps, timeout_s=8.0)
    if rc == 0 and out:
        try:
            d = json.loads(out.splitlines()[-1])
            return {"ok": bool(d.get("ok")), "level": d.get("level"), "supported": bool(d.get("ok"))}
        except Exception:
            pass
    return {"ok": False, "level": None, "supported": False}


def set_brightness(level: int) -> dict[str, Any]:
    lvl = max(0, min(100, int(level)))
    ps = f"""try {{
  $m = Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods -ErrorAction Stop | Select-Object -First 1
  if (-not $m) {{ throw 'No WMI brightness display' }}
  [void]$m.WmiSetBrightness(1, {lvl})
  Start-Sleep -Milliseconds 120
  $cur = (Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness | Select-Object -First 1).CurrentBrightness
  @{{ ok=$true; level=[int]$cur }} | ConvertTo-Json -Compress
}} catch {{
  @{{ ok=$false; error=$_.Exception.Message }} | ConvertTo-Json -Compress
}}"""
    rc, out, err = _run_ps(ps, timeout_s=10.0)
    if rc == 0 and out:
        try:
            d = json.loads(out.splitlines()[-1])
            if d.get("ok"):
                actual = int(d.get("level", lvl))
                return {"ok": True, "verified": abs(actual - lvl) <= 5, "level": actual,
                        "result": f"Screen brightness set to {actual}%."}
            return {"ok": False, "verified": False, "result": f"Brightness control unsupported on this display ({d.get('error') or 'DDC/WMI unavailable'})."}
        except Exception:
            pass
    return {"ok": False, "verified": False, "result": f"Brightness failed: {err or out}"}


def _linux_clipboard_cmds() -> tuple[list[str] | None, list[str] | None]:
    """(get_cmd, set_cmd) for wl-clipboard / xclip / xsel, else (None, None)."""
    import shutil
    if shutil.which("wl-paste") and shutil.which("wl-copy"):
        return ["wl-paste", "--no-newline"], ["wl-copy"]
    if shutil.which("xclip"):
        return (["xclip", "-selection", "clipboard", "-o"],
                ["xclip", "-selection", "clipboard", "-i"])
    if shutil.which("xsel"):
        return ["xsel", "--clipboard", "--output"], ["xsel", "--clipboard", "--input"]
    if shutil.which("pbpaste") and shutil.which("pbcopy"):
        return ["pbpaste"], ["pbcopy"]
    return None, None


def get_clipboard() -> dict[str, Any]:
    if os.name != "nt":
        get_cmd, _ = _linux_clipboard_cmds()
        if get_cmd:
          try:
              proc = subprocess.run(get_cmd, capture_output=True, text=True,
                                    encoding="utf-8", errors="replace", timeout=8)
              if proc.returncode != 0:
                  return {"ok": False, "verified": False, "text": "",
                          "result": f"Clipboard read failed: {(proc.stderr or '').strip()[:200]}"}
              txt = proc.stdout
              return {"ok": True, "verified": True, "text": txt, "preview": txt[:300],
                      "result": f"Clipboard ({len(txt)} chars):\n{txt[:1200]}" if txt else "Clipboard abhi khali hai."}
          except Exception as exc:
              return {"ok": False, "verified": False, "text": "",
                      "result": f"Clipboard read failed: {exc}"}
    ps = "$txt = Get-Clipboard -Raw -ErrorAction SilentlyContinue; @{ ok=$true; text=if($txt){[string]$txt}else{''} } | ConvertTo-Json -Compress"
    rc, out, err = _run_ps(ps, timeout_s=8.0)
    if rc == 0 and out:
        try:
            d = json.loads(out.splitlines()[-1])
            txt = str(d.get("text") or "")
            return {"ok": True, "verified": True, "text": txt, "preview": txt[:300],
                    "result": f"Clipboard ({len(txt)} chars):\n{txt[:1200]}" if txt else "Clipboard abhi khali hai."}
        except Exception:
            pass
    hint = (" Install wl-clipboard (Wayland) or xclip/xsel (X11)."
            if os.name != "nt" else "")
    return {"ok": False, "verified": False, "text": "",
            "result": f"Clipboard read failed: {err or out}.{hint}"}


def set_clipboard(text: str) -> dict[str, Any]:
    val = str(text or "")
    if os.name != "nt":
        _, set_cmd = _linux_clipboard_cmds()
        if set_cmd:
          try:
              proc = subprocess.run(set_cmd, input=val, capture_output=True, text=True,
                                    encoding="utf-8", errors="replace", timeout=8)
              if proc.returncode != 0:
                  return {"ok": False, "verified": False,
                          "result": f"Clipboard copy failed: {(proc.stderr or '').strip()[:200]}"}
              back = get_clipboard()
              verified = bool(back.get("ok")) and back.get("text") == val
              return {"ok": True, "verified": verified, "len": len(val),
                      "result": f"Clipboard mein copy ho gaya ({len(val)} chars)."}
          except Exception as exc:
              return {"ok": False, "verified": False, "result": f"Clipboard copy failed: {exc}"}
    ps = f"Set-Clipboard -Value {_ps_quote(val)}; $check = Get-Clipboard -Raw -ErrorAction SilentlyContinue; @{{ ok=($check -eq {_ps_quote(val)}); len=([string]$check).Length }} | ConvertTo-Json -Compress"
    rc, out, err = _run_ps(ps, timeout_s=8.0)
    if rc == 0 and out:
        try:
            d = json.loads(out.splitlines()[-1])
            if d.get("ok"):
                return {"ok": True, "verified": True, "len": int(d.get("len", len(val))),
                        "result": f"Clipboard mein copy ho gaya ({len(val)} chars)."}
        except Exception:
            pass
    return {"ok": False, "verified": False, "result": f"Clipboard copy failed: {err or out}"}


def media_control(action: str) -> dict[str, Any]:
    act = str(action or "play_pause").strip().lower().replace("-", "_").replace(" ", "_")
    vk_map = {
        "play_pause": (0xB3, "Play / Pause"),
        "play": (0xB3, "Play / Pause"),
        "pause": (0xB3, "Play / Pause"),
        "next": (0xB0, "Next Track"),
        "next_track": (0xB0, "Next Track"),
        "prev": (0xB1, "Previous Track"),
        "previous": (0xB1, "Previous Track"),
        "previous_track": (0xB1, "Previous Track"),
        "stop": (0xB2, "Stop Media"),
        "mute": (0xAD, "Mute Toggle"),
        "vol_up": (0xAF, "Volume Up"),
        "vol_down": (0xAE, "Volume Down"),
    }
    if act not in vk_map:
        return {"ok": False, "verified": False, "result": f"Unknown media action '{action}'."}
    vk, label = vk_map[act]
    ps = f"""{_WIN_USER32_PRELUDE}
[MbaWin]::keybd_event([byte]{vk}, 0, 0, [UIntPtr]::Zero)
Start-Sleep -Milliseconds 35
[MbaWin]::keybd_event([byte]{vk}, 0, 2, [UIntPtr]::Zero)
'MEDIA_OK'
"""
    rc, out, err = _run_ps(ps, timeout_s=8.0)
    if rc == 0 and "MEDIA_OK" in out:
        return {"ok": True, "verified": True, "action": act, "result": f"Media command '{label}' bhej di gayi."}
    return {"ok": False, "verified": False, "result": f"Media control failed: {err or out}"}


def window_state(app: str, state: str = "restore") -> dict[str, Any]:
    needle = _needle(app)
    st_low = str(state or "restore").strip().lower()
    sw_map = {"minimize": 6, "min": 6, "maximize": 3, "max": 3, "restore": 9, "normal": 9}
    if st_low not in sw_map:
        return {"ok": False, "verified": False, "result": f"Invalid window state '{state}' (use minimize|maximize|restore)."}
    sw_cmd = sw_map[st_low]
    ps = f"""{_WIN_USER32_PRELUDE}
$p = Find-MbaWindow {_ps_quote(needle)}
if (-not $p) {{ throw 'Window not found' }}
[void][MbaWin]::ShowWindow($p.MainWindowHandle, {sw_cmd})
if ({sw_cmd} -ne 6) {{ [void][MbaWin]::SetForegroundWindow($p.MainWindowHandle) }}
@{{ ok=$true; process=$p.ProcessName; title=$p.MainWindowTitle; state={_ps_quote(st_low)} }} | ConvertTo-Json -Compress
"""
    rc, out, err = _run_ps(ps, timeout_s=10.0)
    if rc == 0 and out:
        try:
            d = json.loads(out.splitlines()[-1])
            return {"ok": True, "verified": True, **d, "result": f"Window '{d.get('title') or app}' -> {st_low}."}
        except Exception:
            pass
    return {"ok": False, "verified": False, "result": f"Window control failed for '{app}': {err or out}"}


def pc_power_action(action: str, *, confirmed: bool = False) -> dict[str, Any]:
    act = str(action or "").strip().lower()
    if act == "lock":
        if os.name == "nt":
            subprocess.Popen(["rundll32.exe", "user32.dll,LockWorkStation"], shell=False, close_fds=True)
            return {"ok": True, "verified": True, "action": "lock", "result": "PC lock screen activate kar diya hai."}
        if sys.platform.startswith("linux"):
            subprocess.Popen(["loginctl", "lock-session"], shell=False, close_fds=True)
            return {"ok": True, "verified": True, "action": "lock", "result": "PC lock screen activate kar diya hai."}
        return {"ok": False, "verified": False, "result": "Lock sirf Windows/Linux par supported hai."}
    if act not in ("sleep", "restart", "shutdown"):
        return {"ok": False, "verified": False, "result": f"Unsupported power action '{action}'. Use lock|sleep|restart|shutdown."}
    if not confirmed:
        return {
            "ok": False,
            "verified": False,
            "requiresApproval": True,
            "action": act,
            "result": f"Safety check: '{act.upper()}' chalane ke liye card par Approve confirm karein.",
        }
    if os.name == "nt":
        if act == "sleep":
            subprocess.Popen(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"], shell=False, close_fds=True)
        elif act == "restart":
            subprocess.Popen(["shutdown", "/r", "/t", "5"], shell=False, close_fds=True)
        elif act == "shutdown":
            subprocess.Popen(["shutdown", "/s", "/t", "5"], shell=False, close_fds=True)
        return {"ok": True, "verified": True, "action": act, "result": f"PC {act} sequence start kar di gayi (5s)."}
    return {"ok": False, "verified": False, "result": "Power actions sirf Windows par supported hain."}


def _linux_telemetry() -> dict[str, Any]:
    """Real Linux telemetry from /proc + statvfs (no fake zeros)."""
    import shutil
    ram_total_gb = ram_used_gb = 0.0
    ram_pct = 0
    try:
        info = {}
        with open("/proc/meminfo", encoding="utf-8") as fh:
            for line in fh:
                parts = line.split(":")
                if len(parts) == 2:
                    info[parts[0]] = int(parts[1].split()[0])  # kB
        total_kb = info.get("MemTotal", 0)
        avail_kb = info.get("MemAvailable", info.get("MemFree", 0))
        if total_kb:
            ram_total_gb = round(total_kb / (1024 ** 2), 1)
            ram_used_gb = round((total_kb - avail_kb) / (1024 ** 2), 1)
            ram_pct = int(round((total_kb - avail_kb) * 100 / total_kb))
    except Exception:
        pass
    uptime_sec = 0
    try:
        with open("/proc/uptime", encoding="utf-8") as fh:
            uptime_sec = int(float(fh.read().split()[0]))
    except Exception:
        pass
    disks = []
    try:
        tot, used, free = shutil.disk_usage("/")
        disks.append({"drive": "/", "total_gb": round(tot / (1024 ** 3), 1),
                      "free_gb": round(free / (1024 ** 3), 1),
                      "used_pct": int(round(used * 100 / tot)) if tot else 0})
    except Exception:
        pass
    battery = None
    try:
        import glob
        for cap_path in sorted(glob.glob("/sys/class/power_supply/BAT*/capacity")):
            with open(cap_path, encoding="utf-8") as fh:
                pct = int(fh.read().strip())
            status = ""
            try:
                with open(cap_path.replace("capacity", "status"), encoding="utf-8") as fh:
                    status = fh.read().strip()
            except Exception:
                pass
            battery = {"percent": pct, "charging": status.lower() == "charging"}
            break
    except Exception:
        pass
    load = None
    try:
        load = round(os.getloadavg()[0], 2)
    except Exception:
        pass
    return {
        "ok": True, "platform": sys.platform,
        "cpu_percent": None, "cpu_cores": os.cpu_count() or 1, "load_avg_1m": load,
        "ram_used_gb": ram_used_gb, "ram_total_gb": ram_total_gb,
        "ram_percent": ram_pct, "uptime_seconds": uptime_sec,
        "disks": disks, "battery": battery, "volume": None, "muted": False,
        "brightness": None, "clipboard_preview": "", "active_window": None,
        "windows": [], "ts": int(time.time() * 1000),
    }


def get_system_telemetry() -> dict[str, Any]:
    """Return fast unified live OS telemetry (CPU, RAM, disks, battery, audio, brightness, uptime, active windows)."""
    if os.name != "nt":
        return _linux_telemetry()
    import ctypes
    import shutil

    ram_total_gb = 0.0
    ram_used_gb = 0.0
    ram_pct = 0
    uptime_sec = 0
    cpu_cores = os.cpu_count() or 1
    if os.name == "nt":
        try:
            class _MEMSTAT(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]
            st = _MEMSTAT()
            st.dwLength = ctypes.sizeof(st)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
                ram_total_gb = round(st.ullTotalPhys / (1024**3), 1)
                ram_used_gb = round((st.ullTotalPhys - st.ullAvailPhys) / (1024**3), 1)
                ram_pct = int(st.dwMemoryLoad)
            uptime_sec = int(ctypes.windll.kernel32.GetTickCount64() // 1000)
        except Exception:
            pass

    disks: list[dict[str, Any]] = []
    for drv in ("C:\\", "D:\\", "E:\\", "F:\\"):
        if os.path.exists(drv):
            try:
                tot, used, free = shutil.disk_usage(drv)
                if tot > 0:
                    disks.append({
                        "drive": drv.rstrip("\\"),
                        "total_gb": round(tot / (1024**3), 1),
                        "free_gb": round(free / (1024**3), 1),
                        "used_pct": int(round((used / tot) * 100)),
                    })
            except Exception:
                pass

    cpu_pct_val: int | None = None
    if os.name == "nt":
        try:
            class _FILETIME(ctypes.Structure):
                _fields_ = [("dwLowDateTime", ctypes.c_uint32), ("dwHighDateTime", ctypes.c_uint32)]
            def _ft_int(ft):
                return (int(ft.dwHighDateTime) << 32) | int(ft.dwLowDateTime)
            i1, k1, u1 = _FILETIME(), _FILETIME(), _FILETIME()
            i2, k2, u2 = _FILETIME(), _FILETIME(), _FILETIME()
            if ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(i1), ctypes.byref(k1), ctypes.byref(u1)):
                time.sleep(0.08)
                if ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(i2), ctypes.byref(k2), ctypes.byref(u2)):
                    idle_d = _ft_int(i2) - _ft_int(i1)
                    kern_d = _ft_int(k2) - _ft_int(k1)
                    user_d = _ft_int(u2) - _ft_int(u1)
                    tot_d = kern_d + user_d
                    if tot_d > 0:
                        cpu_pct_val = max(0, min(100, int(round((tot_d - idle_d) * 100.0 / tot_d))))
        except Exception:
            cpu_pct_val = None

    ps = f"""{_WIN_AUDIO_PRELUDE}
{_WIN_USER32_PRELUDE}
$bat = $null
try {{
  $b = Get-CimInstance Win32_Battery -ErrorAction Stop | Select-Object -First 1
  if ($b) {{ $bat = @{{ percent=[int]$b.EstimatedChargeRemaining; charging=($b.BatteryStatus -eq 2) }} }}
}} catch {{}}
$br = $null
try {{ $br = [int](Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness -ErrorAction Stop | Select-Object -First 1).CurrentBrightness }} catch {{}}
$vol = $null; $muted = $false
try {{ $vol = [math]::Round([MbaAudio]::Get() * 100); $muted = [bool][MbaAudio]::GetMute() }} catch {{}}
$cb = ''
try {{ $cbt = Get-Clipboard -Raw -ErrorAction SilentlyContinue; if ($cbt) {{ $cb = ([string]$cbt).Substring(0, [math]::Min(160, ([string]$cbt).Length)) }} }} catch {{}}
$fg = [long][MbaWin]::GetForegroundWindow()
$procs = @{{}}; Get-Process | ForEach-Object {{ $procs[$_.Id] = $_.ProcessName }}
$wins = @([MbaWin]::ListTopWindows() | ForEach-Object {{
  $hw = [long]$_[0]; $pidv = [int]$_[1]; $ttl = [string]$_[2]
  if ($ttl -in @('Program Manager','Settings','Windows Input Experience','Microsoft Text Input Application')) {{ return }}
  @{{ pid=$pidv; process=if($procs.ContainsKey($pidv)){{$procs[$pidv]}}else{{'app'}}; title=$ttl; foreground=($hw -eq $fg) }}
}} | Select-Object -First 18)
@{{ battery=$bat; brightness=$br; volume=$vol; muted=$muted; clipboard=$cb; windows=$wins }} | ConvertTo-Json -Compress -Depth 4
"""
    rc, out, _ = _run_ps(ps, timeout_s=8.0)
    ps_data: dict[str, Any] = {}
    if rc == 0 and out:
        try:
            ps_data = json.loads(out.splitlines()[-1]) or {}
        except Exception:
            ps_data = {}

    wins_raw = ps_data.get("windows") or []
    if isinstance(wins_raw, dict):
        wins_raw = [wins_raw]
    active_win = next((w for w in wins_raw if w.get("foreground")), wins_raw[0] if wins_raw else None)

    return {
        "ok": True,
        "cpu_percent": cpu_pct_val,
        "cpu_cores": cpu_cores,
        "ram_used_gb": ram_used_gb,
        "ram_total_gb": ram_total_gb,
        "ram_percent": ram_pct,
        "uptime_seconds": uptime_sec,
        "disks": disks,
        "battery": ps_data.get("battery"),
        "volume": ps_data.get("volume"),
        "muted": bool(ps_data.get("muted", False)),
        "brightness": ps_data.get("brightness"),
        "clipboard_preview": str(ps_data.get("clipboard") or ""),
        "active_window": active_win,
        "windows": wins_raw,
        "ts": int(time.time() * 1000),
    }


def locate_file(query: str, root: str = "") -> dict[str, Any]:
    q = (query or "").strip()
    if len(q) < 2:
        return {"ok": False, "verified": False, "result": "Query must be at least 2 characters."}
    roots = [Path(root).expanduser()] if root else [
        Path.home() / "Desktop",
        Path.home() / "Documents",
        Path.home() / "Downloads",
    ]
    hits: list[tuple[float, str]] = []
    ql = q.lower()
    for base in roots:
        if not base.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames if d not in (".git", "node_modules", "venv", "__pycache__")]
            for fn in filenames:
                if ql in fn.lower():
                    fp = os.path.join(dirpath, fn)
                    try:
                        hits.append((os.path.getmtime(fp), fp))
                    except OSError:
                        hits.append((0.0, fp))
                    if len(hits) >= 40:
                        break
            if len(hits) >= 40:
                break
    hits.sort(key=lambda x: x[0], reverse=True)
    paths = [p for _, p in hits[:15]]
    if not paths:
        return {"ok": False, "verified": True, "result": f"No files matching '{q}' found in Desktop/Documents/Downloads."}
    return {"ok": True, "verified": True, "files": paths, "result": "Found files:\n" + "\n".join(paths)}


def _should_retry_cmd(cmd: str, rc: int, stderr: str) -> bool:
    """True when PS AST parse failed on classic cmd.exe syntax (e.g. ``&&``, ``||``, ``dir /s``)."""
    if rc != 199 and "__MBA_PS_PARSE__:" not in str(stderr or ""):
        return False
    low = str(cmd or "").strip().lower()
    if not low or "\n" in low:
        return False
    if "$env:" in low or "$_" in low or "get-" in low or "set-" in low:
        return False
    return ("&&" in low or "||" in low or low.startswith(("dir ", "copy ", "move ", "ren ", "type ", "start ", "mklink ", "cd /d ")))


def _run_cmd_fallback(command: str, cwd: str, timeout_s: float) -> tuple[int, str, str]:
    """Execute one-line cmd.exe compatible commands when PS 5.1 rejects ``&&`` / ``||``."""
    safe_cwd = cwd if os.path.isdir(cwd) else str(Path.home())
    cmd_line = f"{command} && echo {_CWD_MARK}%CD%"
    try:
        proc = subprocess.run(
            ["cmd.exe", "/d", "/c", cmd_line],
            cwd=safe_cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except subprocess.TimeoutExpired:
        return 124, "", f"cmd.exe timed out after {timeout_s}s"
    except Exception as exc:
        return 1, "", str(exc)


def _shell_exec_posix(cmd: str, session_id: str, cwd: str, secs: int) -> dict[str, Any]:
    """Linux/macOS shell session: /bin/sh with `cd` persisted across calls."""
    import shlex
    wrapped = f"{cmd}\n__mba_rc=$?\nprintf '\\n{_CWD_MARK}%s\\n' \"$PWD\"\nexit $__mba_rc"
    try:
        proc = subprocess.run(
            ["/bin/sh", "-c", wrapped],
            cwd=cwd if os.path.isdir(cwd) else str(Path.home()),
            capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=secs,
        )
        rc, stdout, stderr = proc.returncode, proc.stdout, proc.stderr.strip()
    except subprocess.TimeoutExpired:
        return {"ok": False, "verified": False, "cwd": cwd,
                "result": f"Command timed out after {secs}s."}
    except Exception as exc:
        return {"ok": False, "verified": False, "cwd": cwd, "result": str(exc)}
    idx = stdout.rfind(_CWD_MARK)
    if idx >= 0:
        reported = stdout[idx + len(_CWD_MARK):].splitlines()[0].strip() if stdout[idx + len(_CWD_MARK):].splitlines() else ""
        if reported and os.path.isdir(reported):
            with _CWD_LOCK:
                _SESSION_CWDS[session_id] = reported
                cwd = reported
        stdout = stdout[:idx].rstrip("\n")
    out_text = stdout[:5000]
    if rc == 0:
        return {"ok": True, "verified": True, "cwd": cwd,
                "result": out_text or f"(ok in {cwd})"}
    return {"ok": False, "verified": False, "cwd": cwd,
            "result": stderr[:1500] or out_text or f"Exited with code {rc}"}


def shell_exec_session(command: str, session_id: str = "default", timeout_seconds: int = 60) -> dict[str, Any]:
    """Run a shell command preserving working directory (`cd`) across calls.

    Windows: PowerShell. Linux/macOS: /bin/sh (previously this always
    failed with "[Errno 2] No such file or directory: 'powershell'").
    """
    cmd = str(command or "").strip()
    if not cmd:
        return {"ok": False, "verified": False, "result": "command is required."}
    try:
        secs = max(1, min(240, int(timeout_seconds or 60)))
    except (TypeError, ValueError):
        secs = 60
    with _CWD_LOCK:
        cwd = _SESSION_CWDS.get(session_id) or str(Path.home())
    if os.name != "nt":
        return _shell_exec_posix(cmd, session_id, cwd, secs)

    wrapped = "\n".join([
        f"Set-Location -LiteralPath {_ps_quote(cwd)} -ErrorAction SilentlyContinue",
        cmd,
        "$__mba_ok = $?; $__mba_code = $LASTEXITCODE",
        f'Write-Output ("`n{_CWD_MARK}" + (Get-Location).Path)',
        "if ($__mba_code) { exit $__mba_code }; if (-not $__mba_ok) { exit 1 }",
    ])
    rc, stdout, stderr = _run_ps(wrapped, timeout_s=float(secs))
    if _should_retry_cmd(cmd, rc, stderr):
        rc, stdout, stderr = _run_cmd_fallback(cmd, cwd, timeout_s=float(secs))
    idx = stdout.rfind(_CWD_MARK)
    if idx >= 0:
        reported = stdout[idx + len(_CWD_MARK):].splitlines()[0].strip()
        if reported and os.path.isdir(reported):
            with _CWD_LOCK:
                _SESSION_CWDS[session_id] = reported
                cwd = reported
        stdout = stdout[:idx].rstrip()

    out_text = (stdout or "")[:5000]
    err_text = (stderr or "")[:1500]
    if rc == 0:
        return {"ok": True, "verified": True, "cwd": cwd, "result": out_text or f"(ok in {cwd})"}
    if rc == 124:
        return {"ok": False, "verified": False, "cwd": cwd, "result": f"Command timed out after {secs}s."}
    return {"ok": False, "verified": False, "cwd": cwd, "result": err_text or out_text or f"Exited with code {rc}"}


def list_windows() -> dict[str, Any]:
    """List currently open visible desktop windows with HWND, PID, process name, title, and foreground status."""
    if os.name != "nt":
        return {"ok": False, "verified": False, "windows": [],
                "result": "list_windows is Windows-only (Win32 window enumeration); "
                          "not available on this Linux machine."}
    ps = f"""{_WIN_USER32_PRELUDE}
$fg = [long][MbaWin]::GetForegroundWindow()
$procs = @{{}}
Get-Process | ForEach-Object {{ $procs[$_.Id] = $_.ProcessName }}
$wins = @([MbaWin]::ListTopWindows() | ForEach-Object {{
  $hw = [long]$_[0]
  $pidv = [int]$_[1]
  $ttl = [string]$_[2]
  if ($ttl -in @('Program Manager', 'Settings', 'Windows Input Experience', 'Microsoft Text Input Application')) {{ return }}
  @{{
    hwnd = $hw
    pid = $pidv
    process = if ($procs.ContainsKey($pidv)) {{ $procs[$pidv] }} else {{ 'unknown' }}
    title = $ttl
    foreground = ($hw -eq $fg)
  }}
}})
$seenProcs = @{{}}
foreach ($w in $wins) {{ $seenProcs[([string]$w.process).ToLower()] = $true }}
$appNames = @('notepad','notepad++','wordpad','chrome','msedge','brave','firefox','comet')
foreach ($gp in (Get-Process -ErrorAction SilentlyContinue | Where-Object {{ $appNames -contains $_.ProcessName.ToLower() }} | Sort-Object MainWindowTitle -Descending)) {{
  $pLow = ([string]$gp.ProcessName).ToLower()
  if (-not $seenProcs.ContainsKey($pLow)) {{
    $seenProcs[$pLow] = $true
    $wins += @{{
      hwnd = [long]$gp.MainWindowHandle
      pid = [int]$gp.Id
      process = [string]$gp.ProcessName
      title = if ($gp.MainWindowTitle) {{ [string]$gp.MainWindowTitle }} else {{ [string]$gp.ProcessName }}
      foreground = $false
    }}
  }}
}}
$wins | ConvertTo-Json -Compress
"""
    rc, out, err = _run_ps(ps, timeout_s=12.0)
    if rc != 0:
        return {"ok": False, "verified": False, "windows": [], "result": f"Failed to list windows: {err}"}
    windows: list[dict[str, Any]] = []
    if out:
        try:
            data = json.loads(out)
            if isinstance(data, dict):
                data = [data]
            windows = [w for w in (data or []) if isinstance(w, dict)]
        except Exception:
            windows = []
    lines = [
        f"- {w.get('title')} ({w.get('process')}, pid={w.get('pid')}{' [ACTIVE]' if w.get('foreground') else ''})"
        for w in windows
    ]
    return {
        "ok": True,
        "verified": True,
        "windows": windows,
        "result": ("Open windows:\n" + "\n".join(lines)) if lines else "No visible titled windows are currently open.",
    }


def close_window(target: str = "") -> dict[str, Any]:
    """Gracefully close a matching window, or active text-editor / .txt file window via WM_CLOSE."""
    raw = str(target or "").strip().lower()
    is_text_target = (not raw) or any(
        k in raw for k in ("text file", "text editor", "notepad", ".txt", "active window", "current window")
    )
    if is_text_target:
        ps = f"""{_WIN_USER32_PRELUDE}
$fg = [long][MbaWin]::GetForegroundWindow()
$procs = @{{}}
Get-Process | ForEach-Object {{ $procs[$_.Id] = $_.ProcessName }}
$editorProcs = @('notepad','notepad++','wordpad','write','sublime_text')
$all = @([MbaWin]::ListTopWindows() | ForEach-Object {{
  $pidv = [int]$_[1]
  $pnm = if ($procs.ContainsKey($pidv)) {{ $procs[$pidv] }} else {{ '' }}
  [PSCustomObject]@{{ hwnd = [long]$_[0]; pid = $pidv; proc = $pnm; title = [string]$_[2] }}
}})
$hits = @($all | Where-Object {{
  ($_.title -match '(?i)\\.txt(\\b|$)|notepad') -or ($editorProcs -contains $_.proc.ToLower())
}})
if ($hits.Count -eq 0 -and {_ps_quote(raw)} -match 'active|current') {{
  $hits = @($all | Where-Object {{ $_.hwnd -eq $fg }})
}}
if ($hits.Count -eq 0) {{
  $procHits = @(Get-Process -ErrorAction SilentlyContinue | Where-Object {{ $editorProcs -contains $_.ProcessName.ToLower() }})
  if ($procHits.Count -gt 0) {{
    $pNames = @($procHits | Select-Object -ExpandProperty ProcessName -Unique) -join ','
    $procHits | ForEach-Object {{ try {{ [void]$_.CloseMainWindow() }} catch {{}} }}
    Start-Sleep -Milliseconds 400
    $rem = @(Get-Process -ErrorAction SilentlyContinue | Where-Object {{ $editorProcs -contains $_.ProcessName.ToLower() }})
    if ($rem.Count -gt 0) {{ $rem | Stop-Process -Force -ErrorAction SilentlyContinue; Start-Sleep -Milliseconds 250 }}
    "CLOSED:$pNames|process"
    exit 0
  }}
  'NONE'; exit 0
}}
$fgHits = @($hits | Where-Object {{ $_.hwnd -eq $fg }})
$pick = if ($fgHits.Count -gt 0) {{ $fgHits[0] }} else {{ $hits[0] }}
$title = $pick.title
$proc = $pick.proc
$hw = [IntPtr]$pick.hwnd
[void][MbaWin]::PostMessage($hw, 0x0010, [IntPtr]::Zero, [IntPtr]::Zero)
Start-Sleep -Milliseconds 700
if (-not [MbaWin]::IsWindowVisible($hw)) {{
  "CLOSED:$proc|$title"
}} else {{
  "PROMPT_OR_OPEN:$proc|$title"
}}
"""
        rc, out, err = _run_ps(ps, timeout_s=12.0)
        if "NONE" in out:
            return {"ok": False, "verified": True, "result": "No open text file or text editor window was found."}
        if "CLOSED:" in out:
            detail = out.split("CLOSED:", 1)[1].strip()
            return {"ok": True, "verified": True, "result": f"Closed text editor window ({detail})."}
        if "PROMPT_OR_OPEN:" in out:
            detail = out.split("PROMPT_OR_OPEN:", 1)[1].strip()
            return {"ok": True, "verified": False, "result": f"Sent close signal to '{detail}' (it may be asking to save unsaved changes)."}
        return {"ok": False, "verified": False, "result": f"Could not close window: {err or out}"}
    return close_app(target)


def _focus_target_window(app: str = "") -> str:
    """Bring best matching window (or browser/title match) to foreground and return its title."""
    raw = str(app or "").strip()
    ps = f"""{_WIN_USER32_PRELUDE}
$q = {_ps_quote(raw.lower())}
$pick = $null
if ($q) {{
  $procs = @{{}}
  Get-Process | ForEach-Object {{ $procs[$_.Id] = $_.ProcessName }}
  $all = @([MbaWin]::ListTopWindows() | ForEach-Object {{
    $pidv = [int]$_[1]
    $pnm = if ($procs.ContainsKey($pidv)) {{ $procs[$pidv] }} else {{ '' }}
    [PSCustomObject]@{{ hwnd = [IntPtr][long]$_[0]; pid = $pidv; proc = $pnm; title = [string]$_[2] }}
  }})
  $needles = if ($q -match 'whatsapp') {{ @('whatsapp','whatsapp.root','web.whatsapp') }} elseif ($q -match 'comet|perplexity') {{ @('comet','perplexity') }} elseif ($q -match 'gmail|compose|mail|browser') {{ @('gmail','compose','mail.google','comet','chrome','msedge','brave','firefox') }} else {{ @($q -replace '[^a-z0-9]','') }}
  foreach ($nd in $needles) {{
    if (-not $nd) {{ continue }}
    $hit = $all | Where-Object {{ ($_.title.ToLower() -replace '[^a-z0-9]','').Contains($nd) -or ($_.proc.ToLower() -replace '[^a-z0-9]','').Contains($nd) }} | Select-Object -First 1
    if ($hit) {{ $pick = $hit; break }}
  }}
  if ($pick) {{
    [MbaWin]::AttachAndFocus($pick.hwnd)
    Start-Sleep -Milliseconds 260
  }}
}}
$fg = [MbaWin]::GetForegroundWindow()
$len = [MbaWin]::GetWindowTextLength($fg)
$sb = New-Object System.Text.StringBuilder ([Math]::Max(1, $len + 1))
if ($len -gt 0) {{ [void][MbaWin]::GetWindowText($fg, $sb, $sb.Capacity) }}
'FG_TITLE:' + $sb.ToString()
"""
    rc, out, _ = _run_ps(ps, timeout_s=10.0)
    if "FG_TITLE:" in out:
        return out.split("FG_TITLE:", 1)[1].strip()
    return ""


def _window_title_blocked(title: str, cfg: dict | None = None) -> tuple[str, str] | None:
    try:
        from core import hands as hands_mod
        if title:
            tl = title.lower()
            for w in hands_mod._blocklist_words(cfg or {}):
                if w and w in tl:
                    return ("window", title)
            return None
        return hands_mod.active_window_blocked(cfg or {})
    except Exception:
        return None


def press_hotkey(keys: str, app: str = "", config: dict | None = None) -> dict[str, Any]:
    """Send a keyboard shortcut (e.g. 'ctrl+enter', 'ctrl+s', 'alt+f4') to a window."""
    raw = str(keys or "").strip().lower()
    if not raw:
        return {"ok": False, "verified": False, "result": "keys is required (e.g. 'ctrl+enter')."}
    fg_title = _focus_target_window(app)
    cfg = config or {}
    bw = _window_title_blocked(fg_title, cfg)
    if bw:
        return {"ok": False, "verified": False, "result": f"Blocked window active ({bw[1] or bw[0]})."}
    parts = [p.strip() for p in re.split(r"[+\s]+", raw) if p.strip()]
    try:
        from core import hands as hands_mod
        msg = hands_mod.hotkey(*parts, config=cfg) if len(parts) > 1 else hands_mod.press(parts[0], config=cfg)
        return {"ok": True, "verified": True, "window": fg_title, "result": f"{msg} (window: {fg_title or 'active'})"}
    except Exception as exc:
        return {"ok": False, "verified": False, "result": f"Hotkey failed: {exc}"}


def type_text_window(text: str, app: str = "", submit: bool = False, config: dict | None = None) -> dict[str, Any]:
    """Focus a window and type text safely into the active input (optionally pressing Enter)."""
    if not text:
        return {"ok": False, "verified": False, "result": "text is required."}
    fg_title = _focus_target_window(app)
    cfg = config or {}
    try:
        from core import hands as hands_mod
        res = hands_mod.type_text(str(text), config=cfg)
        if submit:
            hands_mod.press("enter", config=cfg)
        return {"ok": True, "verified": True, "window": fg_title, "result": f"{res} (window: {fg_title or 'active'})"}
    except Exception as exc:
        return {"ok": False, "verified": False, "result": f"Type text failed: {exc}"}


def _ocr_find_button(target: str, fg_title: str = "") -> tuple[int, int, str] | None:
    """Offline Windows.Media.Ocr locator inside foreground window bounds (zero cloud rate limit)."""
    try:
        from PIL import ImageGrab
        import tempfile
        ps_rect = f"""{_WIN_USER32_PRELUDE}
$fg = [MbaWin]::GetForegroundWindow()
if ($fg -eq [IntPtr]::Zero) {{ 'NO_RECT'; exit 0 }}
$r = New-Object MbaWin+RECT
[void][MbaWin]::GetWindowRect($fg, [ref]$r)
"$($r.Left),$($r.Top),$($r.Right),$($r.Bottom)"
"""
        rc_r, out_r, _ = _run_ps(ps_rect, timeout_s=6.0)
        bbox = None
        if rc_r == 0 and "," in out_r and "NO_RECT" not in out_r:
            parts = [int(x.strip()) for x in out_r.splitlines()[-1].split(",")]
            if len(parts) == 4 and parts[2] > parts[0] + 40 and parts[3] > parts[1] + 40:
                bbox = (max(0, parts[0]), max(0, parts[1]), parts[2], parts[3])
        shot = ImageGrab.grab(bbox=bbox) if bbox else ImageGrab.grab()
        off_x = bbox[0] if bbox else 0
        off_y = bbox[1] if bbox else 0
        tmp_png = tempfile.mktemp(suffix=".png")
        shot.save(tmp_png, format="PNG")
        try:
            ps_ocr = """
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.IsGenericMethodDefinition } | Select-Object -First 1)
function Await($op, $rt) {
  $t = $asTaskGeneric.MakeGenericMethod($rt).Invoke($null, @($op))
  $t.GetAwaiter().GetResult()
}
$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync(__PNG_PATH__)) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$dec = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$sbmp = Await ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$eng = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
$res = Await ($eng.RecognizeAsync($sbmp)) ([Windows.Media.Ocr.OcrResult])
$words = @()
foreach ($ln in $res.Lines) {
  $words += @{ line=$true; text=[string]$ln.Text; x=[int]$ln.Words[0].BoundingRect.X; y=[int]$ln.Words[0].BoundingRect.Y; w=[int](($ln.Words[-1].BoundingRect.X + $ln.Words[-1].BoundingRect.Width) - $ln.Words[0].BoundingRect.X); h=[int]$ln.Words[0].BoundingRect.Height }
  foreach ($w in $ln.Words) {
    $r = $w.BoundingRect
    $words += @{ line=$false; text=[string]$w.Text; x=[int]$r.X; y=[int]$r.Y; w=[int]$r.Width; h=[int]$r.Height }
  }
}
$words | ConvertTo-Json -Compress
""".replace("__PNG_PATH__", _ps_quote(tmp_png))
            rc_o, out_o, _ = _run_ps(ps_ocr, timeout_s=12.0)
        finally:
            try:
                os.remove(tmp_png)
            except Exception:
                pass
        if rc_o != 0 or not out_o:
            return None
        rows = json.loads(out_o)
        if isinstance(rows, dict):
            rows = [rows]
        needle = re.sub(r"\s+", " ", target.lower()).strip()
        stop_words = {"the", "button", "bar", "box", "area", "field", "input", "icon", "on", "in", "of", "to", "a"}
        q_tokens = [re.sub(r"[^a-z0-9]", "", w) for w in needle.split()]
        q_tokens = [w for w in q_tokens if len(w) >= 2 and w not in stop_words]
        best = None
        best_score = -1
        for rw in rows or []:
            txt = re.sub(r"\s+", " ", str(rw.get("text") or "")).strip()
            tl = txt.lower()
            if not tl:
                continue
            sc = 0
            if tl == needle:
                sc = 100
            elif q_tokens and rw.get("line") and all(t in tl for t in q_tokens):
                sc = 88
            elif not rw.get("line") and q_tokens and tl == q_tokens[0]:
                sc = 84
            elif not rw.get("line") and needle and tl == needle.split()[0]:
                sc = 80
            elif needle in tl and len(tl) <= len(needle) + 18:
                sc = 76
            elif q_tokens and rw.get("line"):
                hits = sum(1 for t in q_tokens if t in tl)
                if hits >= max(1, (len(q_tokens) + 1) // 2):
                    sc = 62 + min(22, hits * 8)
            if sc > 0:
                # Ignore top address bar/tab matches when looking for action buttons like Send
                if int(rw.get("y") or 0) > 105:
                    sc += 15
                if int(rw.get("x") or 0) > 60:
                    sc += 5
                if sc > best_score:
                    best_score = sc
                    best = rw
        if best:
            cx = off_x + int(best["x"]) + max(4, int(best["w"]) // 2)
            cy = off_y + int(best["y"]) + max(4, int(best["h"]) // 2)
            return cx, cy, str(best.get("text") or target)
    except Exception:
        return None
    return None


def click_button(target: str, app: str = "", config: dict | None = None) -> dict[str, Any]:
    """Click any visible button/control on the active Windows desktop via UI Automation, Local Windows OCR, Vision AI, or Gmail hotkey."""
    clean_target = str(target or "").strip().strip("\"'")
    if not clean_target:
        return {"ok": False, "verified": False, "result": "Button target name is required (e.g. 'Send')."}

    cfg = config
    if cfg is None:
        try:
            from core.config import load_config
            cfg = load_config(str(Path(__file__).resolve().parent.parent / "config.yaml"))
        except Exception:
            cfg = {}

    # Focus appropriate window first when context given
    inferred_app = str(app or "").strip()
    tl = clean_target.lower()
    if not inferred_app and "whatsapp" in tl:
        inferred_app = "whatsapp"
    elif not inferred_app and any(k in tl for k in ("gmail", "compose", "inbox")):
        inferred_app = "gmail"
    fg_title = _focus_target_window(inferred_app)

    bw = _window_title_blocked(fg_title, cfg)
    if bw:
        return {"ok": False, "verified": False, "result": f"Click blocked: protected window '{bw[1] or bw[0]}' is active."}

    # 1) Native Windows UI Automation (UIAutomationClient) search & click (buttons + Edit/ComboBox/Document/ListItem/Tab/Custom)
    ps_uia = f"""{_WIN_USER32_PRELUDE}
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
$fg = [MbaWin]::GetForegroundWindow()
if ($fg -eq [IntPtr]::Zero) {{ 'UIA_NO_WINDOW'; exit 0 }}
$root = [System.Windows.Automation.AutomationElement]::FromHandle($fg)
if (-not $root) {{ 'UIA_NO_ROOT'; exit 0 }}
$ctProp = [System.Windows.Automation.AutomationElement]::ControlTypeProperty
$offProp = [System.Windows.Automation.AutomationElement]::IsOffscreenProperty
$cBtn = New-Object System.Windows.Automation.PropertyCondition($ctProp, [System.Windows.Automation.ControlType]::Button)
$cMenu = New-Object System.Windows.Automation.PropertyCondition($ctProp, [System.Windows.Automation.ControlType]::MenuItem)
$cSplit = New-Object System.Windows.Automation.PropertyCondition($ctProp, [System.Windows.Automation.ControlType]::SplitButton)
$orBtns = New-Object System.Windows.Automation.OrCondition($cBtn, $cMenu, $cSplit)
$cEdit = New-Object System.Windows.Automation.PropertyCondition($ctProp, [System.Windows.Automation.ControlType]::Edit)
$cCombo = New-Object System.Windows.Automation.PropertyCondition($ctProp, [System.Windows.Automation.ControlType]::ComboBox)
$cDoc = New-Object System.Windows.Automation.PropertyCondition($ctProp, [System.Windows.Automation.ControlType]::Document)
$cList = New-Object System.Windows.Automation.PropertyCondition($ctProp, [System.Windows.Automation.ControlType]::ListItem)
$cTab = New-Object System.Windows.Automation.PropertyCondition($ctProp, [System.Windows.Automation.ControlType]::TabItem)
$cCustom = New-Object System.Windows.Automation.PropertyCondition($ctProp, [System.Windows.Automation.ControlType]::Custom)
$cData = New-Object System.Windows.Automation.PropertyCondition($ctProp, [System.Windows.Automation.ControlType]::DataItem)
$cChk = New-Object System.Windows.Automation.PropertyCondition($ctProp, [System.Windows.Automation.ControlType]::CheckBox)
$cRad = New-Object System.Windows.Automation.PropertyCondition($ctProp, [System.Windows.Automation.ControlType]::RadioButton)
$cArrInputs = [System.Windows.Automation.Condition[]]@($cEdit, $cCombo, $cDoc, $cList, $cTab, $cCustom, $cData, $cChk, $cRad)
$orInputs = New-Object System.Windows.Automation.OrCondition(,$cArrInputs)
$notOff = New-Object System.Windows.Automation.PropertyCondition($offProp, $false)
$cond = New-Object System.Windows.Automation.AndCondition($orBtns, $notOff)
$items = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cond)
$needle = {_ps_quote(tl)}
$qTokens = @($needle -split '[^a-z0-9]+' | Where-Object {{ $_.Length -ge 2 -and $_ -notin @('the','button','bar','box','area','field','input','icon','on','in','of','to','a') }})
$isSearch = ($needle -match 'search|find|start a new chat')
$preferEdit = ($needle -match 'search|bar|box|input|field|type|message|compose|chat')
$script:best = $null
$script:bestScore = 0
function Score-Items($list, [int]$bonus) {{
  if (-not $list) {{ return }}
  foreach ($el in $list) {{
    try {{
      if (-not $el.Current.IsEnabled) {{ continue }}
      $nm = ([string]$el.Current.Name -replace '[\\u200e\\u200f\\u202a-\\u202e]','').Trim()
      $ht = ''
      $aid = ''
      try {{ $ht = ([string]$el.Current.HelpText -replace '[\\u200e\\u200f\\u202a-\\u202e]','').Trim() }} catch {{}}
      try {{ $aid = ([string]$el.Current.AutomationId).Trim() }} catch {{}}
      $comb = ($nm + ' ' + $ht + ' ' + $aid).Trim().ToLower()
      if (-not $comb) {{ continue }}
      $r = $el.Current.BoundingRectangle
      if ($r.IsEmpty -or $r.Width -lt 4 -or $r.Height -lt 4) {{ continue }}
      $nl = $nm.ToLower()
      $sc = 0
      if ($nl -eq $needle -or $ht.ToLower() -eq $needle) {{ $sc = 110 }}
      elseif ($nl -and $nl.StartsWith($needle)) {{ $sc = 95 }}
      elseif ($comb.Contains($needle)) {{ $sc = 88 }}
      elseif ($qTokens.Count -gt 0) {{
        $mc = 0
        foreach ($tk in $qTokens) {{ if ($comb.Contains($tk)) {{ $mc++ }} }}
        if ($mc -eq $qTokens.Count) {{ $sc = 85 }}
        elseif ($mc -gt 0) {{ $sc = 50 + ($mc * 10) }}
      }}
      if ($sc -eq 0 -and $isSearch -and ($comb -match 'search|start a new chat|find|chatlist')) {{ $sc = 72 }}
      if ($sc -gt 0) {{
        $sc += $bonus
        if ($r.Top -gt 85) {{ $sc += 8 }}
        if ($needle -eq 'send' -and $nl -match 'send') {{ $sc += 15 }}
        if ($nl -match 'schedule send|send options|more options|close|minimize') {{ $sc -= 35 }}
        $disp = if ($nm) {{ $nm }} elseif ($ht) {{ $ht }} else {{ $aid }}
        if ($sc -gt $script:bestScore) {{
          $script:best = @{{ el = $el; name = $disp; rect = $r }}
          $script:bestScore = $sc
        }}
      }}
    }} catch {{}}
  }}
}}
$script:best = $null
$script:bestScore = 0
$itemsE = $null
if ($preferEdit) {{
  $condE = New-Object System.Windows.Automation.AndCondition($orInputs, $notOff)
  $itemsE = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $condE)
  Score-Items $itemsE 14
  if (-not $script:best -or $script:bestScore -lt 85) {{
    Score-Items $items 0
  }}
}} else {{
  Score-Items $items 6
  if (-not $script:best) {{
    $cLink = New-Object System.Windows.Automation.PropertyCondition($ctProp, [System.Windows.Automation.ControlType]::Hyperlink)
    $condL = New-Object System.Windows.Automation.AndCondition($cLink, $notOff)
    $itemsL = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $condL)
    Score-Items $itemsL 0
  }}
  if (-not $script:best) {{
    $condE = New-Object System.Windows.Automation.AndCondition($orInputs, $notOff)
    $itemsE = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $condE)
    Score-Items $itemsE 0
  }}
}}
$best = $script:best
if (-not $best) {{ 'UIA_NOT_FOUND:' + $items.Count; exit 0 }}
$r = $best.rect
if (-not $r.IsEmpty -and $r.Width -gt 4 -and $r.Height -gt 4) {{
  $cx = [int][Math]::Round($r.Left + $r.Width / 2.0)
  $cy = [int][Math]::Round($r.Top + $r.Height / 2.0)
  [MbaWin]::ClickAt($cx, $cy)
  'UIA_CLICKED:' + $best.name + '|' + $cx + ',' + $cy
  exit 0
}}
try {{
  $pat = $null
  if ($best.el.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$pat)) {{
    $pat.Invoke()
    'UIA_INVOKED:' + $best.name
    exit 0
  }}
}} catch {{}}
'UIA_UNCLICKABLE:' + $best.name
"""
    rc, out, _ = _run_ps(ps_uia, timeout_s=15.0)
    if "UIA_CLICKED:" in out or "UIA_INVOKED:" in out:
        detail = out.splitlines()[-1].strip()
        return {"ok": True, "verified": True, "method": "uia", "window": fg_title, "result": f"Clicked '{clean_target}' in '{fg_title}' ({detail})."}

    # 2) Offline Local Windows.Media.Ocr locator + Win32 hardware click (works even when Cloud Vision is rate-limited)
    ocr_hit = _ocr_find_button(clean_target, fg_title)
    if ocr_hit:
        ox, oy, olabel = ocr_hit
        ps_clk = f"""{_WIN_USER32_PRELUDE}
[MbaWin]::ClickAt({ox}, {oy})
'OCR_CLICKED:{ox},{oy}'
"""
        rc_c, out_c, _ = _run_ps(ps_clk, timeout_s=8.0)
        if rc_c == 0 and "OCR_CLICKED:" in out_c:
            return {
                "ok": True,
                "verified": True,
                "method": "windows_ocr",
                "window": fg_title,
                "result": f"OCR located and clicked '{olabel}' at ({ox}, {oy}) in '{fg_title}'.",
            }

    # 3) Cloud Vision AI fallback (locate visible button visually & click exact center)
    try:
        from core import vision as vision_mod, hands as hands_mod
        png = vision_mod._capture()
        vis_res = vision_mod.locate_in_png(png, f"the '{clean_target}' UI control, button, or input field", cfg, allow_cloud=True)
        if vis_res.get("found"):
            px, py = vision_mod._coords_to_pixels(vis_res["x"], vis_res["y"])
            click_msg = hands_mod.click(px, py, cfg)
            return {
                "ok": True,
                "verified": True,
                "method": "vision",
                "window": fg_title,
                "result": f"Visually located and clicked '{clean_target}' at ({px}, {py}) in '{fg_title}' ({click_msg}).",
            }
        vis_reason = vis_res.get("reason") or "not found"
    except Exception as exc:
        vis_reason = str(exc)

    # 3) Gmail / Mail compose active Ctrl+Enter fallback when UIA & Vision cannot locate the Send button
    fg_low = (fg_title or "").lower()
    if tl in ("send", "send button", "send email") and any(k in fg_low for k in ("gmail", "compose", "google mail", "inbox", "- mail")):
        hk = press_hotkey("ctrl+enter", app=inferred_app or "gmail", config=cfg)
        if hk.get("ok"):
            return {
                "ok": True,
                "verified": False,
                "method": "gmail_ctrl_enter",
                "window": fg_title,
                "result": f"Triggered Gmail Send shortcut (Ctrl+Enter) in active window '{fg_title}'. Check compose window to confirm delivery.",
            }

    return {
        "ok": False,
        "verified": False,
        "window": fg_title,
        "result": f"Could not find or click '{clean_target}' in '{fg_title or 'active window'}' (UIA: {out.strip() or 'none'}; Vision: {vis_reason}).",
    }


def _read_browser_history_fallback(proc_key: str, limit: int = 5) -> list[dict[str, str]]:
    """Read recent page titles/URLs from Chromium/Edge/Comet/Brave History DB snapshot when UIA tab bar is hidden/minimized."""
    import sqlite3
    import tempfile
    import shutil as _sh
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    candidates = {
        "chrome": [local / "Google" / "Chrome" / "User Data" / "Default" / "History"],
        "msedge": [local / "Microsoft" / "Edge" / "User Data" / "Default" / "History"],
        "comet": [local / "Perplexity" / "Comet" / "User Data" / "Default" / "History"],
        "brave": [local / "BraveSoftware" / "Brave-Browser" / "User Data" / "Default" / "History"],
    }.get(proc_key, [])
    for hist in candidates:
        if not hist.is_file():
            continue
        tmp = None
        try:
            fd, tmp = tempfile.mkstemp(prefix="mba_hist_", suffix=".db")
            os.close(fd)
            _sh.copyfile(str(hist), tmp)
            con = sqlite3.connect(tmp)
            rows = con.execute(
                "SELECT title, url FROM urls WHERE title != '' ORDER BY last_visit_time DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
            con.close()
            return [{"title": str(r[0] or "")[:100], "url": str(r[1] or "")[:160]} for r in rows if r]
        except Exception:
            pass
        finally:
            if tmp:
                try:
                    os.unlink(tmp)
                except Exception:
                    pass
    return []


def control_browser_tab(query: str = "", action: str = "switch", browser: str = "") -> dict[str, Any]:
    """List, switch to, or close any open browser tab across Chrome, Edge, Comet, Brave, Firefox via Windows UIA."""
    ql = str(query or "").strip()
    act = str(action or "switch").strip().lower()
    bl = str(browser or "").strip().lower()
    if "perplexity" in bl or "comet" in bl:
        target_b = "comet"
    elif "edge" in bl or "adge" in bl:
        target_b = "msedge"
    elif "chrome" in bl:
        target_b = "chrome"
    elif "brave" in bl:
        target_b = "brave"
    elif "firefox" in bl:
        target_b = "firefox"
    else:
        target_b = ""

    ps_q = _ps_quote(ql.lower())
    ps_b = _ps_quote(target_b)
    ps_act = _ps_quote(act)
    ps = f"""{_WIN_USER32_PRELUDE}
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes,System.Windows.Forms
$q = {ps_q}
$tb = {ps_b}
$act = {ps_act}
$bList = if ($tb) {{ @($tb) }} else {{ @('comet','chrome','msedge','brave','firefox','opera') }}
$cTab = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::TabItem)
$procMap = @{{}}
foreach ($p in (Get-Process -ErrorAction SilentlyContinue)) {{ $procMap[[int]$p.Id] = $p.ProcessName.ToLower() }}

$allTabs = @()
$switched = ''
foreach ($w in [MbaWin]::ListTopWindows()) {{
  $hw = [long]$w[0]; $pidv = [int]$w[1]; $ttl = [string]$w[2]
  $pn = if ($procMap.ContainsKey($pidv)) {{ $procMap[$pidv] }} else {{ '' }}
  if (-not ($bList -contains $pn)) {{ continue }}
  try {{
    $el = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]$hw)
    if (-not $el) {{ continue }}
    foreach ($ti in $el.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cTab)) {{
      $nm = ([string]$ti.Current.Name -replace '[\\u200e\\u200f\\u202a-\\u202e]','').Trim()
      if (-not $nm -or $nm -in @('New Tab','Tab actions menu','Close','Search tabs')) {{ continue }}
      $allTabs += [PSCustomObject]@{{ browser=$pn; hwnd=$hw; title=$nm }}
      if (($act -in @('switch','focus','close')) -and $q -and -not $switched -and $nm.ToLower().Contains($q)) {{
        [void][MbaWin]::ShowWindow($hw, 9)
        [void][MbaWin]::SetForegroundWindow($hw)
        Start-Sleep -Milliseconds 150
        $sel = $null; $inv = $null
        if ($ti.TryGetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern, [ref]$sel)) {{
          $sel.Select()
        }} elseif ($ti.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$inv)) {{
          $inv.Invoke()
        }}
        if ($act -eq 'close') {{
          Start-Sleep -Milliseconds 120
          [System.Windows.Forms.SendKeys]::SendWait('^w')
        }}
        $switched = "$pn|$nm"
      }}
    }}
  }} catch {{}}
}}
[PSCustomObject]@{{ ok=$true; switched=$switched; count=$allTabs.Count; tabs=$allTabs }} | ConvertTo-Json -Depth 4 -Compress
"""
    rc, out, err = _run_ps(ps, timeout_s=12.0)
    if rc == 0 and out.strip().startswith("{"):
        try:
            d = json.loads(out.strip())
            tabs = d.get("tabs") or []
            if isinstance(tabs, dict):
                tabs = [tabs]
            sw = str(d.get("switched") or "")
            if act in ("switch", "focus", "close"):
                if sw:
                    b_nm, t_nm = sw.split("|", 1) if "|" in sw else ("browser", sw)
                    return {"ok": True, "verified": True, "switched": sw, "tabs": tabs, "result": f"{'Closed' if act=='close' else 'Switched'} tab '{t_nm}' in {b_nm}."}
                return {"ok": False, "verified": False, "tabs": tabs, "result": f"No open tab matching '{query}' found across browsers ({len(tabs)} tabs checked)."}
            lines = [f"Open tabs across browsers ({len(tabs)}):"] + [f"- [{t.get('browser')}] {t.get('title')}" for t in tabs[:40]]
            return {"ok": True, "verified": True, "tabs": tabs, "result": "\n".join(lines)}
        except Exception:
            pass
    return {"ok": False, "verified": False, "result": f"Browser tab inspection failed: {err or out}"}


def inspect_system_activity(query: str = "") -> dict[str, Any]:
    """Deep real-time audit of all running browsers, open browser tabs (UIA), active windows, software & CPU/RAM."""
    ql = str(query or "").lower()
    want_browser = (
        "msedge" if ("edge" in ql or "adge" in ql) else (
            "chrome" if "chrome" in ql else (
                "comet" if "comet" in ql else (
                    "brave" if "brave" in ql else (
                        "firefox" if "firefox" in ql else ""
                    )
                )
            )
        )
    )
    ps = f"""{_WIN_USER32_PRELUDE}
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
$fg = [long][MbaWin]::GetForegroundWindow()
$browserKeys = @('msedge','chrome','comet','brave','firefox','opera','vivaldi')
$sysIgnore = @('svchost','csrss','smss','services','lsass','winlogon','dwm','system','idle','registry','fontdrvhost','conhost','sihost','taskhostw','ctfmon','runtimebroker','dllhost','searchindexer','backgroundtaskhost','applicationframehost','shellexperiencehost','startmenuexperiencehost','textinputhost','securityhealthservice','audiodg')

$allProcs = Get-Process -ErrorAction SilentlyContinue
$procMap = @{{}}
foreach ($p in $allProcs) {{ $procMap[[int]$p.Id] = $p }}

# Collect visible windows + UIA TabItem & URL per browser HWND
$cTab = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::TabItem)
$cEdit = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Edit)

$windows = @()
$browserWins = @{{}}
foreach ($w in [MbaWin]::ListTopWindows()) {{
  $hw = [long]$w[0]; $pidv = [int]$w[1]; $ttl = [string]$w[2]
  if ($ttl -in @('Program Manager', 'Settings', 'Windows Input Experience', 'Microsoft Text Input Application')) {{ continue }}
  $pn = if ($procMap.ContainsKey($pidv)) {{ [string]$procMap[$pidv].ProcessName }} else {{ 'unknown' }}
  $pnl = $pn.ToLower()
  $isFg = ($hw -eq $fg)
  $windows += [PSCustomObject]@{{ hwnd=$hw; pid=$pidv; process=$pn; title=$ttl; foreground=$isFg }}
  if ($browserKeys -contains $pnl) {{
    $tabs = @()
    $addr = ''
    try {{
      $el = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]$hw)
      if ($el) {{
        $tItems = $el.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cTab)
        $seenT = @{{}}
        foreach ($ti in $tItems) {{
          try {{
            $nm = ([string]$ti.Current.Name -replace '[\\u200e\\u200f\\u202a-\\u202e]','').Trim()
            if ($nm -and $nm -notin @('New Tab','Tab actions menu','Close','Search tabs') -and -not $seenT.ContainsKey($nm)) {{
              $seenT[$nm] = $true
              $tabs += $nm
              if ($tabs.Count -ge 25) {{ break }}
            }}
          }} catch {{}}
        }}
        $edits = $el.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cEdit)
        foreach ($ed in $edits) {{
          try {{
            $enm = ([string]$ed.Current.Name).ToLower()
            if ($enm -match 'address|search or enter') {{
              $vp = $null
              if ($ed.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$vp)) {{
                $addr = [string]$vp.Current.Value
                break
              }}
            }}
          }} catch {{}}
        }}
      }}
    }} catch {{}}
    if (-not $browserWins.ContainsKey($pnl)) {{ $browserWins[$pnl] = @() }}
    $browserWins[$pnl] += @{{ hwnd=$hw; pid=$pidv; title=$ttl; foreground=$isFg; tabs=$tabs; url=$addr }}
  }}
}}

# Summarize running browsers (processes + RAM) even if minimized
$browsers = @()
foreach ($bk in $browserKeys) {{
  $gp = @($allProcs | Where-Object {{ $_.ProcessName.ToLower() -eq $bk }})
  if ($gp.Count -gt 0) {{
    $ramMb = [math]::Round((($gp | Measure-Object -Property WorkingSet64 -Sum).Sum) / 1MB, 1)
    $bw = if ($browserWins.ContainsKey($bk)) {{ $browserWins[$bk] }} else {{ @() }}
    $browsers += [PSCustomObject]@{{ key=$bk; procs=$gp.Count; ram_mb=$ramMb; windows=$bw }}
  }}
}}

# Summarize open user software (titled + key desktop tools)
$appsMap = @{{}}
foreach ($w in $windows) {{
  $k = $w.process.ToLower()
  if (-not $appsMap.ContainsKey($k)) {{
    $gp = @($allProcs | Where-Object {{ $_.ProcessName.ToLower() -eq $k }})
    $ram = [math]::Round((($gp | Measure-Object -Property WorkingSet64 -Sum).Sum) / 1MB, 1)
    $appsMap[$k] = [PSCustomObject]@{{ process=$w.process; count=$gp.Count; ram_mb=$ram; titles=@($w.title) }}
  }} else {{
    $appsMap[$k].titles += $w.title
  }}
}}
foreach ($gp in ($allProcs | Group-Object ProcessName)) {{
  $kl = $gp.Name.ToLower()
  if (($browserKeys -contains $kl) -or ($sysIgnore -contains $kl) -or $appsMap.ContainsKey($kl)) {{ continue }}
  if ($gp.Name -match 'ytsaver|notepad|antigravity|code|electron|python|vlc|capcut|movavi|obs|whatsapp|telegram|discord|postman|winrar|stardesk') {{
    $ram = [math]::Round((($gp.Group | Measure-Object -Property WorkingSet64 -Sum).Sum) / 1MB, 1)
    $appsMap[$kl] = [PSCustomObject]@{{ process=$gp.Name; count=$gp.Count; ram_mb=$ram; titles=@() }}
  }}
}}

$fgTitle = ($windows | Where-Object {{ $_.foreground }} | Select-Object -First 1).title
$fgProc = ($windows | Where-Object {{ $_.foreground }} | Select-Object -First 1).process

[PSCustomObject]@{{
  foreground = @{{ process=$fgProc; title=$fgTitle }}
  browsers = $browsers
  windows = $windows
  apps = @($appsMap.Values | Sort-Object ram_mb -Descending)
}} | ConvertTo-Json -Depth 6 -Compress
"""
    rc, out, err = _run_ps(ps, timeout_s=15.0)
    data: dict[str, Any] = {}
    if rc == 0 and out:
        try:
            data = json.loads(out)
        except Exception:
            data = {}
    browsers = data.get("browsers") or []
    if isinstance(browsers, dict):
        browsers = [browsers]
    windows = data.get("windows") or []
    if isinstance(windows, dict):
        windows = [windows]
    apps = data.get("apps") or []
    if isinstance(apps, dict):
        apps = [apps]

    browser_labels = {
        "msedge": "Microsoft Edge", "chrome": "Google Chrome", "comet": "Comet Browser",
        "brave": "Brave Browser", "firefox": "Mozilla Firefox", "opera": "Opera", "vivaldi": "Vivaldi",
    }

    lines: list[str] = []
    try:
        from core.system_intel import get_live_cpu_ram
        cr = get_live_cpu_ram()
        if cr.get("ram_total_gb"):
            lines.append(f"PC Load: CPU {cr['cpu_pct']}% | RAM {cr['ram_used_gb']}/{cr['ram_total_gb']} GB ({cr['ram_pct']}%)")
    except Exception:
        pass

    fg = data.get("foreground") or {}
    if fg.get("title"):
        lines.append(f"Active Foreground Window: {fg.get('title')} ({fg.get('process')})")

    target_browsers = [b for b in browsers if not want_browser or str(b.get("key") or "").lower() == want_browser]
    if want_browser and not target_browsers:
        lines.append(f"{browser_labels.get(want_browser, want_browser)} is NOT currently running on this PC.")
    elif browsers:
        lines.append(f"Running Browsers ({len(browsers)}):")
        for b in target_browsers:
            bk = str(b.get("key") or "").lower()
            blabel = browser_labels.get(bk, bk)
            bwins = b.get("windows") or []
            if isinstance(bwins, dict):
                bwins = [bwins]
            lines.append(f"- {blabel}: {b.get('procs', 0)} processes | {b.get('ram_mb', 0)} MB RAM | {len(bwins)} open window(s)")
            any_tabs = False
            for w in bwins:
                wtitle = w.get("title") or blabel
                url_part = f" | URL: {w['url']}" if w.get("url") else ""
                lines.append(f"  * Window: {wtitle}{url_part}")
                wtabs = w.get("tabs") or []
                if isinstance(wtabs, str):
                    wtabs = [wtabs]
                if wtabs:
                    any_tabs = True
                    lines.append("    Open Tabs (" + str(len(wtabs)) + "): " + " | ".join(str(t) for t in wtabs))
            if not any_tabs:
                rec = _read_browser_history_fallback(bk, limit=5)
                if rec:
                    lines.append("  * Recent History (UIA tab strip hidden/minimized): " + " ; ".join(f"{r['title']}" for r in rec if r.get("title")))
    else:
        lines.append("Running Browsers: No web browser is currently running.")

    if windows:
        lines.append("Open windows:")
        for w in windows[:25]:
            lines.append(f"- {w.get('title')} ({w.get('process')}, pid={w.get('pid')}{' [ACTIVE]' if w.get('foreground') else ''})")
    if apps:
        lines.append(f"Active Desktop Software ({len(apps)}):")
        for a in apps[:15]:
            ts = a.get("titles") or []
            t_str = f" — {ts[0][:70]}" if ts else ""
            lines.append(f"- {a.get('process')} ({a.get('count')} proc, {a.get('ram_mb')} MB){t_str}")

    return {
        "ok": True,
        "verified": bool(browsers or windows or apps or rc == 0),
        "browsers": browsers,
        "windows": windows,
        "apps": apps,
        "result": "\n".join(lines) if lines else "No active user windows or browsers found.",
    }


def _summarize_app_ui_context(
    fg_title: str,
    controls: list[dict[str, Any]],
    ocr_lines: list[dict[str, Any]],
) -> dict[str, Any]:
    """Derive app-aware structured hints (WhatsApp chat/composer or Gmail compose/inbox) from live UI controls."""
    tl = str(fg_title or "").lower()
    names = [str(c.get("name") or "") for c in controls if c.get("name")]
    ocr_texts = [str(o.get("text") or "") for o in ocr_lines if o.get("text")]
    all_texts = names + ocr_texts
    ctx: dict[str, Any] = {"kind": "desktop", "buttons": [], "inputs": []}

    for c in controls:
        ct = str(c.get("type") or "").lower()
        nm = str(c.get("name") or c.get("aid") or "").strip()
        if not nm:
            continue
        if ct in ("edit", "document", "combobox"):
            ctx["inputs"].append({"name": nm[:60], "value": str(c.get("value") or "")[:80], "center": c.get("center")})
        elif ct in ("button", "menuitem", "tabitem"):
            if nm not in ctx["buttons"] and len(ctx["buttons"]) < 24:
                ctx["buttons"].append(nm[:50])

    if "whatsapp" in tl:
        ctx["kind"] = "whatsapp"
        comp = next((c for c in controls if "type a message" in str(c.get("name") or "").lower() or "type a message" in str(c.get("aid") or "").lower()), None)
        if not comp:
            comp_ocr = next((o for o in ocr_lines if "type a message" in str(o.get("text") or "").lower()), None)
            comp = comp_ocr
        ctx["composer_visible"] = comp is not None
        ctx["composer_center"] = comp.get("center") if isinstance(comp, dict) else None
        ctx["recent_text_lines"] = [t for t in all_texts if len(t.strip()) >= 2][-16:]
    elif any(k in tl for k in ("gmail", "mail.google", "inbox", "chrome", "msedge", "comet", "firefox")):
        blob = " ".join(all_texts).lower()
        is_gmail = "gmail" in tl or "compose" in blob or "search mail" in blob or "inbox" in blob
        ctx["kind"] = "gmail_web" if is_gmail else "browser"
        ctx["compose_visible"] = any(k in blob for k in ("new message", "recipients", "subject"))
        ctx["send_visible"] = any(str(b).lower().startswith("send") for b in ctx["buttons"]) or ("send" in [t.lower() for t in ocr_texts])
    return ctx


def inspect_screen_ui(app: str = "", include_ocr: bool = True, max_items: int = 45) -> dict[str, Any]:
    """Inspect all open desktop windows plus active/target window UIA controls and OCR text with screen coordinates."""
    if os.name != "nt":
        return {"ok": False, "result": "inspect_screen_ui is supported on Windows desktop only."}

    cap = max(10, min(80, int(max_items or 45)))
    target_q = str(app or "").strip().lower()
    ps = f"""{_WIN_USER32_PRELUDE}
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
$procs = @{{}}
Get-Process | ForEach-Object {{ $procs[$_.Id] = $_.ProcessName }}
$fg = [MbaWin]::GetForegroundWindow()
$wins = @()
$targetHwnd = $fg
$q = {_ps_quote(target_q)}
foreach ($row in [MbaWin]::ListTopWindows()) {{
  $h = [IntPtr][long]$row[0]
  $pidv = [int]$row[1]
  $ttl = [string]$row[2]
  $pnm = if ($procs.ContainsKey($pidv)) {{ [string]$procs[$pidv] }} else {{ '' }}
  if ($ttl.Length -lt 2) {{ continue }}
  $rc = New-Object MbaWin+RECT
  [void][MbaWin]::GetWindowRect($h, [ref]$rc)
  $wRect = @([int]$rc.Left, [int]$rc.Top, [int]($rc.Right - $rc.Left), [int]($rc.Bottom - $rc.Top))
  $isFg = ($h -eq $fg)
  $wins += [PSCustomObject]@{{ hwnd=[long]$h; process=$pnm; title=$ttl; rect=$wRect; iconic=[bool][MbaWin]::IsIconic($h); foreground=$isFg }}
  if ($q -and ($ttl.ToLower().Contains($q) -or $pnm.ToLower().Contains($q))) {{
    $targetHwnd = $h
  }}
  if ($wins.Count -ge 25) {{ break }}
}}
if ($q -and $targetHwnd -ne $fg) {{
  [MbaWin]::AttachAndFocus($targetHwnd)
  Start-Sleep -Milliseconds 180
}}
$controls = @()
$tgtTitle = ''; $tgtRect = @(0,0,0,0)
if ($targetHwnd -ne [IntPtr]::Zero) {{
  $root = [System.Windows.Automation.AutomationElement]::FromHandle($targetHwnd)
  if ($root) {{
    $tgtTitle = ([string]$root.Current.Name).Trim()
    $br = $root.Current.BoundingRectangle
    if (-not $br.IsEmpty) {{ $tgtRect = @([int]$br.Left, [int]$br.Top, [int]$br.Width, [int]$br.Height) }}
    $ctProp = [System.Windows.Automation.AutomationElement]::ControlTypeProperty
    $notOff = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::IsOffscreenProperty, $false)
    $ctList = @(
      [System.Windows.Automation.ControlType]::Button,
      [System.Windows.Automation.ControlType]::Edit,
      [System.Windows.Automation.ControlType]::Document,
      [System.Windows.Automation.ControlType]::ComboBox,
      [System.Windows.Automation.ControlType]::TabItem,
      [System.Windows.Automation.ControlType]::ListItem,
      [System.Windows.Automation.ControlType]::MenuItem,
      [System.Windows.Automation.ControlType]::Hyperlink
    )
    $conds = [System.Windows.Automation.Condition[]]@($ctList | ForEach-Object {{ New-Object System.Windows.Automation.PropertyCondition($ctProp, $_) }})
    $allCond = New-Object System.Windows.Automation.AndCondition((New-Object System.Windows.Automation.OrCondition(,$conds)), $notOff)
    foreach ($el in $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $allCond)) {{
      try {{
        $r = $el.Current.BoundingRectangle
        if ($r.IsEmpty -or $r.Width -lt 4 -or $r.Height -lt 4) {{ continue }}
        $nm = ([string]$el.Current.Name -replace '[\\u200e\\u200f\\u202a-\\u202e]','').Trim()
        $aid = ([string]$el.Current.AutomationId).Trim()
        $ct = ($el.Current.ControlType.ProgrammaticName -replace '^ControlType\\.','').ToLower()
        $val = ''
        $vp = $null
        if ($el.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$vp)) {{
          $val = ([string]$vp.Current.Value).Trim()
        }}
        if (-not $nm -and -not $aid -and $ct -notin @('edit','document','listitem')) {{ continue }}
        $cx = [int][Math]::Round($r.Left + $r.Width / 2.0)
        $cy = [int][Math]::Round($r.Top + $r.Height / 2.0)
        $controls += [PSCustomObject]@{{
          type=$ct; name=$nm; aid=$aid; value=if($val.Length -gt 80){{$val.Substring(0,80)}}else{{$val}};
          rect=@([int]$r.Left, [int]$r.Top, [int]$r.Width, [int]$r.Height); center=@($cx, $cy)
        }}
        if ($controls.Count -ge {cap}) {{ break }}
      }} catch {{}}
    }}
  }}
}}
[PSCustomObject]@{{
  ok=$true; targetTitle=$tgtTitle; targetRect=$tgtRect; windows=$wins; controls=$controls
}} | ConvertTo-Json -Depth 4 -Compress
"""
    rc, out, err = _run_ps(ps, timeout_s=15.0)
    payload: dict[str, Any] = {}
    if rc == 0:
        for line in reversed((out or "").splitlines()):
            s = line.strip()
            if s.startswith("{"):
                try:
                    payload = json.loads(s)
                    break
                except Exception:
                    pass
    if not payload:
        return {"ok": False, "verified": False, "result": f"Screen inspection failed: {err or out}"}

    ocr_lines: list[dict[str, Any]] = []
    tgt_rect = payload.get("targetRect") or [0, 0, 0, 0]
    if include_ocr and isinstance(tgt_rect, list) and len(tgt_rect) == 4 and int(tgt_rect[2]) > 40 and int(tgt_rect[3]) > 40:
        import tempfile
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
            tmp_png = tf.name
        try:
            ox, oy, ow, oh = [int(v) for v in tgt_rect]
            ps_ocr = _WIN_USER32_PRELUDE + """
Add-Type -AssemblyName System.Drawing,System.Runtime.WindowsRuntime
$bmp = New-Object System.Drawing.Bitmap __W__, __H__
$g = [System.Drawing.Graphics]::FromImage($bmp)
$g.CopyFromScreen(__X__, __Y__, 0, 0, $bmp.Size)
$g.Dispose()
$bmp.Save(__PNG__, [System.Drawing.Imaging.ImageFormat]::Png)
$bmp.Dispose()
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function AwaitOp($op, $tp) { $asTask.MakeGenericMethod($tp).Invoke($null, @($op)).GetAwaiter().GetResult() }
$sf = AwaitOp ([Windows.Storage.StorageFile]::GetFileFromPathAsync(__PNG__)) ([Windows.Storage.StorageFile])
$stream = AwaitOp ($sf.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$dec = AwaitOp ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$sbmp = AwaitOp ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$stream.Dispose()
$eng = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
$res = AwaitOp ($eng.RecognizeAsync($sbmp)) ([Windows.Media.Ocr.OcrResult])
$sbmp.Dispose()
$linesOut = @()
foreach ($ln in $res.Lines) {
  $wds = @($ln.Words)
  if ($wds.Count -eq 0) { continue }
  $minX = 999999; $minY = 999999; $maxX = 0; $maxY = 0
  foreach ($w in $wds) {
    $b = $w.BoundingRect
    if ($b.X -lt $minX) { $minX = $b.X }
    if ($b.Y -lt $minY) { $minY = $b.Y }
    if (($b.X + $b.Width) -gt $maxX) { $maxX = $b.X + $b.Width }
    if (($b.Y + $b.Height) -gt $maxY) { $maxY = $b.Y + $b.Height }
  }
  $cx = __X__ + [int][Math]::Round(($minX + $maxX) / 2.0)
  $cy = __Y__ + [int][Math]::Round(($minY + $maxY) / 2.0)
  $linesOut += [PSCustomObject]@{ text=$ln.Text; rect=@(__X__+[int]$minX, __Y__+[int]$minY, [int]($maxX-$minX), [int]($maxY-$minY)); center=@($cx,$cy) }
  if ($linesOut.Count -ge 45) { break }
}
$linesOut | ConvertTo-Json -Compress
"""
            ps_ocr = (
                ps_ocr.replace("__X__", str(ox))
                .replace("__Y__", str(oy))
                .replace("__W__", str(min(ow, 2400)))
                .replace("__H__", str(min(oh, 1600)))
                .replace("__PNG__", _ps_quote(tmp_png))
            )
            rc_o, out_o, _ = _run_ps(ps_ocr, timeout_s=10.0)
            if rc_o == 0 and out_o.strip():
                for ln in reversed(out_o.splitlines()):
                    s = ln.strip()
                    if s.startswith("[") or s.startswith("{"):
                        parsed_o = json.loads(s)
                        ocr_lines = [parsed_o] if isinstance(parsed_o, dict) else list(parsed_o)
                        break
        except Exception:
            pass
        finally:
            try:
                os.remove(tmp_png)
            except Exception:
                pass

    tgt_title = str(payload.get("targetTitle") or "")
    controls = payload.get("controls") or []
    windows = payload.get("windows") or []
    app_ctx = _summarize_app_ui_context(tgt_title, controls, ocr_lines)
    win_names = ", ".join(f"{w.get('process')}: {str(w.get('title'))[:40]}" for w in windows[:6])
    btn_names = ", ".join(app_ctx.get("buttons") or [])
    summary = (
        f"Active/Target Window: '{tgt_title}' ({app_ctx.get('kind')})\n"
        f"Open Windows ({len(windows)}): {win_names}\n"
        f"Visible Buttons: {btn_names or '(none detected)'}\n"
        f"Inputs ({len(app_ctx.get('inputs') or [])}): {json.dumps(app_ctx.get('inputs') or [], ensure_ascii=False)[:500]}\n"
        f"OCR Highlights: {' | '.join(str(o.get('text') or '') for o in ocr_lines[:15])[:900]}"
    )
    return {
        "ok": True,
        "verified": True,
        "targetTitle": tgt_title,
        "targetRect": tgt_rect,
        "windows": windows,
        "controls": controls,
        "ocrLines": ocr_lines,
        "appContext": app_ctx,
        "result": summary,
    }


def gmail_desktop_read_inbox(query: str = "", account_index: int = 0) -> dict[str, Any]:
    """Focus an open browser Gmail tab (or open Gmail Inbox) and inspect visible inbox emails via UIA+OCR."""
    import webbrowser
    from urllib.parse import quote
    tab = control_browser_tab("gmail", action="switch")
    browser_app = ""
    if tab.get("ok"):
        browser_app = str(tab.get("browser") or "chrome")
    else:
        acct = max(0, int(account_index or 0))
        url = f"https://mail.google.com/mail/u/{acct}/#search/{quote(query)}" if query else f"https://mail.google.com/mail/u/{acct}/#inbox"
        webbrowser.open_new_tab(url)
        time.sleep(2.4)
        tab2 = control_browser_tab("gmail", action="switch")
        browser_app = str(tab2.get("browser") or "chrome") if tab2.get("ok") else "chrome"
    snap = inspect_screen_ui(app=browser_app, include_ocr=True, max_items=45)
    ocr_texts = [str(o.get("text") or "").strip() for o in (snap.get("ocrLines") or []) if str(o.get("text") or "").strip()]
    return {
        "ok": bool(snap.get("ok")),
        "verified": bool(snap.get("ok") and ("gmail" in str(snap.get("targetTitle") or "").lower() or tab.get("ok"))),
        "via": f"desktop_browser:{browser_app}",
        "targetTitle": snap.get("targetTitle") or "",
        "appContext": snap.get("appContext") or {},
        "ocrLines": ocr_texts[:25],
        "result": (
            f"Browser Gmail ({snap.get('targetTitle') or browser_app}):\n"
            + ("\n".join(f"- {ln}" for ln in ocr_texts[:18]) if ocr_texts else str(snap.get("result") or ""))
        ),
    }


def gmail_desktop_compose_send(
    to_addr: str,
    subject: str = "",
    body: str = "",
    *,
    auto_send: bool = False,
    account_index: int | None = None,
) -> dict[str, Any]:
    """Open Gmail compose in Chrome/Edge/Comet, prefill To/Subject/Body, and optionally trigger+verify Send."""
    import webbrowser
    from urllib.parse import quote
    to_clean = str(to_addr or "").strip()
    if not to_clean:
        return {"ok": False, "verified": False, "result": "Recipient email ('to') is required."}
    subj = str(subject or "").strip() or "Message"
    msg = str(body or "").strip()

    tab = control_browser_tab("gmail", action="switch")
    browser_app = str(tab.get("browser") or "") if tab.get("ok") else ""
    u_seg = f"u/{int(account_index)}/" if account_index is not None else ""
    url = f"https://mail.google.com/mail/{u_seg}?view=cm&fs=1&to={quote(to_clean)}&su={quote(subj)}&body={quote(msg)}"
    opened = bool(webbrowser.open(url))
    if not opened:
        return {"ok": False, "verified": False, "result": f"Could not open Gmail compose tab for '{to_clean}'."}
    time.sleep(2.4)
    if not browser_app:
        tab2 = control_browser_tab("gmail", action="switch")
        browser_app = str(tab2.get("browser") or "") if tab2.get("ok") else "chrome"
    else:
        focus_app(browser_app)

    if not auto_send or not msg:
        return {
            "ok": True,
            "verified": False,
            "via": f"desktop_browser:{browser_app}",
            "result": f"Opened Gmail compose tab for '{to_clean}' (Subject: '{subj}') in {browser_app or 'browser'}.",
        }

    # Wait for Compose Send button (retry if mail.google.com still hydrating) -> click Send or verified Ctrl+Enter
    target_app = browser_app or "gmail"
    clk = click_button("Send", app=target_app)
    if not clk.get("ok"):
        time.sleep(1.4)
        clk = click_button("Send", app=target_app)
    if not clk.get("ok"):
        fg_now = _focus_target_window(target_app)
        if any(k in (fg_now or "").lower() for k in ("gmail", "compose", "chrome", "edge", "comet", "brave")):
            clk = press_hotkey("ctrl+enter", app=target_app)
    time.sleep(1.2)
    snap_after = inspect_screen_ui(app=target_app, include_ocr=True, max_items=30)
    app_ctx = snap_after.get("appContext") or {}
    ocr_blob = " ".join(str(o.get("text") or "") for o in (snap_after.get("ocrLines") or [])).lower()
    verified = ("message sent" in ocr_blob) or (bool(clk.get("ok")) and not app_ctx.get("compose_visible"))
    return {
        "ok": bool(clk.get("ok") or verified),
        "verified": bool(verified),
        "via": f"desktop_browser:{browser_app}",
        "result": (
            f"Browser Gmail se '{to_clean}' ko email send kar diya gaya aur verify ho gaya!"
            if verified else f"Gmail compose mein '{to_clean}' ke liye Send trigger hua ({clk.get('result')}); confirm browser tab."
        ),
    }


def click_and_type(target: str, text: str, app: str = "", submit: bool = False, replace: bool | None = None, config: dict | None = None) -> dict[str, Any]:
    """Click/focus a visible UI input/search field (or Ctrl+F fallback), verify foreground window, and type text cleanly."""
    clean_target = str(target or "").strip().strip("\"'") or "search"
    val = str(text or "")
    if not val:
        return {"ok": False, "verified": False, "result": "Text to type is required."}

    inferred_app = str(app or "").strip()
    if not inferred_app and "whatsapp" in clean_target.lower():
        inferred_app = "whatsapp"

    clk = click_button(clean_target, app=inferred_app, config=config)
    if not clk.get("ok"):
        # If targeting a search box, try Ctrl+F / Ctrl+L after focusing target app window
        if any(k in clean_target.lower() for k in ("search", "find", "filter", "address")):
            fg_title = _focus_target_window(inferred_app)
            if fg_title:
                hk_key = "ctrl+l" if "address" in clean_target.lower() else "ctrl+f"
                hk = press_hotkey(hk_key, app=inferred_app, config=config)
                clk = {
                    "ok": bool(hk.get("ok")),
                    "verified": False,
                    "method": f"hotkey_{hk_key}",
                    "window": fg_title,
                    "result": f"Focused '{fg_title}' and triggered {hk_key}.",
                }

    if not clk.get("ok"):
        return {
            "ok": False,
            "verified": False,
            "window": clk.get("window") or "",
            "result": f"Could not focus '{clean_target}' to type '{val}': {clk.get('result')}",
        }

    target_win = inferred_app or str(clk.get("window") or "").strip()
    # Verify target window is actually still foreground before typing (prevent accidental keystrokes into wrong app)
    if target_win:
        fg_check = _focus_target_window(target_win)
        if inferred_app and fg_check and not any(tok in fg_check.lower() for tok in re.findall(r"[a-z0-9]{3,}", inferred_app.lower())[:2]):
            if not any(b in fg_check.lower() for b in ("chrome", "edge", "comet", "whatsapp", "gmail")):
                return {
                    "ok": False,
                    "verified": False,
                    "window": fg_check,
                    "result": f"Foreground window '{fg_check}' lost focus from '{target_win}' before typing.",
                }

    should_replace = replace if replace is not None else any(
        k in clean_target.lower() for k in ("search", "find", "filter", "address", "url", "subject", "to ")
    )
    if should_replace:
        try:
            press_hotkey("ctrl+a", app=target_win, config=config)
        except Exception:
            pass
    tp = type_text_window(val, app=target_win, submit=submit, config=config)
    ok_all = bool(clk.get("ok") and tp.get("ok"))
    return {
        "ok": ok_all,
        "verified": bool(clk.get("verified") and tp.get("ok")),
        "method": f"{clk.get('method', 'ui')}+paste",
        "window": clk.get("window") or tp.get("window") or "",
        "result": (
            f"Clicked '{clean_target}' ({clk.get('method')}) and typed '{val}'"
            + (" + Enter" if submit else "")
            + f" in '{clk.get('window') or 'active window'}'."
            if ok_all else f"Type failed after clicking '{clean_target}': {tp.get('result')}"
        ),
    }


def desktop_action(args: dict[str, Any]) -> dict[str, Any]:
    action = str((args or {}).get("action") or "").strip().lower()
    if action in ("launch_app", "open_app", "open", "launch", "start", "start_app", "run"):
        return launch_app(str(args.get("app") or args.get("target") or ""))
    if action in ("focus_app", "focus", "switch", "switch_app", "activate", "bring_to_front"):
        return focus_app(str(args.get("app") or args.get("target") or ""))
    if action in ("close_app", "close", "quit", "exit", "kill", "terminate"):
        force_arg = args.get("force", True)
        force = str(force_arg).lower() not in ("false", "0", "no") if not isinstance(force_arg, bool) else force_arg
        return close_app(str(args.get("app") or args.get("target") or ""), force=force)
    if action == "close_window":
        return close_window(str(args.get("app") or args.get("target") or ""))
    if action in ("inspect_screen", "inspect_ui", "read_screen_ui", "whats_on_screen"):
        return inspect_screen_ui(
            app=str(args.get("app") or args.get("target") or ""),
            include_ocr=bool(args.get("include_ocr", True)),
            max_items=int(args.get("max_items") or 45),
        )
    if action in ("gmail_send", "gmail_compose"):
        return gmail_desktop_compose_send(
            str(args.get("to") or args.get("recipient_email") or args.get("target") or ""),
            str(args.get("subject") or "Message"),
            str(args.get("body") or args.get("text") or ""),
            auto_send=_is_confirmed(args.get("confirmed")) or _is_confirmed(args.get("auto_send")),
        )
    if action in ("gmail_inbox", "gmail_read"):
        return gmail_desktop_read_inbox(str(args.get("query") or args.get("target") or ""))
    if action == "list_windows":
        return list_windows()
    if action in ("switch_tab", "focus_tab", "list_tabs", "close_tab"):
        tab_act = "list" if action == "list_tabs" else ("close" if action == "close_tab" else "switch")
        return control_browser_tab(str(args.get("query") or args.get("target") or ""), action=tab_act, browser=str(args.get("browser") or args.get("app") or ""))
    if action in ("inspect_system_activity", "list_browser_tabs", "inspect_browsers", "running_apps", "system_status"):
        return inspect_system_activity(str(args.get("query") or args.get("app") or args.get("target") or ""))
    if action == "click_button":
        return click_button(str(args.get("target") or args.get("app") or ""), app=str(args.get("app") or ""))
    if action == "click_and_type":
        return click_and_type(
            str(args.get("target") or "search"),
            str(args.get("text") or ""),
            app=str(args.get("app") or ""),
            submit=bool(args.get("submit")),
        )
    if action == "press_hotkey":
        return press_hotkey(str(args.get("keys") or args.get("target") or ""), app=str(args.get("app") or ""))
    if action == "type_text":
        return type_text_window(str(args.get("text") or args.get("target") or ""), app=str(args.get("app") or ""), submit=bool(args.get("submit")))
    if action == "arrange_windows":
        return arrange_windows(str(args.get("app") or ""), str(args.get("second_app") or ""))
    if action == "switch_monitor":
        return move_to_display(str(args.get("app") or ""), str(args.get("display") or "next"))
    if action == "set_volume":
        try:
            lvl = int(float(args.get("level", 50)))
        except Exception:
            return {"ok": False, "verified": False, "result": "level must be 0..100"}
        return set_volume(lvl)
    if action in ("mute", "unmute", "set_mute"):
        m_val = True if action == "mute" else (False if action == "unmute" else bool(args.get("muted", True)))
        return set_mute(m_val)
    if action == "get_audio":
        return get_audio_state()
    if action == "set_brightness":
        try:
            lvl = int(float(args.get("level", 70)))
        except Exception:
            return {"ok": False, "verified": False, "result": "brightness level must be 0..100"}
        return set_brightness(lvl)
    if action == "get_brightness":
        return get_brightness()
    if action == "get_clipboard":
        return get_clipboard()
    if action == "set_clipboard":
        return set_clipboard(str(args.get("text") or ""))
    if action == "media_control":
        return media_control(str(args.get("subaction") or args.get("target") or args.get("media_action") or "play_pause"))
    if action == "window_state":
        return window_state(str(args.get("app") or args.get("target") or ""), str(args.get("state") or "restore"))
    if action == "pc_power":
        return pc_power_action(str(args.get("power_action") or args.get("target") or "lock"), confirmed=_is_confirmed(args.get("confirmed")))
    if action in ("system_telemetry", "get_system_telemetry"):
        return get_system_telemetry()
    if action == "locate_file":
        return locate_file(str(args.get("query") or ""), str(args.get("root") or ""))
    if action in ("inspect_path", "list_path", "scan_pc", "search_pc"):
        from core import system_intel
        if action in ("inspect_path", "list_path"):
            txt = system_intel.inspect_path_contents(str(args.get("path") or args.get("target") or args.get("query") or ""))
        else:
            txt = system_intel.search_pc_files_and_folders(str(args.get("query") or args.get("target") or "scan"))
        return {"ok": True, "verified": True, "result": txt}
    if action == "open_url":
        import webbrowser
        url = str(args.get("url") or "").strip()
        if not re.match(r"^https?://", url, re.I):
            url = "https://" + url
        ok = webbrowser.open(url)
        return {"ok": bool(ok), "verified": False, "result": f"Opened URL: {url}" if ok else f"Could not open URL: {url}"}
    if action == "gmail_send":
        to_v = str(args.get("to") or args.get("recipient_email") or args.get("target") or "").strip()
        subj_v = str(args.get("subject") or "Message").strip()
        body_v = str(args.get("body") or args.get("message") or args.get("text") or "").strip()
        auto_send = _is_confirmed(args.get("confirmed"))
        if auto_send:
            try:
                from core import gmail_oauth
                if gmail_oauth.oauth_configured():
                    ores = gmail_oauth.GmailOAuthClient().send(to_v, subj_v, body_v)
                    if ores.get("ok"):
                        return {"ok": True, "verified": True, "via": "gmail_oauth", "result": f"Gmail OAuth se '{to_v}' ko email send ho gayi."}
            except Exception:
                pass
        return gmail_desktop_compose_send(to_v, subj_v, body_v, auto_send=auto_send)
    if action == "gmail_read":
        q_v = str(args.get("query") or args.get("target") or "").strip()
        try:
            from core import gmail_oauth
            if gmail_oauth.oauth_configured():
                items = gmail_oauth.GmailOAuthClient().list_messages(q_v or "in:inbox", 6)
                return {"ok": True, "verified": True, "via": "gmail_oauth", "result": json.dumps(items, ensure_ascii=False)[:3500]}
        except Exception:
            pass
        return gmail_desktop_read_inbox(q_v)
    if action == "whatsapp_send":
        from core import whatsapp as wa_mod
        return wa_mod.whatsapp_desktop_send(
            to=str(args.get("to") or args.get("contact") or args.get("target") or "").strip(),
            message=str(args.get("message") or args.get("text") or args.get("body") or "").strip(),
            browser=str(args.get("browser") or args.get("app") or "").strip(),
        )
    if action == "whatsapp_read":
        from core import whatsapp as wa_mod
        return wa_mod.whatsapp_desktop_read(
            contact=str(args.get("contact") or args.get("target") or "").strip(),
            limit=int(args.get("limit") or 10),
        )
    if action == "whatsapp_call":
        from core import whatsapp as wa_mod
        return wa_mod.whatsapp_desktop_call(
            contact=str(args.get("contact") or args.get("to") or args.get("target") or "").strip(),
            video=bool(args.get("video")),
        )
    if action == "pc_process":
        return _handle_pc_process(args)
    return {"ok": False, "verified": False, "result": f"Unknown desktop_action: {action}"}


def _handle_pc_process(args: dict[str, Any]) -> dict[str, Any]:
    """Manage background processes via Hermes-style ProcessSupervisor."""
    from core.harness import get_process_supervisor
    sup = get_process_supervisor()
    args = args if isinstance(args, dict) else {}
    op = str(args.get("op") or args.get("subaction") or "list").strip().lower()
    def _int(v, default):
        try: return int(v)
        except (TypeError, ValueError): return default
    def _float(v, default):
        try: return float(v)
        except (TypeError, ValueError): return default
    if op == "start":
        res = sup.start(str(args.get("command") or ""), cwd=str(args.get("cwd") or "."), label=str(args.get("label") or ""))
        return {"ok": bool(res.get("ok")), "verified": bool(res.get("ok")), **res, "result": json.dumps(res, ensure_ascii=False)}
    if op == "poll":
        res = sup.poll(str(args.get("proc_id") or args.get("id") or ""), tail=_int(args.get("tail"), 40))
        return {"ok": bool(res.get("ok")), "verified": True, **res, "result": json.dumps(res, ensure_ascii=False)}
    if op == "wait":
        res = sup.wait(str(args.get("proc_id") or args.get("id") or ""), timeout_s=_float(args.get("timeout_seconds"), 15.0))
        return {"ok": bool(res.get("ok")), "verified": True, **res, "result": json.dumps(res, ensure_ascii=False)}
    if op == "stdin":
        res = sup.write_stdin(str(args.get("proc_id") or args.get("id") or ""), str(args.get("data") or args.get("text") or ""))
        return {"ok": bool(res.get("ok")), "verified": bool(res.get("ok")), **res, "result": json.dumps(res, ensure_ascii=False)}
    if op == "kill":
        res = sup.kill(str(args.get("proc_id") or args.get("id") or ""))
        return {"ok": bool(res.get("ok")), "verified": True, **res, "result": json.dumps(res, ensure_ascii=False)}
    if op != "list":
        return {"ok": False, "verified": False,
                "result": f"Unknown pc_process op '{op}'. Use start|poll|wait|stdin|kill|list."}
    procs = sup.list_processes()
    return {"ok": True, "verified": True, "processes": procs, "result": json.dumps(procs, ensure_ascii=False)}


def list_tools() -> list[dict[str, Any]]:
    return [
        {
            "name": "desktop_action",
            "description": (
                "Verified Windows OS & GUI controller (works on Chrome, Edge, Comet, Gmail, WhatsApp, Windows apps): "
                "inspect_screen(app) to see all open windows + live buttons/inputs/OCR coords, "
                "launch_app(app), focus_app(app), close_app(app), window_state(app, state), list_windows(), inspect_system_activity(query), close_window(target), "
                "click_button(target, app), click_and_type(target, text, app, submit), press_hotkey(keys, app), type_text(text, app), "
                "gmail_send(to, subject, body, confirmed), gmail_read(query), whatsapp_send(to, message), whatsapp_read(contact), whatsapp_call(contact, video), "
                "arrange_windows(app, second_app), switch_monitor(app, display), set_volume(level), set_mute(muted), "
                "set_brightness(level), media_control(subaction), get_clipboard(), set_clipboard(text), system_telemetry(), pc_power(power_action), locate_file(query), open_url(url)."
            ),
            "args": {
                "action": "inspect_screen|launch_app|focus_app|close_app|window_state|close_window|list_windows|switch_tab|list_tabs|close_tab|inspect_system_activity|list_browser_tabs|click_button|click_and_type|press_hotkey|type_text|gmail_send|gmail_read|whatsapp_send|whatsapp_read|whatsapp_call|arrange_windows|switch_monitor|set_volume|set_mute|get_audio|set_brightness|get_brightness|media_control|get_clipboard|set_clipboard|system_telemetry|pc_power|locate_file|inspect_path|scan_pc|open_url|pc_process",
                "app": "application name or window title (e.g. 'chrome', 'comet', 'whatsapp', 'gmail', 'notepad')",
                "to": "recipient email or WhatsApp contact name/number",
                "subject": "email subject for gmail_send",
                "body": "email body or message text",
                "target": "button text for click_button (e.g. 'Send', 'Save', 'Publish') or target for close_window",
                "keys": "hotkey combo for press_hotkey e.g. 'ctrl+enter', 'ctrl+s'",
                "text": "text for type_text",
                "second_app": "second app for arrange_windows",
                "level": "volume 0-100",
                "display": "next|primary|1|2",
                "query": "filename part for locate_file",
                "url": "URL for open_url",
            },
        },
        {
            "name": "find_applications",
            "description": "Search installed Windows Start Menu & App Paths by fuzzy name.",
            "args": {"query": "app query string"},
        },
        {
            "name": "pc_exec_session",
            "description": "Run a PowerShell command in a stateful session where `cd` folder persists across steps.",
            "args": {"command": "PowerShell command", "timeout_seconds": "int optional (default 60)"},
        },
        {
            "name": "pc_process",
            "description": "Start, poll output, send stdin, wait for, list, or kill long-running background OS processes cleanly.",
            "args": {"op": "start|poll|wait|stdin|kill|list", "command": "command for start", "cwd": "working dir", "proc_id": "process id", "data": "stdin input"},
        },
    ]


def dispatch(name: str, args: dict[str, Any] | None = None, *, session_id: str = "default") -> dict[str, Any]:
    a = args if isinstance(args, dict) else {}
    if name == "desktop_action":
        return desktop_action(a)
    if name == "pc_process":
        return _handle_pc_process(a)
    if name == "find_applications":
        q = str(a.get("query") or "").strip()
        apps = list_installed_apps()
        matches = rank_apps(q, apps, limit=8)
        if not matches:
            apps = list_installed_apps(force_refresh=True)
            matches = rank_apps(q, apps, limit=8)
        return {
            "ok": True,
            "verified": True,
            "matches": matches,
            "result": json.dumps(matches, ensure_ascii=False) if matches else f"No installed app matches '{q}'.",
        }
    if name == "pc_exec_session":
        return shell_exec_session(
            str(a.get("command") or ""),
            session_id=session_id,
            timeout_seconds=a.get("timeout_seconds") or 60,
        )
    return {"ok": False, "result": f"Unknown desktop skill tool: {name}"}
