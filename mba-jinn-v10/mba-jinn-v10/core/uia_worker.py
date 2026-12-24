"""Persistent Win32 UIA Worker & Change-Gated Screen FrameStream for Aether Pilot.

Eliminates the 1-2s per-call PowerShell startup bottleneck by keeping a single
warm UIAutomationClient + Win32 PostMessage/User32 worker in RAM, and adds
password-field bounding-box redaction (`IsPassword` never read, visually masked)
plus a 96x60 luma `ChangeGate` + `FrameRing`.
"""
from __future__ import annotations

import atexit
from collections import deque
from dataclasses import dataclass, field
import hashlib
import io
import json
import os
import subprocess
import tempfile
import threading
import time
from typing import Any

from PIL import Image, ImageChops, ImageDraw, ImageStat


MAX_ELEMENTS = 140
MAX_FRAME_EDGE = 1280
FRAME_RING_SIZE = 8
CHANGE_THRESHOLD = 1.5
HEARTBEAT_S = 2.0


def _mask_password_rects(jpeg: bytes, password_rects: list[list[int]]) -> bytes:
    """Paint solid black over detected password/secure field bounding boxes before LLM transfer."""
    if not jpeg or not password_rects:
        return jpeg
    try:
        with Image.open(io.BytesIO(jpeg)) as im:
            rgb = im.convert("RGB")
            draw = ImageDraw.Draw(rgb)
            for r in password_rects:
                if not isinstance(r, (list, tuple)) or len(r) != 4:
                    continue
                x, y, w, h = int(r[0]), int(r[1]), int(r[2]), int(r[3])
                if w <= 0 or h <= 0:
                    continue
                draw.rectangle((x - 2, y - 2, x + w + 2, y + h + 2), fill=(0, 0, 0))
            buf = io.BytesIO()
            rgb.save(buf, format="JPEG", quality=78)
            return buf.getvalue()
    except Exception:
        return jpeg


@dataclass
class CapturedFrame:
    jpeg: bytes
    width: int
    height: int
    screen_w: int
    screen_h: int
    seq: int
    t: float
    changed: bool = True
    diff: float = 0.0
    screen_origin: tuple[int, int] = (0, 0)


class ChangeGate:
    """96x60 grayscale mean-absolute-difference gate with periodic heartbeat."""

    def __init__(self, threshold: float = CHANGE_THRESHOLD, heartbeat_s: float = HEARTBEAT_S) -> None:
        self.threshold = float(threshold)
        self.heartbeat_s = float(heartbeat_s)
        self._last_thumb: Image.Image | None = None
        self._last_t: float = 0.0

    def check(self, img: Image.Image, now: float | None = None) -> tuple[bool, bool, float]:
        t = time.monotonic() if now is None else float(now)
        thumb = img.convert("L").resize((96, 60), Image.Resampling.BILINEAR)
        if self._last_thumb is None:
            self._last_thumb = thumb
            self._last_t = t
            return True, True, 255.0
        diff_img = ImageChops.difference(self._last_thumb, thumb)
        score = float(ImageStat.Stat(diff_img).mean[0])
        changed = score >= self.threshold
        keep = changed or (t - self._last_t) >= self.heartbeat_s
        if keep:
            self._last_thumb = thumb
            self._last_t = t
        return keep, changed, round(score, 2)


class FrameRing:
    """Thread-safe recent screen frame ring with change wait helpers."""

    def __init__(self, maxlen: int = FRAME_RING_SIZE) -> None:
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._frames: deque[CapturedFrame] = deque(maxlen=maxlen)
        self._seq = 0
        self.changes = 0
        self.last_changed_t = 0.0

    def push(self, frame: CapturedFrame) -> CapturedFrame:
        with self._cond:
            self._seq += 1
            frame.seq = self._seq
            self._frames.append(frame)
            if frame.changed:
                self.changes += 1
                self.last_changed_t = frame.t
            self._cond.notify_all()
            return frame

    def newest(self) -> CapturedFrame | None:
        with self._lock:
            return self._frames[-1] if self._frames else None

    def wait_change_after(self, min_seq: int, timeout_s: float = 1.5) -> CapturedFrame | None:
        deadline = time.monotonic() + max(0.05, float(timeout_s))
        with self._cond:
            while True:
                for f in reversed(self._frames):
                    if f.seq > min_seq and f.changed:
                        return f
                rem = deadline - time.monotonic()
                if rem <= 0:
                    return None
                self._cond.wait(timeout=min(0.25, rem))


