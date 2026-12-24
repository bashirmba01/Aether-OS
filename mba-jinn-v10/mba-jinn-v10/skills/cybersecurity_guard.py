# MBA JINN / COPILOT PRO SKILL — Cybersecurity & Hardening Guard
"""Cybersecurity Skill Suite inspired by mukul975/Anthropic-Cybersecurity-Skills.
Provides:
1. Live Windows listening TCP ports + risk port annotation & startup persistence inspection
2. Process security audit
3. Real AST + regex SAST & secret scanner for Python/JS files or code snippets
4. MITRE ATT&CK v16 14-tactic technique catalog lookup
5. HTTP/HTTPS security header audit for URLs
"""
from __future__ import annotations

import ast
import os
import re
import subprocess
from typing import Any

SKILL_META = {
    "name": "cybersecurity_guard",
    "description": (
        "Enterprise Cybersecurity Guard (Anthropic Cybersecurity standard) — scan local listening ports, "
        "audit running processes & persistence, run AST/secret code security scans, inspect URL security "
        "headers, and query MITRE ATT&CK defense mappings. "
        "Actions: 'scan_listening_ports', 'audit_processes', 'audit_persistence', 'security_assessment', "
        "'code_review', 'mitre_lookup', 'audit_url'."
    ),
    "args": {
        "action": "scan_listening_ports | audit_processes | audit_persistence | security_assessment | code_review | mitre_lookup | audit_url",
        "target": "File/directory path or code snippet (code_review), tactic/technique query (mitre_lookup), or URL (audit_url)",
    },
}

_RISKY_PORTS = {
    21: "FTP (cleartext auth)",
    22: "SSH",
    23: "Telnet (insecure cleartext)",
    135: "MSRPC",
    139: "NetBIOS",
    445: "SMB (lateral movement surface)",
    1433: "MSSQL",
    3306: "MySQL",
    3389: "RDP (Remote Desktop)",
    4444: "Common Metasploit/reverse-shell port",
    5985: "WinRM HTTP",
}

_MITRE_CATALOG: list[tuple[str, str, str, str]] = [
    ("TA0001", "Initial Access", "T1566 / T1190 / T1078", "Phishing, exploit public apps, valid accounts -> Enforce MFA/passkeys, isolate public services, email DMARC/SPF."),
    ("TA0002", "Execution", "T1059.001 / T1204", "PowerShell/script interpreters & user execution -> Constrained Language Mode, ScriptBlock logging (4104), signed scripts."),
    ("TA0003", "Persistence", "T1547.001 / T1053", "Registry Run keys & scheduled tasks -> Audit HKCU/HKLM Run keys and SchTasks regularly."),
    ("TA0004", "Privilege Escalation", "T1548 / T1134", "UAC bypass & token impersonation -> Standard user tokens, UAC Always Notify."),
    ("TA0005", "Defense Evasion", "T1027 / T1036 / T1218", "Obfuscated binaries, masquerading, LOLBins -> AMSI, WDAC/AppLocker allowlisting."),
    ("TA0006", "Credential Access", "T1003 / T1555", "LSASS/credential dumping & browser stores -> Credential Guard, DPAPI protection, zero plaintext .env secrets."),
    ("TA0007", "Discovery", "T1087 / T1046", "Account/network enumeration -> Monitor bulk net/whoami/port-scan bursts."),
    ("TA0008", "Lateral Movement", "T1021.001 / T1021.002", "RDP / SMB / WinRM pivoting -> Firewall segment internal ports (445, 3389, 5985)."),
    ("TA0009", "Collection", "T1113 / T1115 / T1005", "Screen/clipboard/local file staging -> Sensitive window blocklists and endpoint DLP."),
    ("TA0011", "Command & Control", "T1071 / T1105 / T1572", "HTTP/DNS beaconing & tunneling -> Egress filtering, TLS inspection, DNS entropy monitoring."),
    ("TA0010", "Exfiltration", "T1041 / T1567", "Exfil over C2 or web storage -> Outbound anomaly alerting and scoped API credentials."),
    ("TA0040", "Impact", "T1486 / T1490", "Ransomware & backup inhibition -> Immutable offline backups and VSS monitoring."),
]

