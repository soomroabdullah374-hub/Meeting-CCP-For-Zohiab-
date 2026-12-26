"""Save the agent's events. Every handler may see the same message twice (section 10)."""

import logging
from datetime import UTC, date, datetime

from django.db import transaction
from django.db.models import F
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from agents.models import WakeVariant, script_of
from audit.models import record
from budgets.models import BudgetDay
from meetings import services
from meetings.models import BoardSnapshot, Meeting, Note, NoteType, Participant, Status, TranscriptLine
from meetings.serializers import LineSerializer, NoteSerializer, ParticipantSerializer
from usage.models import EgressLog, UsageRecord

from . import bus
from .models import HandledEvent

log = logging.getLogger(__name__)


def handle(message):
    """Return True when the event was new and saved."""
    handler = HANDLERS.get(message["type"])
    if handler is None:
        log.warning("unknown event type %s", message["type"])
        return False
    with transaction.atomic():
        _, new = HandledEvent.objects.get_or_create(id=message["id"][:64])
        if not new:
            return False
        meeting = Meeting.objects.select_for_update().filter(pk=int(message["meeting_id"])).first()
        if meeting is None:
            return False
        at = parse_datetime(message["at"]) or timezone.now()
        pushed = handler(meeting, message["data"], at)
    if pushed is not None:
        bus.push(meeting, message["type"], pushed)
    return True


def _when(value, default):
    return datetime.fromtimestamp(float(value), UTC) if value else default


def _status(meeting, data, at):
    state = data.get("state")
    if state in ("notes_done", "notes_waiting"):
        if state == "notes_done":
            meeting.notes_from = ""
            meeting.save(update_fields=["notes_from"])
        return _state(meeting)
    if meeting.agent_seen_at is None or at > meeting.agent_seen_at:
        meeting.agent_seen_at = at
    if meeting.agent_status == "removed" and state != "left":
        meeting.save(update_fields=["agent_seen_at"])
        return None
    fields = ["agent_seen_at", "agent_status", "agent_error", "status"]
    if state in ("joined", "alive"):
        changed = meeting.agent_status != "joined"
        meeting.agent_status, meeting.agent_error = "joined", ""
        if meeting.status == Status.STARTING:
            meeting.status, changed = Status.LIVE, True
        meeting.save(update_fields=fields)
        return _state(meeting) if changed else None
    if state == "left":
        reason = data.get("reason", "")
        if meeting.agent_status != "removed":
            meeting.agent_status = "left"
        meeting.notes_from = str(data.get("notes_from") or "")[:40]
        meeting.save(update_fields=[*fields, "notes_from"])
        if reason in ("empty", "time_limit"):
            transaction.on_commit(lambda: services.end(meeting, reason))
        return _state(meeting)
    if state in ("failed", "starting", "restarting"):
        meeting.agent_status = "failed" if state == "failed" else "starting"
        meeting.agent_error = str(data.get("reason", ""))[:300] if state == "failed" else ""
        # People can still talk without the agent, so the meeting itself goes live.
        if state == "failed" and meeting.status == Status.STARTING:
            meeting.status = Status.LIVE
        meeting.save(update_fields=fields)
        return _state(meeting)
    return None


def _state(meeting):
    return {
        "status": meeting.status,
        "agent_status": meeting.agent_status,
        "agent_error": meeting.agent_error,
        "notes_waiting": bool(meeting.notes_from),
        "started_at": meeting.started_at.isoformat() if meeting.started_at else None,
    }


def _participant(meeting, token_id):
    if not str(token_id or "").startswith("p_"):
        return None
    return Participant.objects.filter(meeting=meeting, pk=int(token_id[2:])).first() if token_id[2:].isdigit() else None


def _participant_event(meeting, data, at):
    person = _participant(meeting, data.get("token_id"))
    if person is None:
        return None
    person.jitsi_id = str(data.get("jitsi_id", ""))[:40]
    if data.get("state") == "left":
        person.left_at = at
    else:
        person.joined_at, person.left_at = person.joined_at or at, None
    person.save()
    return ParticipantSerializer(person).data


def _line(meeting, data, at):
    text = str(data.get("text", "")).strip()
    if not text:
        return None
    line, new = TranscriptLine.objects.get_or_create(
        meeting=meeting,
        uid=str(data["id"])[:40],
        defaults={
            "participant": _participant(meeting, data.get("token_id")),
            "speaker": str(data.get("speaker", ""))[:60],
            "text": text,
            "started_at": _when(data.get("started_at"), at),
            "ended_at": _when(data.get("ended_at"), at),
            "is_agent": bool(data.get("is_agent")),
            "is_late": bool(data.get("is_late")),
        },
    )
    transaction.on_commit(lambda: bus.save_state(meeting))
    return LineSerializer(line).data if new else None