def capture_screen_frame(
    gate: ChangeGate | None = None,
    password_rects: list[list[int]] | None = None,
    *,
    force: bool = True,
) -> CapturedFrame | None:
    """Grab desktop via mss, downscale <=1280 long edge, mask password fields, return CapturedFrame."""
    try:
        import mss
    except Exception:
        return None
    t0 = time.monotonic()
    try:
        with mss.mss() as sct:
            mon = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
            raw = sct.grab(mon)
            screen_w, screen_h = int(raw.width), int(raw.height)
            ox, oy = int(mon.get("left", 0)), int(mon.get("top", 0))
            im = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
    except Exception:
        return None

    scale = min(1.0, MAX_FRAME_EDGE / float(max(screen_w, screen_h, 1)))
    fw = max(1, int(round(screen_w * scale)))
    fh = max(1, int(round(screen_h * scale)))
    if (fw, fh) != (screen_w, screen_h):
        im = im.resize((fw, fh), Image.Resampling.BILINEAR)

    changed, diff = True, 255.0
    if gate is not None:
        keep, changed, diff = gate.check(im, t0)
        if not keep and not force:
            return None

    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=76)
    jpeg = buf.getvalue()
    if password_rects:
        scaled_boxes = [
            [int(r[0] - ox) * scale, int(r[1] - oy) * scale, int(r[2]) * scale, int(r[3]) * scale]
            for r in password_rects if isinstance(r, (list, tuple)) and len(r) == 4
        ]
        jpeg = _mask_password_rects(jpeg, scaled_boxes)

    return CapturedFrame(
        jpeg=jpeg,
        width=fw,
        height=fh,
        screen_w=screen_w,
        screen_h=screen_h,
        seq=0,
        t=t0,
        changed=changed,
        diff=diff,
        screen_origin=(ox, oy),
    )


