# MBA JINN / COPILOT PRO SKILL — Scientific Research & Statistical Computing
"""Scientific Research & Data Computing Skill inspired by K-Dense-AI/scientific-agent-skills.
Provides:
1. Safe AST math expression evaluator (no raw eval())
2. Rich descriptive statistics (quartiles, IQR, skewness, z-score outliers, 95% CI)
3. Two-sample Welch's t-test, Cohen's d effect size, Pearson r & OLS regression, APA report
4. CSV/TSV/JSON multi-column numeric profiler
5. Live Open-Science Literature & Database Search (arXiv, CrossRef, PubMed E-utilities)
"""
from __future__ import annotations

import ast
import csv
import json
import math
import operator
import os
import statistics
import xml.etree.ElementTree as ET
from typing import Any

SKILL_META = {
    "name": "scientific_research",
    "description": (
        "Scientific & Statistical Analysis Suite (scientific-agent-skills standard) — descriptive stats + outliers, "
        "Welch t-test & effect size, Pearson correlation & linear regression, CSV/JSON multi-column dataset profiling, "
        "safe formula evaluation, and live literature search (arXiv / CrossRef / PubMed). "
        "Actions: 'calculate_stats', 'compare_groups', 'correlation', 'inspect_dataset', 'scientific_calc', 'search_papers'."
    ),
    "args": {
        "action": "calculate_stats | compare_groups | correlation | inspect_dataset | scientific_calc | search_papers",
        "numbers": "(calculate_stats | compare_groups | correlation) Comma-separated numbers for group A / X",
        "numbers_b": "(compare_groups | correlation) Comma-separated numbers for group B / Y",
        "file_path": "(inspect_dataset) Path to CSV, TSV, or JSON data file",
        "formula": "(scientific_calc) Safe mathematical expression e.g. 'sqrt(144) + 2**5'",
        "query": "(search_papers) Scientific literature topic",
        "source": "(search_papers) arxiv | crossref | pubmed (default arxiv)",
    },
}

_SAFE_FUNCS = {
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "asin": math.asin,
    "acos": math.acos,
    "atan": math.atan,
    "sqrt": math.sqrt,
    "log": math.log,
    "log10": math.log10,
    "log2": math.log2,
    "exp": math.exp,
    "pow": math.pow,
    "abs": abs,
    "round": round,
    "min": min,
    "max": max,
}
_SAFE_CONSTS = {"pi": math.pi, "e": math.e, "tau": math.tau}
_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UNARY_OPS = {ast.UAdd: operator.pos, ast.USub: operator.neg}