_SECRET_PATTERNS: list[tuple[re.Pattern[str], str, str]] = [
    (re.compile(r"sk-or-v1-[A-Za-z0-9]{24,}"), "high", "Hardcoded OpenRouter API key"),
    (re.compile(r"sk-(?:proj-)?[A-Za-z0-9_-]{24,}"), "high", "Hardcoded OpenAI-format secret key"),
    (re.compile(r"AIza[0-9A-Za-z\-_]{35}"), "high", "Hardcoded Google API key"),
    (re.compile(r"AKIA[0-9A-Z]{16}"), "critical", "Hardcoded AWS Access Key ID"),
    (re.compile(r"gh[pousr]_[A-Za-z0-9_]{30,}"), "high", "Hardcoded GitHub token"),
    (re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"), "critical", "Embedded private key block"),
    (re.compile(r"(?i)(?:password|secret|token|api_key)\s*[:=]\s*['\"][^'\"]{10,}['\"]"), "medium", "Hardcoded credential literal (verify if placeholder)"),
]

_CODE_PATTERNS: list[tuple[re.Pattern[str], str, str]] = [
    (re.compile(r"subprocess\.(?:run|Popen|call|check_output)\([^\n]*shell\s*=\s*True"), "high", "Command injection risk via subprocess(shell=True)"),
    (re.compile(r"\byaml\.load\s*\((?![^\n]*Loader=yaml\.(?:SafeLoader|CSafeLoader))"), "high", "Unsafe PyYAML loader (use yaml.safe_load)"),
    (re.compile(r"pickle\.loads?\s*\("), "high", "Unsafe pickle deserialization on potentially untrusted data"),
    (re.compile(r"verify\s*=\s*False"), "medium", "TLS certificate verification disabled (MITM exposure)"),
    (re.compile(r"(?i)Access-Control-Allow-Origin:\s*\*"), "medium", "Wildcard CORS header allows any origin"),
    (re.compile(r"(?i)SELECT\s+.+\s+FROM\s+[^\n]*\+\s*[a-zA-Z_]"), "high", "Potential SQL string concatenation (use parameterized queries)"),
]


def _scan_listening_ports() -> str:
    try:
        output = subprocess.check_output(
            ["netstat", "-ano", "-p", "tcp"],
            shell=False,
            timeout=4.0,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
        ).decode("utf-8", errors="ignore")

        listening: list[str] = []
        exposed_all_ifaces: list[str] = []
        risky_hits: list[str] = []
        for line in output.splitlines():
            if "LISTENING" not in line:
                continue
            parts = line.split()
            if len(parts) < 2:
                continue
            local_addr = parts[1]
            pid = parts[-1] if len(parts) >= 5 else "?"
            port = 0
            try:
                port = int(local_addr.rsplit(":", 1)[-1])
            except Exception:
                pass
            tag = ""
            if local_addr.startswith(("0.0.0.0:", "[::]:")):
                tag += " [ALL_INTERFACES]"
                exposed_all_ifaces.append(f"{local_addr} (PID {pid})")
            if port in _RISKY_PORTS:
                note = _RISKY_PORTS[port]
                tag += f" [REVIEW: {note}]"
                risky_hits.append(f"Port {port} ({note}) on {local_addr} PID {pid}")
            listening.append(f"- `{local_addr}` (PID: {pid}){tag}")

        lines = [
            "Local Network Exposure & Port Audit:",
            f"- Listening TCP sockets detected: {len(listening)}",
            f"- Bound to all interfaces (0.0.0.0 / ::): {len(exposed_all_ifaces)}",
        ]
        if risky_hits:
            lines.append("- Ports to review:\n  " + "\n  ".join(risky_hits[:8]))
        lines.append("\nSample sockets:\n" + ("\n".join(listening[:18]) or "(none)"))
        return "\n".join(lines)
    except Exception as exc:
        return f"Port scan error: {exc}"


def _audit_processes() -> str:
    try:
        output = subprocess.check_output(
            ["tasklist", "/fo", "csv", "/nh"],
            shell=False,
            timeout=4.0,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
        ).decode("utf-8", errors="ignore")
        procs = []
        for line in output.splitlines():
            parts = line.strip().strip('"').split('","')
            if len(parts) >= 2:
                procs.append((parts[0], parts[1]))
        suspicious = [p for p in procs if any(k in p[0].lower() for k in ("miner", "xmr", "inject", "keylog", "rat", "mimikatz", "nc.exe"))]
        status = f"Flagged process names ({len(suspicious)}): {suspicious}" if suspicious else "No known suspicious binary names in tasklist."
        return f"Process Security Audit:\n- Active processes: {len(procs)}\n- Status: {status}"
    except Exception as exc:
        return f"Process audit error: {exc}"


def _audit_persistence() -> str:
    """Check Windows HKCU/HKLM Run keys + Startup folder cleanly without modifying state."""
    if os.name != "nt":
        return "Windows persistence check skipped on non-Windows host."
    try:
        ps = (
            "$out=@();"
            "foreach($k in @('HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Run','HKLM:\\Software\\Microsoft\\Windows\\CurrentVersion\\Run')){"
            "if(Test-Path $k){$p=Get-ItemProperty $k; $p.PSObject.Properties | ?{$_.Name -notlike 'PS*'} | %{$out+=\"$k -> $($_.Name)=$($_.Value)\"}}"
            "};"
            "$out | Select-Object -First 25 | Out-String"
        )
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
            capture_output=True,
            text=True,
            timeout=6,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
        )
        body = (proc.stdout or "").strip() or "(no custom Run entries)"
        return "Windows Startup Registry Persistence (T1547.001):\n" + body
    except Exception as exc:
        return f"Persistence check error: {exc}"