_UIA_WORKER_PS = r"""
$ErrorActionPreference = 'SilentlyContinue'
[Console]::InputEncoding = [System.Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
Add-Type @"
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Text;

public static class PilotWin {
  [StructLayout(LayoutKind.Sequential)] public struct RECT { public int Left, Top, Right, Bottom; }
  [StructLayout(LayoutKind.Sequential)] public struct POINT { public int X, Y; }
  [StructLayout(LayoutKind.Sequential)] public struct GUITHREADINFO {
    public int cbSize, flags;
    public IntPtr hwndActive, hwndFocus, hwndCapture, hwndMenuOwner, hwndMoveSize, hwndCaret;
    public RECT rcCaret;
  }
  public delegate bool EnumWindowsProc(IntPtr hWnd, IntPtr lParam);
  [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out int pid);
  [DllImport("user32.dll")] public static extern int GetWindowTextLengthW(IntPtr hWnd);
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetWindowTextW(IntPtr hWnd, StringBuilder sb, int cap);
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetClassNameW(IntPtr hWnd, StringBuilder sb, int cap);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr hWnd);
  [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr hWnd);
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr hWnd, out RECT r);
  [DllImport("user32.dll")] public static extern bool EnumWindows(EnumWindowsProc cb, IntPtr lp);
  [DllImport("user32.dll")] public static extern bool EnumChildWindows(IntPtr hWndParent, EnumWindowsProc cb, IntPtr lp);
  [DllImport("user32.dll")] public static extern bool GetGUIThreadInfo(uint tid, ref GUITHREADINFO info);
  [DllImport("user32.dll")] public static extern IntPtr WindowFromPoint(POINT p);
  [DllImport("user32.dll")] public static extern bool ScreenToClient(IntPtr hWnd, ref POINT p);
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern bool PostMessageW(IntPtr hWnd, uint msg, IntPtr wp, IntPtr lp);

  public static List<object[]> TopWindows() {
    var rows = new List<object[]>();
    EnumWindows((h, lp) => {
      if (!IsWindowVisible(h)) return true;
      int len = GetWindowTextLengthW(h);
      if (len < 2) return true;
      var sb = new StringBuilder(len + 2);
      GetWindowTextW(h, sb, sb.Capacity);
      int pid = 0; GetWindowThreadProcessId(h, out pid);
      RECT rc; GetWindowRect(h, out rc);
      if ((rc.Right - rc.Left) < 40 || (rc.Bottom - rc.Top) < 30) return true;
      rows.Add(new object[] { (long)h, pid, sb.ToString(), rc.Left, rc.Top, rc.Right - rc.Left, rc.Bottom - rc.Top, IsIconic(h) });
      return rows.Count < 35;
    }, IntPtr.Zero);
    return rows;
  }

  public static IntPtr FindEditChild(IntPtr root) {
    if (root == IntPtr.Zero) return IntPtr.Zero;
    int unusedPid = 0;
    uint tid = GetWindowThreadProcessId(root, out unusedPid);
    var gti = new GUITHREADINFO();
    gti.cbSize = Marshal.SizeOf(typeof(GUITHREADINFO));
    if (tid != 0 && GetGUIThreadInfo(tid, ref gti) && gti.hwndFocus != IntPtr.Zero) {
      var fsb = new StringBuilder(64);
      GetClassNameW(gti.hwndFocus, fsb, 64);
      string fcls = fsb.ToString();
      if (fcls.IndexOf("Edit", StringComparison.OrdinalIgnoreCase) >= 0 ||
          fcls.IndexOf("RichEdit", StringComparison.OrdinalIgnoreCase) >= 0 ||
          fcls.IndexOf("Scintilla", StringComparison.OrdinalIgnoreCase) >= 0) {
        return gti.hwndFocus;
      }
    }
    IntPtr found = IntPtr.Zero;
    EnumChildWindows(root, (h, lp) => {
      var sb = new StringBuilder(64);
      GetClassNameW(h, sb, 64);
      string cls = sb.ToString();
      if (cls.IndexOf("RichEdit", StringComparison.OrdinalIgnoreCase) >= 0 ||
          cls.Equals("Edit", StringComparison.OrdinalIgnoreCase) ||
          cls.IndexOf("Scintilla", StringComparison.OrdinalIgnoreCase) >= 0) {
        found = h;
        return false;
      }
      return true;
    }, IntPtr.Zero);
    return found;
  }

  public static bool PostUnicodeString(IntPtr targetHwnd, string text) {
    if (targetHwnd == IntPtr.Zero || string.IsNullOrEmpty(text)) return false;
    foreach (char ch in text) {
      if (ch == '\r') continue;
      if (ch == '\n') {
        PostMessageW(targetHwnd, 0x0100, (IntPtr)0x0D, IntPtr.Zero);
        PostMessageW(targetHwnd, 0x0102, (IntPtr)0x0D, IntPtr.Zero);
        PostMessageW(targetHwnd, 0x0101, (IntPtr)0x0D, IntPtr.Zero);
      } else {
        PostMessageW(targetHwnd, 0x0102, (IntPtr)(int)ch, (IntPtr)1);
      }
    }
    return true;
  }

  public static IntPtr MakeLParam(int x, int y) {
    return (IntPtr)((y << 16) | (x & 0xFFFF));
  }
}
"@

function Get-ElementText($el) {
  $nm = ''
  $aid = ''
  try { $nm = ([string]$el.Current.Name -replace '[\u200e\u200f\u202a-\u202e]','').Trim() } catch {}
  try { $aid = ([string]$el.Current.AutomationId).Trim() } catch {}
  return @($nm, $aid)
}

function Get-InteractiveElementsBfs($root, [int]$cap = 80, [int]$maxVisit = 1100, [int]$maxMs = 750) {
  $els = New-Object System.Collections.ArrayList
  $pwRects = New-Object System.Collections.ArrayList
  if (-not $root) { return ,@($els, $pwRects) }
  $walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker
  $q = New-Object 'System.Collections.Generic.Queue[System.Windows.Automation.AutomationElement]'
  $q.Enqueue($root)
  $sw = [System.Diagnostics.Stopwatch]::StartNew()
  $visited = 0
  $idx = 0
  $keepRoles = @('button','edit','document','combobox','tabitem','listitem','menuitem','checkbox','radiobutton','hyperlink','splitbutton')
  $skipSubtree = @('titlebar','scrollbar','thumb')
  while ($q.Count -gt 0 -and $els.Count -lt $cap -and $visited -lt $maxVisit -and $sw.ElapsedMilliseconds -lt $maxMs) {
    $cur = $q.Dequeue()
    $visited++
    $ct = ''
    try {
      $ct = ($cur.Current.ControlType.ProgrammaticName -replace '^ControlType\.','').ToLowerInvariant()
      $isOff = [bool]$cur.Current.IsOffscreen
      $isContainerClick = $false
      if (-not $isOff -and $ct -in @('group','custom')) {
        $rc0 = $cur.Current.BoundingRectangle
        if (-not $rc0.IsEmpty -and $rc0.Width -ge 8 -and $rc0.Height -ge 8 -and $rc0.Width -le 420 -and $rc0.Height -le 120) {
          $ip0 = $null
          if ($cur.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$ip0)) { $isContainerClick = $true }
        }
      }
      if (-not $isOff -and ($ct -in $keepRoles -or $isContainerClick)) {
        $r = $cur.Current.BoundingRectangle
        if (-not $r.IsEmpty -and $r.Width -ge 4 -and $r.Height -ge 4) {
          $rectArr = @([int]$r.Left, [int]$r.Top, [int]$r.Width, [int]$r.Height)
          if ([bool]$cur.Current.IsPassword) {
            [void]$pwRects.Add($rectArr)
            continue
          }
          $pairs = Get-ElementText $cur
          $nm = $pairs[0]; $aid = $pairs[1]
          if ($nm -or $aid -or $ct -in @('edit','document','combobox')) {
            $val = ''
            if ($ct -in @('edit','combobox','document')) {
              $vp = $null
              $tp = $null
              if ($cur.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$vp)) {
                $val = ([string]$vp.Current.Value).Trim()
              } elseif ($ct -eq 'document' -and $cur.TryGetCurrentPattern([System.Windows.Automation.TextPattern]::Pattern, [ref]$tp)) {
                try { $val = ([string]$tp.DocumentRange.GetText(120)).Trim() } catch {}
              }
              if ($val.Length -gt 80) { $val = $val.Substring(0, 80) }
            }
            $idx++
            [void]$els.Add([PSCustomObject]@{
              n=$idx; role=$ct; name=$nm; aid=$aid; value=$val; enabled=[bool]$cur.Current.IsEnabled;
              is_password=$false; rect=$rectArr;
              center=@([int][Math]::Round($r.Left + $r.Width/2.0), [int][Math]::Round($r.Top + $r.Height/2.0))
            })
          }
        }
      }
    } catch {}
    if ($ct -in $skipSubtree) { continue }
    try {
      $child = $walker.GetFirstChild($cur)
      while ($child -ne $null -and $q.Count -lt 900) {
        $q.Enqueue($child)
        $child = $walker.GetNextSibling($child)
      }
    } catch {}
  }
  return ,@($els, $pwRects)
}

function Find-TargetHwnd([string]$q) {
  $fg = [PilotWin]::GetForegroundWindow()
  if (-not $q) { return $fg }
  $ql = ($q -replace '\.exe$','').ToLowerInvariant().Trim()
  if (-not $ql) { return $fg }
  $procs = @{}
  Get-Process | ForEach-Object { $procs[$_.Id] = $_.ProcessName }
  foreach ($row in [PilotWin]::TopWindows()) {
    $pidv = [int]$row[1]
    $ttl = ([string]$row[2]).ToLowerInvariant()
    $pnm = if ($procs.ContainsKey($pidv)) { ([string]$procs[$pidv]).ToLowerInvariant() } else { '' }
    if ($ttl.Contains($ql) -or $pnm.Contains($ql)) {
      return [IntPtr][long]$row[0]
    }
  }
  return [IntPtr]::Zero
}

function Do-Snapshot($req) {
  $procs = @{}
  Get-Process | ForEach-Object { $procs[$_.Id] = $_.ProcessName }
  $fg = [PilotWin]::GetForegroundWindow()
  $wins = @()
  foreach ($row in [PilotWin]::TopWindows()) {
    $h = [long]$row[0]; $pidv = [int]$row[1]
    $pnm = if ($procs.ContainsKey($pidv)) { [string]$procs[$pidv] } else { '' }
    $wins += [PSCustomObject]@{
      hwnd=$h; pid=$pidv; process=$pnm; title=[string]$row[2];
      rect=@([int]$row[3],[int]$row[4],[int]$row[5],[int]$row[6]);
      iconic=[bool]$row[7]; foreground=($h -eq [long]$fg)
    }
  }
  $q = [string]$req.target_app
  $hwnd = Find-TargetHwnd $q
  $tgtWin = $wins | Where-Object { $_.hwnd -eq [long]$hwnd } | Select-Object -First 1
  if (-not $tgtWin -and -not $q -and $fg -ne [IntPtr]::Zero) {
    $pid0 = 0; [void][PilotWin]::GetWindowThreadProcessId($fg, [ref]$pid0)
    $tgtWin = [PSCustomObject]@{ hwnd=[long]$fg; pid=$pid0; process=([string]$procs[$pid0]); title=''; rect=@(0,0,0,0); iconic=$false; foreground=$true }
  }
  $cap = [Math]::Max(10, [Math]::Min(140, [int]($req.max_items)))
  $els = @()
  $pwRects = @()
  $focusedInfo = $null
  if ($hwnd -ne [IntPtr]::Zero) {
    $root = [System.Windows.Automation.AutomationElement]::FromHandle($hwnd)
    if ($root) {
      $scanned = Get-InteractiveElementsBfs $root $cap 1100 750
      $els = @($scanned[0])
      $pwRects = @($scanned[1])
    }
    try {
      $fe = [System.Windows.Automation.AutomationElement]::FocusedElement
      if ($fe -and -not $fe.Current.IsPassword) {
        $fp = Get-ElementText $fe
        $fc = ($fe.Current.ControlType.ProgrammaticName -replace '^ControlType\.','').ToLowerInvariant()
        $fr = $fe.Current.BoundingRectangle
        $fRect = if (-not $fr.IsEmpty) { @([int]$fr.Left,[int]$fr.Top,[int]$fr.Width,[int]$fr.Height) } else { @(0,0,0,0) }
        $focusedInfo = [PSCustomObject]@{ role=$fc; name=$fp[0]; aid=$fp[1]; rect=$fRect }
      }
    } catch {}
  }
  return [PSCustomObject]@{ ok=$true; target=$tgtWin; target_missing=($q -and $hwnd -eq [IntPtr]::Zero); windows=$wins; elements=$els; password_rects=$pwRects; focused=$focusedInfo }
}

function Do-Act($req) {
  $hwnd = if ($req.hwnd -and [long]$req.hwnd -ne 0) { [IntPtr][long]$req.hwnd } else { Find-TargetHwnd ([string]$req.target_app) }
  if ($hwnd -eq [IntPtr]::Zero) { return [PSCustomObject]@{ ok=$false; error='no_target_app' } }
  $action = ([string]$req.action).ToLowerInvariant()
  if ($action -eq 'resolve_point') {
    $ptObj = New-Object System.Windows.Point([double]$req.x, [double]$req.y)
    try {
      $hitEl = [System.Windows.Automation.AutomationElement]::FromPoint($ptObj)
      $walkerRp = [System.Windows.Automation.TreeWalker]::ControlViewWalker
      for ($up = 0; $up -lt 4 -and $hitEl -ne $null; $up++) {
        $ctUp = ($hitEl.Current.ControlType.ProgrammaticName -replace '^ControlType\.','').ToLowerInvariant()
        if ($ctUp -notin @('text','image')) { break }
        $hitEl = $walkerRp.GetParent($hitEl)
      }
      if ($hitEl -and ($hitEl.Current.ControlType.ProgrammaticName -replace '^ControlType\.','').ToLowerInvariant() -in @('group','document','pane','custom')) {
        $stk = New-Object 'System.Collections.Generic.Stack[object]'
        $stk.Push(@($hitEl, 0))
        $best = $null; $bestArea = [double]::MaxValue; $bgt = 450
        $leafRoles = @('button','edit','combobox','tabitem','listitem','menuitem','checkbox','radiobutton','hyperlink','splitbutton')
        while ($stk.Count -gt 0 -and $bgt -gt 0) {
          $pair = $stk.Pop(); $node = $pair[0]; $dep = [int]$pair[1]
          if ($dep -ge 28) { continue }
          $c = $walkerRp.GetFirstChild($node)
          while ($c -ne $null -and $bgt-- -gt 0) {
            try {
              $box = $c.Current.BoundingRectangle
              if (-not $box.IsEmpty -and $box.Contains($ptObj) -and -not $c.Current.IsOffscreen -and $c.Current.IsEnabled -and -not $c.Current.IsPassword) {
                $cr = ($c.Current.ControlType.ProgrammaticName -replace '^ControlType\.','').ToLowerInvariant()
                $area = $box.Width * $box.Height
                if ($cr -in $leafRoles -and $area -lt $bestArea) { $best = $c; $bestArea = $area }
                if ($cr -notin @('edit','combobox')) { $stk.Push(@($c, ($dep + 1))) }
              }
            } catch {}
            $c = $walkerRp.GetNextSibling($c)
          }
        }
        if ($best) { $hitEl = $best }
      }
      if (-not $hitEl -or $hitEl.Current.IsPassword) { return [PSCustomObject]@{ ok=$false; error='not_found' } }
      $pr = Get-ElementText $hitEl; $hb = $hitEl.Current.BoundingRectangle
      $hct = ($hitEl.Current.ControlType.ProgrammaticName -replace '^ControlType\.','').ToLowerInvariant()
      return [PSCustomObject]@{ ok=$true; role=$hct; name=$pr[0]; aid=$pr[1]; enabled=[bool]$hitEl.Current.IsEnabled; rect=@([int]$hb.Left,[int]$hb.Top,[int]$hb.Width,[int]$hb.Height) }
    } catch { return [PSCustomObject]@{ ok=$false; error='resolve_failed' } }
  }
  if ($action -eq 'post_click') {
    $pt = New-Object PilotWin+POINT
    $pt.X = [int]$req.x; $pt.Y = [int]$req.y
    $hit = [PilotWin]::WindowFromPoint($pt)
    $tPid = 0; [void][PilotWin]::GetWindowThreadProcessId($hwnd, [ref]$tPid)
    $hPid = 0; [void][PilotWin]::GetWindowThreadProcessId($hit, [ref]$hPid)
    if ($hit -eq [IntPtr]::Zero -or $hPid -ne $tPid) {
      return [PSCustomObject]@{ ok=$false; error='off_target_window' }
    }
    $cpt = $pt
    [void][PilotWin]::ScreenToClient($hit, [ref]$cpt)
    $lp = [PilotWin]::MakeLParam($cpt.X, $cpt.Y)
    [void][PilotWin]::PostMessageW($hit, 0x0200, [IntPtr]::Zero, $lp)
    [void][PilotWin]::PostMessageW($hit, 0x0201, [IntPtr]1, $lp)
    [void][PilotWin]::PostMessageW($hit, 0x0202, [IntPtr]::Zero, $lp)
    return [PSCustomObject]@{ ok=$true; via='pid-events' }
  }
  if ($action -eq 'type_window') {
    $editHwnd = [PilotWin]::FindEditChild($hwnd)
    if ($editHwnd -ne [IntPtr]::Zero -and [PilotWin]::PostUnicodeString($editHwnd, [string]$req.text)) {
      return [PSCustomObject]@{ ok=$true; via='win32-postmsg' }
    }
    $rootTw = [System.Windows.Automation.AutomationElement]::FromHandle($hwnd)
    if ($rootTw) {
      $editCand = $rootTw.FindFirst([System.Windows.Automation.TreeScope]::Descendants, (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Edit)))
      if ($editCand -and -not $editCand.Current.IsPassword) {
        $vp0 = $null
        if ($editCand.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$vp0) -and -not $vp0.Current.IsReadOnly) {
          $vp0.SetValue([string]$req.text)
          return [PSCustomObject]@{ ok=$true; via='ax-insert' }
        }
      }
    }
    return [PSCustomObject]@{ ok=$false; error='bg_type_unsupported' }
  }
  $root = [System.Windows.Automation.AutomationElement]::FromHandle($hwnd)
  if (-not $root) { return [PSCustomObject]@{ ok=$false; error='no_target_app' } }
  $notOff = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::IsOffscreenProperty, $false)
  $all = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $notOff)
  $wantName = ([string]$req.name).Trim().ToLowerInvariant()
  $wantRole = ([string]$req.role).Trim().ToLowerInvariant()
  $wantAid = ([string]$req.aid).Trim().ToLowerInvariant()
  $match = $null
  foreach ($el in $all) {
    try {
      if ($el.Current.IsPassword) { continue }
      $pairs = Get-ElementText $el
      $nm = $pairs[0].ToLowerInvariant()
      $aid = $pairs[1].ToLowerInvariant()
      $ct = ($el.Current.ControlType.ProgrammaticName -replace '^ControlType\.','').ToLowerInvariant()
      if ($wantRole -and $ct -ne $wantRole) { continue }
      if ($wantAid -and $aid -eq $wantAid -and (-not $wantName -or $nm -eq $wantName)) { $match = $el; break }
      if ($wantName -and $nm -eq $wantName) { $match = $el; break }
    } catch {}
  }
  if (-not $match) { return [PSCustomObject]@{ ok=$false; error='stale_target' } }
  if (-not $match.Current.IsEnabled) { return [PSCustomObject]@{ ok=$false; error='element_disabled' } }
  if ($action -eq 'focus') {
    try { $match.SetFocus(); return [PSCustomObject]@{ ok=$true; via='ax-focus' } }
    catch { return [PSCustomObject]@{ ok=$false; error='ax_focus_failed' } }
  }
  if ($action -eq 'press') {
    $ip = $null
    if ($match.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$ip)) {
      $ip.Invoke(); return [PSCustomObject]@{ ok=$true; via='ax-press' }
    }
    $tp = $null
    if ($match.TryGetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern, [ref]$tp)) {
      $tp.Toggle(); return [PSCustomObject]@{ ok=$true; via='ax-press' }
    }
    $sp = $null
    if ($match.TryGetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern, [ref]$sp)) {
      $sp.Select(); return [PSCustomObject]@{ ok=$true; via='ax-press' }
    }
    $ep = $null
    if ($match.TryGetCurrentPattern([System.Windows.Automation.ExpandCollapsePattern]::Pattern, [ref]$ep)) {
      $ep.Expand(); return [PSCustomObject]@{ ok=$true; via='ax-press' }
    }
    return [PSCustomObject]@{ ok=$false; error='ax_press_unsupported' }
  }
  if ($action -eq 'type') {
    try { $match.SetFocus() } catch {}
    $vp = $null
    if ($match.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$vp)) {
      if (-not $vp.Current.IsReadOnly) {
        $vp.SetValue([string]$req.text)
        return [PSCustomObject]@{ ok=$true; via='ax-insert' }
      }
    }
    $eh = [PilotWin]::FindEditChild($hwnd)
    if ($eh -ne [IntPtr]::Zero -and [PilotWin]::PostUnicodeString($eh, [string]$req.text)) {
      return [PSCustomObject]@{ ok=$true; via='win32-postmsg' }
    }
    return [PSCustomObject]@{ ok=$false; error='ax_insert_unsupported' }
  }
  return [PSCustomObject]@{ ok=$false; error='bad_command' }
}

while ($true) {
  $line = [Console]::In.ReadLine()
  if ($null -eq $line) { break }
  if (-not $line.Trim()) { continue }
  try {
    $req = $line | ConvertFrom-Json
    $res = if ($req.op -eq 'ping') { [PSCustomObject]@{ ok=$true; pong=$true } } elseif ($req.op -eq 'snapshot') { Do-Snapshot $req } elseif ($req.op -eq 'act') { Do-Act $req } else { [PSCustomObject]@{ ok=$false; error='unknown_op' } }
    [Console]::Out.WriteLine(($res | ConvertTo-Json -Depth 6 -Compress))
    [Console]::Out.Flush()
  } catch {
    $errObj = [PSCustomObject]@{ ok=$false; error=$_.Exception.Message }
    [Console]::Out.WriteLine(($errObj | ConvertTo-Json -Compress))
    [Console]::Out.Flush()
  }
}
"""


