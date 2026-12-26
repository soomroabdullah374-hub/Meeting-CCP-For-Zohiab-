import json
from datetime import timedelta

import pytest
from asgiref.sync import sync_to_async
from channels.testing import WebsocketCommunicator
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from agents.models import WakeVariant
from audit.models import AuditEvent
from budgets import store
from budgets.models import BudgetDay, PanelSetting
from ccp_common import budget, messages
from live import handlers
from live.retention import purge
from meetings.models import Meeting, Note, TranscriptLine
from usage.models import UsageRecord

J = "application/json"
pytestmark = pytest.mark.django_db


def stream(redis, name):
    return [messages.decode(fields) for _, fields in redis.xrange(name)]


def event(meeting, type_, data, id_=None):
    return handlers.handle(messages.envelope(type_, meeting.pk, data, id_=id_))


def test_host_join_starts_one_agent(host, meeting, redis, on_commit):
    for _ in range(2):  # pressing Join twice must not start two agents
        with on_commit():
            host.post(f"/api/meetings/{meeting.pk}/join")
    sent = stream(redis, messages.RUNNER_STREAM)
    assert [m["type"] for m in sent] == ["agent.start"]
    config = sent[0]["data"]["config"]
    assert config["abilities"] == ["speak", "whiteboard", "notes"]
    assert "سی سی پی" in config["agent"]["variants"]
    assert config["sites"] == [] and config["host_id"].startswith("p_")
    assert json.loads(redis.get(messages.state_key(meeting.pk)))["notes"] == []


def test_a_guest_does_not_start_the_agent(client, meeting, redis, on_commit):
    with on_commit():
        client.post(f"/api/invite/{meeting.invite_code}/join", {"name": "B", "accept_ai": True}, content_type=J)
    assert not redis.exists(messages.RUNNER_STREAM)


def test_the_live_meeting_limit(host, running):
    second = host.post("/api/meetings", {"title": "Two"}, content_type=J).json()
    reply = host.post(f"/api/meetings/{second['id']}/join")
    assert reply.status_code == 400 and "limit is 1" in reply.content.decode()


def test_monthly_minutes_limit(host, running):
    host.user.monthly_minutes_limit = 70
    host.user.save()
    Meeting.objects.filter(pk=running.pk).update(
        started_at=timezone.now() - timedelta(minutes=30), ended_at=timezone.now(), status="ended"
    )
    assert host.post("/api/meetings", {"title": "x", "max_minutes": 45}, content_type=J).status_code == 400
    assert host.post("/api/meetings", {"title": "x", "max_minutes": 40}, content_type=J).status_code == 201


def test_status_goes_scheduled_starting_live_ended(host, meeting, running):
    assert running.status == "starting"
    event(running, "agent.status", {"state": "joined"})
    running.refresh_from_db()
    assert (running.status, running.agent_status) == ("live", "joined")
    host.post(f"/api/meetings/{running.pk}/end")
    running.refresh_from_db()
    assert running.status == "ended" and running.ended_at


def test_an_empty_room_ends_the_meeting(running, on_commit):
    event(running, "agent.status", {"state": "joined"})
    with on_commit():
        event(running, "agent.status", {"state": "left", "reason": "empty"})
    running.refresh_from_db()
    assert running.status == "ended"


def test_a_silent_agent_is_shown_as_lost_and_comes_back(running):
    event(running, "agent.status", {"state": "joined"})
    handlers.tick(timezone.now() + timedelta(seconds=20))
    assert Meeting.objects.get(pk=running.pk).agent_status == "joined"
    handlers.tick(timezone.now() + timedelta(seconds=31))
    assert Meeting.objects.get(pk=running.pk).agent_status == "lost"
    event(running, "agent.status", {"state": "alive"})
    assert Meeting.objects.get(pk=running.pk).agent_status == "joined"


