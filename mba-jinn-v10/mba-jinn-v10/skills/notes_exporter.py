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
        "format": "Export format: 'markdown' (default), 'json', or 'csv'.",
        "output_dir": "Optional folder to write into (default: Desktop)."
    }
}

def _run(args=None):
    args = args or {}
    fmt = str(args.get("format") or "markdown").lower().strip()

    # Retrieve memory from agent context (args["memory"] allows direct use/tests)
    mem = args.get("memory")
    if mem is None:
        try:
            from agent_api import get_agent_context
            mem = get_agent_context().get("memory")
        except Exception as exc:
            return f"Error: memory context nahi mila: {exc}"
    if mem is None:
        return "Error: memory wired nahi hai — export nahi ho sakta."

    # core.memory shapes: notes {id,text,created_at},
    # tasks {id,text,done,created_at}, contacts {id,name,phone,role,...}.
    # (This exporter previously read title/content/status, which do not
    # exist, so every export silently contained empty notes/tasks.)
    notes = mem.list_notes(limit=200)
    tasks = mem.list_tasks(include_done=True)
    contacts = mem.list_contacts()

    out_dir = str(args.get("output_dir") or "").strip() or os.path.join(
        os.path.expanduser("~"), "Desktop")
    try:
        os.makedirs(out_dir, exist_ok=True)
    except Exception as exc:
        return f"Error: export folder nahi ban saka ({out_dir}): {exc}"
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")

    try:
        if fmt == "json":
            out_file = os.path.join(out_dir, f"MBA_Notes_Backup_{ts}.json")
            data = {
                "exported_at": datetime.datetime.now().isoformat(),
                "notes": notes,
                "tasks": tasks,
                "contacts": contacts
            }
            with open(out_file, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)

        elif fmt == "csv":
            out_file = os.path.join(out_dir, f"MBA_Notes_Backup_{ts}.csv")
            import csv
            with open(out_file, "w", encoding="utf-8", newline="") as f:
                writer = csv.writer(f)
                writer.writerow(["Type", "ID", "Text", "Status", "Timestamp"])
                for n in notes:
                    writer.writerow(["Note", n.get("id"), n.get("text"), "", n.get("created_at")])
                for t in tasks:
                    writer.writerow(["Task", t.get("id"), t.get("text"),
                                     "done" if t.get("done") else "open",
                                     t.get("created_at")])
                for c in contacts:
                    writer.writerow(["Contact", c.get("id"),
                                     f"{c.get('name', '')} {c.get('phone', '')}".strip(),
                                     c.get("role", ""), c.get("created_at", "")])

        else:  # markdown
            out_file = os.path.join(out_dir, f"MBA_Memory_Export_{ts}.md")
            lines = [
                "# MBA Copilot Pro — Memory & Knowledge Export",
                f"**Exported At:** {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n",
                f"## 📝 Saved Notes ({len(notes)})"
            ]
            for i, n in enumerate(notes, 1):
                lines.append(f"### {i}. Note #{n.get('id')}")
                lines.append(f"*{n.get('created_at', '')}*")
                lines.append(f"{n.get('text', '')}\n")

            lines.append(f"\n## ✅ Tasks ({len(tasks)})")
            for t in tasks:
                status_box = "[x]" if t.get("done") else "[ ]"
                lines.append(f"- {status_box} {t.get('text')}")

            lines.append(f"\n## 👤 Contacts ({len(contacts)})")
            for c in contacts:
                lines.append(f"- {c.get('name', '')} — {c.get('phone', '')}"
                             + (f" ({c['role']})" if c.get("role") else ""))

            with open(out_file, "w", encoding="utf-8") as f:
                f.write("\n".join(lines))
    except Exception as exc:
        return f"Error: export file nahi likhi ja saki: {exc}"

    opened = False
    if not args.get("output_dir"):
        try:
            os.startfile(out_file)  # Windows only; harmless elsewhere
            opened = True
        except Exception:
            opened = False

    return (
        f"✅ [Memory Export Completed]:\n"
        f"• Saved At: {out_file}\n"
        f"• Notes: {len(notes)} | Tasks: {len(tasks)} | Contacts: {len(contacts)}"
        + ("\n• File opened on your desktop." if opened else "")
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
