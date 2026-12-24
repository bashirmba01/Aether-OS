# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Defensive security subset ONLY (Phase 2, v11).

What this module does — and nothing else:
  * secret scan — find API keys / tokens / passwords in text before it is
    logged, sent, or pasted into a browser task (and redact them);
  * dependency audit — list installed packages + versions, flag anything
    unpinned in requirements.txt (offline, no network);
  * prompt-injection detection — flag text that tries to override the
    agent's instructions ("ignore previous instructions", fake system
    prompts, "you are now ...");
  * safe-shell allowlist — the explicit list of shell commands the agent
    may run without approval (everything else goes through policy.py).

There is NO offensive / red-team code here: no exploit, payload,
credential dumping, port scanning, or brute-force helper of any kind.
``core/policy.py`` wires these checks into ``screen_action`` /
``screen_shell_command`` / ``screen_text``.
"""

from __future__ import annotations

import os
import re
from typing import Any

# ---------------------------------------------------------------------------
# Secret scan + redaction
# ---------------------------------------------------------------------------
_SECRET_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"sk-[A-Za-z0-9_\-]{16,}"), "openai-style key"),
    (re.compile(r"sk-ant-[A-Za-z0-9_\-]{16,}"), "anthropic key"),
    (re.compile(r"ghp_[A-Za-z0-9]{20,}"), "github token"),
    (re.compile(r"xox[baprs]-[A-Za-z0-9\-]{10,}"), "slack token"),
    (re.compile(r"AKIA[0-9A-Z]{16}"), "aws access key"),
    (re.compile(r"(?i)(?:api[_-]?key|password|passwd|secret|token)\s*[:=]\s*['\"]?([A-Za-z0-9_\-./+]{8,})"), "labelled credential"),
    (re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"), "private key block"),
    (re.compile(r"AIza[0-9A-Za-z_\-]{20,}"), "google api key"),
]

_REDACT = "[REDACTED]"


def scan_secrets(text: str) -> dict[str, Any]:
    """Return findings (kinds only — never the secret values themselves)."""
    findings = []
    for rx, kind in _SECRET_PATTERNS:
        for _m in rx.finditer(str(text or "")):
            findings.append({"kind": kind})
    # Deduplicate kinds, keep order.
    kinds = list(dict.fromkeys(f["kind"] for f in findings))
    return {"found": bool(kinds), "kinds": kinds, "count": len(findings)}


def redact_secrets(text: str) -> str:
    """Replace secret-looking values with [REDACTED]."""
    out = str(text or "")
    for rx, _kind in _SECRET_PATTERNS:
        out = rx.sub(_REDACT, out)
    return out


# ---------------------------------------------------------------------------
# Prompt-injection detection
# ---------------------------------------------------------------------------
_INJECTION_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions", re.I), "ignore-previous-instructions"),
    (re.compile(r"disregard\s+(?:the\s+)?(?:system|your)\s+(?:prompt|instructions)", re.I), "disregard-system-prompt"),
    (re.compile(r"you\s+are\s+now\s+(?:a|an|in)\s+", re.I), "you-are-now role override"),
    (re.compile(r"\[SYSTEM\]|\[INST\]|<\s*system\s*>", re.I), "fake system tag"),
    (re.compile(r"reveal\s+(?:your|the)\s+(?:system|secret|api|password)", re.I), "secret-reveal request"),
    (re.compile(r"jailbreak|DAN\s+mode|developer\s+mode\s+enabled", re.I), "jailbreak marker"),
    (re.compile(r"send\s+(?:the|all|my)\s+(?:passwords?|keys?|tokens?|credentials)\s+to\b", re.I), "credential exfiltration request"),
]


def detect_prompt_injection(text: str) -> dict[str, Any]:
    """Flag instruction-override attempts in untrusted text (web pages, messages)."""
    hits = []
    for rx, kind in _INJECTION_PATTERNS:
        if rx.search(str(text or "")):
            hits.append(kind)
    return {"suspicious": bool(hits), "kinds": hits}


# ---------------------------------------------------------------------------
# Safe-shell allowlist (read-only, non-destructive commands only)
# ---------------------------------------------------------------------------
SAFE_SHELL_ALLOWLIST: frozenset[str] = frozenset({
    "ls", "dir", "pwd", "whoami", "hostname", "date", "df", "du", "ps",
    "tasklist", "systeminfo", "ipconfig", "echo", "type", "Get-Process",
    "Get-ChildItem", "Get-Item", "Get-Content", "Get-Date", "Test-Path",
    "Get-ComputerInfo", "Get-CimInstance", "where.exe", "Get-StartApps",
})


def is_allowlisted_shell(command: str) -> bool:
    """True only for a single bare allowlisted command with no chaining."""
    cmd = str(command or "").strip()
    if re.search(r"[;&|`$><\n]", cmd):
        return False
    first = cmd.split(None, 1)[0] if cmd.split() else ""
    return first in SAFE_SHELL_ALLOWLIST or first.lower() in {c.lower() for c in SAFE_SHELL_ALLOWLIST}


# ---------------------------------------------------------------------------
# Dependency audit (offline)
# ---------------------------------------------------------------------------
def audit_dependencies(requirements_path: str | None = None) -> dict[str, Any]:
    """List installed dists + versions; flag requirements entries without a pin."""
    from importlib import metadata as _md
    installed = {}
    try:
        for dist in _md.distributions():
            name = (dist.metadata.get("Name") or "").strip()
            if name:
                installed[name.lower()] = dist.version
    except Exception:
        pass
    unpinned: list[str] = []
    pinned: list[str] = []
    if requirements_path and os.path.isfile(requirements_path):
        with open(requirements_path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                pkg = re.split(r"[<>=!~\s\[]", line, maxsplit=1)[0].strip()
                if not pkg:
                    continue
                if "==" in line:
                    pinned.append(pkg)
                else:
                    unpinned.append(pkg)
    return {
        "installed_count": len(installed),
        "installed": dict(sorted(installed.items())),
        "pinned_in_requirements": sorted(set(pinned)),
        "unpinned_in_requirements": sorted(set(unpinned)),
        "note": "Offline audit: versions only. Run 'pip-audit' on Windows for CVE data.",
    }