def test_a_removed_agent_stays_removed(host, running, redis):
    event(running, "agent.status", {"state": "joined"})
    host.post(f"/api/meetings/{running.pk}/control", {"action": "remove"}, content_type=J)
    event(running, "agent.status", {"state": "alive"})
    running.refresh_from_db()
    assert running.agent_status == "removed" and running.status == "live"
    assert stream(redis, messages.RUNNER_STREAM)[-1]["type"] == "agent.stop"


def test_the_same_event_is_saved_once(running):
    line = {"id": "l1", "speaker": "Ali", "text": "سلام", "started_at": 1000, "ended_at": 1001}
    assert event(running, "transcript.line", line, "same")
    assert not event(running, "transcript.line", line, "same")
    event(running, "transcript.line", line)  # a new message id for the same line
    assert running.lines.count() == 1
    usage = {"provider": "gemini", "kind": "requests", "units": 1}
    event(running, "usage", usage, "u1")
    event(running, "usage", usage, "u1")
    assert BudgetDay.objects.get(provider="gemini").requests == 1
    assert UsageRecord.objects.count() == 1


def test_late_lines_sort_by_start_time(host, running):
    for uid, start in (("b", 2000), ("a", 1000)):
        event(
            running,
            "transcript.line",
            {"id": uid, "speaker": "x", "text": uid, "started_at": start, "ended_at": start, "is_late": uid == "a"},
        )
    got = host.get(f"/api/meetings/{running.pk}/transcript").json()
    assert [(x["uid"], x["is_late"]) for x in got] == [("a", True), ("b", False)]


def test_the_agent_never_overwrites_a_persons_edit(host, running, redis, on_commit):
    note = {
        "id": "n1",
        "type": "task",
        "text": "Fix login",
        "owner": "Ali",
        "due": "not a date",
        "source_lines": ["l1"],
    }
    event(running, "note.saved", note)
    saved = Note.objects.get()
    assert saved.due_date is None and saved.source_lines == ["l1"]
    event(running, "note.saved", note | {"text": "Fix the login page"})
    saved.refresh_from_db()
    assert saved.text == "Fix the login page"
    host.patch(f"/api/notes/{saved.pk}", {"text": "Ship login", "owner_name": "Sara"}, content_type=J)
    event(running, "note.saved", note)
    saved.refresh_from_db()
    assert (saved.text, saved.owner_name) == ("Ship login", "Sara")
    state = json.loads(redis.get(messages.state_key(running.pk)))
    assert state["notes"][0]["edited"] is True

    host.delete(f"/api/notes/{saved.pk}")
    event(running, "note.saved", note)
    assert host.get(f"/api/meetings/{running.pk}/notes").json() == []


def test_controls_reach_the_agent(host, running, redis):
    url = f"/api/meetings/{running.pk}/control"
    for action, value in [
        ("mute", None),
        ("say", "ٹھیک ہے"),
        ("set_mode", "whiteboard"),
        ("set_voice", "live"),
        ("pause_listening", None),
        ("stop_browser", None),
    ]:
        assert host.post(url, {"action": action, "value": value}, content_type=J).status_code == 202, action
    types = [m["type"] for m in stream(redis, messages.agent_stream(running.pk))]
    assert types == [
        "agent.mute",
        "agent.say",
        "agent.set_mode",
        "agent.set_voice",
        "agent.pause_listening",
        "agent.stop_browser",
    ]
    # Browser is off for this meeting, and these are not real actions.
    for action, value in [("set_mode", "showcase"), ("kick", "p_1"), ("say", ""), ("set_voice", "x")]:
        assert host.post(url, {"action": action, "value": value}, content_type=J).status_code == 400
    assert AuditEvent.objects.filter(action="live.say").exists()


