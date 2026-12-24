# MBA JINN / COPILOT PRO SKILL — Advanced Computer Use & Screen GUI Automation
"""Autonomous OS & Screen GUI Agent (inspired by Agent S3 / Stonic Computer).
Allows the agent to see any element on screen, execute visual grounding,
click, type, drag, manage windows, and execute multi-step tasks autonomously.
"""

import os
import sys
import json
import queue
import subprocess
import time
import threading

_PENDING_TASK = None
_PENDING_TASK_LOCK = threading.Lock()

SKILL_META = {
    "name": "computer_use",
    "description": (
        "Autonomous Computer Use & GUI Navigation Agent — screen dekh kar insaan ki tarah mouse aur keyboard chalana. "
        "Actions:\n"
        "1. 'run_task': Multi-step task; preview and separate user approval required. args: task, max_steps (1-10, default 8), overlay\n"
        "2. 'quick_click': Pehle target ka preview; sirf user ke alag se confirm karne ke baad click. args: target_text, confirmed\n"
        "3. 'quick_type': Active window mein text type karein. args: text\n"
        "4. 'quick_hotkey': Shortcut press karein (misal 'ctrl+alt+t', 'win+d', 'alt+f4'). args: keys\n"
        "5. 'take_screenshot': Screen ka snapshot lein aur path return karein. args: filename (optional)\n"
    ),
    "args": {
        "action": "run_task | quick_click | quick_type | quick_hotkey | take_screenshot",
        "task": "(run_task) high level instruction for GUI agent",
        "max_steps": "(run_task) maximum GUI actions (1-10; default 8)",
        "confirmed": "true only after the user approves the shown task plan or click preview",
        "overlay": "(run_task) draw transparent overlay HUD on screen (true/false)",
        "target_text": "(quick_click) button or text label to click",
        "text": "(quick_type) text to type",
        "keys": "(quick_hotkey) keyboard shortcut e.g. 'ctrl,c' or 'win,r'",
        "filename": "(take_screenshot) output image name",
    },
}

def _get_python_runtime():
    """Find best python with gui_agents installed (env, local venv, or installed Stonic runtime)."""
    configured = os.environ.get("MBA_COMPUTER_PYTHON", "").strip()
    if configured and os.path.isfile(configured):
        return configured
    local_app = os.environ.get("LOCALAPPDATA", "").strip() or os.path.expanduser(r"~\AppData\Local")
    candidates = [
        os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "engine_computer", "venv", "Scripts", "python.exe")),
        os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "engine_computer", "venv", "Scripts", "python.exe")),
        os.path.join(local_app, "Programs", "Stonic AI", "resources", "computer-runtime", "venv", "Scripts", "python.exe"),
    ]
    for exe in candidates:
        if exe and os.path.isfile(exe):
            return exe
    return sys.executable


def _resolve_runner() -> tuple[str, str, bool]:
    """Locate ``runner.py`` and required safety sidecars (local dev engine_computer or installed Stonic)."""
    override = os.environ.get("MBA_COMPUTER_RUNNER_DIR", "").strip()
    local_app = os.environ.get("LOCALAPPDATA", "").strip() or os.path.expanduser(r"~\AppData\Local")
    candidates = []
    if override:
        candidates.append((os.path.abspath(override), ("esc_guard.py",)))
    candidates.extend([
        (os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "engine_computer")), ("safe_action_exec.py", "esc_guard.py")),
        (os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "engine_computer")), ("safe_action_exec.py", "esc_guard.py")),
        (os.path.join(local_app, "Programs", "Stonic AI", "resources", "stonic-computer"), ("esc_guard.py",)),
    ])
    for cdir, sidecars in candidates:
        rpath = os.path.join(cdir, "runner.py")
        if os.path.exists(rpath) and all(os.path.exists(os.path.join(cdir, s)) for s in sidecars):
            return cdir, rpath, True
    fallback_dir = candidates[0][0]
    return fallback_dir, os.path.join(fallback_dir, "runner.py"), False

