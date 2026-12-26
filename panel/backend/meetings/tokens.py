"""Meeting tokens (section 5.4). Every token names one exact room."""

import time
from urllib.parse import quote

import jwt
from django.conf import settings
from django.utils import timezone

MAX_AGE = 6 * 3600


def sign(meeting, user_id, name, affiliation):
    if affiliation not in ("owner", "member"):
        raise ValueError(f"unknown affiliation {affiliation!r}")
    now = int(time.time())
    expires = int(meeting.planned_end.timestamp()) + 3600
    return jwt.encode(
        {
            "aud": settings.JWT_APP_ID,
            "iss": settings.JWT_APP_ID,
            "sub": settings.JITSI_XMPP_DOMAIN,
            "room": meeting.room_name,
            "nbf": now - 10,
            "exp": min(max(expires, now + 3600), now + MAX_AGE),
            "context": {"user": {"id": user_id, "name": name, "affiliation": affiliation}},
        },
        settings.JWT_APP_SECRET,
        algorithm="HS256",
    )


def join_url(meeting, participant, affiliation):
    token = sign(meeting, participant.token_id, participant.name, affiliation)
    return f"{settings.JITSI_URL}/{quote(meeting.room_name)}?jwt={token}"


def is_over(meeting):
    return meeting.ended_at is not None and meeting.ended_at <= timezone.now()
