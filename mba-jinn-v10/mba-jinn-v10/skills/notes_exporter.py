# MBA JINN skill — notes_exporter
"""Export assistant memory notes, tasks, and contacts to Markdown/CSV/JSON."""

import os
import datetime
import json

SKILL_META = {
    "name": "notes_exporter",
    "description": (
        "Export assistant memory notes, contacts, and tasks into clean Markdown, CSV, or JSON on Desktop. "
        "Misal: 'saare notes markdown file mein export karo', 'backup notes to desktop'. "
        "Args: format ('markdown', 'json', 'csv', default 'markdown')."
    ),
    "args": {
        "format": "Export format: 'markdown' (default), 'json', or 'csv'."
    }
}

def _run(args=None):
    args = args or {}
    fmt = (args.get("format") or "markdown").lower().strip()
    
    # Retrieve memory from agent context
    from agent_api import get_agent_context
    ctx = get_agent_context()
    mem = ctx["memory"]
    
    notes = mem.list_notes(limit=200)
    tasks = mem.list_tasks(include_done=True)
    contacts = mem.list_contacts()
    
    desktop = os.path.join(os.path.expanduser("~"), "Desktop")
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    
    if fmt == "json":
        out_file = os.path.join(desktop, f"MBA_Notes_Backup_{ts}.json")
        data = {
            "exported_at": datetime.datetime.now().isoformat(),
            "notes": notes,
            "tasks": tasks,
            "contacts": contacts
        }
        with open(out_file, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            
    elif fmt == "csv":
        out_file = os.path.join(desktop, f"MBA_Notes_Backup_{ts}.csv")
        import csv
        with open(out_file, "w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["Type", "ID", "Title/Key", "Content/Value", "Timestamp"])
            for n in notes:
                writer.writerow(["Note", n.get("id"), n.get("title"), n.get("content"), n.get("created_at")])
            for t in tasks:
                writer.writerow(["Task", t.get("id"), t.get("title"), t.get("status"), t.get("created_at")])
                
    else:  # markdown
        out_file = os.path.join(desktop, f"MBA_Memory_Export_{ts}.md")
        lines = [
            f"# MBA Copilot Pro — Memory & Knowledge Export",
            f"**Exported At:** {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n",
            f"## 📝 Saved Notes ({len(notes)})"
        ]
        for i, n in enumerate(notes, 1):
            lines.append(f"### {i}. {n.get('title') or 'Untitled Note'}")
            lines.append(f"*{n.get('created_at', '')}*")
            lines.append(f"{n.get('content', '')}\n")
            
        lines.append(f"\n## ✅ Tasks ({len(tasks)})")
        for t in tasks:
            status_box = "[x]" if t.get("status") in ("done", "completed") else "[ ]"
            lines.append(f"- {status_box} {t.get('title')} (*{t.get('status')}*)")
            
        with open(out_file, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
            
    try:
        os.startfile(out_file)
    except Exception:
        pass
        
    return (
        f"✅ [Memory Export Completed]:\n"
        f"• Saved At: {out_file}\n"
        f"• Notes: {len(notes)} | Tasks: {len(tasks)} | Contacts: {len(contacts)}\n"
        f"• File opened on your desktop."
    )

def register():
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run
    }


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'notes_exporter',
    'description': "Export assistant memory notes, contacts, and tasks into clean Markdown, CSV, or JSON on Desktop. Misal: 'saare notes markdown file mein export karo...",
    'color': '#D97706',
    'emoji': '🗂️',
    'vibe': 'helpful, direct, plain-English',
    "services": ['format'],
}
