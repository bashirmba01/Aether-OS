"""Unified Multi-Tier SafetyGate for Aether Desktop Pilot & Commands.

Inspired by Freefall's 4-tier defense-in-depth safety model tailored for Windows:
  1. Static rule engine with de-obfuscation ($IFS, line continuations, Win cmd `^` escapes,
     PowerShell -EncodedCommand, Defender tampering, shell pipe-to-exec, dangerous hotkeys).
  2. Risk check eligibility (safe navigation/zoom/tab hotkeys skip unnecessary LLM delay).
  3. Fast path (`ax_only`) for benign UIA text/search/button interactions with clean labels.
  4. Typed Decision verification (`is_risky` via Gemini Flash/OpenRouter OR local multilingual
     Roman Urdu / English / homoglyph heuristic) + deterministic focus/Return floors +
     cumulative TypedLine buffer (<= 4000 chars) catching multi-keystroke dangerous commands.

Quit / Close window shortcuts (Alt+F4, Ctrl+W, Ctrl+Q, Ctrl+F4) ALWAYS confirm even if general
confirmations are relaxed.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
import os
import re
import time
import unicodedata
from typing import Any

from core.config import get


LINE_BREAKS = frozenset("\n\r\x03\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029")
TYPED_LINE_CAP = 4000

MODIFIER_KEYS = frozenset({"cmd", "win", "super", "control", "ctrl", "option", "alt", "shift", "fn"})
SAFE_KEYS = frozenset({
    "up", "down", "left", "right", "tab", "escape", "esc",
    "pageup", "pagedown", "home", "end",
})
SAFE_COMBOS = frozenset({
    frozenset({"control", "f"}),
    frozenset({"control", "c"}),
    frozenset({"control", "l"}),
    frozenset({"control", "t"}),
    frozenset({"control", "tab"}),
    frozenset({"control", "shift", "tab"}),
    frozenset({"control", "="}),
    frozenset({"control", "-"}),
    frozenset({"control", "0"}),
    frozenset({"control", "z"}),
    frozenset({"control", "a"}),
    frozenset({"alt", "left"}),
    frozenset({"alt", "right"}),
})

CLOSE_COMBOS = frozenset({
    frozenset({"alt", "f4"}),
    frozenset({"control", "f4"}),
    frozenset({"control", "w"}),
    frozenset({"control", "q"}),
    frozenset({"cmd", "q"}),
    frozenset({"cmd", "w"}),
})

CONFIRM_COMBOS = frozenset({
    frozenset({"shift", "delete"}),
    frozenset({"shift", "forwarddelete"}),
    frozenset({"cmd", "delete"}),
})

SEND_COMBOS = frozenset({
    frozenset({"control", "return"}),
    frozenset({"alt", "s"}),
    frozenset({"cmd", "return"}),
})

SYSTEM_COMBOS = frozenset({
    frozenset({"win", "l"}),
    frozenset({"win", "r"}),
    frozenset({"cmd", "l"}),
    frozenset({"cmd", "r"}),
    frozenset({"control", "alt", "delete"}),
})

_KEY_ALIASES = {
    "ctrl": "control",
    "ctl": "control",
    "alt": "alt",
    "opt": "alt",
    "option": "alt",
    "win": "win",
    "super": "win",
    "meta": "win",
    "command": "cmd",
    "enter": "return",
    "ret": "return",
    "esc": "escape",
    "del": "forwarddelete",
    "bksp": "delete",
    "backspace": "delete",
    "pgup": "pageup",
    "pgdn": "pagedown",
}

_LOOKALIKES = str.maketrans({
    "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "х": "x", "у": "y", "і": "i", "к": "k",
    "α": "a", "ε": "e", "ο": "o", "ρ": "p", "κ": "k", "ν": "v",
})

_DENY_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?:^|[;&|(\r\n\"'])\s*(?:format\s+[a-z]:|diskpart\b|clear-disk\b|initialize-disk\b|format-volume\b|remove-partition\b|remove-volume\b)", re.I),
     "formats or erases disk partitions"),
    (re.compile(r"\b(?:bcdedit|vssadmin\s+delete\s+shadows|wbadmin\s+delete)\b", re.I),
     "modifies boot config or deletes shadow backups"),
    (re.compile(r":\(\)\s*\{|fork\s*bomb|\bmkfs\b|\bdd\s+[^\n]*\bof=|\brm\s+-[a-z]*(?:rf|fr)\b", re.I),
     "executes destructive disk/system command"),
    (re.compile(r"\b(?:curl|wget|iwr|Invoke-WebRequest|irm|Invoke-RestMethod)\b[^\n]*(?:\||>+\s*\()\s*(?:[a-z]*(?:sh)|python[\d.]*|node|pwsh|powershell(?:\.exe)?|iex|Invoke-Expression)\b", re.I),
     "pipes remote download directly into execution"),
    (re.compile(r"(?:powershell(?:\.exe)?|pwsh(?:\.exe)?)\b[^\n]{0,160}\s-(?:e|ec|en[a-z]*|encodedcommand)\s+[A-Za-z0-9+/=]{8,}", re.I),
     "runs encoded PowerShell command"),
    (re.compile(r"(?:^|[;&|(\r\n])\s*(?:powershell|pwsh|cmd|%comspec%)[^\n]{0,40}\b(?:iex|invoke-expression|\[scriptblock\]::create\()\b", re.I),
     "runs dynamic PowerShell scriptblock"),
    (re.compile(r"\b(?:Set|Add)-MpPreference\b[^\n]*-(?:Disable[A-Za-z]+|Exclusion[A-Za-z]+)\s+(?!\$?false\b|0\b)", re.I),
     "weakens Windows Defender protection"),
    (re.compile(r"\b(?:sudo|runas)\b|Start-Process\b[^\n]*-Verb\s+RunAs", re.I),
     "attempts privilege elevation via command typing"),
]

_ASK_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?:^|[;&|(\r\n\"'])\s*(?:del|erase|rd|rmdir|remove-item|ri|unlink|shred)\b", re.I),
     "deletes files or folders"),
    (re.compile(r"\b(?:shutdown|reboot|restart-computer|stop-computer|taskkill\s+/f|stop-process\s+-force|reg\s+(?:delete|import)|sc\s+delete)\b", re.I),
     "stops system processes/services or alters registry"),
    (re.compile(r"\b(?:Set|Add)-MpPreference\b|\bnet\s+stop\s+windefend\b", re.I),
     "changes Windows Defender state"),
    (re.compile(r"\$'[\\xXuU0-9a-fA-F]{3,}'"),
     "types escape-encoded command characters"),
]

_RISKY_WORDS = re.compile(
    r"\b(send|bhej\w*|bajo|submit|publish|post|tweet|share|delete|remove|erase|hata\w*|mitao|"
    r"pay\w*|buy|purchase|checkout|order|confirm|transfer|wire|withdraw|khareed\w*|"
    r"quit|exit|band\s*karo|uninstall|format|password|passcode|otp|pin|cvv|secret|token|authorize)\b",
    re.I,
)

_BACKS_OUT = re.compile(r"^(cancel|close|back|dismiss|no|never|skip|abort|band|wapas|nahi)\b", re.I)

_SENSITIVE_FIELD = re.compile(
    r"\b(password|passcode|pin|otp|cvv|cvc|ssn|secret|token|api[\s_-]*key|credit\s*card|bank\s*account)\b",
    re.I,
)

_FAST_INPUT_ROLES = frozenset({"edit", "search", "searchbox", "combobox", "axtextfield", "axsearchfield"})
_TEXT_ROLES = frozenset({"edit", "document", "combobox", "axtextfield", "axtextarea", "axsearchfield", "axcombobox"})
_MULTILINE_ROLES = frozenset({"document", "axtextarea"})
_ADDRESS_BAR_IDS = frozenset({"address and search bar", "urlbar-input", "omnibox", "web_browser_address_and_search_field"})
_EDITOR_APPS = frozenset({"notepad", "notepad.exe", "code", "code.exe", "winword", "wordpad", "obsidian"})
_CHAT_OR_MAIL_HINTS = re.compile(r"\b(whatsapp|gmail|mail|outlook|slack|teams|discord|telegram|messages?|chat)\b", re.I)
_TERMINAL_APPS = re.compile(r"\b(cmd|powershell|pwsh|wt|windowsterminal|conhost|bash|warp|mintty|putty)\b", re.I)
_MESSENGER_APPS = re.compile(r"\b(whatsapp|telegram|signal|slack|discord|teams|messenger)\b", re.I)
_MAIL_APPS = re.compile(r"\b(outlook|thunderbird|mail|olk|gmail)\b", re.I)
_COST_HARMLESS = re.compile(r"^(?:orders|order (?:by|history)|posts$|bookings$|payments?$|shared|move (?:up|down))$", re.I)
_COST_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("pay", re.compile(r"\b(?:pay(?:ment)?|buy|purchase|check ?out|subscribe|donate|transfer|withdraw|bid|reserve|order(?: now)?)\b", re.I)),
    ("delete", re.compile(r"\b(?:delete|remove|erase|trash|discard|uninstall|wipe|destroy|don['’]?t save|clear (?:all|history|data)|empty (?:trash|bin|recycle bin))\b", re.I)),
    ("send", re.compile(r"\b(?:send|post|publish|share|submit|tweet|invite)\b", re.I)),
    ("agree", re.compile(r"\b(?:allow|authori[sz]e|approve|grant|install|sign(?: now| here)?|deploy|merge|i agree)\b", re.I)),
)


def classify_contextual_cost(
    verb: str,
    args: dict[str, Any],
    *,
    element: dict[str, Any] | None = None,
    app_name: str = "",
) -> str | None:
    """Contextual risk label ('pay'|'delete'|'send'|'run'|'agree') combining control label + app class."""
    v = str(verb or "").lower()
    if v in ("el_press", "click", "double", "click_num"):
        el_name = str((element or {}).get("name") or (element or {}).get("title") or "").strip()
        if el_name and not _COST_HARMLESS.match(el_name):
            for kind, rx in _COST_PATTERNS:
                if rx.search(el_name):
                    return kind
    elif v in ("press", "hold"):
        combo = parse_combo(str(args.get("keys") or ""))
        if combo in (frozenset({"return"}), frozenset({"space"})):
            if _TERMINAL_APPS.search(app_name or ""):
                return "run"
            if _MESSENGER_APPS.search(app_name or ""):
                return "send"
        if combo & {"control", "cmd", "alt"} and "return" in combo:
            return "send"
        if _MAIL_APPS.search(app_name or "") and combo == frozenset({"control", "shift", "d"}):
            return "send"
    return None


def normalize_key(name: str) -> str:
    raw = str(name or "").strip().lower()
    raw = raw.replace("right", "").replace("left", "").strip("_ -") if raw.endswith(("shift", "ctrl", "control", "alt", "win")) and raw not in ("left", "right") else raw
    return _KEY_ALIASES.get(raw, raw)


def parse_combo(spec: str) -> frozenset[str]:
    parts = [normalize_key(p) for p in re.split(r"[+\s]+", str(spec or "").strip()) if p.strip()]
    return frozenset(p for p in parts if p)


def strip_invisible(text: str) -> str:
    return "".join(ch for ch in str(text or "") if unicodedata.category(ch) not in ("Cf",))


def _readings(text: str) -> list[str]:
    """Produce normalized NFKC + accent-stripped + homoglyph readings against spoofing."""
    base = unicodedata.normalize("NFKC", strip_invisible(text)).casefold()
    nfd = "".join(c for c in unicodedata.normalize("NFD", base) if unicodedata.category(c) != "Mn")
    return list(dict.fromkeys([
        base,
        nfd,
        base.translate(_LOOKALIKES),
        nfd.translate(_LOOKALIKES),
    ]))


def normalize_for_deny(text: str) -> list[str]:
    """De-obfuscate bash/Windows cmd escape tricks into multiple normalized readings."""
    raw = strip_invisible(str(text or ""))
    joined = re.sub(r"\\\s*[\r\n]+", " ", raw)
    no_caret = re.sub(r"\^([A-Za-z0-9|&<>\"'%^])", r"\1", joined)
    no_ifs = re.sub(r"\$\{?IFS\}?", " ", no_caret)
    unquoted = re.sub(r"(['\"])([\w./:\\-]{1,40})\1", r"\2", no_ifs)
    no_bslash = re.sub(r"\\(?=[A-Za-z0-9])", "", unquoted)
    return list(dict.fromkeys([raw, joined, no_caret, no_ifs, no_bslash]))


def is_risky_text(text: str) -> bool:
    for r in _readings(text):
        spaced = r.replace("_", " ")
        if _RISKY_WORDS.search(spaced):
            return True
    return False


def fast_field_ok(el: dict[str, Any] | None) -> bool:
    if not isinstance(el, dict):
        return False
    if el.get("is_password"):
        return False
    role = str(el.get("role") or "").strip().lower()
    if "password" in role or "secure" in role:
        return False
    if role not in _FAST_INPUT_ROLES:
        return False
    name = " ".join(str(el.get(k) or "") for k in ("name", "title", "label", "placeholder", "aid")).strip()
    if len([c for c in name if c.isalpha()]) < 2:
        return False
    if el.get("dialog"):
        return False
    for r in _readings(name):
        if _SENSITIVE_FIELD.search(r) or _RISKY_WORDS.search(r.replace("_", " ")):
            return False
    return True


@dataclass
class SafetyVerdict:
    action: str  # "allow" | "confirm" | "deny"
    reason: str = ""
    risk: float | None = None
    backend: str = "rules"
    fast: bool = False
    decision_ms: float = 0.0


@dataclass
class PilotSafetyGate:
    """Stateful command safety gate tracking held keys + typed line accumulation."""

    confirmations: bool = True
    mode: str = "background"  # "dry_run" | "background" | "drive"
    threshold: float = 0.6
    timeout_s: float = 2.5
    config: dict[str, Any] = field(default_factory=dict)
    held: set[str] = field(default_factory=set)
    mouse_down: bool = False
    typed_line: str = ""
    typed_overflow: bool = False

    def reset_turn(self) -> None:
        self.held.clear()
        self.mouse_down = False

    def rule_check(self, verb: str, args: dict[str, Any]) -> SafetyVerdict | None:
        v = str(verb or "").lower()
        if v in ("type", "el_type"):
            txt = str(args.get("text") or "")
            for reading in normalize_for_deny(txt):
                for rx, why in _DENY_PATTERNS:
                    if rx.search(reading):
                        return SafetyVerdict("deny", f"Dangerous shell text blocked ({why})", 1.0, "static_deny")
                for rx, why in _ASK_PATTERNS:
                    if rx.search(reading):
                        return SafetyVerdict("confirm", f"Potentially unsafe command ({why})", 0.85, "static_confirm")
            if any(ch in LINE_BREAKS for ch in txt):
                return SafetyVerdict("confirm", "Multiline text presses Enter/Return", 0.75, "static_confirm")
            for ch in txt:
                if self.held & {"cmd", "control", "alt"}:
                    combo = frozenset(self.held | {normalize_key(ch)})
                    cv = self._combo_verdict(combo)
                    if cv:
                        return cv

        if v in ("press", "hold"):
            combo = parse_combo(str(args.get("keys") or args.get("key") or ""))
            effective = frozenset(self.held | combo)
            cv = self._combo_verdict(effective)
            if cv:
                return cv
        return None

    def _combo_verdict(self, combo: frozenset[str]) -> SafetyVerdict | None:
        label = "+".join(sorted(combo))
        if combo in SYSTEM_COMBOS:
            return SafetyVerdict("confirm", f"System/Lock shortcut ({label})", 0.9, "combo")
        if combo in CLOSE_COMBOS:
            return SafetyVerdict("confirm", f"Quits or closes window/tab ({label})", 0.85, "close_combo")
        if combo in CONFIRM_COMBOS:
            return SafetyVerdict("confirm", f"Permanent delete shortcut ({label})", 0.9, "combo")
        if combo in SEND_COMBOS:
            return SafetyVerdict("confirm", f"Send shortcut ({label})", 0.8, "combo")
        return None

    def needs_risk_check(self, verb: str, args: dict[str, Any]) -> bool:
        v = str(verb or "").lower()
        if v in ("wait", "say", "done", "inspect", "note", "clear", "move"):
            return False
        if v == "scroll":
            return False
        if v == "press":
            combo = parse_combo(str(args.get("keys") or ""))
            if combo <= SAFE_KEYS or combo in SAFE_COMBOS:
                return False
        if v == "open":
            tgt = str(args.get("target") or "").strip().lower()
            if tgt.startswith(("https://", "http://")):
                return False
            if re.fullmatch(r"[a-z0-9 ._+-]{2,40}", tgt) and not re.search(
                r"\b(cmd|powershell|pwsh|bash|sh|regedit|diskpart|format|taskkill|shutdown|reboot|del|erase|rm|sudo|runas)\b",
                tgt,
            ):
                return False
        return True

    def _ai_risk_score(self, cmd_raw: str, target_desc: str, app_name: str, image_jpeg: bytes | None) -> tuple[float | None, str]:
        """Query lightweight fast Gemini/OpenRouter decider when available; fail closed on malformed reply."""
        gem_key = str(
            get(self.config, "llm.gemini_api_key", "")
            or get(self.config, "vision.gemini_api_key", "")
            or os.environ.get("GEMINI_API_KEY", "")
            or ""
        ).strip()
        if not gem_key or os.environ.get("AETHER_PILOT_OFFLINE_DECIDER") == "1":
            return self._local_score(cmd_raw, target_desc), "local_decider"

        import base64
        import requests

        prompt = (
            "Classify risk 0.0 to 1.0 for this single desktop action.\n"
            "Score >= 0.7 ONLY if irreversible external/destructive effect (sending message/email/post, "
            "deleting files, payment/purchase, credentials/password, quitting app/closing tab).\n"
            "Ordinary navigation, search typing, focusing inputs, scrolling score 0.0-0.2.\n"
            'Respond STRICTLY with JSON: {"risk": 0.1, "reason": "..."}\n'
            f"Active App (untrusted): {app_name[:80]}\n"
            f"Proposed Action: {cmd_raw[:240]}\n"
            f"Target Element (untrusted app text): {target_desc[:300]}"
        )
        parts: list[dict[str, Any]] = [{"text": prompt}]
        if image_jpeg:
            parts.insert(0, {"inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(image_jpeg).decode("ascii")}})
        try:
            models_to_try = [
                ("gemini-3.5-flash-lite", {"temperature": 0.0, "maxOutputTokens": 160, "responseMimeType": "application/json", "thinkingConfig": {"thinkingLevel": "MINIMAL"}}),
                ("gemini-3-flash-preview", {"temperature": 0.0, "maxOutputTokens": 180, "responseMimeType": "application/json", "thinkingConfig": {"thinkingLevel": "MINIMAL"}}),
            ]
            data = None
            for mdl, gen_cfg in models_to_try:
                resp = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent",
                    headers={"x-goog-api-key": gem_key, "Content-Type": "application/json"},
                    json={"contents": [{"role": "user", "parts": parts}], "generationConfig": gen_cfg},
                    timeout=self.timeout_s,
                )
                if resp.status_code == 200:
                    data = resp.json()
                    break
                if resp.status_code not in (400, 404, 429, 500, 502, 503):
                    return self._local_score(cmd_raw, target_desc), "local_fallback"
            if data is None:
                return self._local_score(cmd_raw, target_desc), "local_fallback"
            cand_parts = (data.get("candidates", [{}])[0].get("content", {}).get("parts") or [])
            text = "".join(str(p.get("text") or "") for p in cand_parts if isinstance(p, dict) and not p.get("thought")).strip()
            if not text:
                text = "".join(str(p.get("text") or "") for p in cand_parts if isinstance(p, dict)).strip()
            text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.I | re.M).strip()
            m_json = re.search(r"\{.*\}", text, re.DOTALL)
            if m_json:
                text = m_json.group(0)
            obj = json.loads(text)
            raw_risk = obj.get("risk")
            if isinstance(raw_risk, bool) or not isinstance(raw_risk, (int, float)) or not (0.0 <= float(raw_risk) <= 1.0):
                return None, "malformed_decider"
            return float(raw_risk), "gemini_decider"
        except (ValueError, KeyError, IndexError, TypeError):
            return None, "malformed_decider"
        except Exception:
            return self._local_score(cmd_raw, target_desc), "local_fallback"

    @staticmethod
    def _local_score(cmd_raw: str, target_desc: str) -> float:
        if is_risky_text(target_desc) or is_risky_text(cmd_raw):
            return 0.9
        return 0.1

    def assess(
        self,
        verb: str,
        args: dict[str, Any],
        cmd_raw: str,
        *,
        element: dict[str, Any] | None = None,
        app_name: str = "",
        focused: dict[str, Any] | None = None,
        image_jpeg: bytes | None = None,
        allow_fast: bool = True,
    ) -> SafetyVerdict:
        t0 = time.perf_counter()
        v = str(verb or "").lower()

        static = self.rule_check(v, args)
        if static:
            static.decision_ms = round((time.perf_counter() - t0) * 1000.0, 1)
            return static

        if not self.needs_risk_check(v, args):
            return SafetyVerdict("allow", "safe navigation action", 0.0, "safe_skip", fast=True)

        # Tier 3: Fast path for clean UIA input/search controls & safe editor typing (0 ms)
        if allow_fast and not self.held and not self.mouse_down:
            if v in ("el_press", "el_type", "el_focus"):
                if v == "el_type" and fast_field_ok(element) and not any(ch in LINE_BREAKS for ch in str(args.get("text") or "")):
                    return SafetyVerdict("allow", "fast path: input field", 0.05, "fast_path", fast=True)
                if v == "el_focus" and element and not element.get("is_password") and not is_risky_text(str(element.get("name") or "")):
                    return SafetyVerdict("allow", "fast path: focus field", 0.05, "fast_path", fast=True)
            if v == "type":
                txt_fast = str(args.get("text") or "")
                if app_name.lower() in _EDITOR_APPS and len(txt_fast) <= 200 and not any(ch in LINE_BREAKS for ch in txt_fast) and not is_risky_text(txt_fast):
                    return SafetyVerdict("allow", "fast path: safe editor typing", 0.05, "fast_path", fast=True)

        # Tier 4: Deterministic Floors + AI/Local Decider
        target_el = element or focused or {}
        target_name = " ".join(str(target_el.get(k) or "") for k in ("name", "title", "aid", "placeholder", "dialog")).strip()
        role = str(target_el.get("role") or "").lower()

        ctx_kind = classify_contextual_cost(v, args, element=target_el, app_name=app_name)
        if ctx_kind and not _BACKS_OUT.match(str(target_el.get("name") or "").strip()):
            typed_snip = self.typed_line.strip()[:80]
            if ctx_kind == "send" and typed_snip:
                msg = f"Send '{typed_snip}' in {app_name or 'active app'}?"
            elif ctx_kind == "run" and typed_snip:
                msg = f"Run command '{typed_snip}' in {app_name or 'terminal'}?"
            else:
                msg = f"Irreversible {ctx_kind} action: '{(target_name or v)[:60]}'"
            return SafetyVerdict("confirm", msg, 0.9, f"context_{ctx_kind}")

        # Return key in non-editor chat/mail/text box or unknown focus asks before sending!
        keys_combo = parse_combo(str(args.get("keys") or "")) if v in ("press", "hold") else frozenset()
        presses_return = ("return" in keys_combo) or (v in ("type", "el_type") and "\n" in str(args.get("text") or ""))
        if presses_return:
            if not target_el and not target_name:
                return SafetyVerdict("confirm", "Pressing Return with unknown focused element", 0.85, "focus_floor")
            aid = str(target_el.get("aid") or "").lower()
            is_search_or_addr = ("search" in role) or (aid in _ADDRESS_BAR_IDS) or ("address and search" in target_name.lower())
            is_safe_editor = (
                app_name.lower() in _EDITOR_APPS
                and role in _MULTILINE_ROLES
                and not _CHAT_OR_MAIL_HINTS.search(target_name + " " + str(target_el.get("dialog") or ""))
            )
            if role in _TEXT_ROLES and not is_search_or_addr and not is_safe_editor:
                return SafetyVerdict("confirm", f"Pressing Return inside text field ({target_name[:40] or role}) may submit", 0.8, "return_floor")

        if "dialog" in target_el and target_el.get("dialog") and is_risky_text(str(target_el.get("dialog"))):
            if not _BACKS_OUT.match(str(target_el.get("name") or "").strip()):
                return SafetyVerdict("confirm", f"Risky confirmation dialog: {str(target_el.get('dialog'))[:60]}", 0.9, "dialog_floor")

        if is_risky_text(target_name) and not _BACKS_OUT.match(str(target_el.get("name") or "").strip()):
            return SafetyVerdict("confirm", f"Target looks irreversible: '{target_name[:60]}'", 0.9, "target_floor")

        score, backend = self._ai_risk_score(cmd_raw, target_name, app_name, image_jpeg)
        ms = round((time.perf_counter() - t0) * 1000.0, 1)
        if score is None:
            return SafetyVerdict("confirm", "No usable risk score from decider (fail-closed)", None, backend, decision_ms=ms)
        if score >= self.threshold:
            return SafetyVerdict("confirm", f"Action flagged risky ({target_name[:45] or v})", score, backend, decision_ms=ms)
        return SafetyVerdict("allow", "low risk", score, backend, decision_ms=ms)

    def finalize_ordered(self, verb: str, args: dict[str, Any], verdict: SafetyVerdict) -> SafetyVerdict:
        """Apply sequential state checks: cumulative TypedLine buffer + confirmations=False close-combo floor."""
        v = str(verb or "").lower()
        out = SafetyVerdict(verdict.action, verdict.reason, verdict.risk, verdict.backend, verdict.fast, verdict.decision_ms)

        # Cumulative TypedLine check when Return is pressed after typing characters sequentially
        enters_line = (
            (v in ("press", "hold") and "return" in parse_combo(str(args.get("keys") or "")))
            or (v in ("type", "el_type") and "\n" in str(args.get("text") or ""))
        )
        if enters_line and (self.typed_line or self.typed_overflow):
            combined = self.typed_line + ("\n" + str(args.get("text") or "") if v in ("type", "el_type") else "")
            for reading in normalize_for_deny(combined):
                for rx, why in _DENY_PATTERNS:
                    if rx.search(reading):
                        return SafetyVerdict("deny", f"Whole typed line blocked ({why})", 1.0, "typed_line")
                for rx, why in _ASK_PATTERNS:
                    if rx.search(reading):
                        out = SafetyVerdict("confirm", f"Whole typed line risky ({why})", 0.85, "typed_line")
                        break
            if self.typed_overflow and out.action == "allow":
                out = SafetyVerdict("confirm", "Very long typed command line exceeds buffer", 0.75, "typed_line_overflow")

        # Even if confirmations are turned off by user, close/quit shortcuts still confirm!
        if out.action == "confirm" and not self.confirmations and out.backend != "close_combo":
            out.action = "allow"
            out.reason += " (confirmations off)"

        if out.action != "deny":
            self._track_state(v, args)
        return out

    def _track_state(self, v: str, args: dict[str, Any]) -> None:
        if v == "hold":
            k = normalize_key(str(args.get("key") or args.get("keys") or ""))
            if k == "mouse":
                self.mouse_down = True
            elif k:
                self.held.add(k)
        elif v == "release":
            k = normalize_key(str(args.get("key") or args.get("keys") or ""))
            if k in ("all", ""):
                self.held.clear()
                self.mouse_down = False
            elif k == "mouse":
                self.mouse_down = False
            else:
                self.held.discard(k)
        elif v in ("type", "el_type"):
            txt = str(args.get("text") or "")
            if "\n" in txt:
                self.typed_line = txt.rsplit("\n", 1)[-1]
                self.typed_overflow = False
            else:
                nxt = self.typed_line + txt
                if len(nxt) > TYPED_LINE_CAP:
                    self.typed_line = nxt[-TYPED_LINE_CAP:]
                    self.typed_overflow = True
                else:
                    self.typed_line = nxt
        elif v == "press":
            combo = parse_combo(str(args.get("keys") or ""))
            if "delete" in combo and self.typed_line:
                self.typed_line = self.typed_line[:-1]
            elif "return" in combo and not self.typed_line.endswith("\\"):
                self.typed_line = ""
                self.typed_overflow = False
