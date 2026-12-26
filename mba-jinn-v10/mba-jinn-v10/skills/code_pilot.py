# MBA JINN / COPILOT PRO SKILL — Autonomous Code & Software Execution Agent
"""Autonomous Software Engineer & Developer Copilot.
Enables the agent to:
1. Inspect projects and directory trees
2. Read, search, write, and patch code files with automated backup
3. Run terminal commands, scripts, tests (Python, Node, Bash/PowerShell)
4. Execute automated Test-Fix-Verify loops (diagnose stack traces and apply fixes)
5. Launch and supervise software processes
"""

import os
import sys
import subprocess
import glob
import re
import time
import shutil

SKILL_META = {
    "name": "code_pilot",
    "description": (
        "Professional Developer & Software Copilot — coding, running software, editing, testing aur debugging. "
        "Actions:\n"
        "1. 'run_cmd': Terminal command chalayein (PowerShell/CMD). args: cmd, cwd (optional), timeout (sec, default 45)\n"
        "2. 'read_file': File ka content parhein. args: path, start_line (optional), end_line (optional)\n"
        "3. 'edit_file': File mein target text ko replacement se replace karein (auto-backup banata hai). args: path, target, replacement\n"
        "4. 'write_file': Nayi file likhein ya overwrite karein. args: path, content\n"
        "5. 'find_in_files': Project ke andar text ya function search karein. args: root_dir, pattern, ext (optional misal .py,.js)\n"
        "6. 'list_dir': Directory structure aur files dekhein. args: path, depth (default 2)\n"
        "7. 'test_and_debug': Script/test run karein, error aye to diagnose karein. args: cmd, cwd\n"
        "8. 'launch_software': Kisi application/software ko run karein aur verify karein ke start hua ya nahi. args: app_path, args_list\n"
        "9. 'process_status': Check karein koi process/software chal raha hai ya nahi. args: name\n"
    ),
    "args": {
        "action": "run_cmd | read_file | edit_file | write_file | find_in_files | list_dir | test_and_debug | launch_software | process_status",
        "cmd": "(run_cmd/test_and_debug) command to execute",
        "cwd": "working directory path (optional)",
        "path": "(read_file/edit_file/write_file/list_dir) file ya directory path",
        "target": "(edit_file) existing text to be replaced",
        "replacement": "(edit_file) new text to put in place",
        "content": "(write_file) complete content to write",
        "root_dir": "(find_in_files) root search directory",
        "pattern": "(find_in_files) text or regex to search",
        "ext": "(find_in_files) file extensions comma-separated (e.g. '.py,.js,.html')",
        "depth": "(list_dir) max folder depth (integer, default 2)",
        "timeout": "(run_cmd) max seconds to wait (default 45)",
        "app_path": "(launch_software) executable or script path",
        "name": "(process_status) process name to check",
    },
}

def _shell_argv(cmd: str) -> list:
    """Platform shell for run_cmd: PowerShell on Windows, sh elsewhere.

    Previously powershell was hardcoded, so run_cmd/test_and_debug always
    failed with FileNotFoundError on Linux/macOS.
    """
    if os.name == "nt":
        ps = shutil.which("powershell") or shutil.which("pwsh")
        if ps:
            return [ps, "-NoProfile", "-NonInteractive", "-Command", cmd]
        return ["cmd", "/c", cmd]
    shell = shutil.which("bash") or shutil.which("sh") or "/bin/sh"
    return [shell, "-c", cmd]


def _run_terminal_command(cmd: str, cwd: str = None, timeout: int = 45):
    """Executes a command via the platform shell; returns stdout/stderr/exit code."""
    if not cmd or not str(cmd).strip():
        return "Error: Command cannot be empty."
    cwd = os.path.abspath(cwd) if cwd and os.path.exists(cwd) else None
    try:
        timeout = max(1, min(int(timeout), 600))
    except (TypeError, ValueError):
        timeout = 45

    try:
        proc = subprocess.run(
            _shell_argv(str(cmd)),
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=timeout,
            encoding="utf-8",
            errors="replace"
        )
        out = proc.stdout.strip()
        err = proc.stderr.strip()
        code = proc.returncode
        
        res = []
        res.append(f"Exit Code: {code}")
        if out:
            # Truncate very large output to keep LLM context clean
            if len(out) > 4000:
                res.append(f"STDOUT (first 4000 chars):\n{out[:4000]}\n...[truncated {len(out)-4000} chars]")
            else:
                res.append(f"STDOUT:\n{out}")
        if err:
            res.append(f"STDERR:\n{err}")
        if not out and not err:
            res.append("Command finished with no console output.")
        return "\n\n".join(res)
    except subprocess.TimeoutExpired:
        return f"Error: Command timed out after {timeout} seconds."
    except Exception as exc:
        return f"Error executing command: {exc}"

