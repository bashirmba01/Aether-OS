# MBA JINN — (c) 2026 Bashir — MIT License.
"""MBA JINN v7 — pluggable AI providers + WhatsApp bridge + ffmpeg video tools
+ autonomous agent loop (research, stock media, script-to-video director).

Text mode:            python main.py --text
Voice mode:           python main.py --voice    (needs requirements-audio.txt)
WhatsApp listen mode: python main.py --whatsapp-listen
                      (needs the bridge running: cd whatsapp-bridge && node bridge.js)
Computer Memory:      config.yaml me watcher.enabled: true (local only)
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys

if hasattr(sys.stdout, 'reconfigure'):
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

from core.config import load_config, get
from core import actions as actions_mod
from core import agent as agent_mod
from core import agents_studio as agents_mod
from core import abilities_registry as abilities_mod
from core import connected_apps as conn_mod
from core import desktop_skills as desk_mod
from core import director as director_mod
from core import license_check as license_mod
from core import llm as llm_mod
from core import media as media_mod
from core import memory as memory_mod
from core import mcp_client as mcp_mod
from core import mba_erp_tools as erp_mod
from core import news_horizon as news_mod
from core import policy as policy_mod
from core import research as research_mod
from core import scheduler as sched_mod
from core import skills as skills_mod
from core import video_tools as video_tools_mod

APP_NAME_FALLBACK = "MBA JINN"

# Actions allowed when the license is missing/invalid (limited mode):
# chat is always allowed; these read-only, side-effect-free actions too.
SAFE_READONLY = {
    "get_time",
    "get_date",
    "tell_joke",
    "web_search",
    "recall",
    "list_tasks",
}

_OFFLINE_HINT_OLLAMA = (
    "Ollama is not running. Install from https://ollama.com then run: "
    "ollama pull qwen2.5:7b\n"
    "(Ollama chal nahi raha. Pehle https://ollama.com se install karo, "
    "phir `ollama pull qwen2.5:7b` chalao — us ke baad main full smart "
    "mode me aa jaunga. Tab tak simple commands try karo: 'what time is "
    "it', 'tell me a joke', 'add task buy milk'.)"
)

_OFFLINE_HINT_CLOUD = (
    "The configured LLM provider is not usable right now (missing API key "
    "or unreachable — see the [llm] message above). Simple commands still "
    "work: 'what time is it', 'tell me a joke', 'add task buy milk'."
)


def _offline_hint(ctx: dict) -> str:
    provider = get(ctx.get("config") or {}, "llm.provider", "ollama") or "ollama"
    if str(provider).lower() == "ollama":
        return _OFFLINE_HINT_OLLAMA
    return _OFFLINE_HINT_CLOUD


class _UnavailableLLM:
    """Stand-in when the configured LLM provider can't be built.

    Used when e.g. a cloud provider has no API key: the app still boots
    and the keyword fallback keeps working instead of crashing.
    """

    def __init__(self, reason: str = ""):
        self.reason = reason

    def is_available(self) -> bool:
        return False

    def chat(self, messages):
        raise RuntimeError(self.reason or "LLM unavailable")

    def chat_with_tools(self, messages, tools):
        raise RuntimeError(self.reason or "LLM unavailable")

    def plan(self, user_text, tools):
        raise RuntimeError(self.reason or "LLM unavailable")


# ---------------------------------------------------------------------------
# turn handling (shared by --text and --voice)
# ---------------------------------------------------------------------------

def _license_refusal(ctx: dict) -> dict:
    """Limited-mode refusal result. Never raises."""
    lic = ctx.get("license") or {}
    message = lic.get("message") or "License missing or invalid."
    return {
        "ok": False,
        "result": message + " Full features need a valid license.",
        "needs_confirmation": False,
    }


def _limited_dispatch(name: str, args: dict, ctx: dict) -> dict:
    """Dispatch an action, enforcing limited mode. Never raises."""
    if ctx["limited"] and name not in SAFE_READONLY:
        return _license_refusal(ctx)
    return actions_mod.dispatch(name, args, dry_run=False, memory=ctx["memory"])


def _limited_video_dispatch(name: str, args: dict, ctx: dict,
                            confirmed: bool = False) -> dict:
    """Dispatch a video tool, enforcing limited mode. Never raises.

    Video tools are NOT part of SAFE_READONLY: in limited mode they are
    refused with the license message.
    """
    if ctx["limited"]:
        return _license_refusal(ctx)
    try:
        return video_tools_mod.dispatch(
            name, args, dry_run=False, config=ctx["config"],
            confirmed=confirmed)
    except Exception as exc:  # pragma: no cover - defensive
        return {"ok": False, "result": f"Video tool error: {exc}",
                "needs_confirmation": False}


def _skill_call(name: str, args: dict, ctx: dict) -> str:
    if ctx["limited"]:
        return (ctx["license"]["message"]
                + " Full features need a valid license.")
    try:
        return str(ctx["skills"][name]["run"](args or {}))
    except Exception as exc:
        return f"Skill '{name}' failed: {exc}"


_CORE_SKILL_NAMES = (
    "code_pilot",
    "browser_pilot",
    "computer_use",
    "mcp_bridge",
    "system_doctor",
    "file_organizer",
    "process_terminator",
    "terminal_automation",
    "git_copilot",
    "web_scraper",
    "calculate",
)


def _select_focused_skills(skills: dict, query: str) -> dict:
    """Return all loaded skills, relevance-ordered (core + query-matched first, no 18-skill cap)."""
    selected: dict = {}
    for name in _CORE_SKILL_NAMES:
        if name in skills:
            selected[name] = skills[name]
    ql = (query or "").lower()
    words = [w for w in ql.replace(",", " ").split() if len(w) > 2]
    for name, meta in skills.items():
        if name in selected:
            continue
        blob = f"{name} {meta.get('description', '')}".lower()
        if words and any(w in blob for w in words):
            selected[name] = meta
    for name, meta in skills.items():
        if name not in selected:
            selected[name] = meta
    return selected


def _make_registry(ctx: dict, user_text: str = "", *, task_id: str | None = None):
    """Build the tool registry (list + dispatch) the agent goal-loop uses.

    Defined at module level so both ``handle_turn`` and the ``--goal`` CLI
    path share it. ``dispatch_fn`` takes ``(name, args)`` and never raises;
    enforces Settings -> Abilities switches and `core/policy` security/approval
    gates before calling any tool.
    """
    mcp_mgr = mcp_mod.get_mcp_manager()

    _PRIORITY_MCP = (
        "pc_exec_session",
        "desktop_action",
        "fs_read",
        "fs_write",
        "fs_list",
        "pc_exec",
        "web_open",
        "web_read_page",
        "web_social_post",
        "web_click",
        "web_fill",
        "system_info",
    )

    def _mcp_tool_schemas() -> list[dict]:
        all_tools = mcp_mgr.list_all_tools()
        by_name = {t.get("name"): t for t in all_tools if isinstance(t, dict) and t.get("name")}
        chosen: list[dict] = []
        seen_names: set[str] = set()
        for pname in _PRIORITY_MCP:
            if pname in by_name:
                chosen.append(by_name[pname])
                seen_names.add(pname)
        q_words = [w for w in (user_text or "").lower().replace(",", " ").split() if len(w) > 2]
        for t in all_tools:
            tname = t.get("name")
            if not tname or tname in seen_names:
                continue
            blob = f"{tname} {t.get('server', '')} {t.get('description', '')}".lower()
            if q_words and any(w in blob for w in q_words):
                chosen.append(t)
                seen_names.add(tname)
        for t in all_tools:
            tname = t.get("name")
            if not tname or tname in seen_names:
                continue
            chosen.append(t)
            seen_names.add(tname)
        out: list[dict] = []
        for t in chosen:
            tname = t.get("name")
            props = ((t.get("inputSchema") or {}).get("properties") or {})
            out.append({
                "name": f"mcp__{tname}",
                "description": f"[MCP:{t.get('server')}] {t.get('description', '')}"[:110],
                "args": {k: (str(v.get("description") or "value")[:50]) for k, v in list(props.items())[:8]} if isinstance(props, dict) else {},
            })
        return out

    def _focused_agent_tools() -> list:
        ql = (user_text or "").lower()
        wants_agent = any(k in ql for k in (
            "agent", "proxy", "useragent", "user-agent", "workflow", "pipeline",
            "drive.google", "download", "schedule", "upload", "facebook", "youtube",
            "tiktok", "blog", "elevenlabs", "claude", "grok", "muse", "delegate",
            "meta", "page", "pages", "bulk", "seo", "keyword", "hashtag",
            "ixbrowser", "android", "adb", "emulator", "csv", "import", "gmail",
        ))
        has_agents = bool(agents_mod._load_agents())
        if wants_agent:
            return agents_mod.list_tools()
        if has_agents:
            return [t for t in agents_mod.list_tools() if t.get("name") in ("list_agents", "assign_agent_task", "get_agent_report")]
        return []

    def _registry_tools() -> list:
        skills = _select_focused_skills(ctx.get("skills") or {}, user_text)
        return (desk_mod.list_tools()
                + _focused_agent_tools()
                + conn_mod.list_tools()
                + actions_mod.list_tools()
                + skills_mod.skills_as_tools(skills)
                + _mcp_tool_schemas()
                + research_mod.list_tools()
                + news_mod.list_tools()
                + erp_mod.list_tools()
                + sched_mod.list_tools()
                + media_mod.list_tools()
                + video_tools_mod.list_tools())

    def _dispatch_inner(name: str, args: dict) -> dict:
        """Inner tool router wrapped with skill telemetry."""
        try:
            args = dict(args or {})
            if abilities_mod.is_ability_disabled(name):
                return {
                    "ok": False,
                    "result": f"ABILITY_DISABLED: '{name}' is turned OFF in Settings -> Abilities.",
                    "needs_confirmation": False,
                }

            verdict = policy_mod.screen_action(name, args)
            if verdict["level"] == "never":
                return {
                    "ok": False,
                    "result": f"COMMAND_BLOCKED: Refused because {verdict['reason']}. Reach the goal safely another way.",
                    "needs_confirmation": False,
                }
            if verdict["level"] == "ask":
                # FAIL-CLOSED: an "ask" verdict must actually block unless a
                # human approved via HUD or the interactive prompt. Connected
                # -app tools are the one exception: they carry their own
                # preview gate (nothing executes unconfirmed), so they may
                # proceed to render that preview. Previously a task with no
                # active HUD fell through and EXECUTED the dangerous tool.
                approved_by_human = False
                mgr = policy_mod.get_pilot_manager()
                if task_id and mgr.hud_active():
                    approved, code = mgr.request_approval(task_id, name, verdict["reason"], verdict.get("detail", ""))
                    if not approved:
                        return {
                            "ok": False,
                            "result": f"{code}: User did not approve '{name}' ({verdict['reason']}). Do not try another way.",
                            "needs_confirmation": False,
                        }
                    approved_by_human = True
                elif ctx.get("interactive"):
                    answer = input(f"'{name}' ({verdict['reason']}) — allow? (y/n): ").strip().lower()
                    if answer not in ("y", "yes"):
                        return {"ok": False, "result": "APPROVAL_DENIED: Cancelled by user.", "needs_confirmation": False}
                    approved_by_human = True
                if approved_by_human:
                    args["confirmed"] = True
                elif name not in conn_mod.TOOL_NAMES:
                    return {
                        "ok": False,
                        "result": f"APPROVAL_REQUIRED: '{name}' requires user confirmation ({verdict['reason']}).",
                        "needs_confirmation": True,
                    }

            if name in ("desktop_action", "find_applications", "pc_exec_session", "pc_process"):
                return desk_mod.dispatch(name, args, session_id=task_id or "default")
            if name in agents_mod.TOOL_NAMES:
                return agents_mod.dispatch(name, args, config=ctx.get("config"), mem=ctx.get("memory"))
            if name in conn_mod.TOOL_NAMES:
                return conn_mod.dispatch(name, args, llm=ctx.get("llm"))
            if name.startswith("mcp__"):
                raw_tool = name[5:]
                return mcp_mgr.call_tool("", raw_tool, args)
            # research & live news are read-only: allowed even in limited mode
            if name in research_mod.TOOL_NAMES:
                return research_mod.dispatch(name, args, ctx["config"])
            if name in news_mod.TOOL_NAMES:
                return news_mod.dispatch(name, args, ctx.get("config"))
            if name in erp_mod.TOOL_NAMES:
                return erp_mod.dispatch(name, args, ctx.get("config"))
            if name in sched_mod.TOOL_NAMES:
                return sched_mod.dispatch(name, args, ctx.get("config"))
            # limited mode: media / director / run_goal refused with the
            # license message (actions + video tools enforce it internally)
            if ctx.get("limited") and (
                    name in media_mod.TOOL_NAMES
                    or name in director_mod.TOOL_NAMES
                    or name in agent_mod.TOOL_NAMES):
                return _license_refusal(ctx)
            if name in actions_mod.ACTIONS:
                return _limited_dispatch(name, args, ctx)
            if name in video_tools_mod.TOOL_NAMES:
                res = _limited_video_dispatch(name, args, ctx,
                                              confirmed=False)
                if res.get("needs_confirmation"):
                    if ctx.get("interactive"):
                        answer = input(
                            f"'{name}' is destructive — confirm? (y/n): "
                        ).strip().lower()
                        if answer == "y":
                            res = _limited_video_dispatch(
                                name, args, ctx, confirmed=True)
                        else:
                            res = {"ok": False,
                                   "result": "Cancelled by user.",
                                   "needs_confirmation": False}
                    else:
                        res = {"ok": False,
                               "result": (f"'{name}' needs user confirmation "
                                          "— run in text mode to confirm."),
                               "needs_confirmation": False}
                return res
            if name in media_mod.TOOL_NAMES:
                return media_mod.dispatch(name, args, ctx["config"])
            if name in director_mod.TOOL_NAMES:
                return director_mod.dispatch(
                    name, args, ctx["config"], llm=ctx.get("llm"),
                    progress_cb=lambda s, m: print(f"[video] {s}: {m}"))
            skills = ctx.get("skills") or {}
            if name in skills:
                skill_res = _skill_call(name, args, ctx)
                return {"ok": not skill_res.startswith(f"Skill '{name}' failed:"),
                        "result": skill_res,
                        "needs_confirmation": False}
            # Direct fallback to MCP tool name without prefix if model dropped "mcp__"
            mcp_res = mcp_mgr.call_tool("", name, args)
            if mcp_res.get("ok"):
                return mcp_res
            return {"ok": False,
                    "result": f"Unknown tool: {name}.",
                    "needs_confirmation": False}
        except Exception as exc:  # pragma: no cover - defensive
            return {"ok": False,
                    "result": f"Tool '{name}' failed: {exc}",
                    "needs_confirmation": False}

    def _registry_dispatch(name: str, args: dict) -> dict:
        """Dispatch one inner-loop tool call and record telemetry. Never raises."""
        import time as _time
        t0 = _time.monotonic()
        res = _dispatch_inner(name, args)
        mem_obj = ctx.get("memory")
        if mem_obj is not None and hasattr(mem_obj, "record_skill_run"):
            try:
                is_ok = bool((res or {}).get("ok"))
                err_txt = "" if is_ok else str((res or {}).get("result") or "")[:180]
                mem_obj.record_skill_run(
                    name,
                    is_ok,
                    error=err_txt,
                    duration_ms=int((_time.monotonic() - t0) * 1000),
                )
            except Exception:
                pass
        return res

    _registry_dispatch._records_skill_telemetry = True
    return _registry_tools, _registry_dispatch


def _run_goal_cli(goal_text: str, ctx: dict) -> int:
    """Run one --goal through the agent loop and print the summary.

    Always returns 0 (the summary itself carries ok/fail).
    """
    list_tools_fn, dispatch_fn = _make_registry(ctx)
    try:
        res = agent_mod.run_goal(
            goal_text,
            config=ctx["config"],
            llm=ctx["llm"],
            list_tools_fn=list_tools_fn,
            dispatch_fn=dispatch_fn,
            interactive=True,
            progress_cb=lambda s, m: print(f"[goal] {s}: {m}"),
        )
    except Exception as exc:  # pragma: no cover - defensive
        res = {"ok": False, "result": f"Goal runner failed: {exc}",
               "run_dir": ""}
    print(res.get("result", ""))
    if res.get("run_dir"):
        print(f"run_dir: {res['run_dir']}")
    return 0


def handle_turn(user_text: str, ctx: dict) -> str:
    """One assistant turn: log, plan (LLM or keyword fallback), act, reply."""
    mem = ctx["memory"]
    llm_client = ctx["llm"]
    skills = ctx["skills"]

    mem.log("user", user_text)

    focused_skills = _select_focused_skills(skills, user_text)
    list_tools_fn, dispatch_fn = _make_registry(ctx, user_text)
    tools = list_tools_fn() + agent_mod.list_tools()

    recent_turns = mem.recent(8)
    convo_ctx = ""
    if len(recent_turns) > 1:
        lines = [f"{t['role']}: {t['text'][:200]}" for t in recent_turns[:-1]]
        convo_ctx = "Recent session history:\n" + "\n".join(lines) + "\n\nCurrent request: "
    planner_input = convo_ctx + user_text

    reply = None
    plan = None
    if llm_client.is_available():
        try:
            plan = llm_client.plan(planner_input, tools)
        except Exception:
            plan = None  # fall through to keyword fallback

    if isinstance(plan, dict) and "action" in plan:
        act = plan.get("action")
        args = plan.get("args") or {}
        if act == "chat":
            reply = plan.get("reply") or ""
            if reply.startswith("LLM error:"):
                fb = _keyword_fallback(user_text, ctx)
                if fb and "Install from https://ollama.com" not in fb:
                    reply = fb
        elif act in actions_mod.ACTIONS:
            res = _limited_dispatch(act, args, ctx)
            if res.get("needs_confirmation"):
                if ctx.get("interactive"):
                    answer = input(f"'{act}' is destructive — confirm? (y/n): ").strip().lower()
                    if answer == "y":
                        res = _limited_dispatch(act, {**args, "confirm": True}, ctx)
                    else:
                        reply = "Cancelled."
                else:
                    reply = f"'{act}' needs confirmation — please use text mode to confirm it."
            if reply is None:
                reply = res.get("result") or ""
        elif act in video_tools_mod.TOOL_NAMES:
            res = _limited_video_dispatch(act, args, ctx, confirmed=False)
            if res.get("needs_confirmation"):
                if ctx.get("interactive"):
                    answer = input(f"'{act}' video render karega — confirm? (y/n): ").strip().lower()
                    if answer == "y":
                        res = _limited_video_dispatch(act, args, ctx, confirmed=True)
                    else:
                        reply = "Cancelled."
                elif "haan banao" in user_text.lower():
                    res = _limited_video_dispatch(act, args, ctx, confirmed=True)
                else:
                    reply = "Ye video render karega — confirm karne ke liye 'haan banao' likh kar bhejo."
            if reply is None:
                reply = res.get("result") or ""
        elif act in research_mod.TOOL_NAMES:
            try:
                res = research_mod.dispatch(act, args, ctx["config"])
            except Exception as exc:
                res = {"ok": False, "result": f"Research tool error: {exc}", "needs_confirmation": False}
            if reply is None:
                reply = res.get("result") or ""
        elif act in media_mod.TOOL_NAMES:
            if ctx["limited"]:
                res = _license_refusal(ctx)
            else:
                try:
                    res = media_mod.dispatch(act, args, ctx["config"])
                except Exception as exc:
                    res = {"ok": False, "result": f"Media tool error: {exc}", "needs_confirmation": False}
            if reply is None:
                reply = res.get("result") or ""
        elif act in director_mod.TOOL_NAMES:
            if ctx["limited"]:
                res = _license_refusal(ctx)
            else:
                try:
                    res = director_mod.dispatch(
                        act, args, ctx["config"], llm=ctx["llm"],
                        progress_cb=lambda s, m: print(f"[video] {s}: {m}"))
                except Exception as exc:
                    res = {"ok": False, "result": f"Director tool error: {exc}", "needs_confirmation": False}
            if reply is None:
                reply = res.get("result") or ""
        elif act in agent_mod.TOOL_NAMES:
            if ctx["limited"]:
                res = _license_refusal(ctx)
            else:
                try:
                    res = agent_mod.dispatch(
                        "run_goal", args, ctx["config"],
                        llm=ctx["llm"],
                        list_tools_fn=list_tools_fn,
                        dispatch_fn=dispatch_fn,
                        interactive=False,
                        progress_cb=lambda s, m: print(f"[goal] {s}: {m}"))
                except Exception as exc:
                    res = {"ok": False, "result": f"Goal runner failed: {exc}"}
            if reply is None:
                reply = res.get("result") or ""
        elif act in skills or act.startswith("mcp__"):
            res = dispatch_fn(act, args)
            reply = res.get("result") or ""
        else:
            res = dispatch_fn(act, args)
            if res.get("ok"):
                reply = res.get("result") or ""
            else:
                reply = f"Sorry, I don't know the tool '{act}'."

    if reply is None:
        reply = _keyword_fallback(user_text, ctx)

    mem.log("jinn", reply)
    return reply


def _keyword_fallback(user_text: str, ctx: dict) -> str:
    """Smart rule-based handling and skill dispatch when Ollama/LLM is offline."""
    t = (user_text or "").lower().strip()
    skills = ctx.get("skills") or {}

    def run(name: str, args: dict) -> str:
        return _limited_dispatch(name, args, ctx).get("result") or ""

    def run_skill(name: str, args: dict) -> str:
        if name in skills:
            return _skill_call(name, args, ctx)
        return ""

    # Friendly Greetings & Chat
    if any(k in t for k in ("salam", "assalam", "hello", "hi jinn", "hey")):
        return "Wa Alaikum Assalam! MBA Copilot Pro hazir hai. Main aap ki kya madad kar sakta hoon?"

    if any(k in t for k in ("kaise ho", "kese ho", "kya haal hai", "how are you")):
        return "Alhamdulillah, main theek hoon aur command lene ke liye bilkul tayyar hoon!"

    if "time" in t or "waqt" in t:
        return run("get_time", {})
    if "date" in t or "tareekh" in t:
        return run("get_date", {})
    if "joke" in t or "latifa" in t:
        return run("tell_joke", {})

    # Calculator & Math
    if any(k in t for k in ("calculate", "calc", "hisab", "math")) or any(sym in t for sym in ("+", "*", "/", "%")) and any(c.isdigit() for c in t):
        expr = t
        for lead in ("calculate", "calc", "hisab karo", "hisab", "evaluate", "what is"):
            if lead in expr:
                expr = expr.split(lead, 1)[1].strip()
        expr = expr.replace("x", "*").replace("÷", "/").replace("percent of", "* 0.01 *").strip()
        res = run_skill("calculate", {"expression": expr})
        if res and not res.startswith("Skill 'calculate' failed"):
            return f"Hisab ka jawab: {res}"

    # Weather
    if "weather" in t or "mausam" in t:
        city = "Lahore"
        for word in ("in", "of", "ka", "ki"):
            if f"weather {word}" in t or f"mausam {word}" in t:
                parts = t.split(f" {word} ", 1)
                if len(parts) > 1 and parts[1].strip():
                    city = parts[1].strip().split()[0]
        res = run_skill("weather", {"city": city})
        if res:
            return res

    # Prayer Times / Namaz
    if "prayer" in t or "namaz" in t:
        res = run_skill("prayer_times", {"city": "Lahore"})
        if res:
            return res

    # Currency
    if "currency" in t or "dollar" in t or "pkr" in t or "exchange" in t:
        res = run_skill("convert_currency", {"amount": 1, "from_curr": "USD", "to_curr": "PKR"})
        if res:
            return res

    # Vision / Snapshot / Screen
    if "snapshot" in t or "screenshot" in t or "screen" in t:
        res = run_skill("vision", {"action": "describe"})
        if res:
            return res

    # Status
    if "status" in t:
        lic = ctx.get("license", {})
        return (f"System Status: ONLINE\n"
                f"Skills loaded: {len(skills)}\n"
                f"License: {lic.get('status', 'grace')} ({lic.get('plan', 'pro')})\n"
                f"Full features: {lic.get('features_full', True)}\n"
                f"HTTP Server: http://127.0.0.1:8765")

    if t.startswith("note ") or t.startswith("add note"):
        text = user_text.split(None, 1)[1] if len(user_text.split(None, 1)) > 1 else ""
        if not text.strip():
            return "What should the note say? (e.g. 'note buy milk')"
        return run("add_note", {"text": text})

    if "remember" in t and " as " in t:
        rest = t.split("remember", 1)[1]
        parts = rest.split(" as ", 1)
        if len(parts) == 2 and parts[0].strip() and parts[1].strip():
            return run("remember", {"key": parts[0].strip(),
                                    "value": parts[1].strip()})
        return "Say it like: remember my birthday as 5 May"

    if "todo" in t or "task" in t:
        if "list" in t or "show" in t:
            return run("list_tasks", {})
        text = t
        for marker in ("add task", "add todo", "task", "todo"):
            if marker in t:
                text = t.split(marker, 1)[1].strip()
                break
        if not text:
            return "What task should I add? (e.g. 'add task buy milk')"
        return run("add_task", {"text": text})

    if t.startswith("search ") or t.startswith("search for "):
        q = user_text.split(None, 1)[1] if len(user_text.split(None, 1)) > 1 else ""
        return run("web_search", {"query": q})

    if "khamoshi kaat do" in t:
        return _keyword_video(user_text, "khamoshi kaat do", ctx,
                              "video_remove_silence")
    if "vertical banao" in t:
        return _keyword_video(user_text, "vertical banao", ctx,
                              "video_to_vertical")

    return _offline_hint(ctx)



_VIDEO_EXTS_KEYWORD = (".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v")


def _keyword_video(user_text: str, phrase: str, ctx: dict, tool: str) -> str:
    """Run a video tool from a Roman-Urdu keyword trigger.

    Explicit filename after the phrase wins; otherwise the newest video
    file in video.working_dir is used. Keyword mode counts as explicit
    user intent, so it dispatches with confirmed=True.
    """
    after = ""
    parts = user_text.lower().split(phrase, 1)
    if len(parts) == 2:
        after = parts[1].strip().strip("\"'")
        # "haan banao" may trail the message as a confirm word, not a filename
        if after.endswith("haan banao"):
            after = after[: -len("haan banao")].strip()

    vcfg = video_tools_mod._video_cfg(ctx["config"])  # noqa: SLF001
    try:
        video_tools_mod._ensure_dirs(vcfg)  # noqa: SLF001
    except Exception:
        pass
    wdir = vcfg["working_dir"]

    file_path = None
    if after:
        cand = after if os.path.isabs(after) else os.path.join(wdir, after)
        if os.path.exists(cand):
            file_path = cand
        else:
            return (f"File nahi mili: {after} — video working_dir me rakho "
                    f"({wdir}) ya sahi naam likho.")
    else:
        try:
            cands = [os.path.join(wdir, f) for f in os.listdir(wdir)
                     if f.lower().endswith(_VIDEO_EXTS_KEYWORD)
                     and os.path.isfile(os.path.join(wdir, f))]
        except OSError:
            cands = []
        if not cands:
            return (f"Video working_dir me koi video file nahi mili ({wdir}). "
                    f"Pehle file wahan rakho, ya naam do: '{phrase} clip.mp4'")
        file_path = max(cands, key=os.path.getmtime)

    res = _limited_video_dispatch(tool, {"path": file_path}, ctx,
                                  confirmed=True)
    return res.get("result") or ""


# ---------------------------------------------------------------------------
# modes
# ---------------------------------------------------------------------------

def text_loop(ctx: dict) -> int:
    aname = ctx.get("assistant_name") or "JINN"
    print("Type 'exit' or 'quit' to leave.")
    while True:
        try:
            user_text = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if user_text.lower() in ("exit", "quit"):
            break
        if not user_text:
            continue
        reply = handle_turn(user_text, ctx)
        print(f"{aname}: {reply}")
    print("Bye!")
    return 0


def voice_loop(ctx: dict) -> int:
    # Lazy imports: main.py must import cleanly without audio deps installed.
    from core.stt import make_stt
    from core.tts import make_tts
    from core.wake import WakeWord

    cfg = ctx["config"]
    audio_cfg = get(cfg, "audio", {}) or {}
    aname = ctx.get("assistant_name") or "JINN"
    wake = None
    try:
        wake = WakeWord(
            wake_word=get(audio_cfg, "wake_word", "jinn") or "jinn",
            model_path=get(audio_cfg, "wake_model_path", "") or "",
        )
        stt = make_stt(cfg)
        tts = make_tts(cfg)
        print(f"Voice mode: say '{wake.wake_word}' to wake me. Ctrl+C to exit.")
        while True:
            if not wake.wait():
                continue
            print("Yes?")
            tts.speak("Yes?")
            text = stt.listen(
                seconds=6.0,
                device_index=get(audio_cfg, "microphone_index"),
            )
            print(f"Heard: {text if text.strip() else '(nothing)'}")
            if not text.strip():
                continue
            reply = handle_turn(text, ctx)
            print(f"{aname}: {reply}")
            tts.speak(reply)
    except RuntimeError as exc:
        print(f"\n[voice] {exc}")
        print("[voice] Install audio deps: pip install -r requirements-audio.txt")
        return 1
    except KeyboardInterrupt:
        print("\n[voice] Bye!")
    finally:
        if wake is not None:
            wake.close()
    return 0


def whatsapp_listen_loop(ctx: dict) -> int:
    """Serve WhatsApp webhook callbacks from the bridge and reply.

    Blocking. Start the Node bridge first:
        cd whatsapp-bridge && node bridge.js
    """
    from core import whatsapp_receiver as receiver_mod

    cfg = ctx["config"]
    if not get(cfg, "whatsapp.enabled", False):
        print("[whatsapp] Note: whatsapp.enabled is false in config.yaml — "
              "set it true to use WhatsApp mode.")
    port = int(get(cfg, "whatsapp.webhook_port", 8763) or 8763)

    def turn_fn(body: str) -> str:
        try:
            return handle_turn(body or "", ctx)
        except Exception as exc:  # one bad turn must never kill the webhook
            return f"Sorry, something went wrong: {exc}"

    print(f"[whatsapp] Listening for bridge callbacks on 127.0.0.1:{port} ...")
    print("[whatsapp] Bridge: cd whatsapp-bridge && node bridge.js "
          "(scan the QR with your phone, once)")
    try:
        receiver_mod.run_receiver(cfg, turn_fn=turn_fn, port=port)
    except KeyboardInterrupt:
        print("\n[whatsapp] Bye!")
    return 0


# ---------------------------------------------------------------------------
# entry point
# ---------------------------------------------------------------------------

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="MBA JINN v7 — pluggable AI providers + WhatsApp bridge + video tools + autonomous agent loop + marketing autopilot + all APIs.")
    ap.add_argument("--text", action="store_true",
                    help="chat in the terminal")
    ap.add_argument("--voice", action="store_true",
                    help="hands-free voice mode (mic + speaker; needs "
                         "requirements-audio.txt)")
    ap.add_argument("--whatsapp-listen", action="store_true",
                    help="receive WhatsApp messages via the bridge and reply "
                         "(needs whatsapp-bridge running; blocks)")
    ap.add_argument("--goal", default=None, metavar='"GOAL TEXT"',
                    help="run one autonomous goal (ReAct loop) then exit")
    ap.add_argument("--check-apis", action="store_true",
                    help="live smoke-test every configured API and print "
                         "a report (LLM/STT/TTS providers + free tools), "
                         "then exit")
    ap.add_argument("--config", default="config.yaml",
                    help="config file path (default: config.yaml)")
    args = ap.parse_args(argv)

    cfg = load_config(args.config)

    if args.check_apis:
        from core import api_doctor as doctor_mod
        results = doctor_mod.check_apis(cfg)
        print(doctor_mod.format_report(results))
        return 0

    data_dir = os.path.expanduser(get(cfg, "paths.data_dir", "~/.stonic"))
    os.makedirs(data_dir, exist_ok=True)

    lic = license_mod.check_license(cfg)
    limited = not lic.get("features_full", True)
    name = get(cfg, "assistant.name", APP_NAME_FALLBACK) or APP_NAME_FALLBACK

    print("=== MBA JINN v10 ===")
    print(f"License: {lic['status']}  |  plan: {lic['plan']}")
    if limited:
        print(f"[LIMITED MODE] {lic['message']}")
        print("Allowed here: chat + read-only tools "
              "(time, date, jokes, web search, recall, task list).")
    else:
        print("Full features unlocked.")

    llm_provider = str(get(cfg, "llm.provider", "ollama") or "ollama").lower()
    try:
        llm_client = llm_mod.make_llm(cfg)
    except (RuntimeError, ValueError) as exc:
        # e.g. cloud provider selected but no API key configured:
        # boot anyway in keyword mode instead of crashing.
        print(f"[llm] {exc}")
        llm_client = _UnavailableLLM(str(exc))
    print(f"LLM provider: {llm_provider}")
    skills_dir = os.path.expanduser(get(cfg, "paths.skills_dir", "skills"))
    skills = skills_mod.load_skills(skills_dir)
    mem = memory_mod.Memory(os.path.join(data_dir, "memory.db"))

    # v8: Computer Memory — activity watcher (opt-in, local only, default OFF)
    try:
        from core import watcher as watcher_mod
        _watcher = watcher_mod.maybe_start_watcher(cfg)
    except Exception as exc:
        print(f"[watcher] {exc}")
        _watcher = None

    print(f"Loaded {len(skills)} skill(s)"
          + (f": {', '.join(sorted(skills))}" if skills else ""))
    ffmpeg_state = "found" if shutil.which("ffmpeg") else "missing"
    print(f"Video tools: {len(video_tools_mod.TOOL_NAMES)} loaded "
          f"(ffmpeg: {ffmpeg_state})")
    if not llm_client.is_available():
        if llm_provider == "ollama":
            print("[note] Ollama not reachable — using simple keyword mode.")
        else:
            print(f"[note] LLM provider '{llm_provider}' not reachable — "
                  "using simple keyword mode.")

    mode_voice = bool(args.voice)
    mode_whatsapp = bool(args.whatsapp_listen)
    if not args.text and not mode_voice and not mode_whatsapp:
        print("Tip: --text for terminal chat, --voice for hands-free mode, "
              "--whatsapp-listen for WhatsApp. (defaulting to --text)")

    ctx = {
        "config": cfg,
        "memory": mem,
        "llm": llm_client,
        "skills": skills,
        "license": lic,
        "limited": limited,
        "interactive": not mode_voice and not mode_whatsapp,
        "assistant_name": name,
    }
    if args.goal:
        if limited:
            print(f"[goal] {lic['message']}"
                  " Full features need a valid license.")
            return 1
        return _run_goal_cli(args.goal, ctx)
    try:
        if mode_whatsapp:
            return whatsapp_listen_loop(ctx)
        if mode_voice:
            return voice_loop(ctx)
        return text_loop(ctx)
    finally:
        try:
            if _watcher is not None:
                _watcher.stop()
        except Exception:
            pass
        mem.close()


if __name__ == "__main__":
    sys.exit(main() or 0)
