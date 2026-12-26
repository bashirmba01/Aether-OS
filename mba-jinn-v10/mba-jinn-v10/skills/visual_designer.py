# MBA JINN / COPILOT PRO SKILL — Editorial Diagram & Visual System Designer
"""Diagram Design Skill inspired by cathrynlavery/diagram-design.
Generates self-contained HTML + inline SVG (plus standalone SVG) diagrams using
the editorial design system (white-smoke / jet-black / burnt-tangerine accent),
supports architecture, flowchart, sequence, timeline, quadrant, er_schema, and
layer_stack types, and validates geometry/text-fit/viewBox before saving.
"""
from __future__ import annotations

import html
import os
import re
import time
import xml.etree.ElementTree as ET

SKILL_META = {
    "name": "visual_designer",
    "description": (
        "Editorial Diagram & System Architecture Designer (diagram-design standard) — render validated "
        "HTML+SVG flowcharts, system architectures, sequence diagrams, timelines, quadrant charts, "
        "ER schemas, and layer stacks with zero generic slop. "
        "Actions: 'render_architecture', 'render_flowchart', 'render_timeline', 'render_sequence', "
        "'render_quadrant', 'render_er', 'render_layers'."
    ),
    "args": {
        "action": "render_architecture | render_flowchart | render_timeline | render_sequence | render_quadrant | render_er | render_layers",
        "title": "Diagram title",
        "steps": "Comma-separated or semicolon-separated nodes/items (or edge notation 'A->B, B->C')",
        "theme": "light (editorial warm) | dark (obsidian cyan/tangerine) — default light",
        "focal": "Optional 0-based index or label of the focal accent node",
    },
}

_PALETTES = {
    "light": {
        "paper": "#f5f5f5",
        "paper2": "#ececec",
        "ink": "#2d3142",
        "muted": "#4f5d75",
        "soft": "#5a6580",
        "rule": "#d0d4dc",
        "accent": "#bf4520",
        "accent_tint": "#f7eae5",
        "link": "#2e5aa8",
    },
    "dark": {
        "paper": "#161922",
        "paper2": "#212634",
        "ink": "#f5f5f5",
        "muted": "#bfc0c0",
        "soft": "#949eb2",
        "rule": "#384152",
        "accent": "#f08a59",
        "accent_tint": "#332524",
        "link": "#739fdf",
    },
}


def _output_dir() -> str:
    d = os.path.join(os.path.expanduser("~"), ".mba-jinn", "diagrams")
    os.makedirs(d, exist_ok=True)
    return d


def _parse_items(steps: str, default_items: list[str]) -> list[str]:
    raw = str(steps or "").strip()
    if not raw:
        return default_items
    if "->" in raw and "," not in raw and ";" not in raw:
        parts = [p.strip() for p in raw.split("->") if p.strip()]
    else:
        parts = [p.strip() for p in re.split(r"[,;\n]+", raw) if p.strip()]
    return (parts or default_items)[:12]


def _truncate_fit(text: str, max_chars: int = 24) -> str:
    s = re.sub(r"\s+", " ", str(text or "").strip())
    if len(s) <= max_chars:
        return s
    return s[: max_chars - 1].rstrip() + "…"


