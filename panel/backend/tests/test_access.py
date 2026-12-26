import jwt
import pytest
from django.conf import settings
from django.test import Client

from accounts.models import Invite, User
from audit.models import AuditEvent
from meetings.models import Meeting, Note

J = "application/json"
pytestmark = pytest.mark.django_db


def claims(url):
    token = url.split("jwt=")[1]
    return jwt.decode(token, settings.JWT_APP_SECRET, algorithms=["HS256"], audience="ccp", issuer="ccp")


# Sign-in ---------------------------------------------------------------------


@pytest.mark.parametrize("value", ["prod", "staging", "", "DEV"])
def test_dev_login_refuses_every_request_outside_dev(settings, value):
    settings.CCP_ENV = value
    reply = Client().post("/api/auth/dev-email", {"email": "admin@example.com"}, content_type=J)
    assert reply.status_code == 404
    assert not User.objects.exists()


def test_sign_up_is_invite_only():
    c = Client()
    body = {"email": "new@example.com"}
    assert c.post("/api/auth/dev-email", body, content_type=J).status_code == 403
    _, token = Invite.issue("new@example.com")
    assert c.post("/api/auth/dev-email", body | {"invite": "wrong"}, content_type=J).status_code == 403
    assert c.post("/api/auth/dev-email", body | {"invite": token}, content_type=J).status_code == 200
    assert c.get("/api/me").json()["role"] == "user"


def test_an_invite_works_once_and_for_one_email():
    _, token = Invite.issue("new@example.com")
    assert (
        Client().post("/api/auth/dev-email", {"email": "x@example.com", "invite": token}, content_type=J).status_code
        == 403
    )
    assert (
        Client().post("/api/auth/dev-email", {"email": "new@example.com", "invite": token}, content_type=J).status_code
        == 200
    )
    assert Invite.usable("new@example.com", token) is None


def test_admin_emails_become_admins():
    c = Client()
    c.post("/api/auth/dev-email", {"email": "Admin@Example.com"}, content_type=J)
    assert c.get("/api/me").json()["role"] == "admin"


def test_a_blocked_user_is_out_at_once(host):
    User.objects.filter(pk=host.user.pk).update(is_blocked=True)
    assert host.get("/api/me").status_code == 401
    assert Client().post("/api/auth/dev-email", {"email": "ali@example.com"}, content_type=J).status_code == 403


def test_google_login_checks_the_token(settings, monkeypatch):
    from google.oauth2 import id_token

    settings.GOOGLE_CLIENT_ID = "client"
    assert Client().post("/api/auth/google", {"credential": "junk"}, content_type=J).status_code == 401

    answer = {"email": "admin@example.com", "email_verified": False, "name": "A"}
    monkeypatch.setattr(id_token, "verify_oauth2_token", lambda *a, **k: answer)
    assert Client().post("/api/auth/google", {"credential": "x"}, content_type=J).status_code == 401
    answer["email_verified"] = True
    assert Client().post("/api/auth/google", {"credential": "x"}, content_type=J).status_code == 200


def test_login_is_limited_by_ip():
    c = Client()
    codes = [c.post("/api/auth/dev-email", {"email": "n@example.com"}, content_type=J).status_code for _ in range(12)]
    assert codes[-1] == 429


def test_unsafe_requests_need_a_csrf_token(meeting):
    c = Client(enforce_csrf_checks=True)
    url = f"/api/invite/{meeting.invite_code}/join"
    body = {"name": "Guest", "accept_ai": True}
    assert c.post(url, body, content_type=J).status_code == 403
    token = c.get("/api/auth/config").json()["csrf"]
    assert c.post(url, body, content_type=J, headers={"X-CSRFToken": token}).status_code == 200


# Permissions -----------------------------------------------------------------


