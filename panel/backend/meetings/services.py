from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from agents.models import AllowedSite, DemoScript
from audit.models import record
from budgets import store
from live import bus

from .models import Meeting, Participant, Status
from .tokens import join_url, sign

FILE_TEXT_FOR_AGENT = 6000


def month_minutes(user, exclude=None):
    now = timezone.now()
    rows = user.meetings.filter(started_at__year=now.year, started_at__month=now.month)
    return round(sum(m.minutes_used for m in rows if m.pk != exclude))


def check_user_limit(user, minutes, exclude=None):
    if user.monthly_minutes_limit is None:
        return
    left = user.monthly_minutes_limit - month_minutes(user, exclude)
    if minutes > left:
        raise ValidationError(f"This meeting needs {minutes} minutes and you have {max(0, int(left))} left this month.")


def agent_config(meeting, s):
    agent = meeting.agent
    # New meetings start on Azure when the month's ElevenLabs credits reach the reserve (6.5).
    voice_mode = meeting.voice_mode
    if voice_mode == "live" and store.elevenlabs_in_reserve(s):
        voice_mode = "dev"
    browser = "browser" in meeting.abilities
    return {
        "agent": {
            "name": agent.name,
            "character_prompt": agent.character_prompt,
            "talkativeness": agent.talkativeness,
            "humour": agent.humour,
            "affiliation": agent.effective_affiliation,
            "azure_voice": agent.voice_id if agent.voice_provider == "azure" else "",
            "elevenlabs_voice": agent.voice_id if agent.voice_provider == "elevenlabs" else "",
            "variants": list(agent.variants.filter(approved=True).values_list("text", flat=True)),
        },
        "title": meeting.title,
        "agenda": meeting.agenda,
        "files": [{"name": f.name, "text": f.extracted_text[:FILE_TEXT_FOR_AGENT]} for f in meeting.files.all()],
        "abilities": meeting.abilities,
        "voice_mode": voice_mode,
        "room": meeting.room_name,
        "host_id": host_participant(meeting).token_id,
        "ends_at": meeting.planned_end.timestamp(),
        "sites": list(AllowedSite.objects.values("host", "port", "allow_private")) if browser else [],
        "demos": list(DemoScript.objects.filter(is_active=True).values("name", "start_url", "steps"))
        if browser
        else [],
        # Settings saved in the panel, keys included. The runner hands them to the agent only.
        "settings": store.saved_settings(),
    }


def host_participant(meeting):
    return Participant.objects.get_or_create(meeting=meeting, user=meeting.host)[0]


def start_agent(meeting, s):
    token = sign(
        meeting,
        "agent",
        f"{meeting.agent.name} (AI)",
        meeting.agent.effective_affiliation,
    )
    bus.save_state(meeting)
    bus.send_runner("agent.start", meeting.pk, {"config": agent_config(meeting, s), "token": token})


def write_late_notes(now):
    """Notes that waited for budget are written once there is some again (6.8, L3)."""
    waiting = Meeting.objects.filter(status=Status.ENDED).exclude(notes_from="")
    if not waiting.exists() or Meeting.objects.running().exists():
        return
    # One try every ten minutes, for one meeting.
    if not store.client().set("ccp:late-notes", "1", nx=True, ex=600):
        return
    s = store.load()
    if min(p["level"] for p in store.overview(s)["providers"]) >= 3:
        return
    for meeting in waiting.order_by("ended_at"):
        if not meeting.lines.exists():  # the transcript was deleted in the meantime
            _forget_late_notes(meeting)
            continue
        bus.save_state(meeting)
        bus.send_runner("agent.start", meeting.pk, {"config": agent_config(meeting, s), "notes_only": True})
        return


def _forget_late_notes(meeting):
    Meeting.objects.filter(pk=meeting.pk).update(notes_from="")


