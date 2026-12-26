import json

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer

from budgets.store import client
from ccp_common import messages


def send_runner(type_, meeting_id, data=None):
    assert type_ in messages.RUNNER_COMMANDS
    client().xadd(messages.RUNNER_STREAM, messages.encode(messages.envelope(type_, meeting_id, data)), maxlen=200)


def send_agent(type_, meeting_id, data=None):
    assert type_ in messages.AGENT_COMMANDS
    stream = messages.agent_stream(meeting_id)
    client().xadd(stream, messages.encode(messages.envelope(type_, meeting_id, data)), maxlen=200)
    client().expire(stream, 12 * 3600)


def push(meeting, type_, data):
    """Send one event to every open panel tab of this meeting."""
    async_to_sync(get_channel_layer().group_send)(
        meeting.group, {"type": "panel.event", "event": {"type": type_, "data": data}}
    )


def save_state(meeting):
    """What a restarted agent needs to carry on (section 10)."""
    first = meeting.lines.filter(uid=meeting.notes_from).first() if meeting.notes_from else None
    if first:
        lines = list(meeting.lines.filter(started_at__gte=first.started_at))
    else:
        lines = list(meeting.lines.order_by("-started_at")[:60])[::-1]
    state = {
        "summary": meeting.summary,
        "notes": [
            {
                "id": n.uid,
                "type": n.type,
                "text": n.text,
                "owner": n.owner_name,
                "due": n.due_date.isoformat() if n.due_date else None,
                "source_lines": n.source_lines,
                "edited": n.is_edited,
            }
            for n in meeting.notes.all()
        ],
        "lines": [
            {
                "id": line.uid,
                "speaker": line.speaker,
                "text": line.text,
                "at": line.started_at.timestamp(),
                "is_agent": line.is_agent,
            }
            for line in lines
        ],
        "mode": meeting.mode,
        "muted": meeting.agent_muted,
        "paused": meeting.listening_paused,
        "voice_mode": meeting.voice_mode,
    }
    client().set(messages.state_key(meeting.pk), json.dumps(state, ensure_ascii=False), ex=12 * 3600)