def _hydrate_computer_env():
    """Populate STONIC_COMPUTER_API_URL / KEY from config.yaml or Storage OpenRouter key if unset."""
    if os.environ.get("STONIC_COMPUTER_API_URL", "").strip() and os.environ.get("STONIC_COMPUTER_API_KEY", "").strip():
        return
    try:
        from core.config import load_config, get
        cfg = load_config(os.path.join(os.path.dirname(__file__), "..", "config.yaml"))
        or_key = (get(cfg, "llm.openrouter_api_key", "") or get(cfg, "llm.api_key", "") or "").strip()
    except Exception:
        or_key = ""
    if not or_key:
        for fp in (
            os.path.expandvars(r"%APPDATA%\MBACopilotPro\Storage\openrouter_key.json"),
            os.path.expandvars(r"%APPDATA%\Stonic AI\Storage\openrouter_key.json"),
        ):
            try:
                if os.path.isfile(fp):
                    d = json.loads(open(fp, "r", encoding="utf-8").read())
                    or_key = str(d.get("token") or d.get("apiKey") or "").strip()
                    if or_key:
                        break
            except Exception:
                pass
    if or_key:
        os.environ.setdefault("STONIC_COMPUTER_API_URL", "https://openrouter.ai/api/v1")
        os.environ.setdefault("STONIC_COMPUTER_API_KEY", or_key)
        os.environ.setdefault("STONIC_COMPUTER_PLANNER_MODEL", "openrouter/free")
        os.environ.setdefault("STONIC_COMPUTER_GROUNDING_MODEL", "nvidia/nemotron-3.5-super-vl:free")