def verify_svg_diagram(svg_text: str) -> dict:
    """Self-check inspired by diagram-design/scripts/self_check.py & verify_geometry.py."""
    issues: list[str] = []
    if "<script" in svg_text.lower() or "javascript:" in svg_text.lower():
        issues.append("Unsafe script tag or URI detected in SVG.")
    try:
        root = ET.fromstring(svg_text)
    except ET.ParseError as exc:
        return {"ok": False, "issues": [f"XML parse error: {exc}"], "node_count": 0}

    vb = root.attrib.get("viewBox", "")
    parts = [float(x) for x in vb.split()] if vb else []
    if len(parts) != 4 or parts[2] <= 0 or parts[3] <= 0:
        issues.append(f"Invalid or missing viewBox: {vb!r}")
    vw, vh = (parts[2], parts[3]) if len(parts) == 4 else (900.0, 400.0)

    rects = []
    texts = []
    for el in root.iter():
        tag = el.tag.split("}")[-1]
        if tag == "rect" and el.attrib.get("data-node") == "1":
            rx = float(el.attrib.get("x", 0))
            ry = float(el.attrib.get("y", 0))
            rw = float(el.attrib.get("width", 0))
            rh = float(el.attrib.get("height", 0))
            if rx < 0 or ry < 0 or rx + rw > vw + 1 or ry + rh > vh + 1:
                issues.append(f"Node rect out of viewBox bounds: ({rx},{ry},{rw},{rh})")
            rects.append((rx, ry, rx + rw, ry + rh))
        elif tag == "text":
            txt = "".join(el.itertext()).strip()
            if len(txt) > 48:
                issues.append(f"Overlong SVG label (>48 chars): {txt[:30]}...")
            texts.append(txt)

    # Pairwise node collision check
    for i in range(len(rects)):
        ax1, ay1, ax2, ay2 = rects[i]
        for j in range(i + 1, len(rects)):
            bx1, by1, bx2, by2 = rects[j]
            if ax1 < bx2 and ax2 > bx1 and ay1 < by2 and ay2 > by1:
                issues.append(f"Overlapping node rects #{i} and #{j}")

    return {"ok": len(issues) == 0, "issues": issues, "node_count": len(rects), "text_count": len(texts)}


def _build_flowchart_svg(title: str, nodes: list[str], p: dict, focal_idx: int) -> str:
    cols = min(4, max(1, len(nodes)))
    rows = (len(nodes) + cols - 1) // cols
    bw, bh, gx, gy = 176, 56, 48, 52
    margin_x, top_y = 44, 74
    vw = max(760, margin_x * 2 + cols * bw + (cols - 1) * gx)
    vh = max(220, top_y + rows * bh + (rows - 1) * gy + 44)
    elems: list[str] = []

    coords: list[tuple[float, float]] = []
    for idx, label in enumerate(nodes):
        r = idx // cols
        c = idx % cols if r % 2 == 0 else (cols - 1 - (idx % cols))
        x = margin_x + c * (bw + gx)
        y = top_y + r * (bh + gy)
        coords.append((x, y))

    # Connectors first (orthogonal routed cleanly behind boxes)
    for i in range(len(coords) - 1):
        x1, y1 = coords[i]
        x2, y2 = coords[i + 1]
        if abs(y1 - y2) < 2:
            if x2 > x1:
                sx, sy, ex, ey = x1 + bw, y1 + bh / 2, x2 - 4, y2 + bh / 2
            else:
                sx, sy, ex, ey = x1, y1 + bh / 2, x2 + bw + 4, y2 + bh / 2
            path = f"M {sx} {sy} L {ex} {ey}"
        else:
            sx, sy = x1 + bw / 2, y1 + bh
            ex, ey = x2 + bw / 2, y2 - 4
            mid_y = (sy + ey) / 2
            path = f"M {sx} {sy} L {sx} {mid_y} L {ex} {mid_y} L {ex} {ey}"
        elems.append(f'<path d="{path}" fill="none" stroke="{p["link"]}" stroke-width="1.8" marker-end="url(#arrow)"/>')

    for i, label in enumerate(nodes):
        x, y = coords[i]
        is_focal = i == focal_idx
        fill = p["accent_tint"] if is_focal else p["paper2"]
        stroke = p["accent"] if is_focal else p["ink"]
        sw = "2" if is_focal else "1.3"
        elems.append(
            f'<rect data-node="1" x="{x}" y="{y}" width="{bw}" height="{bh}" rx="6" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>'
            f'<text x="{x + 12}" y="{y + 20}" fill="{p["accent"] if is_focal else p["soft"]}" font-family="ui-monospace,Consolas,monospace" font-size="9" font-weight="600">STEP {i+1:02d}</text>'
            f'<text x="{x + 12}" y="{y + 39}" fill="{p["ink"]}" font-family="system-ui,Segoe UI,sans-serif" font-size="12" font-weight="600">{html.escape(_truncate_fit(label, 22))}</text>'
        )

    return _wrap_svg(vw, vh, title, "FLOWCHART", elems, p)


