# MBA JINN skill — git_pilot
"""Git version control automation — status, log, diff, branch info."""

import os
import subprocess

SKILL_META = {
    "name": "git_pilot",
    "description": (
        "Automate Git version control queries: git status, recent commits, uncommitted changes. "
        "Misal: 'git status check karo', 'recent commits dekho', 'branch batao'. "
        "Args: repo_path (optional repo directory), action ('status', 'log', 'branches', 'diff')."
    ),
    "args": {
        "repo_path": "Path to git repository (default: current working directory).",
        "action": "'status' (default), 'log', 'branches', or 'diff'."
    }
}

def _run(args=None):
    args = args or {}
    action = (args.get("action") or "status").lower().strip()
    repo_path = (args.get("repo_path") or os.getcwd()).strip('"').strip("'")
    
    if not os.path.isdir(repo_path):
        return f"Directory nahi mili: {repo_path}"
        
    def _git(cmd_args):
        return subprocess.run(
            ["git"] + cmd_args,
            cwd=repo_path,
            capture_output=True,
            text=True,
            timeout=10
        )
        
    try:
        # Check if git repo
        chk = _git(["rev-parse", "--is-inside-work-tree"])
        if chk.returncode != 0:
            return f"⚠️ '{repo_path}' ek Git repository nahi hai."
            
        if action == "log":
            res = _git(["log", "-n", "5", "--oneline", "--decorate"])
            return f"📜 [Recent Git Commits]:\n{res.stdout.strip()}"
            
        elif action == "branches":
            res = _git(["branch", "-a"])
            return f"🌿 [Git Branches]:\n{res.stdout.strip()}"
            
        elif action == "diff":
            res = _git(["diff", "--stat"])
            out = res.stdout.strip() or "No uncommitted modified files."
            return f"📝 [Git Uncommitted Diff Stat]:\n{out}"
            
        else:  # status
            b = _git(["branch", "--show-current"]).stdout.strip()
            s = _git(["status", "--short"]).stdout.strip()
            changes = s if s else "Working tree clean ✨ (Koi pending changes nahi hain)"
            return (
                f"🌱 [Git Status in {os.path.basename(repo_path)}]:\n"
                f"• Active Branch: {b}\n"
                f"• Changed Files:\n{changes}"
            )
    except Exception as e:
        return f"Git command execute karne mein error: {e}"

def register():
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run
    }


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'git_pilot',
    'description': "Automate Git version control queries: git status, recent commits, uncommitted changes. Misal: 'git status check karo', 'recent commits dekho', 'bra...",
    'color': '#7C3AED',
    'emoji': '💻',
    'vibe': 'helpful, direct, plain-English',
    "services": ['repo_path', 'action'],
}
