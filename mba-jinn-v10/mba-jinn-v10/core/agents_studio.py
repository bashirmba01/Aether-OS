"""Multi-Agent Studio: Isolated Worker Agents, Proxy/UA Profiles, n8n Workflows, Scheduler & Mehwish Delegation."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import secrets
import shutil
import threading
import time
from typing import Any

import requests

from core import agent as agent_mod
from core import browser_pool
from core import campaign_db
from core import ix_and_adb
from core import llm as llm_mod
from core import media_fetcher
from core import meta_hub
from core import policy as policy_mod
from core import seo_engine
from core import site_vault

BASE_DIR = Path(__file__).resolve().parent.parent
AGENTS_PATH = BASE_DIR / "data" / "agents_studio.json"
RUNS_PATH = BASE_DIR / "data" / "agents_runs.json"

_LOCK = threading.RLock()
_STATES: dict[str, dict[str, Any]] = {}
_ABORTS: dict[str, threading.Event] = {}

USER_AGENT_PRESETS: dict[str, str] = {
    "win_chrome": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "win_edge": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0",
    "mac_safari": "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Safari/605.1.15",
    "linux_chrome": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "android_mobile": "Mozilla/5.0 (Linux; Android 14; Pixel 8 Pro) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36",
}

WORKFLOW_TEMPLATES: list[dict[str, Any]] = [
    {
        "id": "facebook_auto_post",
        "name": "Facebook Page Video / Post Pipeline",
        "target": "facebook",
        "default_url": "https://www.facebook.com/",
        "description": "Local Folder or Google Drive video -> AI SEO Caption & Hashtags -> Upload & Post/Draft on Facebook Page -> Report to Mehwish.",
    },
    {
        "id": "youtube_auto_upload",
        "name": "YouTube Studio Auto Uploader",
        "target": "youtube",
        "default_url": "https://studio.youtube.com/",
        "description": "Fetch next video (Folder / Google Drive) -> AI Title, Description & Tags -> Open YouTube Studio Upload -> Report to Mehwish.",
    },
    {
        "id": "blog_research_publish",
        "name": "Blog Research & Article Publisher",
        "target": "blog",
        "default_url": "https://wordpress.com/posts",
        "description": "Web Research on Topic -> Write SEO Article -> Open Blog Editor in Agent Browser & Draft/Publish -> Report to Mehwish.",
    },
    {
        "id": "tiktok_auto_post",
        "name": "TikTok Studio / Web Uploader",
        "target": "tiktok",
        "default_url": "https://www.tiktok.com/creator-center/upload",
        "description": "Pick Clip -> AI Hook Caption & Trending Tags -> Upload in Isolated Agent Profile -> Report to Mehwish.",
    },
    {
        "id": "elevenlabs_voice_pack",
        "name": "ElevenLabs Script + Voiceover Generator",
        "target": "elevenlabs",
        "default_url": "https://elevenlabs.io/app/speech-synthesis",
        "description": "Generate voice script -> Synthesize audio via ElevenLabs API (or open Studio UI) -> Save to Workspace Folder.",
    },
    {
        "id": "custom_autonomous",
        "name": "Custom Autonomous Multi-Step Task",
        "target": "custom",
        "default_url": "",
        "description": "Run any custom instruction inside this agent's isolated Proxy/UA Browser, Workspace Folders, and Model.",
    },
]

# Curated specialist agent role blueprints distilled from msitarzewski/agency-agents
AGENCY_ROLE_PRESETS: dict[str, dict[str, Any]] = {
    "research_synthesist": {
        "division": "research",
        "name": "Research Synthesist",
        "role": "Systematic Literature & Evidence Synthesist",
        "color": "#9333EA",
        "connectors": ["browser", "scientific_research", "daily_radar"],
        "instructions": (
            "Trace every claim to its primary source, grade evidentiary quality explicitly, "
            "surface contested findings and methodological limits, and report gaps honestly."
        ),
    },
    "evidence_qa": {
        "division": "testing",
        "name": "EvidenceQA Collector",
        "role": "Verification & Visual Evidence QA Specialist",
        "color": "#F97316",
        "connectors": ["browser", "desktop_action", "pc_process"],
        "instructions": (
            "Never approve work without observed evidence (screenshot, DOM state, or passing test exit code). "
            "Check interactive flows end-to-end and explicitly document untested scope."
        ),
    },
    "security_auditor": {
        "division": "security",
        "name": "AppSec & Hardening Auditor",
        "role": "Cybersecurity & Code Security Auditor",
        "color": "#EF4444",
        "connectors": ["cybersecurity_guard", "code_pilot", "git_pilot"],
        "instructions": (
            "Audit source code, credentials hygiene, open listening sockets, HTTP headers, and persistence paths "
            "against OWASP and MITRE ATT&CK defensive controls before sign-off."
        ),
    },
    "seo_strategist": {
        "division": "marketing",
        "name": "OpenSEO Growth Strategist",
        "role": "Technical SEO, Intent Clustering & AI Search Specialist",
        "color": "#10B981",
        "connectors": ["seo_analyzer", "browser", "youtube_seo"],
        "instructions": (
            "Inspect live crawlability, meta titles/descriptions, canonicals, heading structure, schema markup, "
            "and intent-clustered keyword demand; prioritize high-impact evidence-backed fixes."
        ),
    },
    "cro_copywriter": {
        "division": "marketing",
        "name": "Conversion Copy & CRO Lead",
        "role": "Landing Page CRO & Messaging Strategist",
        "color": "#EC4899",
        "connectors": ["marketing_suite", "seo_analyzer", "browser"],
        "instructions": (
            "Audit above-the-fold clarity, buyer friction, risk reversal, proof metrics, and CTAs; write concrete "
            "PAS/AIDA copy, B2B cold sequences, and ICE-ranked experiment backlogs."
        ),
    },
    "diagram_architect": {
        "division": "design",
        "name": "Visual Systems Architect",
        "role": "Editorial Architecture & Diagram Designer",
        "color": "#0EA5E9",
        "connectors": ["visual_designer", "code_pilot"],
        "instructions": (
            "Distill complex workflows into disciplined editorial HTML+SVG architectures, sequences, timelines, "
            "and layer stacks (max 1 focal accent node, zero overlap, verified bounds)."
        ),
    },
    "pc_operator": {
        "division": "engineering",
        "name": "Desktop Automation Engineer",
        "role": "Windows UI, Terminal & Background Process Operator",
        "color": "#3B82F6",
        "connectors": ["desktop_action", "pc_exec_session", "pc_process", "browser"],
        "instructions": (
            "Prefer deterministic Win32/UIA controls, stateful shell sessions, and supervised background processes "
            "with verification gates before confirming any multi-step PC automation task."
        ),
    },
    "horizon_analyst": {
        "division": "support",
        "name": "Horizon Intelligence Briefer",
        "role": "Multi-Source Tech, AI & Security Signal Briefer",
        "color": "#6366F1",
        "connectors": ["daily_radar", "scientific_research", "browser"],
        "instructions": (
            "Aggregate, deduplicate, and score developments across AI, systems engineering, security, and science "
            "into concise daily executive briefings."
        ),
    },
}


def list_agency_presets() -> list[dict[str, Any]]:
    return [{"id": k, **v} for k, v in AGENCY_ROLE_PRESETS.items()]


def create_agent_from_preset(preset_id: str, **overrides: Any) -> dict[str, Any]:
    key = str(preset_id or "").strip().lower()
    preset = AGENCY_ROLE_PRESETS.get(key)
    if not preset:
        return {"ok": False, "error": f"Unknown agency preset '{preset_id}'. Available: {', '.join(AGENCY_ROLE_PRESETS)}"}
    payload = {
        "name": overrides.get("name") or preset["name"],
        "role": overrides.get("role") or preset["role"],
        "color": overrides.get("color") or preset["color"],
        "connectors": overrides.get("connectors") or preset["connectors"],
        "instructions": overrides.get("instructions") or preset["instructions"],
        "notes": f"Agency division: {preset['division']} (preset={key})",
    }
    for k, v in overrides.items():
        if k not in payload and v is not None:
            payload[k] = v
    res = create_or_update_agent(payload)
    if res.get("ok"):
        res["preset"] = key
    return res


def _slug_id(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", (name or "").strip().lower()).strip("_")[:24] or "agent"
    return f"{base}_{secrets.token_hex(2)}"


def _redact_proxy_uri(proxy: str) -> str:
    """Mask embedded credentials (user:pass@host) before persisting or returning proxy strings."""
    s = str(proxy or "").strip()
    if not s or "@" not in s:
        return s
    if "://" in s:
        scheme, rest = s.split("://", 1)
        if "@" in rest:
            _, host = rest.rsplit("@", 1)
            return f"{scheme}://***@{host}"
    _, host = s.rsplit("@", 1)
    return f"***@{host}"


def _vault_proxy_if_needed(agent_id: str, proxy_raw: str) -> str:
    """Store credentialed proxy URL in DPAPI Site Vault and return masked display URI."""
    s = str(proxy_raw or "").strip()
    if not s or "@" not in s:
        return s
    # Keep previously masked proxy intact if caller re-saves without modifying proxy
    if "://***@" in s or s.startswith("***@"):
        return s
    site_vault.save_credential("agent-proxy", "proxy", s, url=s, agent_id=agent_id)
    return _redact_proxy_uri(s)


def _load_agents() -> list[dict[str, Any]]:
    if not AGENTS_PATH.is_file():
        return []
    try:
        d = json.loads(AGENTS_PATH.read_text(encoding="utf-8"))
        agents = list(d.get("agents") or []) if isinstance(d, dict) else []
        changed = False
        for ag in agents:
            aid = str(ag.get("id") or "")
            br = ag.get("browser") if isinstance(ag.get("browser"), dict) else None
            if br and br.get("proxy"):
                raw_p = str(br.get("proxy") or "").strip()
                if "@" in raw_p and "://***@" not in raw_p and not raw_p.startswith("***@"):
                    br["proxy"] = _vault_proxy_if_needed(aid, raw_p)
                    br["proxyVaulted"] = True
                    changed = True
        if changed:
            _save_agents(agents)
        return agents
    except Exception:
        return []


def _save_agents(agents: list[dict[str, Any]]) -> None:
    AGENTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = AGENTS_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps({"agents": agents}, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(AGENTS_PATH)


def _init_state(aid: str) -> dict[str, Any]:
    with _LOCK:
        st = _STATES.get(aid)
        if st is None:
            st = {
                "agentId": aid,
                "status": "idle",
                "runId": "",
                "currentTask": "",
                "workflowName": "",
                "nodes": [],
                "logs": [],
                "lastReport": "",
                "lastUrl": "",
                "needsHuman": False,
                "startedAt": 0.0,
                "endedAt": 0.0,
            }
            _STATES[aid] = st
        return st


def _append_log(aid: str, line: str) -> None:
    stamp = time.strftime("%H:%M:%S")
    with _LOCK:
        st = _STATES.setdefault(aid, {"agentId": aid, "status": "idle", "nodes": [], "logs": []})
        logs = st.setdefault("logs", [])
        logs.append(f"[{stamp}] {line[:280]}")
        if len(logs) > 80:
            del logs[:-80]


def _set_nodes(aid: str, nodes: list[dict[str, Any]]) -> None:
    with _LOCK:
        st = _STATES.setdefault(aid, {"agentId": aid, "status": "idle", "nodes": [], "logs": []})
        st["nodes"] = [dict(n) for n in nodes]


def _update_node(aid: str, node_id: str, status: str, detail: str = "") -> None:
    with _LOCK:
        st = _STATES.get(aid)
        if not st:
            return
        for n in st.get("nodes") or []:
            if n.get("id") == node_id:
                n["status"] = status
                if detail:
                    n["detail"] = detail[:220]
                n["ts"] = time.time()
                break


def _agent_stats_and_series(aid: str, config: dict | None = None) -> dict[str, Any]:
    runs = campaign_db.list_runs(limit=120, target_id=aid)
    completed = sum(1 for r in runs if str(r.get("status")) == "completed")
    failed = sum(1 for r in runs if str(r.get("status")) == "failed")
    total = len(runs)
    rate = round((completed / total) * 100, 1) if total > 0 else 100.0
    jobs = [j for j in list_agent_jobs(config or {}) if str(j.get("agentId") or "") == aid]
    vault_rows = site_vault.list_credentials(agent_id=aid)

    # Chronological timeline (oldest -> newest up to 14 points) for bar/trend chart
    chron = list(reversed(runs[:14]))
    timeline: list[dict[str, Any]] = []
    for idx, r in enumerate(chron):
        st = str(r.get("status") or "")
        ts_val = float(r.get("ts") or 0.0)
        timeline.append({
            "index": idx + 1,
            "label": time.strftime("%H:%M", time.localtime(ts_val)) if ts_val else f"#{idx + 1}",
            "platform": str(r.get("target_type") or "task"),
            "workflow": str(r.get("workflow") or ""),
            "title": str(r.get("title") or r.get("media_file") or "")[:90],
            "status": st,
            "score": 100 if st == "completed" else (55 if "pause" in st else 22),
            "ts": ts_val,
        })

    # Breakdown by platform / target_type
    by_plat: dict[str, dict[str, Any]] = {}
    for r in runs:
        plat = str(r.get("target_type") or "custom").lower()
        b = by_plat.setdefault(plat, {"platform": plat, "total": 0, "completed": 0, "failed": 0})
        b["total"] += 1
        if r.get("status") == "completed":
            b["completed"] += 1
        elif r.get("status") == "failed":
            b["failed"] += 1
    breakdown = sorted(by_plat.values(), key=lambda x: x["total"], reverse=True)

    return {
        "totalRuns": total,
        "completed": completed,
        "failed": failed,
        "successRate": rate,
        "activeSchedules": len(jobs),
        "savedCredentials": len(vault_rows),
        "sparkline": [p["score"] for p in timeline[-8:]],
        "timeline": timeline,
        "platformBreakdown": breakdown,
        "recentRuns": runs[:25],
        "jobs": jobs,
        "savedLogins": [{"site": v["site"], "username": v["username"], "hasTotp": bool(v.get("has_totp")), "url": v.get("url", "")} for v in vault_rows],
    }


def get_agent_dashboard(agent_id: str, config: dict | None = None) -> dict[str, Any]:
    """Return full single-agent profile, runtime state, SQLite graphs/series, schedules, and masked vault."""
    ag = get_agent(agent_id)
    if not ag:
        return {"ok": False, "error": f"Agent '{agent_id}' not found."}
    aid = ag["id"]
    st = dict(_init_state(aid))
    meta_path = browser_pool.profile_dir_for(aid) / "live_meta.json"
    if meta_path.is_file():
        try:
            m = json.loads(meta_path.read_text(encoding="utf-8"))
            st["lastUrl"] = m.get("url") or st.get("lastUrl", "")
            if m.get("hasCaptcha"):
                st["needsHuman"] = True
        except Exception:
            pass
    analytics = _agent_stats_and_series(aid, config=config)
    return {
        "ok": True,
        "agent": {
            **ag,
            "runtime": st,
            "browserRunning": browser_pool.is_browser_running(aid),
            "savedLogins": analytics["savedLogins"],
        },
        "stats": {
            "totalRuns": analytics["totalRuns"],
            "completed": analytics["completed"],
            "failed": analytics["failed"],
            "successRate": analytics["successRate"],
            "activeSchedules": analytics["activeSchedules"],
            "savedCredentials": analytics["savedCredentials"],
        },
        "timeline": analytics["timeline"],
        "platformBreakdown": analytics["platformBreakdown"],
        "recentRuns": analytics["recentRuns"],
        "jobs": analytics["jobs"],
    }


def list_agents(config: dict | None = None) -> dict[str, Any]:
    agents = _load_agents()
    rows: list[dict[str, Any]] = []
    for a in agents:
        aid = a["id"]
        st = dict(_init_state(aid))
        meta_path = browser_pool.profile_dir_for(aid) / "live_meta.json"
        if meta_path.is_file():
            try:
                m = json.loads(meta_path.read_text(encoding="utf-8"))
                st["lastUrl"] = m.get("url") or st.get("lastUrl", "")
                if m.get("hasCaptcha"):
                    st["needsHuman"] = True
            except Exception:
                pass
        vault_rows = site_vault.list_credentials(agent_id=aid)
        runs = campaign_db.list_runs(limit=24, target_id=aid)
        comp = sum(1 for r in runs if r.get("status") == "completed")
        fail = sum(1 for r in runs if r.get("status") == "failed")
        tot = len(runs)
        spark = [100 if r.get("status") == "completed" else 22 for r in reversed(runs[:8])]
        rows.append({
            **a,
            "runtime": st,
            "browserRunning": browser_pool.is_browser_running(aid),
            "savedLogins": [{"site": v["site"], "username": v["username"], "hasTotp": bool(v.get("has_totp"))} for v in vault_rows],
            "metrics": {
                "totalRuns": tot,
                "completed": comp,
                "failed": fail,
                "successRate": round((comp / tot) * 100, 1) if tot > 0 else 100.0,
                "sparkline": spark,
            },
        })
    jobs = list_agent_jobs(config or {})
    return {
        "ok": True,
        "agents": rows,
        "uaPresets": USER_AGENT_PRESETS,
        "workflowTemplates": WORKFLOW_TEMPLATES,
        "scheduledJobs": jobs,
    }


def get_agent(agent_id: str) -> dict[str, Any] | None:
    aid = (agent_id or "").strip()
    for a in _load_agents():
        if a["id"] == aid or a["name"].strip().lower() == aid.lower():
            return a
    return None


def create_or_update_agent(payload: dict[str, Any]) -> dict[str, Any]:
    p = payload if isinstance(payload, dict) else {}
    name = str(p.get("name") or "").strip()
    if not name:
        return {"ok": False, "error": "Agent name is required."}

    agents = _load_agents()
    raw_id = str(p.get("id") or "").strip()
    existing = next((a for a in agents if a["id"] == raw_id), None) if raw_id else None
    aid = existing["id"] if existing else _slug_id(name)

    ua_key_or_val = str(p.get("userAgentPreset") or p.get("user_agent") or "win_chrome").strip()
    ua_str = USER_AGENT_PRESETS.get(ua_key_or_val, ua_key_or_val) if ua_key_or_val else USER_AGENT_PRESETS["win_chrome"]

    raw_folders = p.get("workspace_folders") or p.get("folders") or []
    if isinstance(raw_folders, str):
        folders = [os.path.expanduser(x.strip()) for x in re.split(r"[\n,;]+", raw_folders) if x.strip()]
    else:
        folders = [os.path.expanduser(str(x).strip()) for x in raw_folders if str(x).strip()]

    raw_urls = p.get("target_urls") or p.get("urls") or []
    if isinstance(raw_urls, str):
        urls = [x.strip() for x in re.split(r"[\n,\s]+", raw_urls) if x.strip()]
    else:
        urls = [str(x).strip() for x in raw_urls if str(x).strip()]

    raw_conns = p.get("connectors") or (existing.get("connectors") if existing else []) or []
    if isinstance(raw_conns, str):
        connectors = [x.strip().lower() for x in re.split(r"[\n,;]+", raw_conns) if x.strip()]
    else:
        connectors = [str(x).strip().lower() for x in raw_conns if str(x).strip()]

    browser_in = p.get("browser") if isinstance(p.get("browser"), dict) else {}
    raw_proxy = str(p.get("proxy") if "proxy" in p else browser_in.get("proxy", "")).strip()
    safe_proxy = _vault_proxy_if_needed(aid, raw_proxy)
    had_vaulted_proxy = bool(safe_proxy and ("***@" in safe_proxy or browser_in.get("proxyVaulted")))
    record: dict[str, Any] = {
        "id": aid,
        "name": name,
        "role": str(p.get("role") or "Autonomous Multi-Platform Pilot").strip(),
        "color": str(p.get("color") or (existing.get("color") if existing else "") or "#22d3ee").strip(),
        "connectors": connectors,
        "notes": str(p.get("notes") if "notes" in p else (existing.get("notes") if existing else "") or "").strip(),
        "quota_daily": int(p.get("quota_daily") or (existing.get("quota_daily") if existing else 0) or 25),
        "instructions": str(p.get("instructions") or "").strip(),
        "llm_model": str(p.get("llm_model") or "").strip(),
        "gmail_account": str(p.get("gmail_account") or "").strip(),
        "browser": {
            "proxy": safe_proxy,
            "proxyVaulted": had_vaulted_proxy,
            "user_agent": ua_str,
            "ua_label": ua_key_or_val if ua_key_or_val in USER_AGENT_PRESETS else "custom",
            "viewport": str(p.get("viewport") or browser_in.get("viewport") or "1366x840").strip(),
            "locale": str(p.get("locale") or browser_in.get("locale") or "en-US").strip(),
            "timezone": str(p.get("timezone") or browser_in.get("timezone") or "").strip(),
            "headless": bool(p.get("headless") if "headless" in p else browser_in.get("headless", False)),
            "engine": str(p.get("browser_engine") or p.get("engine") or browser_in.get("engine") or "auto").strip().lower(),
        },
        "workspace_folders": folders,
        "target_urls": urls,
        "elevenlabs_voice_id": str(p.get("elevenlabs_voice_id") or "").strip(),
        "updatedAt": int(time.time()),
        "createdAt": existing.get("createdAt", int(time.time())) if existing else int(time.time()),
    }

    # Optional DPAPI encrypted credential attachment (never stored in agents_studio.json)
    cred_site = str(p.get("loginSite") or "").strip()
    cred_user = str(p.get("loginUsername") or "").strip()
    cred_pass = str(p.get("loginPassword") or "")
    cred_totp = str(p.get("loginTotp") or p.get("totpSeed") or "").strip()
    if cred_site and cred_user and cred_pass:
        site_vault.save_credential(cred_site, cred_user, cred_pass, url=cred_site, agent_id=aid, totp_seed=cred_totp)

    if existing:
        agents = [record if a["id"] == aid else a for a in agents]
    else:
        agents.append(record)
    _save_agents(agents)
    _init_state(aid)
    return {"ok": True, "agent": record}


def delete_agent(agent_id: str, *, delete_profile: bool = False) -> dict[str, Any]:
    aid = (agent_id or "").strip()
    agents = _load_agents()
    kept = [a for a in agents if a["id"] != aid]
    if len(kept) == len(agents):
        return {"ok": False, "error": f"Agent '{aid}' not found."}
    stop_agent(aid)
    _save_agents(kept)
    with _LOCK:
        _STATES.pop(aid, None)
    if delete_profile:
        pdir = browser_pool.profile_dir_for(aid)
        if pdir.is_dir():
            shutil.rmtree(pdir, ignore_errors=True)
    return {"ok": True, "deleted": aid}


def stop_agent(agent_id: str | None = None, *, close_browser: bool = True) -> dict[str, Any]:
    agents = _load_agents()
    targets = [agent_id] if agent_id else [a["id"] for a in agents]
    stopped: list[str] = []
    for aid in targets:
        ev = _ABORTS.get(aid)
        if ev:
            ev.set()
        with _LOCK:
            st = _STATES.get(aid)
            if st and st.get("status") in ("running", "paused_human"):
                st["status"] = "cancelled"
                st["endedAt"] = time.time()
                stopped.append(aid)
        if close_browser:
            browser_pool.close_browser(aid)
    return {"ok": True, "stopped": stopped}


def _agent_llm(config: dict, agent: dict[str, Any]):
    cfg = json.loads(json.dumps(config or {}))
    model_override = str(agent.get("llm_model") or "").strip()
    if model_override:
        llm_cfg = cfg.setdefault("llm", {})
        if model_override.startswith("ollama/"):
            llm_cfg["provider"] = "ollama"
            llm_cfg["model"] = model_override.split("/", 1)[1]
        elif model_override.startswith("claude") and not llm_cfg.get("anthropic_api_key") and (llm_cfg.get("openrouter_api_key") or llm_cfg.get("api_key")):
            llm_cfg["provider"] = "openrouter"
            llm_cfg["openrouter_model"] = f"anthropic/{model_override}"
        else:
            prov = str(llm_cfg.get("provider") or "openrouter").lower()
            key_name = {
                "openrouter": "openrouter_model",
                "gemini": "gemini_model",
                "openai": "openai_model",
                "anthropic": "anthropic_model",
                "groq": "groq_model",
            }.get(prov, "model")
            llm_cfg[key_name] = model_override
    return llm_mod.make_llm(cfg)


def _generate_post_metadata(llm_client, agent: dict[str, Any], target: str, media_name: str, topic: str) -> dict[str, Any]:
    """Build full platform SEO metadata (autocomplete keywords, A/B titles, hook, description, tags, spintax)."""
    return seo_engine.generate_seo_pack(
        topic=topic,
        platform=target,
        media_name=media_name,
        niche=agent.get("role", ""),
        page_name=agent.get("name", ""),
        llm=llm_client,
        custom_prompt=agent.get("instructions", ""),
    )


def _agent_tools_and_dispatch(agent: dict[str, Any], config: dict, llm_client, task_id: str | None = None):
    """Build scoped tools for a sub-agent (isolated proxy/UA browser + local folder/GDrive media + ElevenLabs + OS)."""
    from core import actions as actions_mod
    from core import connected_apps as conn_mod
    from core import desktop_skills as desk_mod
    from core import research as research_mod

    allowed_folders = [os.path.abspath(os.path.expanduser(f)) for f in (agent.get("workspace_folders") or [])]

    browser_tool_defs = [
        {"name": "agent_web_open", "description": "Open URL in THIS agent's isolated browser profile (own Proxy, UA, cookies).", "args": {"url": "website URL"}},
        {"name": "agent_web_snapshot", "description": "Inspect interactive elements [1..N] and text in THIS agent's browser tab.", "args": {"filter_text": "optional filter"}},
        {"name": "agent_web_click", "description": "Click button/link by [ref] number or text in THIS agent's browser.", "args": {"target": "ref number or label"}},
        {"name": "agent_web_vision_click", "description": "See live browser screenshot with Vision AI and click button/icon (e.g. Publish/Next/Upload) visually.", "args": {"target": "visual button description e.g. 'blue Publish button'"}},
        {"name": "agent_web_wait_upload", "description": "Wait for video/photo upload progress to hit 100% and Publish/Next button to enable.", "args": {"max_seconds": "optional int 5-180", "ready_button": "optional button label e.g. Publish"}},
        {"name": "agent_web_verify_screen", "description": "See screenshot with Vision AI to verify upload or published confirmation.", "args": {"expectation": "what should appear on screen"}},
        {"name": "agent_web_type", "description": "Type into input/textarea/editor in THIS agent's browser.", "args": {"target": "ref or label", "text": "text", "press_enter": "bool optional"}},
        {"name": "agent_web_scroll", "description": "Scroll THIS agent's browser page (down|up|top|bottom).", "args": {"direction": "down|up|top|bottom"}},
        {"name": "agent_web_upload", "description": "Upload local video/image file to upload input/button in THIS agent's browser.", "args": {"target": "ref or button label", "file_paths": "local file path"}},
        {"name": "agent_web_social_post", "description": "Write post caption/article in rich editor (Draft.js/Facebook/Blog). Set publish='true' only when instructed to publish.", "args": {"text": "post body", "publish": "true|false"}},
        {"name": "agent_fill_login", "description": "Autofill THIS agent's encrypted DPAPI login credentials + 2FA TOTP into active login form.", "args": {"site": "optional site domain"}},
        {"name": "agent_fetch_media", "description": "Download Google Drive link / HTTP media URL OR pick next unposted file from allowed local folder.", "args": {"source": "folder path or Google Drive/HTTP URL"}},
        {"name": "agent_generate_seo", "description": "Research real autocomplete keywords and generate full SEO title, description, tags & hashtags.", "args": {"topic": "video or post topic", "platform": "youtube|tiktok|facebook|blog"}},
        {"name": "agent_elevenlabs_tts", "description": "Generate speech MP3 via ElevenLabs API key if set (or open ElevenLabs web UI).", "args": {"text": "script text", "voice_id": "optional voice id", "out_file": "optional output filename"}},
        {"name": "agent_web_wait", "description": "Wait 1-15 seconds for upload/processing/page load.", "args": {"seconds": "number 1-15"}},
        {"name": "agent_obscura_scrape", "description": "Ultra-light (~30 MB RAM) parallel multi-URL fetch/scrape via Obscura headless engine (no Chromium overhead).", "args": {"urls": "comma/newline list of http/https URLs", "concurrency": "optional int 1-25", "eval_js": "optional JS expression"}},
    ]

    def _list_tools():
        return (
            browser_tool_defs
            + research_mod.list_tools()
            + conn_mod.list_tools()
            + [t for t in actions_mod.list_tools() if t.get("name") in ("web_search", "get_time", "get_date")]
            + [t for t in desk_mod.list_tools() if t.get("name") in ("desktop_action", "pc_exec_session")]
        )

    def _check_folder_access(raw_path: str) -> str | None:
        if not allowed_folders:
            return None
        cand = os.path.abspath(os.path.expanduser(raw_path.strip('"')))
        if os.path.isfile(cand) or os.path.isdir(cand):
            # Also allow agent's own downloads dir
            dl_root = os.path.abspath(str(media_fetcher.DEFAULT_DOWNLOADS_DIR / agent["id"]))
            if cand.lower().startswith(dl_root.lower()):
                return None
            if not any(cand.lower().startswith(af.lower()) for af in allowed_folders):
                return f"Access limited to agent's configured workspace folders: {allowed_folders}"
        return None

    def _dispatch(name: str, args: dict) -> dict:
        try:
            a = dict(args or {})
            verdict = policy_mod.screen_action(name, a)
            if verdict["level"] == "never":
                return {"ok": False, "result": f"COMMAND_BLOCKED: {verdict['reason']}", "needs_confirmation": False}
            if verdict["level"] == "ask":
                # Fail-closed (same rule as main dispatch): without a human
                # HUD approval the tool does not run. Connected-app tools
                # carry their own preview gate and may proceed to preview.
                mgr = policy_mod.get_pilot_manager()
                if task_id and mgr.hud_active():
                    approved, reason = mgr.request_approval(task_id, name, verdict["reason"], json.dumps(a, ensure_ascii=False)[:400])
                    if not approved:
                        return {"ok": False, "result": f"APPROVAL_DENIED ({reason}).", "needs_confirmation": True}
                    a["confirmed"] = True
                elif name not in conn_mod.TOOL_NAMES:
                    return {"ok": False,
                            "result": f"APPROVAL_REQUIRED: '{name}' requires user confirmation ({verdict['reason']}).",
                            "needs_confirmation": True}

            aid = agent["id"]
            if name == "agent_web_open":
                res = browser_pool.call_tool(agent, "web_open", a)
                _append_log(aid, f"Opened {a.get('url', '')}")
                return res
            if name == "agent_web_snapshot":
                return browser_pool.call_tool(agent, "web_snapshot", a)
            if name == "agent_web_click":
                res = browser_pool.call_tool(agent, "web_click", a)
                _append_log(aid, f"Clicked {a.get('target', '')}")
                return res
            if name == "agent_web_vision_click":
                res = browser_pool.call_tool(agent, "web_vision_click", a, timeout=75.0)
                _append_log(aid, f"Vision clicked {a.get('target', '')}")
                return res
            if name == "agent_web_wait_upload":
                res = browser_pool.call_tool(agent, "web_wait_upload", a, timeout=190.0)
                _append_log(aid, f"Waited for upload ({a.get('ready_button', 'complete')})")
                return res
            if name == "agent_web_verify_screen":
                res = browser_pool.call_tool(agent, "web_verify_screen", a, timeout=75.0)
                _append_log(aid, "Verified live screen state")
                return res
            if name == "agent_generate_seo":
                pack = seo_engine.generate_seo_pack(
                    topic=str(a.get("topic") or ""),
                    platform=str(a.get("platform") or "youtube"),
                    niche=agent.get("role", ""),
                    page_name=agent.get("name", ""),
                    llm=llm_client,
                )
                return {"ok": True, "result": json.dumps(pack, ensure_ascii=False)}
            if name == "agent_web_type":
                res = browser_pool.call_tool(agent, "web_type", a)
                _append_log(aid, f"Typed into {a.get('target', '')}")
                return res
            if name == "agent_web_scroll":
                return browser_pool.call_tool(agent, "web_scroll", a)
            if name == "agent_web_upload":
                fp = str(a.get("file_paths") or a.get("path") or "")
                err = _check_folder_access(fp)
                if err:
                    return {"ok": False, "result": err}
                res = browser_pool.call_tool(agent, "web_upload", a, timeout=90.0)
                _append_log(aid, f"Uploaded {os.path.basename(fp)}")
                return res
            if name == "agent_web_social_post":
                res = browser_pool.call_tool(agent, "web_social_post", a)
                _append_log(aid, "Composer updated" + (" & published" if str(a.get("publish", "")).lower() == "true" else " (draft)"))
                return res
            if name == "agent_fill_login":
                res = browser_pool.call_tool(agent, "web_fill_saved_login", a)
                _append_log(aid, f"Autofill login ({a.get('site', 'current site')})")
                return res
            if name == "agent_fetch_media":
                src = str(a.get("source") or (allowed_folders[0] if allowed_folders else "")).strip()
                err = _check_folder_access(src)
                if err:
                    return {"ok": False, "result": err}
                res = media_fetcher.download_media(src, agent_id=aid, mark_posted=False)
                _append_log(aid, f"Media ready: {res.get('filename') or res.get('error')}")
                return {"ok": bool(res.get("ok")), "result": json.dumps(res, ensure_ascii=False)}
            if name == "agent_web_wait":
                return browser_pool.call_tool(agent, "web_wait", a)
            if name == "agent_obscura_scrape":
                from core import obscura_browser as ob
                b_cfg = agent.get("browser") if isinstance(agent.get("browser"), dict) else {}
                px = browser_pool._resolved_proxy(aid, b_cfg)
                raw_urls = a.get("urls") or a.get("url") or ""
                url_list = [u.strip() for u in re.split(r"[\s,;\n]+", str(raw_urls)) if u.strip()] if isinstance(raw_urls, str) else list(raw_urls)
                if len(url_list) <= 1 and url_list:
                    r_ob = ob.fetch_page(url_list[0], dump="markdown", eval_js=str(a.get("eval_js") or ""), proxy=px)
                    if r_ob.get("ok"):
                        _append_log(aid, f"Obscura fetched {url_list[0]}")
                        return {"ok": True, "result": str(r_ob.get("content") or "")[:6500]}
                    return {"ok": False, "result": str(r_ob.get("error") or "Obscura fetch failed")}
                r_sc = ob.scrape_many(url_list, concurrency=int(a.get("concurrency") or 8), eval_js=str(a.get("eval_js") or ""), proxy=px)
                if r_sc.get("ok"):
                    _append_log(aid, f"Obscura parallel scraped {r_sc.get('count')} URLs")
                    return {"ok": True, "result": str(r_sc.get("raw") or "")[:7000]}
                return {"ok": False, "result": str(r_sc.get("error") or "Obscura scrape failed")}
            if name == "agent_elevenlabs_tts":
                return _elevenlabs_generate(agent, a)
            if name in research_mod.TOOL_NAMES:
                return research_mod.dispatch(name, a, config)
            if name in conn_mod.TOOL_NAMES:
                return conn_mod.dispatch(name, a, llm=llm_client)
            if name in actions_mod.ACTIONS:
                return actions_mod.dispatch(name, a, dry_run=False)
            if name in ("desktop_action", "find_applications", "pc_exec_session"):
                return desk_mod.dispatch(name, a, session_id=f"agent_{aid}")
            return {"ok": False, "result": f"Tool '{name}' is not enabled for agent '{agent.get('name')}'."}
        except Exception as exc:
            return {"ok": False, "result": f"{name} error: {exc}"}

    return _list_tools, _dispatch


def _elevenlabs_generate(agent: dict[str, Any], args: dict[str, Any]) -> dict[str, Any]:
    text = str(args.get("text") or "").strip()
    if not text:
        return {"ok": False, "result": "text is required for ElevenLabs speech generation."}
    el_key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    if not el_key:
        vault_entry = site_vault.resolve_for_browser("elevenlabs.io", agent_id=agent["id"])
        if vault_entry and vault_entry.get("username") == "api_key":
            el_key = str(vault_entry.get("password") or "").strip()
    if not el_key:
        res = browser_pool.call_tool(agent, "web_open", {"url": "https://elevenlabs.io/app/speech-synthesis"})
        return {
            "ok": True,
            "result": "No ELEVENLABS_API_KEY set; opened ElevenLabs web workspace in agent browser.\n" + str(res.get("result") or ""),
        }
    voice_id = str(args.get("voice_id") or agent.get("elevenlabs_voice_id") or "21m00Tcm4TlvDq8ikWAM").strip()
    out_dir = Path(agent["workspace_folders"][0]) if agent.get("workspace_folders") else (media_fetcher.DEFAULT_DOWNLOADS_DIR / agent["id"])
    out_dir.mkdir(parents=True, exist_ok=True)
    fname = re.sub(r"[^A-Za-z0-9_.-]", "_", str(args.get("out_file") or f"voice_{int(time.time())}.mp3"))
    if not fname.lower().endswith(".mp3"):
        fname += ".mp3"
    out_path = out_dir / fname
    r = requests.post(
        f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}",
        headers={"xi-api-key": el_key, "Content-Type": "application/json", "Accept": "audio/mpeg"},
        json={"text": text[:4500], "model_id": "eleven_multilingual_v2"},
        timeout=45.0,
    )
    if r.status_code != 200:
        return {"ok": False, "result": f"ElevenLabs HTTP {r.status_code}: {r.text[:200]}"}
    out_path.write_bytes(r.content)
    return {"ok": True, "result": f"ElevenLabs MP3 saved at: {out_path} ({round(len(r.content)/1024, 1)} KB)"}


def _report_to_mehwish(mem, pilot_mgr, task_id: str, agent: dict[str, Any], objective: str, ok: bool, report: str) -> None:
    if pilot_mgr and task_id:
        pilot_mgr.finish_task(
            task_id,
            status="completed" if ok else "failed",
            report=f"[{agent['name']}] {report}",
            verified=ok,
            model=str(agent.get("llm_model") or ""),
        )
    if mem is not None:
        try:
            mem.add_episode(f"agent:{agent['id']}", f"[{agent['name']}] Task: {objective[:120]} -> {report[:260]}")
            mem.log("jinn", f"[Sub-Agent {agent['name']} Report] {report[:1500]}")
        except Exception:
            pass


def run_agent_task(agent_id: str, task_text: str, *, config: dict, mem=None, async_mode: bool = True) -> dict[str, Any]:
    """Assign an autonomous goal to a specific isolated Agent & report back to Mehwish + Monitor."""
    agent = get_agent(agent_id)
    if not agent:
        return {"ok": False, "error": f"Agent '{agent_id}' not found."}
    aid = agent["id"]
    goal = (task_text or "").strip()
    if not goal:
        return {"ok": False, "error": "Task instruction is required."}

    pilot_mgr = policy_mod.get_pilot_manager()
    hud_task = pilot_mgr.create_task(f"[{agent['name']}] {goal}", model=agent.get("llm_model") or "")
    abort_ev = threading.Event()
    _ABORTS[aid] = abort_ev
    run_id = f"run_{secrets.token_hex(4)}"

    with _LOCK:
        st = _init_state(aid)
        st.update({
            "status": "running",
            "runId": run_id,
            "currentTask": goal[:280],
            "workflowName": "Autonomous Agent Task",
            "needsHuman": False,
            "startedAt": time.time(),
            "endedAt": 0.0,
        })
    nodes = [
        {"id": "init", "name": "Prepare Isolated Profile & Proxy", "status": "done", "detail": agent.get("browser", {}).get("proxy") or "Direct PC Network"},
        {"id": "exec", "name": "Execute Task in Agent Workspace", "status": "running", "detail": goal[:120]},
        {"id": "report", "name": "Report Back to Mehwish", "status": "pending", "detail": ""},
    ]
    _set_nodes(aid, nodes)
    _append_log(aid, f"Started autonomous task: {goal[:160]}")

    def _worker() -> dict[str, Any]:
        try:
            llm_client = _agent_llm(config, agent)
            esc_llm = llm_mod.make_escalation_llm(config)
            system_addon = (
                f"You are sub-agent '{agent['name']}' (role: {agent.get('role')}). "
                f"Instructions: {agent.get('instructions') or 'Complete task carefully using agent_web_* tools, workspace folders, and verify results.'} "
                f"Workspace folders: {agent.get('workspace_folders') or []}. Target URLs: {agent.get('target_urls') or []}. "
                "CRITICAL: Never bypass CAPTCHAs or 2FA; if human sign-in or CAPTCHA appears, pause and report PAUSED_NEEDS_HUMAN."
            )
            if hasattr(llm_client, "system_prompt"):
                llm_client.system_prompt = system_addon
            list_fn, disp_fn = _agent_tools_and_dispatch(agent, config, llm_client, task_id=hud_task.id)
            res = agent_mod.run_goal(
                goal,
                config=config,
                llm=llm_client,
                list_tools_fn=list_fn,
                dispatch_fn=disp_fn,
                interactive=False,
                max_steps=20,
                escalate_llm=esc_llm,
                task_id=hud_task.id,
                abort_event=abort_ev,
                pilot_mgr=pilot_mgr,
                progress_cb=lambda s, m: _append_log(aid, f"{s}: {m}"),
            )
            ok = bool(res.get("ok"))
            summary = str(res.get("result") or "Completed.")
            paused = "HUMAN_VERIFICATION_REQUIRED" in summary or "PAUSED_NEEDS_HUMAN" in summary
            _update_node(aid, "exec", "paused" if paused else ("done" if ok else "failed"), summary[:160])
            _update_node(aid, "report", "done", "Reported to Mehwish & HUD")
            with _LOCK:
                st = _STATES.get(aid)
                if st is not None:
                    st["status"] = "cancelled" if abort_ev.is_set() else ("paused_human" if paused else ("completed" if ok else "failed"))
                    st["lastReport"] = summary[:2500]
                    st["needsHuman"] = paused
                    st["endedAt"] = time.time()
            campaign_db.record_run(
                "task",
                aid,
                "ad_hoc_task",
                "",
                goal[:180],
                "paused_human" if paused else ("completed" if ok else "failed"),
                post_id=run_id,
                error="" if ok else summary[:300],
            )
            _report_to_mehwish(mem, pilot_mgr, hud_task.id, agent, goal, ok, summary)
            return {"ok": ok, "agentId": aid, "taskId": hud_task.id, "runId": run_id, "report": summary}
        except Exception as exc:
            msg = f"Agent task error: {exc}"
            campaign_db.record_run("task", aid, "ad_hoc_task", "", goal[:180], "failed", post_id=run_id, error=msg[:300])
            _update_node(aid, "exec", "failed", msg)
            with _LOCK:
                st = _STATES.get(aid)
                if st is not None:
                    st["status"] = "failed"
                    st["lastReport"] = msg
                    st["endedAt"] = time.time()
            _report_to_mehwish(mem, pilot_mgr, hud_task.id, agent, goal, False, msg)
            return {"ok": False, "agentId": aid, "error": msg}

    if async_mode:
        threading.Thread(target=_worker, daemon=True, name=f"agent-{aid}").start()
        return {"ok": True, "started": True, "agentId": aid, "runId": run_id, "taskId": hud_task.id}
    return _worker()


def run_agent_workflow(agent_id: str, workflow: dict[str, Any], *, config: dict, mem=None, async_mode: bool = True) -> dict[str, Any]:
    """Execute a chained n8n-style workflow: Fetch/Download Media -> AI Title/Tags -> Upload/Post -> Report Mehwish."""
    agent = get_agent(agent_id)
    if not agent:
        return {"ok": False, "error": f"Agent '{agent_id}' not found."}
    aid = agent["id"]
    wf = workflow if isinstance(workflow, dict) else {}
    target = str(wf.get("target") or "facebook").strip().lower()
    source = str(wf.get("source") or (agent.get("workspace_folders")[0] if agent.get("workspace_folders") else "")).strip()
    topic = str(wf.get("topic") or wf.get("caption_prompt") or "").strip()
    target_url = str(wf.get("target_url") or (agent.get("target_urls")[0] if agent.get("target_urls") else "")).strip()
    publish = bool(wf.get("publish", False))
    wf_name = str(wf.get("name") or f"{target.title()} Automation Pipeline")

    if not target_url:
        target_url = next((t["default_url"] for t in WORKFLOW_TEMPLATES if t["target"] == target and t["default_url"]), "https://www.facebook.com/")

    pilot_mgr = policy_mod.get_pilot_manager()
    hud_task = pilot_mgr.create_task(f"[{agent['name']}] Workflow: {wf_name}", model=agent.get("llm_model") or "")
    abort_ev = threading.Event()
    _ABORTS[aid] = abort_ev
    run_id = f"wf_{secrets.token_hex(4)}"

    nodes = [
        {"id": "media", "name": "1. Fetch Media / Research Source", "status": "running" if source else "done", "detail": source or (topic or "No local media needed")},
        {"id": "ai", "name": "2. AI Generate Title, Caption & Hashtags", "status": "pending", "detail": ""},
        {"id": "browser", "name": f"3. Open {target.title()} & Upload / Post", "status": "pending", "detail": target_url},
        {"id": "report", "name": "4. Verify & Report to Mehwish", "status": "pending", "detail": ""},
    ]
    with _LOCK:
        st = _init_state(aid)
        st.update({
            "status": "running",
            "runId": run_id,
            "currentTask": wf_name,
            "workflowName": wf_name,
            "needsHuman": False,
            "startedAt": time.time(),
            "endedAt": 0.0,
        })
    _set_nodes(aid, nodes)
    _append_log(aid, f"Workflow '{wf_name}' started (target={target}, publish={publish})")

    def _worker() -> dict[str, Any]:
        try:
            llm_client = _agent_llm(config, agent)
            media_path = ""
            media_name = ""
            source_key = ""

            # Step 1: Fetch media (Local Folder / GDrive / HTTP URL) OR Voiceover if ElevenLabs
            if source:
                pilot_mgr.update_activity(hud_task.id, "Fetching media / downloading source")
                dl = media_fetcher.download_media(source, agent_id=aid, mark_posted=False)
                if not dl.get("ok"):
                    err = str(dl.get("error") or "Media fetch failed")
                    _update_node(aid, "media", "failed", err)
                    with _LOCK:
                        _STATES[aid]["status"] = "failed"
                        _STATES[aid]["lastReport"] = err
                        _STATES[aid]["endedAt"] = time.time()
                    _report_to_mehwish(mem, pilot_mgr, hud_task.id, agent, wf_name, False, err)
                    return {"ok": False, "error": err}
                media_path = str(dl["path"])
                media_name = str(dl.get("filename") or os.path.basename(media_path))
                source_key = str(dl.get("source_key") or "")
                _update_node(aid, "media", "done", f"{media_name} ({dl.get('size_mb', 0)} MB)")
                _append_log(aid, f"Node 1 Done: {media_path}")
            else:
                _update_node(aid, "media", "done", "Text/Research mode")

            if abort_ev.is_set():
                return {"ok": False, "error": "Cancelled"}

            # Step 2: AI Title / Caption / Hashtags (or blog research)
            _update_node(aid, "ai", "running", "Generating title, caption & hashtags...")
            pilot_mgr.update_activity(hud_task.id, "Generating SEO title & hashtags")
            meta = _generate_post_metadata(llm_client, agent, target, media_name, topic)
            _update_node(aid, "ai", "done", meta["title"][:90])
            _append_log(aid, f"Node 2 Done: Title='{meta['title'][:70]}'")

            if target == "elevenlabs":
                _update_node(aid, "browser", "running", "Synthesizing ElevenLabs speech...")
                el = _elevenlabs_generate(agent, {"text": meta["caption"], "out_file": meta["title"][:40]})
                _update_node(aid, "browser", "done" if el.get("ok") else "failed", str(el.get("result") or "")[:140])
                _update_node(aid, "report", "done", "Saved & reported")
                with _LOCK:
                    _STATES[aid]["status"] = "completed" if el.get("ok") else "failed"
                    _STATES[aid]["lastReport"] = str(el.get("result") or "")
                    _STATES[aid]["endedAt"] = time.time()
                _report_to_mehwish(mem, pilot_mgr, hud_task.id, agent, wf_name, bool(el.get("ok")), str(el.get("result") or ""))
                return el

            if abort_ev.is_set():
                return {"ok": False, "error": "Cancelled"}

            # Step 3: Isolated Browser Automation Goal to Open -> Autofill Login -> Upload Media -> Fill Title/Tags -> Draft/Post
            _update_node(aid, "browser", "running", f"Automating {target_url}")
            pilot_mgr.update_activity(hud_task.id, f"Running isolated browser on {target}")
            sub_goal = (
                f"Complete this {target} workflow cleanly:\n"
                f"1. Call agent_web_open(url='{target_url}').\n"
                "2. If a login form appears, call agent_fill_login(). If CAPTCHA, checkpoint, or 2FA challenge appears, STOP immediately and report PAUSED_NEEDS_HUMAN.\n"
                + (
                    f"3. Upload media file '{media_path}' using agent_web_upload (if DOM upload fails use agent_web_vision_click), "
                    "then call agent_web_wait_upload(ready_button='Next') or agent_web_wait_upload(ready_button='Publish') until 100% ready.\n"
                    if media_path
                    else ""
                )
                + f"4. Enter SEO Metadata:\n   Title: {meta.get('title', '')}\n   Tags (CSV): {meta.get('tags_csv', '')}\n   Caption / Description:\n{meta.get('description') or meta.get('caption', '')}\n"
                + (
                    "5. Visually find & click Next/Post/Publish using agent_web_click or agent_web_vision_click ONLY because publish=true was authorized.\n"
                    if publish
                    else "5. Fill everything into the composer/draft/visibility=Private-or-Draft and STOP before clicking final Publish so user can review.\n"
                )
                + "6. Call agent_web_verify_screen(expectation='Verify draft saved or upload/post published cleanly') then finish with full report."
            )
            if hasattr(llm_client, "system_prompt"):
                llm_client.system_prompt = (
                    f"You are sub-agent '{agent['name']}'. Focus only on completing this {target} browser workflow. "
                    "Never bypass CAPTCHAs."
                )
            list_fn, disp_fn = _agent_tools_and_dispatch(agent, config, llm_client, task_id=hud_task.id)
            res = agent_mod.run_goal(
                sub_goal,
                config=config,
                llm=llm_client,
                list_tools_fn=list_fn,
                dispatch_fn=disp_fn,
                interactive=False,
                max_steps=16,
                escalate_llm=llm_mod.make_escalation_llm(config),
                task_id=hud_task.id,
                abort_event=abort_ev,
                pilot_mgr=pilot_mgr,
                progress_cb=lambda s, m: _append_log(aid, f"Browser {s}: {m}"),
            )
            ok = bool(res.get("ok"))
            report = str(res.get("result") or "Workflow finished.")
            paused = "HUMAN_VERIFICATION_REQUIRED" in report or "PAUSED_NEEDS_HUMAN" in report
            if ok and publish and source_key and not paused:
                media_fetcher.mark_media_posted(aid, source_key)
            campaign_db.record_run(
                target,
                aid,
                wf_name,
                media_name,
                str(meta.get("title") or ""),
                "paused_human" if paused else ("completed" if ok else "failed"),
                error="" if ok else report[:300],
            )
            _update_node(aid, "browser", "paused" if paused else ("done" if ok else "failed"), report[:140])
            _update_node(aid, "report", "done", f"Title: {meta['title'][:60]}")
            with _LOCK:
                st = _STATES.get(aid)
                if st is not None:
                    st["status"] = "cancelled" if abort_ev.is_set() else ("paused_human" if paused else ("completed" if ok else "failed"))
                    st["lastReport"] = report[:2500]
                    st["needsHuman"] = paused
                    st["endedAt"] = time.time()
            _report_to_mehwish(mem, pilot_mgr, hud_task.id, agent, wf_name, ok, report)
            return {"ok": ok, "agentId": aid, "runId": run_id, "taskId": hud_task.id, "metadata": meta, "report": report}
        except Exception as exc:
            err = f"Workflow error: {exc}"
            campaign_db.record_run(target, aid, wf_name, "", topic, "failed", error=err)
            _update_node(aid, "browser", "failed", err)
            with _LOCK:
                st = _STATES.get(aid)
                if st is not None:
                    st["status"] = "failed"
                    st["lastReport"] = err
                    st["endedAt"] = time.time()
            _report_to_mehwish(mem, pilot_mgr, hud_task.id, agent, wf_name, False, err)
            return {"ok": False, "error": err}

    if async_mode:
        threading.Thread(target=_worker, daemon=True, name=f"wf-{aid}").start()
        return {"ok": True, "started": True, "agentId": aid, "runId": run_id, "taskId": hud_task.id}
    return _worker()


# ---------------------------------------------------------------------------
# Scheduler Integration (reuses core/scheduler.py SQLite jobs table)
# ---------------------------------------------------------------------------

def _sched_run_task(config: dict, args: dict) -> str:
    aid = str(args.get("agent_id") or "")
    task = str(args.get("task") or "")
    res = run_agent_task(aid, task, config=config, async_mode=False)
    return str(res.get("report") or res.get("error") or res)


def _sched_run_workflow(config: dict, args: dict) -> str:
    aid = str(args.get("agent_id") or "")
    wf = args.get("workflow") if isinstance(args.get("workflow"), dict) else args
    res = run_agent_workflow(aid, wf, config=config, async_mode=False)
    return str(res.get("report") or res.get("error") or res)


def register_agent_scheduler_tasks() -> None:
    from core import scheduler as sched_mod
    sched_mod.register_task("agent.run_task", _sched_run_task)
    sched_mod.register_task("agent.run_workflow", _sched_run_workflow)


def schedule_agent_job(config: dict, agent_id: str, name: str, spec: str, workflow_or_task: dict[str, Any] | str) -> dict[str, Any]:
    register_agent_scheduler_tasks()
    from core import scheduler as sched_mod
    agent = get_agent(agent_id)
    if not agent:
        return {"ok": False, "error": f"Agent '{agent_id}' not found."}
    sched = sched_mod.Scheduler(config or {})
    if isinstance(workflow_or_task, dict):
        msg = sched.schedule(name or f"{agent['name']} Auto", spec, "agent.run_workflow", {"agent_id": agent["id"], "workflow": workflow_or_task})
    else:
        msg = sched.schedule(name or f"{agent['name']} Task", spec, "agent.run_task", {"agent_id": agent["id"], "task": str(workflow_or_task)})
    ok = not msg.startswith(("Ghalat", "Interval", "Task nahi"))
    return {"ok": ok, "message": msg, "jobs": list_agent_jobs(config or {})}


def list_agent_jobs(config: dict) -> list[dict[str, Any]]:
    from core import scheduler as sched_mod
    try:
        conn = sched_mod._connect(config or {})
        rows = conn.execute(
            "SELECT id, name, kind, spec, task, args, enabled, last_run, next_run, last_result FROM jobs ORDER BY id DESC"
        ).fetchall()
        conn.close()
        out = []
        for r in rows:
            try:
                args_obj = json.loads(r["args"] or "{}")
            except Exception:
                args_obj = {}
            out.append({
                "id": r["id"],
                "name": r["name"],
                "spec": r["spec"],
                "task": r["task"],
                "agentId": args_obj.get("agent_id", ""),
                "enabled": bool(r["enabled"]),
                "lastRun": r["last_run"] or "",
                "nextRun": r["next_run"] or "",
                "lastResult": r["last_result"] or "",
            })
        return out
    except Exception:
        return []


def delete_agent_job(config: dict, job_id: int) -> dict[str, Any]:
    from core import scheduler as sched_mod
    msg = sched_mod.Scheduler(config or {}).cancel_job(int(job_id))
    return {"ok": "cancel ho gaya" in msg, "message": msg, "jobs": list_agent_jobs(config or {})}


# ---------------------------------------------------------------------------
# Coordinator Tools Exposed to Mehwish (main.py)
# ---------------------------------------------------------------------------

TOOLS: list[dict[str, Any]] = [
    {
        "name": "list_agents",
        "description": "List all created worker agents, their roles, isolated proxy/UA browser status, and live running tasks.",
        "args": {},
    },
    {
        "name": "create_agent",
        "description": "Create a new isolated worker agent with own browser profile, proxy IP, User-Agent, folders, and role.",
        "args": {"name": "agent name", "role": "e.g. YouTube Uploader", "proxy": "optional http/socks5 proxy", "user_agent": "optional preset win_chrome|mac_safari or string", "workspace_folders": "comma-separated paths", "instructions": "custom rules"},
    },
    {
        "name": "assign_agent_task",
        "description": "Assign an autonomous task to a created worker agent (runs in its own proxy/browser profile and reports back to Mehwish).",
        "args": {"agent_id": "agent id or name", "task": "detailed instruction", "wait": "optional bool true to wait for report, default false background"},
    },
    {
        "name": "run_agent_workflow",
        "description": "Run chained n8n-style workflow on an agent: Local folder/Google Drive -> AI Title/Tags -> Upload to Facebook/YouTube/TikTok/Blog.",
        "args": {"agent_id": "agent id or name", "target": "facebook|youtube|blog|tiktok|elevenlabs", "source": "local folder path or Google Drive/HTTP URL", "topic": "optional topic hint", "publish": "bool true|false default false"},
    },
    {
        "name": "get_agent_report",
        "description": "Inspect live workflow steps, URL, logs, and final output report from any sub-agent.",
        "args": {"agent_id": "agent id or name"},
    },
    {
        "name": "download_media",
        "description": "Download a video/image from Google Drive file/folder link or pick next unposted file from a local folder.",
        "args": {"source": "Google Drive link, HTTP URL, or local folder path", "agent_id": "optional agent id"},
    },
    {
        "name": "schedule_agent_job",
        "description": "Schedule recurring agent task/workflow (e.g. '1h', '6h', 'daily@09:00').",
        "args": {"agent_id": "agent id or name", "name": "job label", "spec": "e.g. 1h or daily@09:00", "target": "optional facebook|youtube|blog|tiktok|custom", "source": "optional folder or GDrive URL", "task": "task instruction if custom"},
    },
    {
        "name": "meta_manage_pages",
        "description": "List Meta/Facebook Pages, import all pages from User Token (/me/accounts), check token health, or fetch Page Insights.",
        "args": {"action": "list|import_token|health|insights|oauth_url", "user_token": "optional FB user access token", "page_id": "optional specific page id"},
    },
    {
        "name": "meta_bulk_publish",
        "description": "Publish or schedule text, photo, video, or Reel with unique AI SEO + spintax across single or multiple Facebook Pages via official Meta Graph API.",
        "args": {"page_ids": "comma-separated page ids or 'all'", "topic": "topic/caption", "media_source": "local file, folder, Google Drive, or https URL", "publish": "bool true|false default false", "stagger_minutes": "optional int minutes between scheduled pages"},
    },
    {
        "name": "generate_seo_pack",
        "description": "Research live YouTube/Google Suggest keywords and generate SEO title, A/B titles, hook, description, tags CSV & hashtags.",
        "args": {"topic": "video or post topic", "platform": "youtube|tiktok|facebook|blog", "niche": "optional niche", "language": "optional en|ur|roman_ur"},
    },
    {
        "name": "bulk_import_agents",
        "description": "Bulk create isolated agents with proxies & DPAPI logins from CSV lines, BA Facebook Studio, or ixBrowser Local API V2.",
        "args": {"source": "text|ba_studio|ixbrowser", "platform": "gmail|tiktok|youtube|facebook|blog", "raw_lines": "optional email,pass,proxy,totp lines", "workspace_folder": "optional shared media folder"},
    },
    {
        "name": "bulk_run_campaign",
        "description": "Launch staggered bulk YouTube/TikTok/Facebook/Gmail/Blog upload & SEO automation across multiple selected or all agents.",
        "args": {"agent_ids": "comma-separated ids/names or 'all'", "platform": "youtube|tiktok|facebook|gmail|blog", "source": "folder or Google Drive URL", "topic": "topic/niche prompt", "pacing_sec": "delay sec between agents default 12", "publish": "bool true|false default false"},
    },
    {
        "name": "adb_control",
        "description": "Control connected Android phones or emulators (LDPlayer/BlueStacks/AVD) via ADB for safe mobile TikTok/Facebook automation.",
        "args": {"action": "list|screen|tap|swipe|text|home|back|launch_facebook|launch_tiktok|launch_youtube", "serial": "optional device serial", "x": "optional x", "y": "optional y", "text": "optional text"},
    },
    {
        "name": "list_agency_presets",
        "description": "List specialized agency worker blueprints across research, QA, security, SEO, CRO marketing, diagrams, PC ops, and intelligence.",
        "args": {},
    },
    {
        "name": "spawn_agency_agent",
        "description": "Create and save a specialized isolated worker agent from an agency preset (e.g. 'seo_strategist', 'security_auditor', 'evidence_qa', 'research_synthesist').",
        "args": {"preset_id": "preset key", "name": "optional custom agent name"},
    },
]

TOOL_NAMES = {t["name"] for t in TOOLS}


def list_tools() -> list[dict[str, Any]]:
    return list(TOOLS)


def dispatch(name: str, args: dict[str, Any] | None = None, *, config: dict | None = None, mem=None) -> dict[str, Any]:
    a = args if isinstance(args, dict) else {}
    cfg = config or {}
    if name == "list_agents":
        data = list_agents(cfg)
        summary = [{"id": x["id"], "name": x["name"], "role": x["role"], "status": x["runtime"].get("status"), "proxy": bool(x["browser"].get("proxy")), "lastUrl": x["runtime"].get("lastUrl")} for x in data["agents"]]
        return {"ok": True, "result": json.dumps({"agents": summary, "scheduled": len(data["scheduledJobs"])}, ensure_ascii=False)}
    if name == "create_agent":
        res = create_or_update_agent(a)
        return {"ok": bool(res.get("ok")), "result": json.dumps(res, ensure_ascii=False)}
    if name == "assign_agent_task":
        wait = str(a.get("wait") or "").lower() in ("true", "1", "yes")
        res = run_agent_task(str(a.get("agent_id") or ""), str(a.get("task") or ""), config=cfg, mem=mem, async_mode=not wait)
        return {"ok": bool(res.get("ok")), "result": json.dumps(res, ensure_ascii=False)}
    if name == "run_agent_workflow":
        wf = {
            "target": a.get("target") or "facebook",
            "source": a.get("source") or "",
            "topic": a.get("topic") or "",
            "target_url": a.get("target_url") or "",
            "publish": str(a.get("publish") or "").lower() in ("true", "1", "yes"),
        }
        res = run_agent_workflow(str(a.get("agent_id") or ""), wf, config=cfg, mem=mem, async_mode=True)
        return {"ok": bool(res.get("ok")), "result": json.dumps(res, ensure_ascii=False)}
    if name == "get_agent_report":
        ag = get_agent(str(a.get("agent_id") or ""))
        if not ag:
            return {"ok": False, "result": "Agent not found."}
        st = _init_state(ag["id"])
        frame = browser_pool.get_live_frame(ag, force_refresh=False)
        return {"ok": True, "result": json.dumps({"agent": ag["name"], "state": st, "url": frame.get("url"), "hasCaptcha": frame.get("hasCaptcha")}, ensure_ascii=False)}
    if name == "download_media":
        res = media_fetcher.download_media(str(a.get("source") or ""), agent_id=str(a.get("agent_id") or ""))
        return {"ok": bool(res.get("ok")), "result": json.dumps(res, ensure_ascii=False)}
    if name == "schedule_agent_job":
        if a.get("target") and a.get("target") != "custom":
            wf = {"target": a.get("target"), "source": a.get("source") or "", "topic": a.get("topic") or "", "publish": str(a.get("publish") or "").lower() in ("true", "1", "yes")}
            res = schedule_agent_job(cfg, str(a.get("agent_id") or ""), str(a.get("name") or ""), str(a.get("spec") or "1h"), wf)
        else:
            res = schedule_agent_job(cfg, str(a.get("agent_id") or ""), str(a.get("name") or ""), str(a.get("spec") or "1h"), str(a.get("task") or ""))
        return {"ok": bool(res.get("ok")), "result": json.dumps(res, ensure_ascii=False)}
    if name == "meta_manage_pages":
        act = str(a.get("action") or "list").strip().lower()
        if act == "import_token":
            res = meta_hub.import_user_token(str(a.get("user_token") or ""))
        elif act == "health":
            res = meta_hub.check_page_health(str(a.get("page_id") or ""))
        elif act == "insights":
            res = meta_hub.fetch_page_insights(str(a.get("page_id") or ""))
        elif act == "oauth_url":
            res = meta_hub.build_oauth_url()
        else:
            res = meta_hub.list_pages()
        return {"ok": bool(res.get("ok")), "result": json.dumps(res, ensure_ascii=False)}
    if name == "meta_bulk_publish":
        raw_pids = a.get("page_ids") or ["all"]
        pids = [x.strip() for x in str(raw_pids).split(",") if x.strip()] if not isinstance(raw_pids, list) else raw_pids
        pub_flag = str(a.get("publish") or "").lower() in ("true", "1", "yes")
        llm_cli = None
        if cfg:
            try:
                llm_cli = llm_mod.make_llm(cfg)
            except Exception:
                llm_cli = None
        res = meta_hub.bulk_publish(
            pids,
            media_source=str(a.get("media_source") or ""),
            topic=str(a.get("topic") or ""),
            base_caption=str(a.get("caption") or a.get("topic") or ""),
            stagger_minutes=int(a.get("stagger_minutes") or 0),
            publish=pub_flag,
            llm=llm_cli,
        )
        return {"ok": bool(res.get("ok")), "result": json.dumps(res, ensure_ascii=False)}
    if name == "generate_seo_pack":
        llm_cli = None
        try:
            llm_cli = llm_mod.make_llm(cfg) if cfg else None
        except Exception:
            llm_cli = None
        res = seo_engine.generate_seo_pack(
            topic=str(a.get("topic") or ""),
            platform=str(a.get("platform") or "youtube"),
            niche=str(a.get("niche") or ""),
            language=str(a.get("language") or "en"),
            llm=llm_cli,
        )
        return {"ok": True, "result": json.dumps(res, ensure_ascii=False)}
    if name == "bulk_import_agents":
        src = str(a.get("source") or "text").strip().lower()
        plat = str(a.get("platform") or "gmail").strip().lower()
        fld = str(a.get("workspace_folder") or "").strip()
        if src == "ba_studio":
            res = ix_and_adb.bulk_import_ba_studio(platform=plat, workspace_folder=fld)
        elif src == "ixbrowser":
            res = ix_and_adb.import_ixbrowser_profiles(platform=plat, workspace_folder=fld)
        else:
            res = ix_and_adb.bulk_import_text(str(a.get("raw_lines") or ""), platform=plat, workspace_folder=fld)
        return {"ok": bool(res.get("ok")), "result": json.dumps(res, ensure_ascii=False)}
    if name == "bulk_run_campaign":
        raw_ids = a.get("agent_ids") or ["all"]
        ids = [x.strip() for x in str(raw_ids).split(",") if x.strip()] if not isinstance(raw_ids, list) else raw_ids
        pub_flag = str(a.get("publish") or "").lower() in ("true", "1", "yes")
        res = ix_and_adb.bulk_run_campaign(
            ids,
            platform=str(a.get("platform") or "youtube"),
            source=str(a.get("source") or ""),
            topic=str(a.get("topic") or ""),
            publish=pub_flag,
            pacing_sec=float(a.get("pacing_sec") or 12.0),
            config=cfg,
            mem=mem,
        )
        return {"ok": bool(res.get("ok")), "result": json.dumps(res, ensure_ascii=False)}
    if name == "adb_control":
        res = ix_and_adb.adb_action(
            str(a.get("action") or "list"),
            serial=str(a.get("serial") or ""),
            x=int(a.get("x") or 0),
            y=int(a.get("y") or 0),
            text=str(a.get("text") or ""),
            package=str(a.get("package") or ""),
        )
        return {"ok": bool(res.get("ok")), "result": json.dumps(res, ensure_ascii=False)}
    if name == "list_agency_presets":
        return {"ok": True, "result": json.dumps(list_agency_presets(), ensure_ascii=False)}
    if name == "spawn_agency_agent":
        res = create_agent_from_preset(str(a.get("preset_id") or ""), name=a.get("name"))
        return {"ok": bool(res.get("ok")), "result": json.dumps(res, ensure_ascii=False)}
    return {"ok": False, "result": f"Unknown agent studio tool: {name}"}
