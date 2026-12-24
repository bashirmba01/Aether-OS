# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Phase 2 (v11) skill — agency-agents format (SKILL_FRONTMATTER + companion .md).
Offline-first: no live API calls unless a credential/client is explicitly configured.
"""

from __future__ import annotations

import json
import re

SKILL_META = {
    "name": 'diagram_design',
    "description": 'Draw one self-contained HTML+SVG diagram (flow, timeline, layers) with brand tokens, one accent.',
    "args": {'action': 'diagram', 'kind': 'flow | timeline | layers', 'title': 'Diagram title', 'nodes': 'Comma-separated node labels', 'accent': 'One accent colour hex, e.g. #E11D48'},
}

BRAND = {"bg": "#0B0F19", "surface": "#111827", "text": "#F9FAFB", "muted": "#9CA3AF",
         "border": "#1F2937", "font": "Inter, system-ui, sans-serif"}


def build_diagram_html(title, nodes, kind="flow", accent="#E11D48"):
    nodes = [n.strip() for n in (nodes or []) if str(n).strip()]
    if not nodes:
        nodes = ["Start", "Middle", "End"]
    accent = str(accent or "#E11D48").strip()
    if not re.fullmatch(r"#[0-9A-Fa-f]{6}", accent):
        accent = "#E11D48"
    w, h = 760, 120 + 64 * len(nodes)
    parts = []
    y = 70
    for i, n in enumerate(nodes):
        cy = y + i * 64
        parts.append(f'<circle cx="60" cy="{cy}" r="16" fill="{accent}"/>')
        parts.append(f'<text x="60" y="{cy + 5}" text-anchor="middle" fill="#fff" font-size="14">{i + 1}</text>')
        parts.append(f'<text x="90" y="{cy + 5}" fill="{BRAND["text"]}" font-size="15">{n[:60]}</text>')
        if i < len(nodes) - 1:
            parts.append(f'<line x1="60" y1="{cy + 16}" x2="60" y2="{cy + 48}" stroke="{accent}" stroke-width="2"/>')
    svg = "\n".join(parts)
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>{title}</title><style>
:root {{--brand-bg:{BRAND['bg']};--brand-surface:{BRAND['surface']};--brand-text:{BRAND['text']};
--brand-muted:{BRAND['muted']};--brand-border:{BRAND['border']};--accent:{accent};}}
body {{background:var(--brand-bg);color:var(--brand-text);font-family:{BRAND['font']};margin:0;padding:32px;}}
h1 {{font-size:22px;margin:0 0 4px}} p {{color:var(--brand-muted);margin:0 0 20px}}
.card {{background:var(--brand-surface);border:1px solid var(--brand-border);border-radius:12px;padding:20px;}}
</style></head><body><div class="card"><h1>{title}</h1><p>{kind} diagram &middot; {len(nodes)} steps &middot; one accent colour</p>
<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}" xmlns="http://www.w3.org/2000/svg">{svg}</svg>
</div></body></html>"""

def _run(args: dict) -> str:
        title = str((args or {}).get("title") or "Diagram").strip()
        nodes = [n.strip() for n in str((args or {}).get("nodes") or "").split(",") if n.strip()]
        kind = str((args or {}).get("kind") or "flow").strip().lower()
        if kind not in ("flow", "timeline", "layers"):
            kind = "flow"
        html = build_diagram_html(title, nodes, kind, str((args or {}).get("accent") or "#E11D48"))
        out = (args or {}).get("out_path")
        if out:
            with open(str(out), "w", encoding="utf-8") as fh:
                fh.write(html)
            return f"Diagram written to {out} ({len(html)} bytes, self-contained HTML+SVG)."
        return html


def register() -> dict:
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run,
    }


SKILL_FRONTMATTER = {
    'name': 'diagram_design',
    'description': 'Draw one self-contained HTML+SVG diagram (flow, timeline, layers) with brand tokens, one accent.',
    'color': '#0891B2',
    'emoji': '🖼️',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'kind', 'title', 'nodes', 'accent'],
}