def test_near_misses_wait_for_an_admin(admin, running):
    event(running, "wake.near_miss", {"text": "سی سی بی"})
    event(running, "wake.near_miss", {"text": "سی سی بی"})
    heard = WakeVariant.objects.get(source="heard")
    assert (heard.approved, heard.times_heard, heard.script) == (False, 2, "urdu")
    from meetings.services import agent_config

    assert heard.text not in agent_config(running, store.load())["agent"]["variants"]
    admin.patch(f"/api/admin/wake-variants/{heard.pk}", {"approved": True}, content_type=J)
    assert heard.text in agent_config(running, store.load())["agent"]["variants"]


def test_metadata_changes_are_audited(running):
    event(running, "audit", {"action": "set_metadata", "details": {"key": "whiteboard"}})
    assert AuditEvent.objects.get(actor_name="agent").action == "set_metadata"


def test_forecast(host, meeting, redis, monkeypatch):
    monkeypatch.setenv("CCP_ENV", "prod")
    body = host.get(f"/api/meetings/{meeting.pk}/forecast").json()
    assert body["llm_requests"] == 60 + 12 + 3 and body["ok"]
    s = store.load()
    redis.set(budget.day_key("gemini", "requests", budget.day(s)), 300)  # 360 - 300 = 60 left at L1
    body = host.get(f"/api/meetings/{meeting.pk}/forecast").json()
    assert not body["ok"] and "AI requests" in body["warnings"][0]
    redis.set(budget.month_key("stt_seconds", budget.month()), 300 * 60)
    assert "used up" in " ".join(host.get(f"/api/meetings/{meeting.pk}/forecast").json()["warnings"])


def test_api_keys_are_encrypted_and_never_shown(admin):
    url = "/api/admin/settings"
    reply = admin.put(url, {"GEMINI_API_KEY": "sk-very-secret", "GEMINI_RPD": 1000}, content_type=J)
    assert reply.status_code == 200 and "sk-very-secret" not in reply.content.decode()
    assert "sk-very-secret" not in PanelSetting.objects.get(name="GEMINI_API_KEY").value
    assert store.load().gemini_api_key == "sk-very-secret" and store.load().gemini_rpd == 1000
    assert "sk-very-secret" not in json.dumps(list(AuditEvent.objects.values_list("details", flat=True)))
    admin.put(url, {"GEMINI_API_KEY": ""}, content_type=J)
    assert store.load().gemini_api_key == ""
    for bad in ({"CCP_ENV": "dev"}, {"GEMINI_RPD": "many"}, {"GEMINI_RPD": -1}, {"DJANGO_SECRET_KEY": "x"}):
        assert admin.put(url, bad, content_type=J).status_code == 400


def test_old_transcripts_are_deleted_on_time(running):
    now = timezone.now()
    for uid, days in (("old", 31), ("new", 29)):
        at = now - timedelta(days=days)
        TranscriptLine.objects.create(meeting=running, uid=uid, speaker="x", text="t", started_at=at, ended_at=at)
    assert purge() == 1
    assert running.lines.get().uid == "new"