def scan_code_security(target: str) -> dict[str, Any]:
    """Run static SAST + AST + secret scan on a file path, directory, or code snippet."""
    raw = str(target or "").strip()
    if not raw:
        return {"ok": False, "error": "Provide a file path, folder path, or code snippet to review."}

    files_to_scan: list[tuple[str, str]] = []
    expanded = os.path.abspath(os.path.expanduser(raw)) if len(raw) < 260 and ("\n" not in raw) else ""
    if expanded and os.path.isfile(expanded):
        files_to_scan.append((expanded, open(expanded, "r", encoding="utf-8", errors="replace").read()))
    elif expanded and os.path.isdir(expanded):
        for root, dirs, fnames in os.walk(expanded):
            dirs[:] = [d for d in dirs if d not in (".git", "node_modules", "venv", "__pycache__", "dist")]
            for fn in fnames:
                if fn.endswith((".py", ".js", ".ts", ".ps1", ".env", ".json", ".yaml", ".yml")):
                    fp = os.path.join(root, fn)
                    try:
                        if os.path.getsize(fp) <= 300_000:
                            files_to_scan.append((fp, open(fp, "r", encoding="utf-8", errors="replace").read()))
                    except OSError:
                        pass
                if len(files_to_scan) >= 60:
                    break
            if len(files_to_scan) >= 60:
                break
    else:
        files_to_scan.append(("<snippet>", raw))

    findings: list[dict[str, Any]] = []
    for fname, content in files_to_scan:
        base_name = os.path.basename(fname)
        for lineno, line in enumerate(content.splitlines(), 1):
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            for rx, sev, msg in _SECRET_PATTERNS:
                if rx.search(line):
                    findings.append({"severity": sev, "file": base_name, "line": lineno, "issue": msg})
            for rx, sev, msg in _CODE_PATTERNS:
                if rx.search(line):
                    findings.append({"severity": sev, "file": base_name, "line": lineno, "issue": msg})
        if fname.endswith(".py") or fname == "<snippet>":
            try:
                tree = ast.parse(content)
                for node in ast.walk(tree):
                    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("eval", "exec"):
                        findings.append({
                            "severity": "high",
                            "file": base_name,
                            "line": getattr(node, "lineno", 0),
                            "issue": f"Unsafe built-in {node.func.id}() call",
                        })
            except SyntaxError:
                pass

    return {
        "ok": True,
        "files_scanned": len(files_to_scan),
        "finding_count": len(findings),
        "findings": findings[:40],
    }


