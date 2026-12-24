# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""WhatsApp Auto-Munshi — dukaan ke WhatsApp ka khudkar jawab dene wala.

Sits in front of the v2 WhatsApp bridge/webhook receiver. Every incoming
customer message goes through :class:`Munshi` first:

* **greeting / rate inquiry / stock check** — answered from the editable
  ``munshi_faq.yaml`` (Roman Urdu, user-editable, no code changes).
* **order / human handoff** — forwarded to the owner's number; the customer
  gets a polite confirmation.
* **working hours** — outside ``munshi.working_hours`` customers get the
  "dukaan band hai" message (the owner always gets through).
* **owner controls** — only ``munshi.owner_number`` can toggle:
  ``munshi band karo`` / ``munshi chalu karo``.
* **privacy** — unknown customers never see business internals. Shop numbers
  (sales/udhar via :mod:`core.business`) are answered only when the *owner*
  asks; everyone else gets FAQ text or a "malik se baat karayen" fallback.
* **unknown intent from the owner** — falls through to the full assistant
  (``main.handle_turn``), so the owner keeps the complete MBA JINN.

Run standalone: ``python -m core.munshi [--config config.yaml]``
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import yaml

from .config import get, load_config
from .whatsapp import WhatsAppClient
from . import business as business_mod

DEFAULT_FAQ_FILE = "munshi_faq.yaml"

# (intent, [triggers]) — order matters: owner toggles first, then specific.
_INTENTS = [
    ("owner_off", ["munshi band karo", "munshi off karo", "munshi stop karo",
                   "band kar do munshi", "munshi ko band karo"]),
    ("owner_on", ["munshi chalu karo", "munshi on karo", "munshi start karo",
                  "chalu kar do munshi", "munshi ko chalu karo"]),
    ("human_handoff", ["malik se", "owner se", "insan se baat", "banday se baat",
                       "call karo", "phone karo", "malik ko bulao", "manager se",
                       "admi se baat", "khud baat karo"]),
    ("order", ["order", "mangwana hai", "bhej do", "bhejo", "chahiye",
               "book karna", "book karo", "le lena hai", "parcel kar do"]),
    ("rate_inquiry", ["rate", "qeemat", "price", "kitne ka", "kya rate",
                      "paisa", "daam", "kimat"]),
    ("stock_check", ["stock", "available", "hai kya", "mil jayega",
                     "dastiyab hai", "dastiyab", "mojood hai"]),
    ("greeting", ["salam", "assalam", "aoa", "hello", "hey", "adab",
                  "good morning", "good evening", "good afternoon"]),
]


def _digits(s) -> str:
    return "".join(ch for ch in str(s or "") if ch.isdigit())


def _word_re(trigger: str) -> str:
    # Whole-word/phrase match so "hi" never fires inside "chahiye".
    return r"\b" + re.escape(trigger.strip()) + r"\b"


def classify(text: str):
    """Return the intent name for *text*, or ``None`` if unknown."""
    t = (text or "").lower()
    for intent, triggers in _INTENTS:
        for trig in triggers:
            if re.search(_word_re(trig), t):
                return intent
    return None


def _faq_lookup(text: str, faqs: list):
    t = (text or "").lower()
    best, best_score = None, 0
    for item in faqs or []:
        triggers = item.get("triggers", []) or []
        score = sum(1 for trig in triggers if trig and re.search(_word_re(str(trig)), t))
        if score > best_score:
            best, best_score = item.get("answer"), score
    return best


