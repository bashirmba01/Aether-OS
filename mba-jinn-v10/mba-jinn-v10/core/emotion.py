# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source, no paid APIs.
"""Emotion state machine (Phase 3 backend, v11) — presentation layer only.

Honest note, read first: this module does NOT make the AI "feel"
emotions. It is a *presentation* state machine: the HUD / hologram shows
one of seven named states, derived deterministically from the agent's
*task state* (thinking, awaiting approval, done, error) and its *voice
state* (listening, speaking), plus an optional user-chosen default.
Each state carries a colour, a motion speed for the HUD animation, and
voice tone/pace hints for TTS — so the interface looks alive and
consistent, without pretending the model has feelings.

Emotions: happy, calm, alert, thinking, listening, speaking, error.

Usage:
    state = EmotionState(config)          # config: emotion.default / emotion.auto
    state.derive(task_state="thinking")   # -> thinking
    state.set_emotion("happy", source="user")  # explicit override
    state.as_event()                      # {"type": "emotion", ...} for the SSE stream
    state.voice_hints()                   # {"tone": ..., "pace": ..., "rate": ...}
"""

from __future__ import annotations

import time
from typing import Any

from core.config import get

EMOTIONS: dict[str, dict[str, Any]] = {
    "happy": {
        "colour": "#34d399", "motion_speed": 0.7,
        "tone": "warm, bright", "pace": "lively", "rate": 1.05,
        "description": "Task done / good news — upbeat, warm.",
    },
    "calm": {
        "colour": "#38bdf8", "motion_speed": 0.3,
        "tone": "calm, steady", "pace": "measured", "rate": 0.95,
        "description": "Idle / ready — relaxed, unhurried.",
    },
    "alert": {
        "colour": "#fbbf24", "motion_speed": 0.9,
        "tone": "attentive, clear", "pace": "deliberate", "rate": 1.0,
        "description": "Awaiting the user's approval — needs attention.",
    },
    "thinking": {
        "colour": "#a78bfa", "motion_speed": 0.6,
        "tone": "focused", "pace": "steady", "rate": 1.0,
        "description": "Working on a task — thinking / reasoning.",
    },
    "listening": {
        "colour": "#22d3ee", "motion_speed": 0.5,
        "tone": "attentive", "pace": "n/a (listening)", "rate": 1.0,
        "description": "Microphone open — listening to the user.",
    },
    "speaking": {
        "colour": "#4ade80", "motion_speed": 0.8,
        "tone": "warm, natural", "pace": "conversational", "rate": 1.0,
        "description": "Speaking the reply out loud.",
    },
    "error": {
        "colour": "#f87171", "motion_speed": 0.2,
        "tone": "apologetic, clear", "pace": "slow, clear", "rate": 0.9,
        "description": "Something failed — calm, clear, no panic.",
    },
}

# Task-state -> emotion. Priority order (highest first) when several apply:
# error > awaiting_approval > thinking > speaking > listening > done > idle.
_TASK_MAP = {
    "error": "error", "failed": "error", "failure": "error",
    "awaiting_approval": "alert", "waiting_approval": "alert", "approval": "alert",
    "thinking": "thinking", "working": "thinking", "executing": "thinking",
    "processing": "thinking", "running": "thinking",
    "speaking": "speaking",
    "listening": "listening",
    "done": "happy", "completed": "happy", "success": "happy",
    "idle": "calm", "ready": "calm",
}
_PRIORITY = ["error", "alert", "thinking", "speaking", "listening", "happy", "calm"]


def palette(emotion: str) -> dict[str, Any]:
    """Colour / motion / voice hints for *emotion*; unknown -> calm."""
    name = str(emotion or "").strip().lower()
    spec = EMOTIONS.get(name, EMOTIONS["calm"])
    return {"emotion": name if name in EMOTIONS else "calm", **dict(spec)}


def derive_emotion(*, task_state: str = "", voice_state: str = "",
                   default: str = "calm") -> str:
    """Derive one emotion from task + voice state, deterministically.

    Priority: error > awaiting approval > thinking > speaking >
    listening > done > idle/default. Voice state is treated as a task
    state for this purpose (listening/speaking are task states too).
    """
    candidates = set()
    for raw in (task_state, voice_state):
        key = str(raw or "").strip().lower()
        if key in _TASK_MAP:
            candidates.add(_TASK_MAP[key])
    if not candidates:
        d = str(default or "calm").strip().lower()
        return d if d in EMOTIONS else "calm"
    for name in _PRIORITY:
        if name in candidates:
            return name
    return str(default or "calm").strip().lower() or "calm"


class EmotionState:
    """Holds the current emotion; auto-derives from task/voice state
    unless the user turned auto-emotion off or set one explicitly."""

    def __init__(self, config: dict | None = None, *,
                 default: str | None = None, auto: bool | None = None):
        cfg = config or {}
        self.default = (default or str(get(cfg, "emotion.default", "calm") or "calm")).strip().lower()
        if self.default not in EMOTIONS:
            self.default = "calm"
        self.auto = True if auto is None else bool(auto)
        if auto is None:
            self.auto = bool(get(cfg, "emotion.auto", True))
        self.current = self.default
        self.source = "default"
        self.history: list[dict[str, Any]] = []
        self._record(self.current, "default")

    def _record(self, name: str, source: str) -> None:
        self.history.append({"emotion": name, "source": source, "ts": time.time()})
        self.history = self.history[-50:]
        from core.event_bus import publish
        publish("emotion", emotion=name, source=source, **EMOTIONS[name])

    def set_emotion(self, name: str, source: str = "user") -> dict[str, Any]:
        """Explicitly set the emotion (user choice / HUD button)."""
        key = str(name or "").strip().lower()
        if key not in EMOTIONS:
            raise ValueError(f"Unknown emotion {name!r}; options: {', '.join(EMOTIONS)}")
        changed = key != self.current
        self.current = key
        self.source = source
        self._record(key, source)
        return self.as_event(changed=changed)

    def derive(self, *, task_state: str = "", voice_state: str = "") -> dict[str, Any]:
        """Auto-derive from task/voice state. No-op when auto is off
        (the user's chosen emotion stays until they change it)."""
        if not self.auto:
            return self.as_event(changed=False)
        derived = derive_emotion(task_state=task_state, voice_state=voice_state,
                                 default=self.default)
        changed = derived != self.current
        if changed:
            self.current = derived
            self.source = "auto"
            self._record(derived, "auto")
        return self.as_event(changed=changed)

    def voice_hints(self) -> dict[str, Any]:
        """Tone/pace hints for the current emotion (for TTS prompts)."""
        spec = EMOTIONS[self.current]
        return {"emotion": self.current, "tone": spec["tone"],
                "pace": spec["pace"], "rate": spec["rate"]}

    def as_event(self, *, changed: bool = True) -> dict[str, Any]:
        """SSE-ready event dict (``{"type": "emotion", ...}``)."""
        spec = EMOTIONS[self.current]
        return {
            "type": "emotion",
            "emotion": self.current,
            "colour": spec["colour"],
            "motion_speed": spec["motion_speed"],
            "tone": spec["tone"],
            "pace": spec["pace"],
            "source": self.source,
            "changed": bool(changed),
            "ts": time.time(),
        }

    def to_dict(self) -> dict[str, Any]:
        return {"emotion": self.current, "default": self.default,
                "auto": self.auto, "source": self.source,
                **palette(self.current)}