def test_files(host, meeting, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    url = f"/api/meetings/{meeting.pk}/files"
    ok = host.post(url, {"file": SimpleUploadedFile("../brief.md", "لاگ ان".encode())})
    assert ok.status_code == 201 and ok.json()["name"] == "brief.md"
    assert host.post(url, {"file": SimpleUploadedFile("x.exe", b"MZ")}).status_code == 400
    assert host.post(url, {"file": SimpleUploadedFile("x.pdf", b"not a pdf")}).status_code == 400


def test_demo_and_site_checks(admin):
    good = {
        "name": "Login",
        "start_url": "https://example.com",
        "steps": "- open: https://example.com\n- say: دیکھیں\n- type: Email\n  text: a@b.c\n- wait: 2\n",
    }
    assert admin.post("/api/admin/demos", good, content_type=J).status_code == 201
    for steps in ("nope", "- jump: 3", "- wait: 900", "- click: a\n  open: b", "- type: x", "{"):
        assert (
            admin.post("/api/admin/demos", good | {"name": steps[:9], "steps": steps}, content_type=J).status_code
            == 400
        ), steps
    assert (
        admin.post("/api/admin/sites", {"host": "Example.com.", "port": 443}, content_type=J).json()["host"]
        == "example.com"
    )
    for host in ("https://a.com", "a.com/x", "*.a.com", ""):
        assert admin.post("/api/admin/sites", {"host": host}, content_type=J).status_code == 400, host


def test_voice_button(admin, monkeypatch):
    from agents.models import AgentProfile

    url = f"/api/admin/agents/{AgentProfile.objects.get().pk}/test-voice"
    monkeypatch.setenv("TTS_REPLAY", "1")
    reply = admin.post(url, {}, content_type=J)
    assert reply.status_code == 200 and reply.content[:4] == b"RIFF"
    monkeypatch.setenv("TTS_REPLAY", "0")
    assert "key" in admin.post(url, {}, content_type=J).content.decode()


def test_the_only_default_agent(admin):
    from agents.models import AgentProfile

    first = AgentProfile.objects.get()
    reply = admin.post("/api/admin/agents", {"name": "Noor", "is_default": True}, content_type=J)
    assert reply.status_code == 201
    assert AgentProfile.objects.get(is_default=True).name == "Noor"
    assert admin.delete(f"/api/admin/agents/{reply.json()['id']}").status_code == 400
    assert admin.delete(f"/api/admin/agents/{first.pk}").status_code == 204


def test_redis_counters_come_back_from_the_ledger(running, redis):
    event(running, "usage", {"provider": "azure_stt", "kind": "stt_seconds", "units": 90})
    redis.flushall()
    store.seed_counters()
    assert store.month_total("stt_seconds") == 90


@pytest.mark.django_db(transaction=True)
async def test_live_socket(host, other, meeting):
    from ccp_panel.asgi import application

    def connect(client, origin=b"https://panel.test"):
        cookie = f"sessionid={client.cookies['sessionid'].value}".encode()
        return WebsocketCommunicator(
            application, f"/ws/meetings/{meeting.pk}", headers=[(b"cookie", cookie), (b"origin", origin)]
        )

    assert (await connect(other).connect())[0] is False
    assert (await connect(host, b"https://evil.test").connect())[0] is False
    socket = connect(host)
    assert (await socket.connect())[0] is True
    await sync_to_async(event)(meeting, "transcript.line", {"id": "l1", "speaker": "Ali", "text": "سلام"})
    got = await socket.receive_json_from(timeout=3)
    assert got["type"] == "transcript.line" and got["data"]["text"] == "سلام"
    await socket.disconnect()


def test_notes_that_waited_for_budget_are_written_later(running, redis, on_commit):
    """Section 6.8, L3: the notes job is queued and runs when the budget returns."""
    send = lambda type_, **data: handlers.handle(messages.envelope(type_, running.pk, data))  # noqa: E731
    for i in range(3):
        send("transcript.line", id=f"l{i}", speaker="Ali", text=f"line {i}", started_at=1000 + i, ended_at=1001 + i)
    with on_commit():
        send("agent.status", state="left", reason="time_limit", notes_from="l1")
    running.refresh_from_db()
    assert running.status == "ended" and running.notes_from == "l1"

    starts = lambda: [  # noqa: E731
        m for _, f in redis.xrange(messages.RUNNER_STREAM) if (m := messages.decode(f))["data"].get("notes_only")
    ]
    handlers.tick()
    handlers.tick()
    assert len(starts()) == 1 and "token" not in starts()[0]["data"]
    state = json.loads(redis.get(messages.state_key(running.pk)))
    assert [line["id"] for line in state["lines"]] == ["l1", "l2"]

    send("agent.status", state="notes_waiting")
    running.refresh_from_db()
    assert running.notes_from == "l1" and running.agent_status == "left"
    send("agent.status", state="notes_done")
    running.refresh_from_db()
    assert running.notes_from == ""