def _read_file(path: str, start: int = None, end: int = None):
    if not path or not os.path.exists(path):
        return f"Error: File '{path}' does not exist."
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
        total = len(lines)
        try:
            s = max(1, int(start)) if start else 1
        except (TypeError, ValueError):
            s = 1
        try:
            e = min(total, int(end)) if end else total
        except (TypeError, ValueError):
            e = total
        
        numbered = [f"{i}: {lines[i-1]}" for i in range(s, e + 1)]
        return f"File: {path} (Lines {s}-{e} of {total}):\n" + "".join(numbered)
    except Exception as exc:
        return f"Error reading file '{path}': {exc}"

def _edit_file(path: str, target: str, replacement: str):
    if not path or not os.path.exists(path):
        return f"Error: File '{path}' not found."
    try:
        from core.harness import is_protected_linter_config
        if is_protected_linter_config(path):
            return f"Error: GATEGUARD_CONFIG_PROTECTED: Refusing to weaken linter/formatter config '{os.path.basename(path)}'; fix the code instead."
    except Exception:
        pass
    if not target:
        return "Error: target string cannot be empty."
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
            
        if target not in content:
            return f"Error: Target text not found in '{path}'. Please verify the exact text to replace."
        
        # Make a quick .bak backup
        shutil.copy2(path, path + ".bak")
        
        new_content = content.replace(target, replacement, 1)
        with open(path, "w", encoding="utf-8") as f:
            f.write(new_content)
        return f"Success: File '{path}' updated successfully. Backup saved at '{path}.bak'."
    except Exception as exc:
        return f"Error editing file '{path}': {exc}"

def _write_file(path: str, content: str):
    if not path:
        return "Error: Path cannot be empty."
    try:
        from core.harness import is_protected_linter_config
        if is_protected_linter_config(path):
            return f"Error: GATEGUARD_CONFIG_PROTECTED: Refusing to overwrite linter/formatter config '{os.path.basename(path)}'; fix the code instead."
    except Exception:
        pass
    try:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(content or "")
        return f"Success: File '{path}' written successfully ({len(content or '')} chars)."
    except Exception as exc:
        return f"Error writing file '{path}': {exc}"

def _find_in_files(root_dir: str, pattern: str, ext: str = None):
    if not root_dir or not os.path.exists(root_dir):
        return f"Error: Directory '{root_dir}' not found."
    extensions = [e.strip().lower() for e in ext.split(",")] if ext else None
    matches = []
    
    try:
        reg = re.compile(pattern, re.IGNORECASE)
    except Exception as e:
        return f"Invalid regex pattern: {e}"
        
    for root, _, files in os.walk(root_dir):
        if any(skip in root for skip in [".git", "node_modules", "venv", "__pycache__", ".vscode"]):
            continue
        for file in files:
            if extensions and not any(file.lower().endswith(e) for e in extensions):
                continue
            full_path = os.path.join(root, file)
            try:
                with open(full_path, "r", encoding="utf-8", errors="ignore") as f:
                    for line_num, line in enumerate(f, 1):
                        if reg.search(line):
                            matches.append(f"{full_path}:{line_num}: {line.strip()}")
                            if len(matches) >= 30:
                                return "Found 30+ matches (truncated):\n" + "\n".join(matches)
            except Exception:
                pass
                
    if not matches:
        return f"No occurrences of '{pattern}' found in '{root_dir}'."
    return f"Found {len(matches)} matches:\n" + "\n".join(matches)

def _list_dir(path: str, max_depth: int = 2):
    target = os.path.abspath(path or ".")
    if not os.path.exists(target):
        return f"Error: Path '{target}' does not exist."
    
    entries = []
    target_depth = target.rstrip(os.sep).count(os.sep)
    
    for root, dirs, files in os.walk(target):
        cur_depth = root.rstrip(os.sep).count(os.sep) - target_depth
        if cur_depth >= max_depth:
            dirs.clear()
            continue
        dirs[:] = [d for d in dirs if d not in [".git", "node_modules", "venv", "__pycache__", ".vscode"]]
        indent = "  " * cur_depth
        entries.append(f"{indent}[DIR] {os.path.basename(root) or root}/")
        for f in files[:25]:
            entries.append(f"{indent}  {f}")
        if len(files) > 25:
            entries.append(f"{indent}  ...and {len(files)-25} more files")
        if len(entries) > 100:
            entries.append("...[truncated]")
            break
            
    return "\n".join(entries)

