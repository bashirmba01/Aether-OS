# MBA JINN — (c) 2026 Bashir — MIT License.
"""Teach mode (GUI) — "dekho main kya karta hun", phir "wahi kaam kar do".

v8 ke ``core/teach.py`` ko HAATH NAHI lagaya — ye click-by-click variant hai:
``start_gui_teaching(name)`` → pynput recorder + har click par chhota
screenshot crop (template) save hota hai, taake replay image-anchored ho
(coordinates idhar-udhar hon to bhi button pehchana jaye).

Replay ``core/hands.py`` ke safety gates se guzarta hai: hands.enabled,
interactive confirm, blocklist, emergency stop, dry-run.
"""

from __future__ import annotations

import json
import os
import time

from . import hands as hands_mod
from .config import get

_SESSIONS: dict = {}


def _base_dir(config: dict) -> str:
    explicit = get(config, "hands.template_dir", None)
    if explicit:
        d = os.path.expanduser(str(explicit))
    else:
        d = os.path.expanduser("~/.mba-jinn/teach_gui")
        legacy = os.path.expanduser("~/.stonic/teach_gui")
        if not os.path.isdir(d) and os.path.isdir(legacy):
            d = legacy
    os.makedirs(d, exist_ok=True)
    return d


def _session_path(config: dict, name: str) -> str:
    safe = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in name)[:60]
    return os.path.join(_base_dir(config), f"{safe}.json")


def _templates_dir(config: dict, name: str) -> str:
    safe = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in name)[:60]
    d = os.path.join(_base_dir(config), f"{safe}_templates")
    os.makedirs(d, exist_ok=True)
    return d


def start_gui_teaching(name: str, config: dict | None = None) -> str:
    """GUI teaching shuru karo — clicks/keys record + har click ka template crop."""
    cfg = config or {}
    name = (name or "").strip()
    if not name:
        return "Kaam ka naam do, misal: start_gui_teaching('bill banana')."
    try:
        hands_mod._gates(cfg)
    except hands_mod.HandsError as exc:
        return str(exc)
    if name in _SESSIONS:
        return f"'{name}' pehle se record ho raha hai — pehle stop karo."

    rec = hands_mod.Recorder(cfg)
    tdir = _templates_dir(cfg, name)
    click_count = {"n": 0}
    orig_click = rec._on_click

    def _on_click_with_template(x, y, button, pressed):
        orig_click(x, y, button, pressed)
        if pressed and rec.recording:
            # har click ka chhota crop save karo (image-anchored replay ke liye)
            try:
                pg = hands_mod._load_pyautogui()
                shot = pg.screenshot()
                w, h = shot.size
                box = (max(0, int(x) - 70), max(0, int(y) - 70),
                       min(w, int(x) + 70), min(h, int(y) + 70))
                crop = shot.crop(box)
                click_count["n"] += 1
                tpath = os.path.join(tdir, f"click{click_count['n']:03d}.png")
                crop.save(tpath)
                rec.events[-1]["template"] = tpath
            except Exception:
                pass

    rec._on_click = _on_click_with_template
    try:
        rec.start()
    except hands_mod.HandsError as exc:
        return str(exc)
    _SESSIONS[name] = {"recorder": rec, "started": time.time()}
    return (f"Seekh raha hun (GUI): '{name}'. Apna kaam karo — har click/key note "
            f"ho raha hai. Khatam ho to bolo \"sikhana band karo\".")


def stop_gui_teaching(config: dict | None = None) -> str:
    """Recording roko, session save karo, khulasa do."""
    cfg = config or {}
    if not _SESSIONS:
        return "Koi GUI teaching record nahi ho rahi."
    name, sess = next(reversed(list(_SESSIONS.items())))
    events = sess["recorder"].stop()
    del _SESSIONS[name]
    kinds: dict = {}
    for e in events:
        kinds[e.get("kind", "?")] = kinds.get(e.get("kind", "?"), 0) + 1
    path = _session_path(cfg, name)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"name": name, "saved_at": time.time(), "events": events},
                  fh, ensure_ascii=False, indent=1)
    summary = ", ".join(f"{v} {k}" for k, v in sorted(kinds.items()))
    return (f"Sikhana khatam: '{name}' — {len(events)} actions "
            f"({summary or 'kuch nahi'}). Replay ke liye bolo \"wahi kaam kar do: {name}\".")


def list_gui_teachings(config: dict | None = None) -> str:
    d = _base_dir(config or {})
    names = sorted(f[:-5] for f in os.listdir(d) if f.endswith(".json"))
    if not names:
        return "Koi GUI teaching save nahi hai."
    return "Seekhe hue kaam:\n" + "\n".join(f"- {n}" for n in names)


def _load_session(config: dict, name: str) -> dict | None:
    path = _session_path(config, name or "")
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def replay_gui(name: str, config: dict | None = None, confirmed: bool = False,
               interactive: bool = True, dry_run: bool = False) -> str:
    """Seekha hua kaam dobara chalao — fail-closed: confirm ke baghair nahi."""
    cfg = config or {}
    sess = _load_session(cfg, name)
    if not sess:
        return f"'{name}' nahi mila. list_gui_teachings se naam dekho."
    events = sess.get("events", [])
    # clicks jinke template hain → image-anchored replay
    actions = []
    for e in events:
        e = dict(e)
        if e.get("kind") == "click" and e.get("template") \
                and os.path.exists(e["template"]):
            e = {"ts": e["ts"], "kind": "click_image", "template": e["template"]}
        actions.append(e)
    if dry_run:
        return hands_mod.describe_events(actions, cfg)
    if not confirmed:
        preview = hands_mod.describe_events(actions, cfg)
        return (f"Pehle confirm karo — bolo \"haan chalao\".\n{preview}\n\n"
                f"Note: replay ke darmiyan \"ruko\" kaho to ruk jayega.")
    try:
        return hands_mod.replay(actions, cfg, interactive=interactive)
    except hands_mod.HandsError as exc:
        return str(exc)
