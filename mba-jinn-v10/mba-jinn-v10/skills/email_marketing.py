# MBA JINN skill — Email marketing: contacts + campaigns.
"""Thin wrapper — asal logic ``core/email_marketing.py`` me hai."""

SKILL_META = {
    "name": "email_marketing",
    "description": (
        "Email marketing: contacts aur campaigns sambhalo. "
        "Actions: 'add_contact' (name, email, tags), 'import_csv' (path), "
        "'list_contacts' (tag), 'list_templates', 'create_campaign' "
        "(name, template, tag_filter, scheduled_at 'YYYY-MM-DD HH:MM'), "
        "'send_campaign' (campaign_id, confirmed), 'campaign_status' (campaign_id). "
        "send_campaign PEHLI dafa confirmed=false (ya baghair) call karo — wo preview "
        "dega; user ke 'haan bhejo' ke BAAD dobara confirmed=true ke saath call karo. "
        "Bina confirmation ke ek bhi email nahi jata. "
        "Misal: 'mere customers ko offer wali email bhejo', 'campaign banao'."
    ),
    "args": {
        "action": "add_contact | import_csv | list_contacts | list_templates | create_campaign | send_campaign | campaign_status",
        "name": "(add_contact/create_campaign) naam",
        "email": "(add_contact) email address",
        "tags": "(add_contact/list_contacts) tag filter",
        "path": "(import_csv) CSV file ka path",
        "template": "(create_campaign) template file ka naam",
        "tag_filter": "(create_campaign) kis tag wale contacts ko",
        "scheduled_at": "(create_campaign, optional) 'YYYY-MM-DD HH:MM' — abhi bhejna ho to khaali",
        "campaign_id": "(send_campaign/campaign_status) campaign id",
        "confirmed": "(send_campaign) true sirf user ke 'haan bhejo' ke baad",
    },
}


def _run(args):
    from core import email_marketing as em
    from core.config import load_config

    try:
        cfg = load_config()
    except Exception as exc:
        return f"Config load nahi hui: {exc}"
    args = args or {}
    action = (args.get("action") or "").strip()

    if action == "add_contact":
        return em.add_contact(args.get("name", ""), args.get("email", ""),
                              args.get("tags", ""), cfg)
    if action == "import_csv":
        return em.import_contacts_csv(args.get("path", ""), cfg)
    if action == "list_contacts":
        return em.list_contacts(args.get("tags", "") or args.get("tag", ""), config=cfg)
    if action == "list_templates":
        return em.list_templates(cfg)
    if action == "create_campaign":
        return em.create_campaign(args.get("name", ""), args.get("template", ""),
                                  args.get("tag_filter", ""),
                                  args.get("scheduled_at", ""), cfg)
    if action == "send_campaign":
        confirmed = str(args.get("confirmed", "")).lower() in ("true", "1", "yes", "haan")
        try:
            cid = int(args.get("campaign_id", 0))
        except (TypeError, ValueError):
            return "campaign_id number me do."
        return em.send_campaign(cid, cfg, confirmed=confirmed)
    if action == "campaign_status":
        try:
            cid = int(args.get("campaign_id", 0))
        except (TypeError, ValueError):
            return "campaign_id number me do."
        return em.campaign_status(cid, cfg)
    return ("Action samajh nahi aya. Ek chuno: add_contact, import_csv, list_contacts, "
            "list_templates, create_campaign, send_campaign, campaign_status.")


def register():
    return {"name": SKILL_META["name"], "description": SKILL_META["description"],
            "args": SKILL_META["args"], "run": _run}


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'email_marketing',
    'description': "Email marketing: contacts aur campaigns sambhalo. Actions: 'add_contact' (name, email, tags), 'import_csv' (path), 'list_contacts' (tag), 'list_tem...",
    'color': '#E11D48',
    'emoji': '📣',
    'vibe': 'helpful, direct, plain-English',
    "services": ['action', 'name', 'email', 'tags', 'path', 'template', 'tag_filter', 'scheduled_at'],
}