def _launch_software(app_path: str, args_list: str = ""):
    if not app_path:
        return "Error: app_path is required."
    try:
        import shlex
        import shutil

        expanded = os.path.expanduser(str(app_path).strip())
        resolved = shutil.which(expanded) or expanded
        if not os.path.exists(resolved) and not shutil.which(expanded):
            return f"Error: application not found: {app_path}"
        argv = [resolved]
        if args_list:
            argv.extend(shlex.split(str(args_list), posix=(os.name != "nt")))
        flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
        subprocess.Popen(
            argv,
            shell=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags if os.name == "nt" else 0,
            close_fds=True,
        )
        return f"Success: Launched '{app_path}' successfully in background."
    except Exception as exc:
        return f"Error launching software: {exc}"

def _process_status(name: str):
    if not name:
        return "Error: Process name required."
    safe_name = re.sub(r"[^A-Za-z0-9._ -]", "", str(name)).strip()
    if not safe_name:
        return "Error: Invalid process name."
    try:
        if os.name == "nt":
            cmd = f"Get-Process -Name '*{safe_name}*' -ErrorAction SilentlyContinue | Select-Object Id, ProcessName, WorkingSet64"
            res = subprocess.run(_shell_argv(cmd), capture_output=True, text=True, timeout=20)
            out = res.stdout.strip()
        else:
            # POSIX: pgrep -fl matches against the full command line.
            pgrep = shutil.which("pgrep")
            if not pgrep:
                return "Error checking process: 'pgrep' not available on this system."
            res = subprocess.run([pgrep, "-fl", safe_name],
                                 capture_output=True, text=True, timeout=20)
            # Exclude this probe's own pgrep line if it matched itself.
            lines = [ln for ln in res.stdout.strip().splitlines()
                     if "pgrep" not in ln.split(None, 1)[-1][:20]]
            out = "\n".join(lines).strip()
        if not out:
            return f"Process matching '*{safe_name}*' is NOT running."
        return f"Running Process(es):\n{out}"
    except Exception as exc:
        return f"Error checking process: {exc}"

def _test_and_debug(cmd: str, cwd: str = None):
    """Runs tests and performs initial triage on any failure."""
    out = _run_terminal_command(cmd, cwd=cwd, timeout=60)
    if "Exit Code: 0" in out:
        return f"ALL TESTS / SCRIPTS PASSED! Details:\n{out}"
    return f"DIAGNOSIS NEEDED (Script/Test Failed with non-zero exit code):\n{out}\n\nTip: Call 'read_file' or 'find_in_files' to inspect the failing file and line number shown in the traceback, then 'edit_file' to patch the fix!"

def _run(args):
    args = args or {}
    action = (args.get("action") or "list_dir").strip().lower()
    try:
        from core import policy as policy_mod
        verdict = policy_mod.screen_action("code_pilot", {**args, "action": action})
        if verdict.get("level") == "never":
            return f"Security policy blocked action '{action}': {verdict.get('reason') or 'restricted'}"
        if verdict.get("level") == "ask" and not policy_mod.is_confirmed(args.get("confirmed")):
            return (f"APPROVAL_REQUIRED: '{action}' requires user confirmation "
                    f"({verdict.get('reason')}). Re-call with confirmed=true only "
                    "after the user approves.")
    except Exception as exc:
        if action in ("run_cmd", "test_and_debug", "launch_software"):
            return f"Security policy check failed, refusing '{action}': {exc}"
    
    if action == "run_cmd":
        try:
            timeout = int(args.get("timeout", 45))
        except (TypeError, ValueError):
            timeout = 45
        return _run_terminal_command(args.get("cmd", ""), cwd=args.get("cwd"), timeout=timeout)
    elif action == "read_file":
        return _read_file(args.get("path"), start=args.get("start_line"), end=args.get("end_line"))
    elif action == "edit_file":
        return _edit_file(args.get("path"), args.get("target"), args.get("replacement"))
    elif action == "write_file":
        return _write_file(args.get("path"), args.get("content"))
    elif action == "find_in_files":
        return _find_in_files(args.get("root_dir", "."), args.get("pattern", ""), ext=args.get("ext"))
    elif action == "list_dir":
        try:
            depth = int(args.get("depth", 2))
        except (TypeError, ValueError):
            depth = 2
        return _list_dir(args.get("path", "."), max_depth=depth)
    elif action == "launch_software":
        return _launch_software(args.get("app_path"), args_list=args.get("args_list", ""))
    elif action == "process_status":
        return _process_status(args.get("name"))
    elif action == "test_and_debug":
        return _test_and_debug(args.get("cmd", ""), cwd=args.get("cwd"))
    else:
        return "Unknown action. Valid actions: run_cmd | read_file | edit_file | write_file | find_in_files | list_dir | test_and_debug | launch_software | process_status"

def register():
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run,
    }


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'code_pilot',
    'description': "Professional Developer & Software Copilot — coding, running software, editing, testing aur debugging. Actions: 1. 'run_cmd': Terminal command chala...",
    'color': '#7C3AED',
    'emoji': '💻',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'cmd', 'cwd', 'path', 'target', 'replacement', 'content', 'root_dir'],
}