def test_a_user_cannot_open_another_users_meeting(host, other, meeting):
    base = f"/api/meetings/{meeting.pk}"
    for path in ("", "/notes", "/transcript", "/forecast", "/board"):
        assert other.get(base + path).status_code == 404, path
    for path in ("/join", "/end", "/control", "/files"):
        assert other.post(base + path, {"action": "mute"}, content_type=J).status_code == 404, path
    assert other.patch(base, {"title": "mine"}, content_type=J).status_code == 404
    assert other.delete(f"{base}/transcript").status_code == 404
    assert other.get("/api/meetings?scope=all").json() == []
    note = Note.objects.create(meeting=meeting, uid="n1", type="point", text="secret")
    assert other.patch(f"/api/notes/{note.pk}", {"text": "x"}, content_type=J).status_code == 404
    assert len(host.get("/api/meetings").json()) == 1


ADMIN_URLS = [
    "agents",
    "users",
    "invites",
    "demos",
    "sites",
    "wake-variants",
    "usage",
    "budget",
    "audit",
    "egress",
    "settings",
    "dashboard",
]


@pytest.mark.parametrize("name", ADMIN_URLS)
def test_admin_pages_are_for_admins(host, admin, name):
    assert Client().get(f"/api/admin/{name}").status_code == 401
    assert host.get(f"/api/admin/{name}").status_code == 403
    assert admin.get(f"/api/admin/{name}").status_code == 200


def test_opening_someone_elses_transcript_is_audited(host, admin, meeting):
    host.get(f"/api/meetings/{meeting.pk}/transcript")
    assert not AuditEvent.objects.filter(action="transcript.opened").exists()
    admin.get(f"/api/meetings/{meeting.pk}/transcript")
    assert AuditEvent.objects.get(action="transcript.opened").actor == admin.user


# Meeting tokens --------------------------------------------------------------


def test_only_the_host_is_a_moderator(host, meeting, admin):
    url = host.post(f"/api/meetings/{meeting.pk}/join").json()["url"]
    owner = claims(url)
    assert owner["context"]["user"]["affiliation"] == "owner"
    assert owner["room"] == meeting.room_name
    assert "Sprint" not in url and meeting.room_name == meeting.room_name.lower()

    guest = Client().post(
        f"/api/invite/{meeting.invite_code}/join", {"name": "Bilal", "accept_ai": True}, content_type=J
    )
    assert claims(guest.json()["url"])["context"]["user"]["affiliation"] == "member"
    assert (
        claims(admin.post(f"/api/meetings/{meeting.pk}/join").json()["url"])["context"]["user"]["affiliation"]
        == "member"
    )


def test_a_token_never_lasts_over_six_hours(meeting):
    from meetings.tokens import sign

    meeting.max_minutes = 60 * 24
    data = claims("?jwt=" + sign(meeting, "p_1", "A", "owner"))
    assert data["exp"] - data["nbf"] <= 6 * 3600 + 10
    assert data["room"] != "*"
    with pytest.raises(ValueError):
        sign(meeting, "p_1", "A", "teacher")


def test_a_guest_must_accept_the_ai_notice(meeting):
    url = f"/api/invite/{meeting.invite_code}/join"
    assert Client().post(url, {"name": "Bilal"}, content_type=J).status_code == 400
    assert Client().post(url, {"name": "", "accept_ai": True}, content_type=J).status_code == 400
    assert Client().post(url, {"name": "CCP (AI)", "accept_ai": True}, content_type=J).status_code == 400
    assert Client().post("/api/invite/nope/join", {"name": "B", "accept_ai": True}, content_type=J).status_code == 404


def test_nobody_joins_an_ended_meeting(host, meeting):
    host.post(f"/api/meetings/{meeting.pk}/end")
    assert host.post(f"/api/meetings/{meeting.pk}/join").status_code == 400
    assert Client().get(f"/api/invite/{meeting.invite_code}").status_code == 400
    assert Meeting.objects.get(pk=meeting.pk).status == "ended"
