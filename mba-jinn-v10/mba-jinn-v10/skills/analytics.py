# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Phase 2 (v11) skill — agency-agents format (SKILL_FRONTMATTER + companion .md).
Offline-first: no live API calls unless a credential/client is explicitly configured.
"""

from __future__ import annotations

import json
import re

SKILL_META = {
    "name": 'analytics',
    "description": 'Funnel math from supplied numbers: conversion rates, drop-off, and what to fix first.',
    "args": {'action': 'funnel | trend | summary', 'visitors': 'Visitors (number)', 'signups': 'Signups (number)', 'paying': 'Paying customers (number)', 'metric': 'Metric name (trend)', 'current': 'Current value (trend)', 'previous': 'Previous value (trend)', 'metrics': 'JSON object of metric -> number (summary)', 'previous_metrics': 'JSON object of metric -> number, previous period (summary)'},
}

def _funnel(v, s, p):
    def _n(x):
        try:
            return float(str(x).replace(",", ""))
        except Exception:
            return 0.0
    v, s, p = _n(v), _n(s), _n(p)
    if v <= 0:
        return "Pass visitors, signups and paying as numbers."
    vs = (s / v * 100) if v else 0.0
    sp = (p / s * 100) if s else 0.0
    vp = (p / v * 100) if v else 0.0
    worst = "visitor->signup" if vs <= sp else "signup->paying"
    return "\n".join([f"Visitors {v:g} -> signups {s:g} ({vs:.1f}%) -> paying {p:g} ({sp:.1f}% of signups, {vp:.2f}% overall)",
                       f"Biggest leak: {worst}. Fix that step first — one change, then re-measure."])

def _trend(metric, current, previous):
    """Period-over-period change for one supplied metric, in plain English."""
    def _n(x):
        try:
            return float(str(x).replace(",", ""))
        except Exception:
            return None
    cur, prev = _n(current), _n(previous)
    if cur is None or prev is None:
        return "Pass metric=, current= and previous= as numbers."
    change = cur - prev
    pct = (change / prev * 100) if prev else 0.0
    direction = "up" if change > 0 else ("down" if change < 0 else "flat")
    return (f"{metric or 'Metric'}: {prev:g} -> {cur:g} ({change:+g}, {pct:+.1f}%) — {direction}. "
            "Figures are from the numbers you supplied; no live data was fetched.")


def _summary(metrics, previous_metrics):
    """Plain-English summary of a supplied metrics dict (+ optional previous period)."""
    def _parse(raw):
        if isinstance(raw, dict):
            return raw
        try:
            parsed = json.loads(str(raw or "{}"))
            return parsed if isinstance(parsed, dict) else {}
        except Exception:
            return {}
    cur = {k: float(str(v).replace(",", "")) for k, v in _parse(metrics).items()
           if _is_num(v)}
    if not cur:
        return "Pass metrics= as a JSON object of metric -> number."
    prev = {k: float(str(v).replace(",", "")) for k, v in _parse(previous_metrics).items()
            if _is_num(v)}
    lines = ["Analytics summary (from the numbers you supplied — no live data fetched):"]
    for k, v in sorted(cur.items(), key=lambda kv: -abs(kv[1])):
        if k in prev and prev[k]:
            pct = (v - prev[k]) / prev[k] * 100
            lines.append(f"  - {k}: {v:g} ({pct:+.1f}% vs previous {prev[k]:g})")
        else:
            lines.append(f"  - {k}: {v:g}")
    if prev:
        movers = [(k, (cur[k] - prev[k]) / prev[k] * 100)
                  for k in cur if k in prev and prev[k]]
        if movers:
            biggest = max(movers, key=lambda kv: abs(kv[1]))
            lines.append(f"Biggest mover: {biggest[0]} ({biggest[1]:+.1f}%). "
                         "Look at what changed for that metric first.")
    return "\n".join(lines)


def _is_num(x):
    try:
        float(str(x).replace(",", ""))
        return True
    except Exception:
        return False


def _run(args: dict) -> str:
        args = args or {}
        action = str(args.get("action") or "funnel").strip().lower()
        if action == "trend":
            return _trend(args.get("metric"), args.get("current"), args.get("previous"))
        if action == "summary":
            return _summary(args.get("metrics"), args.get("previous_metrics"))
        return _funnel(args.get("visitors"), args.get("signups"), args.get("paying"))


def register() -> dict:
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run,
    }


SKILL_FRONTMATTER = {
    'name': 'analytics',
    'description': 'Funnel math from supplied numbers: conversion rates, drop-off, and what to fix first.',
    'color': '#6366F1',
    'emoji': '🎛️',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'visitors', 'signups', 'paying', 'metric', 'current', 'previous', 'metrics', 'previous_metrics'],
}