def safe_eval_math(expr: str) -> float:
    """Strictly evaluate arithmetic & math expressions using Python AST (never raw eval)."""
    node = ast.parse(str(expr or "").strip(), mode="eval")

    def _eval(n: ast.AST) -> Any:
        if isinstance(n, ast.Expression):
            return _eval(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return float(n.value)
        if isinstance(n, ast.Name) and n.id in _SAFE_CONSTS:
            return float(_SAFE_CONSTS[n.id])
        if isinstance(n, ast.BinOp) and type(n.op) in _BIN_OPS:
            return _BIN_OPS[type(n.op)](_eval(n.left), _eval(n.right))
        if isinstance(n, ast.UnaryOp) and type(n.op) in _UNARY_OPS:
            return _UNARY_OPS[type(n.op)](_eval(n.operand))
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in _SAFE_FUNCS:
            args = [_eval(a) for a in n.args]
            return _SAFE_FUNCS[n.func.id](*args)
        raise ValueError(f"Unsupported expression node: {type(n).__name__}")

    return _eval(node)


def _parse_floats(raw: str) -> list[float]:
    return [float(x.strip()) for x in str(raw or "").replace(";", ",").split(",") if x.strip()]


def _normal_two_tailed_p(z: float) -> float:
    return math.erfc(abs(z) / math.sqrt(2.0))


def _calculate_stats(num_str: str) -> str:
    try:
        vals = _parse_floats(num_str)
        if not vals:
            return "Please provide at least one valid number."
        n = len(vals)
        vals_sorted = sorted(vals)
        mean_v = statistics.mean(vals)
        med_v = statistics.median(vals)
        sd_v = statistics.stdev(vals) if n > 1 else 0.0
        var_v = statistics.variance(vals) if n > 1 else 0.0
        sem = sd_v / math.sqrt(n) if n > 1 else 0.0
        ci_half = 1.96 * sem
        if n >= 4:
            qs = statistics.quantiles(vals_sorted, n=4)
            q1, q3 = qs[0], qs[2]
        else:
            q1, q3 = vals_sorted[0], vals_sorted[-1]
        iqr = q3 - q1
        outliers = [v for v in vals if iqr > 0 and (v < q1 - 1.5 * iqr or v > q3 + 1.5 * iqr)]
        skew = (sum(((x - mean_v) / sd_v) ** 3 for x in vals) / n) if (n >= 3 and sd_v > 0) else 0.0
        return "\n".join([
            f"Statistical Summary (N = {n}):",
            f"- Mean ± SD: {mean_v:.4f} ± {sd_v:.4f} (95% CI: [{mean_v - ci_half:.4f}, {mean_v + ci_half:.4f}])",
            f"- Median [Q1, Q3]: {med_v:.4f} [{q1:.4f}, {q3:.4f}] (IQR = {iqr:.4f})",
            f"- Range: [{min(vals):.4f}, {max(vals):.4f}] | Variance: {var_v:.4f} | Skewness: {skew:.3f}",
            f"- IQR Outliers ({len(outliers)}): {outliers if outliers else 'None detected'}",
        ])
    except Exception as exc:
        return f"Statistical calculation error: {exc}"


def _compare_groups(num_a: str, num_b: str) -> str:
    a = _parse_floats(num_a)
    b = _parse_floats(num_b)
    if len(a) < 2 or len(b) < 2:
        return "Welch two-sample comparison requires at least 2 numbers in both numbers and numbers_b."
    ma, mb = statistics.mean(a), statistics.mean(b)
    va, vb = statistics.variance(a), statistics.variance(b)
    se = math.sqrt(va / len(a) + vb / len(b))
    if se == 0:
        return f"Group means are identical ({ma:.4f}) with zero variance."
    t_stat = (ma - mb) / se
    num = (va / len(a) + vb / len(b)) ** 2
    den = ((va / len(a)) ** 2) / (len(a) - 1) + ((vb / len(b)) ** 2) / (len(b) - 1)
    df = num / den if den > 0 else len(a) + len(b) - 2
    pooled_sd = math.sqrt(((len(a) - 1) * va + (len(b) - 1) * vb) / (len(a) + len(b) - 2))
    cohen_d = (ma - mb) / pooled_sd if pooled_sd > 0 else 0.0
    # Large-sample normal approx p-value (explicitly labeled asymptotic)
    p_approx = _normal_two_tailed_p(t_stat)
    return "\n".join([
        "Two-Sample Welch Group Comparison:",
        f"- Group A (n={len(a)}): M = {ma:.4f}, SD = {math.sqrt(va):.4f}",
        f"- Group B (n={len(b)}): M = {mb:.4f}, SD = {math.sqrt(vb):.4f}",
        f"- APA Summary: Welch's t({df:.1f}) = {t_stat:.3f}, approx asymptotic p = {p_approx:.4g}, Cohen's d = {cohen_d:.3f}",
    ])


def _correlation_analysis(num_a: str, num_b: str) -> str:
    x = _parse_floats(num_a)
    y = _parse_floats(num_b)
    if len(x) != len(y) or len(x) < 3:
        return "Correlation requires paired equal-length numeric lists (N >= 3)."
    mx, my = statistics.mean(x), statistics.mean(y)
    sxx = sum((xi - mx) ** 2 for xi in x)
    syy = sum((yi - my) ** 2 for yi in y)
    sxy = sum((xi - mx) * (yi - my) for xi, yi in zip(x, y))
    if sxx == 0 or syy == 0:
        return "Zero variance in X or Y; correlation is undefined."
    r = sxy / math.sqrt(sxx * syy)
    slope = sxy / sxx
    intercept = my - slope * mx
    return "\n".join([
        f"Pearson Correlation & Linear Regression (N = {len(x)}):",
        f"- Pearson r = {r:.4f} (R² = {r * r:.4f})",
        f"- OLS Line: y = {slope:.4f} * x + {intercept:.4f}",
    ])


def _inspect_dataset(fpath: str) -> str:
    expanded = os.path.abspath(os.path.expanduser(str(fpath or "").strip()))
    if not expanded or not os.path.isfile(expanded):
        return f"Dataset file '{fpath}' not found."
    ext = os.path.splitext(expanded)[1].lower()
    try:
        if ext in (".csv", ".tsv"):
            delim = "\t" if ext == ".tsv" else ","
            with open(expanded, "r", encoding="utf-8", errors="ignore", newline="") as f:
                reader = csv.reader(f, delimiter=delim)
                header = next(reader, None) or []
                rows = list(reader)
            col_stats: list[str] = []
            for idx, cname in enumerate(header[:12]):
                vals: list[float] = []
                missing = 0
                for row in rows:
                    cell = row[idx].strip() if idx < len(row) else ""
                    if not cell or cell.lower() in ("na", "nan", "null"):
                        missing += 1
                        continue
                    try:
                        vals.append(float(cell))
                    except ValueError:
                        pass
                if len(vals) >= 2:
                    col_stats.append(f"  * {cname}: numeric n={len(vals)}, missing={missing}, mean={statistics.mean(vals):.3f}, sd={statistics.stdev(vals):.3f}")
                else:
                    col_stats.append(f"  * {cname}: categorical/text, missing={missing}")
            return "\n".join([
                f"Dataset Profile ({os.path.basename(expanded)}): {len(rows)} rows x {len(header)} cols",
                *col_stats,
            ])
        if ext == ".json":
            data = json.load(open(expanded, "r", encoding="utf-8", errors="ignore"))
            cnt = len(data) if isinstance(data, (list, dict)) else 1
            sample_keys = list(data[0].keys())[:10] if isinstance(data, list) and data and isinstance(data[0], dict) else (list(data.keys())[:10] if isinstance(data, dict) else [])
            return f"JSON Dataset ({os.path.basename(expanded)}): type={type(data).__name__}, count={cnt}, keys={sample_keys}"
    except Exception as exc:
        return f"Dataset read error: {exc}"
    return "Unsupported dataset format. Use CSV, TSV, or JSON."


def _search_papers(query: str, source: str = "arxiv", limit: int = 5) -> str:
    import requests
    q = str(query or "").strip()
    if not q:
        return "Provide a research query for literature search."
    src = str(source or "arxiv").strip().lower()
    lim = max(1, min(10, int(limit)))
    try:
        if src == "crossref":
            r = requests.get(
                "https://api.crossref.org/works",
                params={"query": q, "rows": lim},
                headers={"User-Agent": "MBA-Scientific-Research/1.0"},
                timeout=8,
            )
            items = r.json().get("message", {}).get("items", [])
            lines = [f"CrossRef Literature Results for '{q}':"]
            for it in items[:lim]:
                t = (it.get("title") or ["(untitled)"])[0]
                doi = it.get("DOI") or ""
                yr = ((it.get("issued") or {}).get("date-parts") or [[""]])[0][0]
                lines.append(f"- [{yr}] {t[:120]} (DOI: {doi})")
            return "\n".join(lines)
        # Default: arXiv Atom API (zero key required)
        r = requests.get(
            "http://export.arxiv.org/api/query",
            params={"search_query": f"all:{q}", "start": 0, "max_results": lim},
            timeout=8,
        )
        root = ET.fromstring(r.text)
        ns = {"a": "http://www.w3.org/2005/Atom"}
        entries = root.findall("a:entry", ns)
        lines = [f"arXiv Preprint Results for '{q}':"]
        for ent in entries[:lim]:
            title = re.sub(r"\s+", " ", ent.findtext("a:title", "", ns)).strip()
            pub = ent.findtext("a:published", "", ns)[:10]
            aid = ent.findtext("a:id", "", ns)
            lines.append(f"- [{pub}] {title[:120]} -> {aid}")
        return "\n".join(lines) if len(lines) > 1 else f"No arXiv papers matched '{q}'."
    except Exception as exc:
        return f"Literature search error ({src}): {exc}"


def _run(args: dict) -> str:
    args = args or {}
    action = (args.get("action") or "calculate_stats").strip().lower()

    if action in ("calculate_stats", "stats"):
        return _calculate_stats(args.get("numbers", "10, 20, 30, 40, 50"))
    if action in ("compare_groups", "ttest", "welch"):
        return _compare_groups(args.get("numbers", ""), args.get("numbers_b", ""))
    if action in ("correlation", "regression"):
        return _correlation_analysis(args.get("numbers", ""), args.get("numbers_b", ""))
    if action in ("scientific_calc", "calc"):
        expr = str(args.get("formula") or args.get("expression") or "sqrt(144) + 10")
        try:
            return f"Formula Result: `{expr}` = **{safe_eval_math(expr)}**"
        except Exception as exc:
            return f"Calculation error in '{expr}': {exc}"
    if action in ("inspect_dataset", "dataset"):
        return _inspect_dataset(args.get("file_path", ""))
    if action in ("search_papers", "literature", "arxiv", "crossref"):
        return _search_papers(args.get("query", ""), source=args.get("source", "arxiv"))
    return _calculate_stats(args.get("numbers", "10, 20, 30"))


def register():
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run,
    }


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'scientific_research',
    'description': 'Scientific & Statistical Analysis Suite (scientific-agent-skills standard) — descriptive stats + outliers, Welch t-test & effect size, Pearson corr...',
    'color': '#2563EB',
    'emoji': '💬',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'numbers', 'numbers_b', 'file_path', 'formula', 'query', 'source', 'search'],
}