def _run_agent_s_task(task: str, max_steps: int = 8, overlay: bool = True, confirmed: bool = False):
    if not task or not str(task).strip():
        return "Task ka wazeh maqsad dein."
    global _PENDING_TASK
    task_text = str(task).strip()
    try:
        max_steps = max(1, min(10, int(max_steps)))
    except (TypeError, ValueError):
        return "Steps ki tadaad 1 se 10 ke darmiyan dein."
    with _PENDING_TASK_LOCK:
        pending = _PENDING_TASK
        if pending and time.monotonic() > pending["expires"]:
            _PENDING_TASK = None
            pending = None
        if not confirmed:
            _PENDING_TASK = {
                "task": task_text.casefold(),
                "max_steps": max_steps,
                "expires": time.monotonic() + 60,
            }
            return (f"Yeh task abhi run nahi hua: {task_text} (max {max_steps} steps). "
                    "Agar yahi sahi hai, user se alag tasdeeq lein; phir isi task ko confirmed=true ke saath bhejein.")
        if (not pending or pending["task"] != task_text.casefold()
                or pending["max_steps"] != max_steps):
            return "Is task ka taza preview nahi mila; pehle preview dikhayein. Abhi koi computer action nahi hua."
        _PENDING_TASK = None

    # The standalone runner requires credentials to be explicitly supplied by
    # the parent process; never invent or persist credentials in this skill.
    if not os.environ.get("STONIC_COMPUTER_API_URL", "").strip() or not os.environ.get("STONIC_COMPUTER_API_KEY", "").strip():
        return ("Computer agent configure nahi hai: parent process me "
                "STONIC_COMPUTER_API_URL aur STONIC_COMPUTER_API_KEY set hon. "
                "Abhi koi computer action nahi hua.")

    script_dir, runner_script, runner_ok = _resolve_runner()
    if not runner_ok:
        return "Computer runner ke zaroori safety files nahi mile. Koi computer action nahi hua."

    py_exe = _get_python_runtime()
    task_id = f"t_{time.time_ns()}"
    req = json.dumps({
        "cmd": "run",
        "id": task_id,
        "task": task_text,
        "max_steps": max_steps,
        "overlay": bool(overlay),
        "confirmed": True,
    }) + "\n"
    proc = None

    def _read_events(stream, out_queue):
        try:
            for line in stream:
                out_queue.put(line)
        finally:
            out_queue.put(None)

    def _send(proc_obj, message):
        try:
            if proc_obj.stdin and not proc_obj.stdin.closed:
                proc_obj.stdin.write(json.dumps(message) + "\n")
                proc_obj.stdin.flush()
        except (BrokenPipeError, OSError, ValueError):
            pass

    try:
        proc = subprocess.Popen(
            [py_exe, runner_script],
            cwd=script_dir,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env={k: v for k, v in os.environ.items()
                 if k != "STONIC_COMPUTER_PARENT_MANAGES_ESC"},
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        if proc.stdin is None or proc.stdout is None:
            raise RuntimeError("Computer runner ke pipes nahi khule.")
        lines = queue.Queue()
        reader = threading.Thread(target=_read_events, args=(proc.stdout, lines), daemon=True)
        reader.start()
        proc.stdin.write(req)
        proc.stdin.flush()

        deadline = time.monotonic() + 120
        events = []
        result = None
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise subprocess.TimeoutExpired([py_exe, runner_script], 120)
            try:
                line = lines.get(timeout=remaining)
            except queue.Empty:
                raise subprocess.TimeoutExpired([py_exe, runner_script], 120)
            if line is None:
                break
            line = line.strip()
            if not line.startswith("{") or not line.endswith("}"):
                continue
            try:
                event = json.loads(line)
            except (TypeError, json.JSONDecodeError):
                continue
            if event.get("event") in ("ready", "task_started", "step", "error", "load_error", "task_done"):
                events.append(event)
            if event.get("event") in ("task_done", "load_error"):
                result = event
                break

        if result and result.get("event") == "task_done":
            _send(proc, {"cmd": "shutdown"})
            try:
                proc.stdin.close()
            except (OSError, ValueError):
                pass
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
            return (f"Task Status: {result.get('status')}\n"
                    f"Steps taken: {result.get('steps')}\n"
                    f"Summary: {result.get('summary', 'Task finished.')}")
        if result and result.get("event") == "load_error":
            return f"Computer agent start nahi hua: {result.get('message', 'unknown error')}"
        last_error = next((e.get("message") for e in reversed(events)
                           if e.get("event") == "error" and e.get("message")), None)
        return f"Computer task ka natija nahi mila{': ' + last_error if last_error else '.'}"
    except subprocess.TimeoutExpired:
        if proc is not None:
            _send(proc, {"cmd": "stop", "id": task_id})
            try:
                if proc.stdin and not proc.stdin.closed:
                    proc.stdin.close()
            except (OSError, ValueError):
                pass
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    pass
        return "Computer task 120 seconds ke baad roka gaya."
    except Exception as exc:
        if proc is not None:
            try:
                proc.kill()
                proc.wait(timeout=3)
            except Exception:
                pass
        return f"Computer agent error: {type(exc).__name__}. Task nahi chala."
    finally:
        if proc is not None and proc.poll() is None:
            try:
                proc.kill()
            except Exception:
                pass

def _quick_click(target_text: str, confirmed: bool = False):
    from core import vision as v
    from core.config import load_config
    if not target_text or not str(target_text).strip():
        return "Click target ka naam dein."
    try:
        cfg = load_config()
        return v.smart_click(str(target_text).strip(), cfg, confirmed=bool(confirmed))
    except Exception as exc:
        return f"Click nahi ho saka: {exc}"

def _quick_type(text: str):
    try:
        from core import hands
        from core.config import load_config
        return hands.type_text(str(text), config=load_config())
    except Exception as exc:
        return f"Text type nahi ho saka: {exc}"

def _quick_hotkey(keys: str):
    try:
        from core import hands
        from core.config import load_config
        k_list = [k.strip().lower() for k in str(keys).split(",") if k.strip()]
        if not k_list or len(k_list) > 4:
            return "Hotkey clear nahi; 1 se 4 keys dein."
        return hands.hotkey(*k_list, config=load_config())
    except Exception as exc:
        return f"Hotkey nahi chal saka: {exc}"

def _take_screenshot(filename: str = None):
    try:
        import pyautogui
        data_dir = os.path.expanduser(r"~\.mba-jinn\screenshots")
        os.makedirs(data_dir, exist_ok=True)
        requested = os.path.basename(str(filename or "").replace("\\", "/").strip())
        fname = requested or f"shot_{int(time.time())}.png"
        if not fname.lower().endswith(".png"):
            fname += ".png"
        out_path = os.path.join(data_dir, fname)
        pyautogui.screenshot(out_path)
        return f"Screenshot saved successfully at: {out_path}"
    except Exception as exc:
        return f"Screenshot error: {exc}"

def _run(args):
    args = args or {}
    action = (args.get("action") or "take_screenshot").strip().lower()
    
    if action == "run_task":
        try:
            max_s = int(args.get("max_steps", 8))
        except (TypeError, ValueError):
            return "Steps ki tadaad 1 se 10 ke darmiyan dein."
        _hydrate_computer_env()
        overlay = str(args.get("overlay", "true")).lower() in ("true", "1", "yes")
        confirmed = args.get("confirmed") is True
        return _run_agent_s_task(args.get("task", ""), max_steps=max_s, overlay=overlay, confirmed=confirmed)
    elif action == "quick_click":
        return _quick_click(args.get("target_text", ""), confirmed=args.get("confirmed") is True)
    elif action == "quick_type":
        return _quick_type(args.get("text", ""))
    elif action == "quick_hotkey":
        return _quick_hotkey(args.get("keys", ""))
    elif action == "take_screenshot":
        return _take_screenshot(args.get("filename"))
    else:
        return "Unknown action. Valid actions: run_task | quick_click | quick_type | quick_hotkey | take_screenshot"

def register():
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run,
    }


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'computer_use_agent',
    'description': "Autonomous Computer Use & GUI Navigation Agent — screen dekh kar insaan ki tarah mouse aur keyboard chalana. Actions: 1. 'run_task': Multi-step tas...",
    'color': '#7C3AED',
    'emoji': '💻',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'task', 'max_steps', 'confirmed', 'overlay', 'target_text', 'text', 'keys'],
}