def _note(meeting, data, at):
    text = str(data.get("text", "")).strip()
    kind = data.get("type")
    if kind not in NoteType.values or not text:
        return None
    try:
        due = date.fromisoformat(data.get("due") or "")
    except ValueError:
        due = None
    values = {
        "type": kind,
        "text": text[:2000],
        "owner_name": str(data.get("owner") or "")[:60],
        "due_date": due,
        "source_lines": [str(i)[:40] for i in data.get("source_lines", [])][:50],
    }
    note, new = Note.objects.get_or_create(meeting=meeting, uid=str(data["id"])[:40], defaults=values)
    if not new:
        if note.is_edited:
            return None  # never overwrite a person's edit (7.1)
        for name, value in values.items():
            setattr(note, name, value)
        note.save()
    transaction.on_commit(lambda: bus.save_state(meeting))
    return NoteSerializer(note).data


def _summary(meeting, data, at):
    meeting.summary = str(data.get("text", ""))[:20000]
    meeting.save(update_fields=["summary"])
    transaction.on_commit(lambda: bus.save_state(meeting))
    return {"text": meeting.summary}


def _board(meeting, data, at):
    image = data.get("image") or ""
    if not image.startswith("data:image/png;base64,"):
        image = ""
    BoardSnapshot.objects.update_or_create(
        meeting=meeting, defaults={"scene_json": data.get("scene") or {}, "image": image}
    )
    return {"has_board": True}


def _mode(meeting, data, at):
    meeting.mode = str(data.get("mode", "notes"))[:12]
    meeting.save(update_fields=["mode"])
    return {"mode": meeting.mode}


COLUMNS = {
    "requests": "requests",
    "tokens": "tokens",
    "tts_chars": "characters",
    "stt_seconds": "seconds",
}


def _usage(meeting, data, at):
    kind, units = data.get("kind"), float(data.get("units", 0))
    if kind not in COLUMNS or units <= 0:
        return None
    add_usage(data["provider"], kind, units, at, meeting, int(data.get("level", 0)), data.get("day"))
    return None


def add_usage(provider, kind, units, at, meeting=None, level=0, day=None):
    UsageRecord.objects.create(
        meeting=meeting, provider=provider, kind=kind, units=units, budget_level=level, created_at=at
    )
    row, _ = BudgetDay.objects.get_or_create(provider=provider, date=day or at.date())
    column = COLUMNS[kind]
    BudgetDay.objects.filter(pk=row.pk).update(**{column: F(column) + units})


def _level(meeting, data, at):
    meeting.budget_level = int(data.get("level", 0))
    meeting.save(update_fields=["budget_level"])
    return {"level": meeting.budget_level}


def _echo(meeting, data, at):
    Meeting.objects.filter(pk=meeting.pk).update(echo_dropped=F("echo_dropped") + int(data.get("count", 1)))
    return None


def _near_miss(meeting, data, at):
    text = " ".join(str(data.get("text", "")).split())[:60]
    if not text:
        return None
    variant, _ = WakeVariant.objects.get_or_create(
        agent=meeting.agent,
        text=text,
        defaults={"script": script_of(text), "source": "heard", "approved": False},
    )
    WakeVariant.objects.filter(pk=variant.pk).update(times_heard=F("times_heard") + 1)
    return None


def _egress(meeting, data, at):
    EgressLog.objects.create(
        meeting=meeting,
        host=str(data.get("host", ""))[:253],
        port=int(data.get("port", 0)),
        allowed=bool(data.get("allowed")),
        reason=str(data.get("reason", ""))[:120],
        created_at=at,
    )
    return None


def _audit(meeting, data, at):
    record("agent", str(data.get("action", ""))[:60], f"meeting:{meeting.pk}", data.get("details") or {})
    return None


def _error(meeting, data, at):
    log.error("meeting %s: %s", meeting.pk, data)
    return {"message": str(data.get("message", ""))[:300]}


def _timing(meeting, data, at):
    log.info("turn timing meeting=%s %s", meeting.pk, data)
    return None


HANDLERS = {
    "agent.status": _status,
    "participant": _participant_event,
    "transcript.line": _line,
    "note.saved": _note,
    "summary.saved": _summary,
    "board.saved": _board,
    "mode.changed": _mode,
    "usage": _usage,
    "budget.level": _level,
    "echo.dropped": _echo,
    "wake.near_miss": _near_miss,
    "egress": _egress,
    "audit": _audit,
    "error": _error,
    "turn.timing": _timing,
}


def tick(now=None):
    """Runs every few seconds: lost agents and meetings that ran past their time."""
    now = now or timezone.now()
    for meeting in Meeting.objects.running():
        seen = meeting.agent_seen_at
        if meeting.agent_status == "joined" and seen and (now - seen).total_seconds() > 30:
            Meeting.objects.filter(pk=meeting.pk, agent_status="joined").update(agent_status="lost")
            meeting.agent_status = "lost"
            bus.push(meeting, "agent.status", _state(meeting))
        elif meeting.agent_status == "starting" and seen and (now - seen).total_seconds() > 90:
            reason = "The agent did not start. Check that the runner is up."
            Meeting.objects.filter(pk=meeting.pk, agent_status="starting").update(
                agent_status="failed", agent_error=reason, status=Status.LIVE
            )
            meeting.refresh_from_db()
            bus.push(meeting, "agent.status", _state(meeting))
        # The agent ends the meeting on time. This covers meetings that lost their agent.
        if (now - meeting.planned_end).total_seconds() > 300:
            services.end(meeting, "time_limit")
    services.write_late_notes(now)