class PersistentUIAWorker:
    """Persistent background PowerShell Win32/UIA automation engine (~20-50 ms per call)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None

    def _script_path(self) -> str:
        digest = hashlib.sha1(_UIA_WORKER_PS.encode("utf-8")).hexdigest()[:10]
        path = os.path.join(tempfile.gettempdir(), f"aether_uia_worker_{digest}.ps1")
        if not os.path.isfile(path):
            with open(path, "w", encoding="utf-8-sig") as f:
                f.write(_UIA_WORKER_PS)
        return path

    def _ensure_proc(self) -> subprocess.Popen[str] | None:
        if os.name != "nt":
            return None
        if self._proc is not None and self._proc.poll() is None:
            return self._proc
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        script_file = self._script_path()
        self._proc = subprocess.Popen(
            ["powershell", "-NoLogo", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script_file],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=flags,
        )
        return self._proc

    def call(self, payload: dict[str, Any], timeout_s: float = 12.0) -> dict[str, Any]:
        with self._lock:
            proc = self._ensure_proc()
            if proc is None or proc.stdin is None or proc.stdout is None:
                return {"ok": False, "error": "uia_unavailable"}
            try:
                proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
                proc.stdin.flush()
                res_box: dict[str, Any] = {}
                done = threading.Event()

                def _read():
                    try:
                        line = proc.stdout.readline()
                        res_box["line"] = line
                    except Exception as exc:
                        res_box["err"] = str(exc)
                    finally:
                        done.set()

                t = threading.Thread(target=_read, daemon=True)
                t.start()
                if not done.wait(timeout=timeout_s):
                    self.close()
                    return {"ok": False, "error": "uia_timeout"}
                line = str(res_box.get("line") or "").strip()
                if not line:
                    self.close()
                    return {"ok": False, "error": res_box.get("err") or "uia_eof"}
                return json.loads(line)
            except Exception as exc:
                self.close()
                return {"ok": False, "error": str(exc)}

    def snapshot(self, target_app: str = "", max_items: int = 80) -> dict[str, Any]:
        return self.call({"op": "snapshot", "target_app": str(target_app or ""), "max_items": int(max_items)})

    def act_element(self, action: str, *, element: dict[str, Any] | None = None, text: str = "", hwnd: int = 0, target_app: str = "", x: int = 0, y: int = 0) -> dict[str, Any]:
        el = element or {}
        return self.call({
            "op": "act",
            "action": str(action or ""),
            "hwnd": int(hwnd or 0),
            "target_app": str(target_app or ""),
            "role": str(el.get("role") or ""),
            "name": str(el.get("name") or ""),
            "aid": str(el.get("aid") or ""),
            "text": str(text or ""),
            "x": int(x or 0),
            "y": int(y or 0),
        })

    def close(self) -> None:
        p = self._proc
        self._proc = None
        if p is not None:
            try:
                p.kill()
            except Exception:
                pass


_WORKER = PersistentUIAWorker()
atexit.register(_WORKER.close)


def get_uia_worker() -> PersistentUIAWorker:
    return _WORKER
