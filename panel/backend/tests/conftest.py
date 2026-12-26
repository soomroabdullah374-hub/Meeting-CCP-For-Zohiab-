import fakeredis
import pytest
from django.core.cache import cache
from django.test import Client

from accounts.models import Role, User
from budgets import store


@pytest.fixture(autouse=True)
def redis(monkeypatch):
    fake = fakeredis.FakeRedis(decode_responses=True)
    monkeypatch.setattr(store, "_client", fake)
    cache.clear()
    return fake


@pytest.fixture
def make_user(db):
    def make(email, role=Role.USER):
        user = User.objects.create_user(email, email.split("@")[0].title(), role)
        client = Client()
        client.force_login(user, backend="django.contrib.auth.backends.ModelBackend")
        client.user = user
        return client

    return make


@pytest.fixture
def host(make_user):
    return make_user("ali@example.com")


@pytest.fixture
def other(make_user):
    return make_user("sara@example.com")


@pytest.fixture
def admin(make_user):
    return make_user("admin@example.com", Role.ADMIN)


@pytest.fixture
def meeting(host):
    from meetings.models import Meeting

    reply = host.post("/api/meetings", {"title": "Sprint plan"}, content_type="application/json")
    assert reply.status_code == 201, reply.content
    return Meeting.objects.get(pk=reply.json()["id"])


@pytest.fixture
def on_commit(django_capture_on_commit_callbacks):
    return lambda: django_capture_on_commit_callbacks(execute=True)


@pytest.fixture
def running(host, meeting, on_commit):
    with on_commit():
        assert host.post(f"/api/meetings/{meeting.pk}/join").status_code == 200
    meeting.refresh_from_db()
    return meeting
