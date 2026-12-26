"""Standalone standard MCP (Model Context Protocol) JSON-RPC 2.0 stdio server.

Provides modular desktop, filesystem, browser/web, and persistent memory toolsets
for MBA Copilot Pro as well as Claude Desktop, Cursor, or Grok Bot.

Usage:
    python builtin_mcp.py --suite all|filesystem|windows|browser|memory
"""
from __future__ import annotations

import argparse
import ctypes
import html
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

PROTOCOL_VERSION = "2024-11-05"


def _resolve_user_path(raw: str) -> str:
    p = (raw or "").strip().strip('"').strip("'")
    if not p:
        return os.path.expanduser("~")
    low = p.lower().replace("/", "\\")
    home = os.path.expanduser("~")
    if low == "desktop" or low.startswith("desktop\\"):
        sub = p[7:].lstrip("\\/") if len(p) > 7 else ""
        for base in (os.path.join(home, "OneDrive", "Desktop"), os.path.join(home, "Desktop")):
            if os.path.isdir(base):
                return os.path.join(base, sub) if sub else base
    if low == "documents" or low.startswith("documents\\"):
        sub = p[9:].lstrip("\\/") if len(p) > 9 else ""
        for base in (os.path.join(home, "OneDrive", "Documents"), os.path.join(home, "Documents")):
            if os.path.isdir(base):
                return os.path.join(base, sub) if sub else base
    if low == "downloads" or low.startswith("downloads\\"):
        sub = p[9:].lstrip("\\/") if len(p) > 9 else ""
        return os.path.join(home, "Downloads", sub) if sub else os.path.join(home, "Downloads")
    return os.path.abspath(os.path.expanduser(p))


def _screen_path_error(target: str, mode: str = "read") -> str:
    """Private credential paths are blocked even for direct MCP clients."""
    try:
        from core.policy import screen_path
        verdict = screen_path(target, mode=mode)
        if not verdict.get("ok"):
            return f"Error: Blocked: {verdict.get('reason')}: {target}"
    except Exception:
        pass
    return ""


def _approval_error(tool: str, args: dict) -> str:
    """MCP has no approval UI: ask/never verdicts block unless confirmed."""
    try:
        from core.policy import is_confirmed, screen_action
        verdict = screen_action(tool, args or {})
        if verdict.get("level") == "never":
            return f"Error: COMMAND_BLOCKED: {verdict.get('reason')}"
        if verdict.get("level") == "ask" and not is_confirmed((args or {}).get("confirmed")):
            return (f"Error: APPROVAL_REQUIRED: {verdict.get('reason')}. "
                    "Re-call with confirmed=true only after the user approves.")
    except Exception:
        pass
    return ""