def host_join(meeting_id, user):
    """The host's Join starts the meeting and the agent. Returns (url, warnings)."""
    s = store.load()
    with transaction.atomic():
        # Lock every running meeting too, so two hosts can't both take the last place.
        running = list(Meeting.objects.select_for_update().running().values_list("pk", flat=True))
        meeting = Meeting.objects.select_for_update().get(pk=meeting_id)
        if meeting.status in (Status.ENDED, Status.FAILED):
            raise ValidationError("This meeting has ended. Create a new one.")
        start = meeting.status == Status.SCHEDULED or meeting.agent_status in ("off", "failed")
        if meeting.status == Status.SCHEDULED:
            if len(running) >= s.max_live_meetings:
                raise ValidationError(
                    f"{len(running)} meeting is already live, and the limit is {s.max_live_meetings}. End it first."
                )
            check_user_limit(meeting.host, meeting.max_minutes, exclude=meeting.pk)
            meeting.status = Status.STARTING
            meeting.started_at = timezone.now()
        if start:
            meeting.agent_status = "starting"
            meeting.agent_seen_at = timezone.now()
            meeting.agent_error = ""
        meeting.save()
        host = host_participant(meeting)
        if start:
            transaction.on_commit(lambda: start_agent(meeting, s))
    warnings = forecast_warnings(store.forecast(s, meeting.max_minutes, "speak" in meeting.abilities))
    return join_url(meeting, host, "owner"), warnings


def forecast_warnings(f):
    out = []
    if not f.llm_ok:
        out.append(
            f"This meeting may need {f.llm_requests} AI requests and today has about {int(f.llm_left)} left. "
            "Shorten it or switch off Speak."
        )
    if f.stt_empty:
        out.append("This month's listening minutes are used up. The agent will not hear or transcribe.")
    elif f.stt_warn:
        out.append(
            f"Only {int(f.stt_left)} listening minutes are left this month; this meeting may use {int(f.stt_minutes)}."
        )
    return out


def end(meeting, reason="ended"):
    changed = (
        Meeting.objects.filter(pk=meeting.pk)
        .exclude(status__in=[Status.ENDED, Status.FAILED])
        .update(status=Status.ENDED, ended_at=timezone.now())
    )
    if changed:
        meeting.refresh_from_db()
        stop_agent(meeting, reason)
        bus.push(meeting, "meeting", {"status": meeting.status})
    return bool(changed)


def stop_agent(meeting, reason):
    """The agent gets time to save its summary; the runner removes the pod after it exits."""
    bus.send_agent("agent.stop", meeting.pk, {"reason": reason})
    bus.send_runner("agent.stop", meeting.pk, {"reason": reason})


def control(meeting, user, action, value):
    if meeting.status not in (Status.STARTING, Status.LIVE):
        raise ValidationError("The meeting is not live.")
    if action == "say":
        text = str(value or "").strip()
        if not 0 < len(text) <= 400:
            raise ValidationError("Write a line of up to 400 characters.")
        bus.send_agent("agent.say", meeting.pk, {"text": text})
    elif action == "set_mode":
        if value not in ("notes", "brainstorm", "whiteboard", "showcase"):
            raise ValidationError("Unknown mode.")
        needed = {"brainstorm": "whiteboard", "whiteboard": "whiteboard", "showcase": "browser"}.get(value)
        if needed and needed not in meeting.abilities:
            raise ValidationError(f"The {needed} ability is off for this meeting.")
        bus.send_agent("agent.set_mode", meeting.pk, {"mode": value})
    elif action == "set_voice":
        if value not in ("dev", "live"):
            raise ValidationError("Unknown voice.")
        if value == "live" and store.elevenlabs_in_reserve(store.load()):
            raise ValidationError("ElevenLabs credits are down to the reserve this month.")
        _update(meeting, voice_mode=value)
        bus.send_agent("agent.set_voice", meeting.pk, {"voice_mode": value})
    elif action in ("mute", "unmute"):
        _update(meeting, agent_muted=action == "mute")
        bus.send_agent(f"agent.{action}", meeting.pk)
    elif action in ("pause_listening", "resume_listening"):
        _update(meeting, listening_paused=action == "pause_listening")
        bus.send_agent(f"agent.{action}", meeting.pk)
    elif action == "stop_browser":
        bus.send_agent("agent.stop_browser", meeting.pk)
    elif action == "remove":
        _update(meeting, agent_status="removed")
        stop_agent(meeting, "removed")
    else:
        raise ValidationError("Unknown action.")
    record(user, f"live.{action}", f"meeting:{meeting.pk}", {} if value is None else {"value": value})


def _update(meeting, **fields):
    Meeting.objects.filter(pk=meeting.pk).update(**fields)
    for name, value in fields.items():
        setattr(meeting, name, value)
    bus.save_state(meeting)
    bus.push(meeting, "meeting", fields)