class Munshi:
    """Auto-replies to dukaan WhatsApp messages per config + FAQ."""

    def __init__(self, cfg: dict, faq: dict = None, sender=None,
                 business_fn=None, now_fn=None):
        self.cfg = cfg or {}
        mcfg = get(self.cfg, "munshi", {}) or {}
        self.enabled = bool(mcfg.get("enabled", False))
        self.owner = _digits(mcfg.get("owner_number", ""))
        wh = mcfg.get("working_hours", {}) or {}
        self.wh_start = int(wh.get("start", 9) or 9)
        self.wh_end = int(wh.get("end", 21) or 21)
        faq_file = mcfg.get("faq_file") or DEFAULT_FAQ_FILE
        self.faq = faq if faq is not None else self.load_faq(faq_file)
        self.sender = sender
        self.business_fn = business_fn
        self._now = now_fn or _dt.datetime.now

    @staticmethod
    def load_faq(path: str) -> dict:
        with open(os.path.expanduser(path), encoding="utf-8") as fh:
            data = yaml.safe_load(fh) or {}
        data.setdefault("faqs", [])
        return data

    # -- helpers -----------------------------------------------------------
    def _is_owner(self, from_jid: str) -> bool:
        return bool(self.owner) and _digits(from_jid).endswith(self.owner[-10:] or self.owner)

    def _within_hours(self) -> bool:
        hour = self._now().hour
        if self.wh_start <= self.wh_end:
            return self.wh_start <= hour < self.wh_end
        return hour >= self.wh_start or hour < self.wh_end  # overnight shift

    def _notify_owner(self, text: str):
        if not self.sender or not self.owner:
            return
        try:
            self.sender.send_message(self.owner, text)
        except Exception:
            traceback.print_exc()  # never crash the receiver on a notify failure

    def classify(self, text: str):
        return classify(text)

    # -- main entry ---------------------------------------------------------
    def handle(self, from_jid: str, body: str):
        """Return the auto-reply, or ``None`` to fall through to the assistant."""
        text = (body or "").strip()
        if not text:
            return None
        is_owner = self._is_owner(from_jid)
        intent = self.classify(text)

        # Owner toggles work even while the munshi is off (else it could never restart).
        if intent in ("owner_on", "owner_off") and is_owner:
            self.enabled = (intent == "owner_on")
            return ("Munshi chalu kar diya hai. Ab dukaan ke messages ka jawab main dunga."
                    if self.enabled else
                    "Munshi band kar diya hai. Ab messages ka jawab aap khud dein.")

        if not self.enabled:
            return None

        # Phase 2 (v11): INTENT FIRST, working-hours SECOND.
        # The old order checked working hours before intent, so outside
        # 9-21 every customer message — greeting, rate question, even an
        # order — got the blunt "Dukaan band hai." reply, and the behaviour
        # tests failed whenever the clock was outside working hours.
        # New order:
        #   1. Informational intents (greeting / rate / stock) + FAQ answers
        #      are answered any time — no human is needed for them.
        #   2. Transactional intents (order / human handoff) outside hours
        #      get the closed message (the owner is NOT woken at night).
        #   3. Unknown intent: FAQ first, then the closed message outside
        #      hours, else the bounded unknown reply.
        # The owner always bypasses the hours gate (unchanged).
        faq = self.faq
        closed = (not self._within_hours()) and not is_owner

        if intent == "greeting":
            return faq.get("greeting") or "Assalam-o-Alaikum! Farmaiye, kya chahiye?"

        if intent in ("rate_inquiry", "stock_check"):
            answer = _faq_lookup(text, faq.get("faqs"))
            if answer:
                return answer
            # Shop internals (sales/udhar numbers) — owner only, never customers.
            if is_owner and self.business_fn:
                try:
                    return self.business_fn(text)
                except Exception as exc:
                    return f"Hisab nikalte waqt masla: {exc}"
            return faq.get("no_answer") or (
                "Is ka jawab malik hi de sakta hai. Thori der me rabta karte hain.")

        if intent == "order":
            if closed:
                return faq.get("closed_message") or (
                    "Dukaan is waqt band hai. Hamari timings subah 9 se raat 9 tak hain. "
                    "Subah rabta karein, shukriya!")
            self._notify_owner(f"Naya order ({from_jid}): {text}")
            return ("Order note kar liya hai! Malik jald aap se rabta karega. Shukriya!")

        if intent == "human_handoff":
            if closed:
                return faq.get("closed_message") or (
                    "Dukaan is waqt band hai. Hamari timings subah 9 se raat 9 tak hain. "
                    "Subah rabta karein, shukriya!")
            self._notify_owner(f"Customer {from_jid} malik se baat karna chahta hai: {text}")
            return "Malik ko ittila de di hai, wo jald rabta karega."

        # Unknown intent: the owner falls through to the full assistant, but first
        # the FAQ gets a chance (timings, address, delivery ...). Customers get
        # a polite bounded reply and never see business internals.
        if not is_owner:
            answer = _faq_lookup(text, faq.get("faqs"))
            if answer:
                return answer
            if closed:
                return faq.get("closed_message") or (
                    "Dukaan is waqt band hai. Hamari timings subah 9 se raat 9 tak hain. "
                    "Subah rabta karein, shukriya!")
            return faq.get("unknown_reply") or (
                "Samajh nahi aaya. Aap rate, stock, timing ya order ke baare me "
                "pooch sakte hain.")
        return None

    def wrap_turn_fn(self, turn_fn):
        """Adapt ``turn_fn(body)`` to ``turn_fn(body, from_jid)`` with munshi first."""

        def _wrapped(body, from_jid=""):
            try:
                reply = self.handle(from_jid, body)
            except Exception:
                traceback.print_exc()
                reply = None
            if reply is not None:
                return reply
            return turn_fn(body)

        return _wrapped