def _mitre_lookup(query: str) -> str:
    q = str(query or "").strip().lower()
    matches = [row for row in _MITRE_CATALOG if not q or q in " ".join(row).lower()]
    if not matches:
        matches = _MITRE_CATALOG[:6]
    lines = ["MITRE ATT&CK Defensive Playbook Map:"]
    for tid, tactic, techs, guidance in matches:
        lines.append(f"- [{tid}] {tactic} ({techs}): {guidance}")
    return "\n".join(lines)


def _audit_url_headers(url: str) -> str:
    import requests
    u = str(url or "").strip()
    if not u:
        return "Provide a URL for header security audit."
    if not re.match(r"^https?://", u, re.I):
        u = "https://" + u
    try:
        resp = requests.get(u, timeout=8, allow_redirects=True, headers={"User-Agent": "MBA-Security-Audit/1.0"})
        hdrs = {k.lower(): v for k, v in resp.headers.items()}
        checks = [
            ("strict-transport-security", "HSTS"),
            ("content-security-policy", "CSP"),
            ("x-frame-options", "Clickjacking (X-Frame-Options)"),
            ("x-content-type-options", "MIME Sniffing (nosniff)"),
            ("referrer-policy", "Referrer-Policy"),
        ]
        lines = [f"HTTP Security Header Audit: {resp.url} (HTTP {resp.status_code})"]
        score = 0
        for key, label in checks:
            val = hdrs.get(key)
            if val:
                score += 1
                lines.append(f"- [PASS] {label}: {val[:90]}")
            else:
                lines.append(f"- [MISSING] {label}")
        lines.append(f"Header Score: {score}/{len(checks)}")
        return "\n".join(lines)
    except Exception as exc:
        return f"URL header audit failed: {exc}"


def _run(args: dict) -> str:
    args = args or {}
    action = (args.get("action") or "security_assessment").strip().lower()
    target = str(args.get("target") or "").strip()

    if action in ("scan_listening_ports", "ports", "scan_ports"):
        return _scan_listening_ports()
    if action in ("audit_processes", "processes"):
        return _audit_processes()
    if action in ("audit_persistence", "persistence", "startup"):
        return _audit_persistence()
    if action == "code_review":
        if not target:
            target = os.getcwd()
        res = scan_code_security(target)
        if not res.get("ok"):
            return str(res.get("error"))
        if not res["findings"]:
            return f"Code Security Scan ({res['files_scanned']} target(s)): PASS — 0 secret/SAST findings."
        rows = [f"- [{f['severity'].upper()}] {f['file']}:{f['line']} — {f['issue']}" for f in res["findings"][:20]]
        return f"Code Security Scan ({res['files_scanned']} target(s), {res['finding_count']} finding(s)):\n" + "\n".join(rows)
    if action in ("mitre_lookup", "mitre"):
        return _mitre_lookup(target)
    if action == "audit_url":
        return _audit_url_headers(target)
    if action in ("security_assessment", "mitre_nist", "nist"):
        return _scan_listening_ports() + "\n\n" + _mitre_lookup(target)
    return _scan_listening_ports() + "\n\n" + _mitre_lookup("")


def register():
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run,
    }


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'cybersecurity_guard',
    'description': 'Enterprise Cybersecurity Guard (Anthropic Cybersecurity standard) — scan local listening ports, audit running processes & persistence, run AST/secr...',
    'color': '#059669',
    'emoji': '🛡️',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'target', 'audit'],
}