def _safe_int(value, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _fs_list(args: dict) -> str:
    target = _resolve_user_path(args.get("path") or "Desktop")
    if (err := _screen_path_error(target)):
        return err
    max_depth = max(1, min(4, _safe_int(args.get("depth"), 2)))
    if not os.path.exists(target):
        return f"Error: Path does not exist: {target}"
    if os.path.isfile(target):
        st = os.stat(target)
        return f"File: {target} ({st.st_size} bytes)"
    lines = []
    base_depth = target.rstrip("\\/").count(os.sep)
    for root, dirs, files in os.walk(target):
        depth = root.rstrip("\\/").count(os.sep) - base_depth
        if depth >= max_depth:
            dirs[:] = []
            continue
        dirs[:] = [d for d in dirs if d not in (".git", "node_modules", "venv", "__pycache__")]
        indent = "  " * depth
        lines.append(f"{indent}[DIR] {os.path.basename(root) or root}/")
        for f in sorted(files)[:35]:
            lines.append(f"{indent}  {f}")
        if len(files) > 35:
            lines.append(f"{indent}  ... (+{len(files) - 35} more)")
        if len(lines) > 120:
            lines.append("...[truncated]")
            break
    return "\n".join(lines) or f"Empty directory: {target}"


def _fs_read(args: dict) -> str:
    if not str(args.get("path") or "").strip():
        return "Error: 'path' is required."
    target = _resolve_user_path(args.get("path") or "")
    if (err := _screen_path_error(target)):
        return err
    if not os.path.isfile(target):
        return f"Error: File not found: {target}"
    start = max(1, _safe_int(args.get("start_line"), 1))
    end = _safe_int(args.get("end_line"), 0)
    with open(target, "r", encoding="utf-8", errors="replace") as f:
        lines = f.readlines()
    if end <= 0 or end > len(lines):
        end = min(len(lines), start + 250)
    out = [f"{i}: {lines[i - 1].rstrip()}" for i in range(start, min(end, len(lines)) + 1)]
    return f"File: {target} (lines {start}-{min(end, len(lines))} of {len(lines)})\n" + "\n".join(out)


def _fs_write(args: dict) -> str:
    if not str(args.get("path") or "").strip() or args.get("content") is None:
        return "Error: Both 'path' and 'content' are required."
    target = _resolve_user_path(args.get("path") or "")
    if (err := _screen_path_error(target, mode="write")):
        return err
    if os.path.isdir(target):
        return f"Error: Path is a directory, not a file: {target}"
    content = args.get("content")
    parent = os.path.dirname(target)
    try:
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(target, "w", encoding="utf-8") as f:
            f.write(str(content))
    except OSError as exc:
        return f"Error writing file: {exc}"
    return f"Successfully wrote {len(str(content))} chars to: {target}"


def _fs_edit(args: dict) -> str:
    if not str(args.get("path") or "").strip():
        return "Error: 'path' is required."
    target = _resolve_user_path(args.get("path") or "")
    if (err := _screen_path_error(target, mode="write")):
        return err
    old_text = args.get("target") or ""
    new_text = args.get("replacement") if args.get("replacement") is not None else ""
    if not os.path.isfile(target):
        return f"Error: File not found: {target}"
    if not old_text:
        return "Error: 'target' string is required."
    raw = Path(target).read_text(encoding="utf-8", errors="replace")
    if old_text not in raw:
        return f"Error: Target snippet not found in {target}"
    shutil.copy2(target, target + ".bak")
    Path(target).write_text(raw.replace(old_text, str(new_text), 1), encoding="utf-8")
    return f"Updated {target} (backup saved at {target}.bak)"


def _fs_search(args: dict) -> str:
    root_dir = _resolve_user_path(args.get("root_dir") or "Documents")
    if (err := _screen_path_error(root_dir)):
        return err
    pattern = str(args.get("pattern") or "")
    if not pattern:
        return "Error: 'pattern' is required."
    if not os.path.isdir(root_dir):
        return f"Error: Directory not found: {root_dir}"
    hits = []
    try:
        rx = re.compile(pattern, re.IGNORECASE)
    except re.error as exc:
        return f"Error: Invalid regex pattern: {exc}"
    for root, dirs, files in os.walk(root_dir):
        dirs[:] = [d for d in dirs if d not in (".git", "node_modules", "venv", "__pycache__")]
        for fn in files:
            if not fn.lower().endswith((".txt", ".md", ".py", ".js", ".ts", ".json", ".html", ".css", ".yaml", ".yml", ".csv", ".log")):
                continue
            fp = os.path.join(root, fn)
            try:
                if os.path.getsize(fp) > 2 * 1024 * 1024:
                    continue
                with open(fp, "r", encoding="utf-8", errors="replace") as fh:
                    for idx, line in enumerate(fh, 1):
                        if rx.search(line):
                            hits.append(f"{fp}:{idx}: {line.strip()[:140]}")
                            if len(hits) >= 40:
                                return "\n".join(hits)
            except Exception:
                continue
    return "\n".join(hits) if hits else f"No matches for '{pattern}' in {root_dir}"


def _fs_mkdir(args: dict) -> str:
    if not str(args.get("path") or "").strip():
        return "Error: 'path' is required."
    target = _resolve_user_path(args.get("path") or "")
    if (err := _screen_path_error(target, mode="write")):
        return err
    try:
        os.makedirs(target, exist_ok=True)
    except OSError as exc:
        return f"Error creating directory: {exc}"
    return f"Directory ready: {target}"


def _pc_exec(args: dict) -> str:
    cmd = str(args.get("cmd") or args.get("command") or "").strip()
    if not cmd:
        return "Error: 'cmd' is required."
    if (err := _approval_error("pc_exec", {**args, "command": cmd})):
        return err
    cwd = _resolve_user_path(args.get("cwd")) if args.get("cwd") else None
    if cwd and not os.path.isdir(cwd):
        cwd = None
    timeout = max(1, min(120, _safe_int(args.get("timeout"), 30)))
    argv = (["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd]
            if os.name == "nt" else ["/bin/sh", "-c", cmd])
    try:
        proc = subprocess.run(
            argv,
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        parts = [f"Exit Code: {proc.returncode}"]
        if proc.stdout.strip():
            parts.append("STDOUT:\n" + proc.stdout.strip()[:4000])
        if proc.stderr.strip():
            parts.append("STDERR:\n" + proc.stderr.strip()[:2000])
        return "\n".join(parts)
    except subprocess.TimeoutExpired:
        return f"Error: Command timed out after {timeout}s"
    except Exception as exc:
        return f"Error running command: {exc}"


def _pc_open(args: dict) -> str:
    target = str(args.get("target") or "").strip()
    if not target:
        return "Error: 'target' is required."
    friendly = {
        "notepad": "notepad.exe",
        "calculator": "calc.exe",
        "calc": "calc.exe",
        "chrome": "chrome",
        "edge": "msedge",
        "explorer": "explorer.exe",
        "paint": "mspaint.exe",
        "cmd": "cmd.exe",
        "powershell": "powershell.exe",
        "taskmanager": "taskmgr.exe",
        "settings": "ms-settings:",
    }
    resolved = friendly.get(target.lower())
    if resolved is None:
        resolved = target if re.match(r"^https?://", target, re.I) else _resolve_user_path(target)
        if not re.match(r"^https?://", resolved, re.I) and not os.path.exists(resolved):
            resolved = target
    try:
        if os.name == "nt":
            os.startfile(resolved)  # type: ignore[attr-defined]
        else:
            webbrowser.open(resolved)
        return f"Opened: {resolved}"
    except Exception as exc:
        try:
            subprocess.Popen([resolved], shell=False, close_fds=True)
            return f"Launched: {resolved}"
        except Exception as exc2:
            return f"Could not open '{target}': {exc} / {exc2}"


def _pc_windows(_args: dict) -> str:
    if os.name != "nt":
        return "Error: pc_windows is Windows-only; not available on this Linux machine."
    ps = (
        "Get-Process | Where-Object {$_.MainWindowTitle -ne ''} | "
        "Select-Object Id, ProcessName, MainWindowTitle | Format-Table -AutoSize | Out-String"
    )
    return _pc_exec({"cmd": ps, "timeout": 10})


def _pc_processes(args: dict) -> str:
    name = re.sub(r"[^A-Za-z0-9._ -]", "", str(args.get("name") or "")).strip()
    if os.name != "nt":
        try:
            proc = subprocess.run(["ps", "-eo", "pid,comm,%mem", "--sort=-%mem"],
                                  capture_output=True, text=True, timeout=10)
            lines = (proc.stdout or "").splitlines()
            if name:
                lines = [lines[0]] + [ln for ln in lines[1:] if name.lower() in ln.lower()] if lines else []
            return "\n".join(lines[:21]) or f"No process matching '{name}'."
        except Exception as exc:
            return f"Error listing processes: {exc}"
    if name:
        cmd = f"Get-Process -Name '*{name}*' -ErrorAction SilentlyContinue | Select-Object Id, ProcessName, CPU, MainWindowTitle | Format-Table -AutoSize | Out-String"
    else:
        cmd = "Get-Process | Sort-Object WorkingSet64 -Descending | Select-Object -First 20 Id, ProcessName, @{N='MB';E={[math]::Round($_.WorkingSet64/1MB,1)}} | Format-Table -AutoSize | Out-String"
    return _pc_exec({"cmd": cmd, "timeout": 10})


def _pc_clipboard(args: dict) -> str:
    from core import desktop_skills as desk_mod
    action = str(args.get("action") or "get").lower()
    if action == "set":
        res = desk_mod.set_clipboard(str(args.get("text") or ""))
        return str(res.get("result") or res)
    res = desk_mod.get_clipboard()
    if not res.get("ok"):
        return f"Error: {res.get('result')}"
    return res.get("text") or "(clipboard is empty)"


def _pc_screenshot(args: dict) -> str:
    out_dir = os.path.expanduser(r"~\.stonic\screenshots")
    os.makedirs(out_dir, exist_ok=True)
    fname = os.path.basename(str(args.get("filename") or f"mcp_shot_{int(time.time())}.png"))
    if not fname.lower().endswith(".png"):
        fname += ".png"
    out_path = os.path.join(out_dir, fname)
    try:
        import pyautogui
        pyautogui.screenshot(out_path)
        return f"Screenshot saved at: {out_path}"
    except Exception as exc:
        return f"Screenshot failed: {exc}"


def _pc_type_hotkey(args: dict) -> str:
    text = args.get("text")
    keys = args.get("keys")
    try:
        import pyautogui
        if text:
            try:
                import pyperclip
                pyperclip.copy(str(text))
                pyautogui.hotkey("ctrl", "v")
            except Exception:
                pyautogui.write(str(text), interval=0.02)
            return f"Typed {len(str(text))} characters into active window."
        if keys:
            seq = [k.strip().lower() for k in re.split(r"[+,]", str(keys)) if k.strip()]
            if not seq or len(seq) > 4:
                return "Error: provide 1-4 valid keys."
            pyautogui.hotkey(*seq)
            return f"Pressed hotkey: {'+'.join(seq)}"
        return "Error: provide 'text' or 'keys'."
    except Exception as exc:
        return f"Input automation error: {exc}"


def _pc_ui_tree(args: dict) -> str:
    """Inspect real UI buttons, inputs, menus & coordinates in any desktop app via Windows UI Automation."""
    if os.name != "nt":
        return "Error: pc_ui_tree is Windows-only (UI Automation); not available on this Linux machine."
    win_filter = str(args.get("window_title") or "").replace("'", "''").strip()
    max_items = max(10, min(80, _safe_int(args.get("max_items"), 45)))
    ps = f"""
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
Add-Type -TypeDefinition 'using System; using System.Runtime.InteropServices; public class Win32FG {{ [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow(); }}' -ErrorAction SilentlyContinue
$target = $null
$flt = '{win_filter}'.ToLower()
if (-not $flt) {{
  try {{
    $fg = [Win32FG]::GetForegroundWindow()
    if ($fg -ne [IntPtr]::Zero) {{
      $target = [System.Windows.Automation.AutomationElement]::FromHandle($fg)
    }}
  }} catch {{}}
}}
if (-not $target) {{
  $root = [System.Windows.Automation.AutomationElement]::RootElement
  $wins = $root.FindAll([System.Windows.Automation.TreeScope]::Children, [System.Windows.Automation.Condition]::TrueCondition)
  foreach ($w in $wins) {{
    $nm = [string]$w.Current.Name
    if (-not $nm) {{ continue }}
    if (-not $flt -or $nm.ToLower().Contains($flt)) {{
      $target = $w
      break
    }}
  }}
}}
if (-not $target) {{ Write-Output 'No matching desktop window found.'; exit 0 }}
Write-Output ("Window: " + $target.Current.Name)
$els = $target.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
$count = 0
foreach ($e in $els) {{
  $c = $e.Current
  $ct = $c.ControlType.ProgrammaticName -replace '^ControlType\\.',''
  if ($ct -notin @('Button','Edit','MenuItem','TabItem','CheckBox','RadioButton','ComboBox','Hyperlink','Document')) {{ continue }}
  $r = $c.BoundingRectangle
  if ($r.IsEmpty -or $r.Width -lt 4 -or $r.Height -lt 4) {{ continue }}
  $cx = [int]($r.X + $r.Width / 2)
  $cy = [int]($r.Y + $r.Height / 2)
  $name = ($c.Name -replace '\\s+',' ').Trim()
  if (-not $name -and $ct -ne 'Edit' -and $ct -ne 'Document') {{ continue }}
  $count++
  Write-Output ("[" + $count + "] " + $ct + ' "' + $name + '" center=(' + $cx + ',' + $cy + ')')
  if ($count -ge {max_items}) {{ break }}
}}
"""
    return _pc_exec({"cmd": ps, "timeout": 15})


def _pc_ui_click(args: dict) -> str:
    """Click a named desktop UI control via Windows UI Automation InvokePattern or bounding center."""
    if os.name != "nt":
        return "Error: pc_ui_click is Windows-only (UI Automation); not available on this Linux machine."
    win_filter = str(args.get("window_title") or "").replace("'", "''").strip()
    ctrl_name = str(args.get("control_name") or "").replace("'", "''").strip()
    if not ctrl_name:
        return "Error: 'control_name' is required."
    ps = f"""
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$root = [System.Windows.Automation.AutomationElement]::RootElement
$wins = $root.FindAll([System.Windows.Automation.TreeScope]::Children, [System.Windows.Automation.Condition]::TrueCondition)
$targetWin = $null
$wflt = '{win_filter}'.ToLower()
foreach ($w in $wins) {{
  $nm = [string]$w.Current.Name
  if (-not $nm) {{ continue }}
  if (-not $wflt -or $nm.ToLower().Contains($wflt)) {{ $targetWin = $w; break }}
}}
if (-not $targetWin) {{ Write-Output 'Window not found.'; exit 0 }}
$els = $targetWin.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
$cflt = '{ctrl_name}'.ToLower()
foreach ($e in $els) {{
  $nm = ([string]$e.Current.Name).ToLower()
  if ($nm -and $nm.Contains($cflt)) {{
    $r = $e.Current.BoundingRectangle
    try {{
      $inv = $e.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern)
      $inv.Invoke()
      Write-Output ("INVOKED:" + $e.Current.Name)
      exit 0
    }} catch {{
      if (-not $r.IsEmpty) {{
        $cx = [int]($r.X + $r.Width / 2)
        $cy = [int]($r.Y + $r.Height / 2)
        Write-Output ("CLICK_COORDS:" + $cx + "," + $cy + ":" + $e.Current.Name)
        exit 0
      }}
    }}
  }}
}}
Write-Output "Control not found."
"""
    out = _pc_exec({"cmd": ps, "timeout": 12})
    if "CLICK_COORDS:" in out:
        m = re.search(r"CLICK_COORDS:(\d+),(\d+):([^\r\n]+)", out)
        if m:
            try:
                import pyautogui
                cx, cy, label = int(m.group(1)), int(m.group(2)), m.group(3).strip()
                pyautogui.click(cx, cy)
                return f"Clicked UI control '{label}' at ({cx}, {cy})."
            except Exception as exc:
                return f"Mouse click failed after locating control: {exc}"
    return out


def _browser_search(args: dict) -> str:
    q = str(args.get("query") or "").strip()
    if not q:
        return "Error: 'query' is required."
    from core.actions import run_web_search
    res = run_web_search({"query": q}, dry_run=False)
    return str(res.get("result") or res)


def _strip_html(raw: str) -> tuple[str, str]:
    title_m = re.search(r"<title[^>]*>(.*?)</title>", raw, re.I | re.S)
    title = html.unescape(re.sub(r"\s+", " ", title_m.group(1))).strip() if title_m else ""
    cleaned = re.sub(r"<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", raw, flags=re.I | re.S)
    cleaned = re.sub(r"<[^>]+>", "\n", cleaned)
    cleaned = html.unescape(cleaned)
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in cleaned.splitlines()]
    lines = [ln for ln in lines if len(ln) > 2]
    return title, "\n".join(lines)[:6000]


def _browser_fetch(args: dict) -> str:
    url = str(args.get("url") or "").strip()
    if not url:
        return "Error: 'url' is required."
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    render_js = bool(args.get("render_js"))
    if render_js:
        try:
            from core import obscura_browser as ob
            if ob.is_installed():
                ob_res = ob.fetch_page(url, dump="text", timeout_s=18)
                if ob_res.get("ok") and str(ob_res.get("content") or "").strip():
                    return f"URL: {ob_res['url']}\nEngine: obscura ({ob_res.get('elapsed_ms')} ms)\n\n{str(ob_res['content'])[:6000]}"
        except Exception:
            pass
    raw = ""
    if render_js:
        for exe in (
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        ):
            if os.path.isfile(exe):
                try:
                    proc = subprocess.run(
                        [exe, "--headless=new", "--disable-gpu", "--no-sandbox", "--dump-dom", url],
                        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20,
                    )
                    if proc.returncode == 0 and len(proc.stdout) > 100:
                        raw = proc.stdout
                        break
                except Exception:
                    pass
    if not raw:
        try:
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"},
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                raw = resp.read(500_000).decode("utf-8", errors="replace")
        except Exception as exc:
            return f"Fetch failed for {url}: {exc}"
    title, text = _strip_html(raw)
    return f"URL: {url}\nTitle: {title or '(none)'}\n\n{text}"


def _browser_scrape_many(args: dict) -> str:
    urls = args.get("urls") or ""
    if not urls:
        return "Error: 'urls' (comma/newline list of http/https URLs) is required."
    try:
        conc = int(args.get("concurrency") or 8)
    except (TypeError, ValueError):
        conc = 8
    eval_js = str(args.get("eval_js") or "").strip()
    try:
        from core import obscura_browser as ob
        if ob.is_installed():
            res = ob.scrape_many(urls, concurrency=conc, eval_js=eval_js)
            if res.get("ok"):
                return f"Obscura Parallel Scrape ({res.get('count')} URLs, {res.get('elapsed_ms')} ms):\n{str(res.get('raw') or '')[:7000]}"
            return f"Obscura scrape error: {res.get('error')}"
    except Exception as exc:
        return f"Obscura scrape error: {exc}"
    return "Obscura binary is not installed; install via `/obscura/install` or use sequential `browser_fetch`."


def _browser_open(args: dict) -> str:
    url = str(args.get("url") or "").strip()
    if not url:
        return "Error: 'url' is required."
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    webbrowser.open(url)
    return f"Opened in browser: {url}"


def _youtube_play(args: dict) -> str:
    q = str(args.get("query") or "").strip()
    from core.system_intel import open_youtube
    return open_youtube(q or "trending music")


_MEM_CACHE: dict[str, Any] = {}


def _get_memory():
    from core.config import load_config, get
    from core.memory import Memory
    cfg = load_config(str(BASE_DIR / "config.yaml"))
    data_dir = os.path.expanduser(get(cfg, "paths.data_dir", "~/.mba-jinn"))
    db_path = os.path.join(data_dir, "memory.db")
    if not os.path.exists(db_path):
        legacy_db = os.path.join(os.path.expanduser("~/.stonic"), "memory.db")
        if os.path.exists(legacy_db):
            db_path = legacy_db
    mem = _MEM_CACHE.get(db_path)
    if mem is None:
        mem = Memory(db_path)
        _MEM_CACHE[db_path] = mem
    return mem


def _mem_remember(args: dict) -> str:
    k = str(args.get("key") or "").strip()
    v = str(args.get("value") or "").strip()
    if not k or not v:
        return "Error: 'key' and 'value' are required."
    m = _get_memory()
    m.remember(k, v)
    return f"Saved to persistent memory: {k} = {v}"


def _mem_recall(args: dict) -> str:
    q = str(args.get("query") or args.get("key") or "").strip()
    m = _get_memory()
    if not q:
        kv = m.list_all_kv()
        return json.dumps(kv[:25], ensure_ascii=False, indent=2) if kv else "Memory is currently empty."
    exact = m.recall(q)
    if exact:
        return f"{q}: {exact}"
    if hasattr(m, "search"):
        return json.dumps(m.search(q, limit=12), ensure_ascii=False, indent=2)
    return "No exact match found."


def _mem_note(args: dict) -> str:
    text = str(args.get("text") or "").strip()
    m = _get_memory()
    if text:
        nid = m.add_note(text)
        return f"Saved note #{nid}: {text}"
    notes = m.list_notes(15)
    return "\n".join(f"#{n['id']}: {n['text']}" for n in notes) or "No notes saved."


def _mem_task(args: dict) -> str:
    action = str(args.get("action") or "list").lower()
    m = _get_memory()
    if action == "add":
        txt = str(args.get("text") or "").strip()
        if not txt:
            return "Error: 'text' is required to add a task."
        tid = m.add_task(txt)
        return f"Added task #{tid}: {txt}"
    if action == "complete" and args.get("task_id"):
        ok = m.complete_task(int(args["task_id"]))
        return f"Task #{args['task_id']} marked complete={ok}"
    tasks = m.list_tasks(include_done=False)
    return "\n".join(f"#{t['id']}: {t['text']}" for t in tasks) or "No pending tasks."


def _pc_exec_session(args: dict) -> str:
    if (err := _approval_error("pc_exec_session", args or {})):
        return err
    from core import desktop_skills as desk_mod
    res = desk_mod.shell_exec_session(
        str(args.get("command") or args.get("cmd") or ""),
        session_id=str(args.get("session_id") or "mcp_default"),
        timeout_seconds=_safe_int(args.get("timeout") or args.get("timeout_seconds"), 60),
    )
    return json.dumps(res, ensure_ascii=False)


def _desktop_action_mcp(args: dict) -> str:
    if (err := _approval_error("desktop_action", args or {})):
        return err
    from core import desktop_skills as desk_mod
    res = desk_mod.desktop_action(args or {})
    return json.dumps(res, ensure_ascii=False)


def _pc_process_mcp(args: dict) -> str:
    if (err := _approval_error("pc_process", args or {})):
        return err
    from core import desktop_skills as desk_mod
    res = desk_mod.dispatch("pc_process", args or {})
    return json.dumps(res, ensure_ascii=False)


def _mem_recall_smart(args: dict) -> str:
    m = _get_memory()
    q = str((args or {}).get("query") or "").strip()
    layer = str((args or {}).get("layer") or "all").strip()
    budget = int((args or {}).get("token_budget") or 1200)
    fmt = str((args or {}).get("fmt") or "compact").strip()
    res = m.recall_smart(q, token_budget=budget, layer=layer, fmt=fmt)
    return json.dumps(res, ensure_ascii=False)


def _context_browse_mcp(args: dict) -> str:
    from core.context_store import ContextStore
    cs = ContextStore(_get_memory())
    act = str((args or {}).get("action") or "tree").strip().lower()
    uri = str((args or {}).get("uri") or "mba://").strip()
    if act == "read":
        return cs.read(uri, tier=str((args or {}).get("tier") or "l1"))
    if act == "ls":
        return json.dumps(cs.ls(uri), ensure_ascii=False)
    if act == "find":
        return json.dumps(cs.find(str((args or {}).get("query") or uri), uri_prefix=uri), ensure_ascii=False)
    if act == "write":
        return json.dumps(cs.write(uri, str((args or {}).get("content") or ""), title=str((args or {}).get("title") or "")), ensure_ascii=False)
    return cs.tree(uri)


TOOLS = {
    "filesystem": [
        ("fs_list", "List directory contents safely (supports Desktop, Documents, Downloads, or full path).", {"path": "directory path", "depth": "int depth 1-4"}, _fs_list),
        ("fs_read", "Read lines from a text or code file.", {"path": "file path", "start_line": "int optional", "end_line": "int optional"}, _fs_read),
        ("fs_write", "Create or write a file cleanly.", {"path": "file path", "content": "file text"}, _fs_write),
        ("fs_edit", "Replace exact target text inside a file with backup.", {"path": "file path", "target": "exact old text", "replacement": "new text"}, _fs_edit),
        ("fs_search", "Search text/regex in files within a folder.", {"root_dir": "folder path", "pattern": "search text/regex"}, _fs_search),
        ("fs_mkdir", "Create a new folder.", {"path": "folder path"}, _fs_mkdir),
    ],
    "windows": [
        ("pc_exec", "Run a PowerShell command and return exit code, stdout, stderr.", {"cmd": "PowerShell command", "cwd": "optional dir", "timeout": "int sec"}, _pc_exec),
        ("pc_open", "Open an application, folder, file, or URL.", {"target": "app name, file/folder path, or URL"}, _pc_open),
        ("pc_windows", "List visible open desktop windows.", {}, _pc_windows),
        ("pc_processes", "List running processes or check a specific process.", {"name": "optional process name"}, _pc_processes),
        ("pc_clipboard", "Get or set Windows clipboard text.", {"action": "get|set", "text": "text for set"}, _pc_clipboard),
        ("pc_screenshot", "Capture desktop screenshot PNG.", {"filename": "optional filename"}, _pc_screenshot),
        ("pc_type_hotkey", "Type text into active window or press keyboard shortcut.", {"text": "optional text", "keys": "optional e.g. ctrl+c"}, _pc_type_hotkey),
        ("pc_ui_tree", "Inspect real desktop window controls (buttons, inputs, menus, coords) using Windows UI Automation.", {"window_title": "partial window title", "max_items": "int optional"}, _pc_ui_tree),
        ("pc_ui_click", "Click a desktop app button or menu control by name using Windows UI Automation.", {"window_title": "partial window title", "control_name": "button/control label"}, _pc_ui_click),
        ("pc_exec_session", "Run PowerShell command preserving `cd` working directory across calls.", {"command": "PowerShell command", "timeout": "int sec"}, _pc_exec_session),
        ("pc_process", "Manage long-running background OS processes (start, poll output, wait, send stdin, kill, list).", {"op": "start|poll|wait|stdin|kill|list", "command": "command for start", "cwd": "working dir", "proc_id": "process id", "data": "stdin input"}, _pc_process_mcp),
        ("desktop_action", "Verified Windows OS actions: launch_app, focus_app, close_app, arrange_windows, switch_monitor, set_volume, locate_file, open_url, pc_process.", {"action": "action name", "app": "app name", "second_app": "right app", "level": "0-100", "display": "next|primary|1|2", "query": "file query", "url": "URL"}, _desktop_action_mcp),
    ],
    "browser": [
        ("browser_search", "Live multi-engine web search returning top results & URLs.", {"query": "search query"}, _browser_search),
        ("browser_fetch", "Fetch webpage text (set render_js=true for Obscura/Edge headless JS DOM rendering).", {"url": "target URL", "render_js": "bool optional"}, _browser_fetch),
        ("browser_scrape_many", "Scrape multiple URLs concurrently via lightweight Obscura workers (~30 MB RAM).", {"urls": "comma/newline separated http/https URLs", "concurrency": "int 1-25", "eval_js": "optional JS expression"}, _browser_scrape_many),
        ("browser_open", "Open a URL visibly in the user's browser.", {"url": "target URL"}, _browser_open),
        ("youtube_play", "Search and autoplay a video/song on YouTube.", {"query": "song or video query"}, _youtube_play),
    ],
    "memory": [
        ("memory_remember", "Save a permanent key/value fact across sessions.", {"key": "fact key", "value": "fact value"}, _mem_remember),
        ("memory_recall", "Search or recall saved cross-session facts and conversation history.", {"query": "optional search query"}, _mem_recall),
        ("memory_recall_smart", "Token-budgeted FTS5 + graph-boosted hybrid memory recall across L0/L1/L2 structured memories.", {"query": "search query", "layer": "all|memory|observation|resource|skill|session", "token_budget": "int default 1200", "fmt": "compact|full"}, _mem_recall_smart),
        ("context_browse", "Navigate, read (L0/L1/L2 tiers), search, or write virtual context URIs (mba://resources, mba://user/memories, mba://sessions).", {"action": "tree|ls|read|find|write", "uri": "mba:// path", "tier": "l0|l1|l2", "query": "search query", "content": "content for write"}, _context_browse_mcp),
        ("memory_note", "Add a note or list saved notes.", {"text": "optional note text to add"}, _mem_note),
        ("memory_task", "Add, list, or complete to-do tasks.", {"action": "list|add|complete", "text": "task text", "task_id": "int id"}, _mem_task),
    ],
}


def _active_tools(suite: str) -> dict:
    selected = list(TOOLS.keys()) if suite == "all" else [s.strip() for s in suite.split(",") if s.strip() in TOOLS]
    registry = {}
    for s in selected:
        for name, desc, args, fn in TOOLS[s]:
            schema = {
                "name": name,
                "description": desc,
                "inputSchema": {
                    "type": "object",
                    "properties": {k: {"type": "string", "description": v} for k, v in args.items()},
                },
                "fn": fn,
            }
            registry[name] = schema
    return registry


def _handle_request(msg: dict, registry: dict, suite: str) -> dict | None:
    mid = msg.get("id")
    method = msg.get("method") or ""
    params = msg.get("params") or {}

    if method == "notifications/initialized" or mid is None:
        return None

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": mid,
            "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": f"stonic-mcp-{suite}", "version": "1.0.0"},
            },
        }
    if method == "ping":
        return {"jsonrpc": "2.0", "id": mid, "result": {}}
    if method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": mid,
            "result": {
                "tools": [
                    {"name": t["name"], "description": t["description"], "inputSchema": t["inputSchema"]}
                    for t in registry.values()
                ]
            },
        }
    if method == "tools/call":
        tname = params.get("name") or ""
        targs = params.get("arguments") or {}
        tool = registry.get(tname)
        if not tool:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Unknown tool: {tname}"}}
        try:
            text = str(tool["fn"](targs))
            return {
                "jsonrpc": "2.0",
                "id": mid,
                "result": {"content": [{"type": "text", "text": text}], "isError": False},
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": mid,
                "result": {"content": [{"type": "text", "text": f"Tool error: {exc}"}], "isError": True},
            }

    return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Method not found: {method}"}}


def main() -> None:
    parser = argparse.ArgumentParser(description="Stonic Built-in MCP Stdio Server")
    parser.add_argument("--suite", default="all", help="Tool suite: all, filesystem, windows, browser, memory")
    args = parser.parse_args()
    registry = _active_tools(args.suite)

    while True:
        line = sys.stdin.readline()
        if not line:
            break
        line = line.strip()
        if not line:
            continue
        if line.lower().startswith("content-length:"):
            length = int(line.split(":", 1)[1].strip())
            while True:
                hdr = sys.stdin.readline()
                if not hdr or not hdr.strip():
                    break
            raw = sys.stdin.read(length)
            lsp_mode = True
        else:
            raw = line
            lsp_mode = False

        try:
            req = json.loads(raw)
        except Exception:
            continue
        resp = _handle_request(req, registry, args.suite)
        if resp is not None:
            payload = json.dumps(resp, ensure_ascii=False)
            if lsp_mode:
                enc = payload.encode("utf-8")
                sys.stdout.write(f"Content-Length: {len(enc)}\r\n\r\n{payload}")
            else:
                sys.stdout.write(payload + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
