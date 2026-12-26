"""Redis Streams messages between the panel, the runner and the agents (section 10)."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime

RUNNER_STREAM = "ccp:cmd:runner"
EVENTS_STREAM = "ccp:events"
EVENTS_GROUP = "panel"
RUNNER_GROUP = "runner"

RUNNER_COMMANDS = ("agent.start", "agent.stop")
AGENT_COMMANDS = (
    "agent.stop",
    "agent.mute",
    "agent.unmute",
    "agent.say",
    "agent.set_mode",
    "agent.set_voice",
    "agent.stop_browser",
    "agent.pause_listening",
    "agent.resume_listening",
)
EVENT_TYPES = (
    "agent.status",
    "transcript.line",
    "note.saved",
    "board.saved",
    "mode.changed",
    "usage",
    "budget.level",
    "echo.dropped",
    "wake.near_miss",
    "egress",
    "audit",
    "error",
    "summary.saved",
    "participant",
    "turn.timing",
)
MODES = ("notes", "brainstorm", "whiteboard", "showcase")
ABILITIES = ("speak", "whiteboard", "browser", "notes")


def agent_stream(meeting_id) -> str:
    return f"ccp:cmd:agent:{meeting_id}"


def state_key(meeting_id) -> str:
    """The panel's snapshot of notes and summary, read by a restarted agent."""
    return f"ccp:state:{meeting_id}"


def heartbeat_key(meeting_id) -> str:
    return f"ccp:hb:{meeting_id}"


def envelope(type_: str, meeting_id, data: dict | None = None, *, id_: str | None = None) -> dict:
    return {
        "id": id_ or uuid.uuid4().hex,
        "type": type_,
        "meeting_id": str(meeting_id),
        "at": datetime.now(UTC).isoformat(),
        "data": data or {},
    }


def encode(message: dict) -> dict:
    return {"m": json.dumps(message, ensure_ascii=False)}


def decode(fields: dict) -> dict:
    raw = fields.get("m", fields.get(b"m"))
    if raw is None:
        raise ValueError("message without a body")
    message = json.loads(raw)
    missing = {"id", "type", "meeting_id", "at", "data"} - message.keys()
    if missing:
        raise ValueError(f"message without {sorted(missing)}")
    return message