# ---------------------------------------------------------------------------
# Standalone runner: python -m core.munshi
# ---------------------------------------------------------------------------

class _NoLLM:
    def chat(self, messages, **kw):
        raise RuntimeError("Koi LLM configure nahi — config.yaml me llm section dekhein.")

    def plan(self, prompt, tools):
        raise RuntimeError("Koi LLM configure nahi.")


def _build_ctx(cfg: dict) -> dict:
    from . import license_check as license_mod, memory as memory_mod
    from . import llm as llm_mod, skills as skills_mod

    data_dir = os.path.expanduser(get(cfg, "paths.data_dir", "~/.stonic"))
    os.makedirs(data_dir, exist_ok=True)
    lic = license_mod.check_license(cfg)
    try:
        llm_client = llm_mod.make_llm(cfg)
    except (RuntimeError, ValueError):
        llm_client = _NoLLM()
    skills = skills_mod.load_skills(os.path.expanduser(get(cfg, "paths.skills_dir", "skills")))
    mem = memory_mod.Memory(os.path.join(data_dir, "memory.db"))
    return {"config": cfg, "memory": mem, "llm": llm_client, "skills": skills,
            "license": lic, "limited": not lic.get("features_full", True),
            "interactive": False}


def run(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="MBA JINN Auto-Munshi — dukaan ke WhatsApp messages ka khudkar jawab.")
    ap.add_argument("--config", default="config.yaml", help="Config file ka path.")
    args = ap.parse_args(argv)

    cfg = load_config(args.config)
    ctx = _build_ctx(cfg)
    sender = WhatsAppClient(get(cfg, "whatsapp.bridge_url", "http://127.0.0.1:8762"))
    munshi = Munshi(cfg, sender=sender,
                    business_fn=lambda q: business_mod.answer_question(q, cfg))

    import main as main_mod
    fallback = lambda body: main_mod.handle_turn(body, ctx)
    turn_fn = munshi.wrap_turn_fn(fallback)
    port = int(get(cfg, "whatsapp.webhook_port", 8763) or 8763)

    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _json(self, code, obj):
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            try:
                if self.path != "/whatsapp/incoming":
                    return self._json(404, {"ok": False})
                length = int(self.headers.get("Content-Length") or 0)
                raw = (self.rfile.read(length) or b"").decode("utf-8", "replace")
                data = json.loads(raw or "{}")
                frm, body = str(data.get("from") or ""), str(data.get("body") or "")
                if not frm or not body:
                    return self._json(400, {"ok": False, "error": "from/body required"})
                print(f"[munshi] {frm}: {body[:80]}", flush=True)
                reply = turn_fn(body, frm) or "..."
                try:
                    sender.send_message(frm, reply)
                except Exception as exc:
                    print(f"[munshi] reply send failed: {exc}", flush=True)
                return self._json(200, {"ok": True})
            except Exception:
                traceback.print_exc()
                try:
                    self._json(500, {"ok": False})
                except Exception:
                    pass

    print(f"[munshi] Auto-Munshi sun raha hai :{port}  "
          f"(enabled={munshi.enabled}, owner={'set' if munshi.owner else 'NOT SET'})", flush=True)
    if not munshi.owner:
        print("[munshi] WARNING: munshi.owner_number khaali hai — owner controls kaam nahi karenge.",
              flush=True)
    ThreadingHTTPServer(("127.0.0.1", port), _Handler).serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