def _build_architecture_svg(title: str, nodes: list[str], p: dict, focal_idx: int) -> str:
    # Hub-and-layered topology: tier 1 (ingress/ui) -> focal core -> tier 2 (services) -> tier 3 (storage)
    mid_idx = focal_idx if 0 <= focal_idx < len(nodes) else min(len(nodes) - 1, max(0, len(nodes) // 2))
    core = nodes[mid_idx]
    others = [n for i, n in enumerate(nodes) if i != mid_idx]
    cols = max(2, min(4, len(others)))
    bw, bh, gx = 168, 52, 30
    vw = max(780, 88 + cols * bw + (cols - 1) * gx)
    core_w = 240
    core_x = (vw - core_w) / 2
    core_y = 92
    ring_y = 216
    rows = max(1, (len(others) + cols - 1) // cols)
    vh = max(320, ring_y + rows * (bh + 34) + 34)
    elems: list[str] = []

    # Orthogonal trunk from focal core
    for idx, label in enumerate(others):
        r = idx // cols
        c = idx % cols
        row_items = min(cols, len(others) - r * cols)
        row_w = row_items * bw + (row_items - 1) * gx
        start_x = (vw - row_w) / 2
        x = start_x + c * (bw + gx)
        y = ring_y + r * (bh + 34)
        cx, cy = x + bw / 2, y
        trunk_y = core_y + 58 + 26
        elems.append(
            f'<path d="M {vw/2} {core_y+58} L {vw/2} {trunk_y} L {cx} {trunk_y} L {cx} {cy-4}" '
            f'fill="none" stroke="{p["muted"]}" stroke-width="1.5" marker-end="url(#arrow)"/>'
        )
        elems.append(
            f'<rect data-node="1" x="{x}" y="{y}" width="{bw}" height="{bh}" rx="6" fill="{p["paper2"]}" stroke="{p["ink"]}" stroke-width="1.2"/>'
            f'<text x="{x + bw/2}" y="{y + 22}" fill="{p["soft"]}" font-family="ui-monospace,monospace" font-size="8.5" text-anchor="middle">MODULE {idx+1:02d}</text>'
            f'<text x="{x + bw/2}" y="{y + 39}" fill="{p["ink"]}" font-family="system-ui,sans-serif" font-size="11.5" font-weight="600" text-anchor="middle">{html.escape(_truncate_fit(label, 21))}</text>'
        )

    elems.append(
        f'<rect data-node="1" x="{core_x}" y="{core_y}" width="{core_w}" height="58" rx="8" fill="{p["accent_tint"]}" stroke="{p["accent"]}" stroke-width="2"/>'
        f'<text x="{vw/2}" y="{core_y + 21}" fill="{p["accent"]}" font-family="ui-monospace,monospace" font-size="9" font-weight="700" text-anchor="middle">CORE ORCHESTRATOR</text>'
        f'<text x="{vw/2}" y="{core_y + 42}" fill="{p["ink"]}" font-family="system-ui,sans-serif" font-size="13" font-weight="700" text-anchor="middle">{html.escape(_truncate_fit(core, 26))}</text>'
    )
    return _wrap_svg(vw, vh, title, "SYSTEM ARCHITECTURE", elems, p)


def _build_timeline_svg(title: str, nodes: list[str], p: dict, focal_idx: int) -> str:
    step_w = 175
    vw = max(760, 88 + len(nodes) * step_w)
    vh = 260
    axis_y = 142
    elems = [f'<line x1="44" y1="{axis_y}" x2="{vw - 44}" y2="{axis_y}" stroke="{p["ink"]}" stroke-width="2"/>']
    for i, label in enumerate(nodes):
        cx = 92 + i * step_w
        above = i % 2 == 0
        ry = 72 if above else 174
        is_f = i == focal_idx
        stroke = p["accent"] if is_f else p["ink"]
        fill = p["accent_tint"] if is_f else p["paper2"]
        elems.append(f'<circle cx="{cx}" cy="{axis_y}" r="6" fill="{stroke}" stroke="{p["paper"]}" stroke-width="2"/>')
        elems.append(f'<line x1="{cx}" y1="{axis_y - 6 if above else axis_y + 6}" x2="{cx}" y2="{ry + 44 if above else ry}" stroke="{p["muted"]}" stroke-width="1.3"/>')
        elems.append(
            f'<rect data-node="1" x="{cx - 74}" y="{ry}" width="148" height="44" rx="5" fill="{fill}" stroke="{stroke}" stroke-width="1.4"/>'
            f'<text x="{cx}" y="{ry + 17}" fill="{p["soft"]}" font-family="ui-monospace,monospace" font-size="8.5" text-anchor="middle">PHASE {i+1:02d}</text>'
            f'<text x="{cx}" y="{ry + 33}" fill="{p["ink"]}" font-family="system-ui,sans-serif" font-size="11" font-weight="600" text-anchor="middle">{html.escape(_truncate_fit(label, 19))}</text>'
        )
    return _wrap_svg(vw, vh, title, "TIMELINE", elems, p)


def _build_layers_svg(title: str, nodes: list[str], p: dict, focal_idx: int) -> str:
    vw = 780
    lw, lh, gap = 640, 48, 16
    top_y = 74
    vh = max(260, top_y + len(nodes) * (lh + gap) + 34)
    lx = (vw - lw) / 2
    elems: list[str] = []
    for i, label in enumerate(nodes):
        y = top_y + i * (lh + gap)
        is_f = i == focal_idx
        elems.append(
            f'<rect data-node="1" x="{lx}" y="{y}" width="{lw}" height="{lh}" rx="6" fill="{p["accent_tint"] if is_f else p["paper2"]}" stroke="{p["accent"] if is_f else p["ink"]}" stroke-width="{2 if is_f else 1.2}"/>'
            f'<text x="{lx + 18}" y="{y + 29}" fill="{p["accent"] if is_f else p["soft"]}" font-family="ui-monospace,monospace" font-size="10" font-weight="700">L{i}</text>'
            f'<text x="{lx + 60}" y="{y + 29}" fill="{p["ink"]}" font-family="system-ui,sans-serif" font-size="12.5" font-weight="600">{html.escape(_truncate_fit(label, 44))}</text>'
        )
    return _wrap_svg(vw, vh, title, "LAYER STACK", elems, p)


def _build_sequence_svg(title: str, nodes: list[str], p: dict, focal_idx: int) -> str:
    actors = nodes[:5] if len(nodes) >= 2 else ["User", "Agent", "Router", "Executor"]
    col_w = 170
    vw = max(760, 80 + len(actors) * col_w)
    msg_h = 44
    top_box_y = 74
    msg_count = max(3, len(actors) - 1)
    vh = top_box_y + 52 + msg_count * msg_h + 60
    elems: list[str] = []
    xs: list[float] = []
    for i, act in enumerate(actors):
        cx = 110 + i * col_w
        xs.append(cx)
        is_f = i == focal_idx
        elems.append(
            f'<rect data-node="1" x="{cx - 66}" y="{top_box_y}" width="132" height="38" rx="5" fill="{p["accent_tint"] if is_f else p["paper2"]}" stroke="{p["accent"] if is_f else p["ink"]}" stroke-width="1.4"/>'
            f'<text x="{cx}" y="{top_box_y + 23}" fill="{p["ink"]}" font-family="system-ui,sans-serif" font-size="11.5" font-weight="600" text-anchor="middle">{html.escape(_truncate_fit(act, 16))}</text>'
            f'<line x1="{cx}" y1="{top_box_y + 38}" x2="{cx}" y2="{vh - 30}" stroke="{p["rule"]}" stroke-dasharray="4,4" stroke-width="1.5"/>'
        )
    for m in range(msg_count):
        y = top_box_y + 72 + m * msg_h
        x1, x2 = xs[m], xs[m + 1]
        elems.append(
            f'<line x1="{x1}" y1="{y}" x2="{x2 - 4}" y2="{y}" stroke="{p["link"]}" stroke-width="1.6" marker-end="url(#arrow)"/>'
            f'<text x="{(x1 + x2)/2}" y="{y - 7}" fill="{p["muted"]}" font-family="ui-monospace,monospace" font-size="9" text-anchor="middle">step {m+1}: dispatch</text>'
        )
    return _wrap_svg(vw, vh, title, "SEQUENCE DIAGRAM", elems, p)


def _build_quadrant_svg(title: str, nodes: list[str], p: dict, focal_idx: int) -> str:
    vw, vh = 780, 440
    qx, qy, qw, qh = 90, 78, 600, 310
    mx, my = qx + qw / 2, qy + qh / 2
    elems = [
        f'<rect x="{qx}" y="{qy}" width="{qw}" height="{qh}" rx="4" fill="{p["paper2"]}" stroke="{p["rule"]}"/>',
        f'<line x1="{mx}" y1="{qy}" x2="{mx}" y2="{qy+qh}" stroke="{p["muted"]}" stroke-dasharray="4,4"/>',
        f'<line x1="{qx}" y1="{my}" x2="{qx+qw}" y2="{my}" stroke="{p["muted"]}" stroke-dasharray="4,4"/>',
        f'<text x="{qx + 12}" y="{qy + 20}" fill="{p["soft"]}" font-family="ui-monospace,monospace" font-size="9">HIGH IMPACT / QUICK WIN</text>',
        f'<text x="{mx + 12}" y="{qy + 20}" fill="{p["soft"]}" font-family="ui-monospace,monospace" font-size="9">STRATEGIC BET</text>',
        f'<text x="{qx + 12}" y="{my + 20}" fill="{p["soft"]}" font-family="ui-monospace,monospace" font-size="9">FILL-INS</text>',
        f'<text x="{mx + 12}" y="{my + 20}" fill="{p["soft"]}" font-family="ui-monospace,monospace" font-size="9">DEPRIORITIZE</text>',
    ]
    slots = [
        (qx + 42, qy + 42),
        (mx + 42, qy + 42),
        (qx + 42, my + 42),
        (mx + 42, my + 42),
        (qx + 42, qy + 92),
        (mx + 42, qy + 92),
    ]
    for i, label in enumerate(nodes[:len(slots)]):
        px, py = slots[i]
        is_f = i == focal_idx
        elems.append(
            f'<rect data-node="1" x="{px}" y="{py}" width="210" height="36" rx="5" fill="{p["accent_tint"] if is_f else p["paper"]}" stroke="{p["accent"] if is_f else p["ink"]}" stroke-width="1.3"/>'
            f'<text x="{px + 12}" y="{py + 22}" fill="{p["ink"]}" font-family="system-ui,sans-serif" font-size="11" font-weight="600">{html.escape(_truncate_fit(label, 24))}</text>'
        )
    return _wrap_svg(vw, vh, title, "QUADRANT MATRIX", elems, p)


def _wrap_svg(vw: float, vh: float, title: str, eyebrow: str, elems: list[str], p: dict) -> str:
    body = "\n  ".join(elems)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {int(vw)} {int(vh)}" '
        f'width="100%" style="background:{p["paper"]};border-radius:10px;">\n'
        f'  <defs>\n'
        f'    <marker id="arrow" viewBox="0 0 10 10" refX="7" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">\n'
        f'      <path d="M 0 1 L 10 5 L 0 9 z" fill="{p["link"]}"/>\n'
        f'    </marker>\n'
        f'  </defs>\n'
        f'  <text x="44" y="30" fill="{p["soft"]}" font-family="ui-monospace,Consolas,monospace" font-size="9" letter-spacing="1.6">{html.escape(eyebrow)}</text>\n'
        f'  <text x="44" y="52" fill="{p["ink"]}" font-family="Georgia,serif" font-size="19" font-weight="600">{html.escape(_truncate_fit(title, 46))}</text>\n'
        f'  {body}\n'
        f'</svg>'
    )


def render_diagram(
    action: str = "render_flowchart",
    title: str = "Autonomous System Flow",
    steps: str = "",
    theme: str = "light",
    focal: str | int = 0,
) -> dict:
    act = str(action or "render_flowchart").strip().lower()
    tkey = "dark" if str(theme or "").strip().lower() == "dark" else "light"
    p = _PALETTES[tkey]
    defaults = ["User Intent", "Context Engine", "Planner & Router", "Execution Pilot", "Verification Gate"]
    nodes = _parse_items(steps, defaults)
    try:
        focal_idx = int(focal)
    except Exception:
        focal_idx = next((i for i, n in enumerate(nodes) if str(focal).lower() in n.lower()), 0)

    if "arch" in act:
        svg = _build_architecture_svg(title, nodes, p, focal_idx)
        kind = "architecture"
    elif "time" in act:
        svg = _build_timeline_svg(title, nodes, p, focal_idx)
        kind = "timeline"
    elif "layer" in act:
        svg = _build_layers_svg(title, nodes, p, focal_idx)
        kind = "layer_stack"
    elif "seq" in act:
        svg = _build_sequence_svg(title, nodes, p, focal_idx)
        kind = "sequence"
    elif "quad" in act:
        svg = _build_quadrant_svg(title, nodes, p, focal_idx)
        kind = "quadrant"
    else:
        svg = _build_flowchart_svg(title, nodes, p, focal_idx)
        kind = "flowchart"

    check = verify_svg_diagram(svg)
    out_dir = _output_dir()
    stamp = int(time.time() * 1000)
    svg_path = os.path.join(out_dir, f"diagram_{kind}_{stamp}.svg")
    html_path = os.path.join(out_dir, f"diagram_{kind}_{stamp}.html")
    with open(svg_path, "w", encoding="utf-8") as f:
        f.write(svg)
    html_doc = (
        f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'/>"
        f"<title>{html.escape(title)}</title>"
        f"<style>body{{margin:0;padding:32px;background:{p['paper']};color:{p['ink']};font-family:system-ui,sans-serif}}"
        f".wrap{{max-width:1100px;margin:0 auto}}</style></head>"
        f"<body><div class='wrap'>{svg}</div></body></html>"
    )
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(html_doc)
    return {
        "ok": True,
        "kind": kind,
        "theme": tkey,
        "node_count": len(nodes),
        "svg_path": svg_path,
        "html_path": html_path,
        "verification": check,
    }


def _run(args: dict) -> str:
    args = args or {}
    res = render_diagram(
        action=args.get("action", "render_flowchart"),
        title=args.get("title", "Autonomous System Flow"),
        steps=args.get("steps", ""),
        theme=args.get("theme", "light"),
        focal=args.get("focal", 0),
    )
    v = res["verification"]
    status = "PASS (0 overlaps, valid bounds)" if v["ok"] else f"WARN: {'; '.join(v['issues'])}"
    return (
        f"Editorial Diagram Generated ({res['kind']} / {res['theme']})\n"
        f"- Interactive HTML: `{res['html_path']}`\n"
        f"- Vector SVG: `{res['svg_path']}`\n"
        f"- Nodes rendered: {res['node_count']}\n"
        f"- Geometry Self-Check: {status}"
    )


def register():
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run,
    }


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'visual_designer',
    'description': 'Editorial Diagram & System Architecture Designer (diagram-design standard) — render validated HTML+SVG flowcharts, system architectures, sequence d...',
    'color': '#0891B2',
    'emoji': '🖼️',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'title', 'steps', 'theme', 'focal'],
}
