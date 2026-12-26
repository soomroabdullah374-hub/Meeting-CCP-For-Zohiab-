from datetime import timedelta

import httpx
from budgets import store
from budgets.models import BudgetDay
from ccp_common.config import ENV_NAMES, SECRET_NAMES, Settings, _cast
from django.db.models import Sum
from django.utils import timezone
from meetings.models import Meeting
from meetings.serializers import MeetingSerializer
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from accounts.auth import IsAdmin
from audit.models import AuditEvent, record

from .models import EgressLog, UsageRecord


@api_view(["GET"])
@permission_classes([IsAdmin])
def dashboard(request):
    meetings = Meeting.objects.running().select_related("host", "agent")
    return Response(
        {
            "live": MeetingSerializer(meetings, many=True).data,
            "budget": store.overview(store.load()),
            "upcoming": Meeting.objects.filter(status="scheduled").count(),
        }
    )


@api_view(["GET"])
@permission_classes([IsAdmin])
def budget_view(request):
    return Response(store.overview(store.load()))


@api_view(["GET"])
@permission_classes([IsAdmin])
def usage(request):
    since = timezone.now() - timedelta(days=30)
    days = BudgetDay.objects.filter(date__gte=since.date()).values(
        "provider", "date", "requests", "tokens", "characters", "seconds"
    )
    rows = (
        UsageRecord.objects.filter(created_at__gte=since, meeting__isnull=False)
        .values("meeting", "meeting__title", "provider", "kind")
        .annotate(units=Sum("units"))
        .order_by("-meeting", "provider")
    )
    body = {"days": list(days), "meetings": list(rows), "budget": store.overview(store.load())}
    if request.query_params.get("check") == "elevenlabs":
        body["elevenlabs_reported"] = _elevenlabs_reported()
    return Response(body)


def _elevenlabs_reported():
    s = store.load()
    if not s.elevenlabs_api_key:
        raise ValidationError("Save an ElevenLabs key first.")
    try:
        reply = httpx.get(
            "https://api.elevenlabs.io/v1/user/subscription",
            headers={"xi-api-key": s.elevenlabs_api_key},
            timeout=10,
        )
        reply.raise_for_status()
        data = reply.json()
        return {"used": data["character_count"], "limit": data["character_limit"]}
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        raise ValidationError(f"ElevenLabs did not answer: {type(exc).__name__}") from exc


@api_view(["GET"])
@permission_classes([IsAdmin])
def audit(request):
    events = AuditEvent.objects.all()
    if q := request.query_params.get("q", "").strip():
        events = events.filter(action__icontains=q) | events.filter(actor_name__icontains=q)
    return Response(
        list(events.values("id", "actor_name", "action", "target", "details", "created_at")[:300])
    )


@api_view(["GET"])
@permission_classes([IsAdmin])
def egress(request):
    return Response(
        list(
            EgressLog.objects.values(
                "id", "meeting", "meeting__title", "host", "port", "allowed", "reason", "created_at"
            )[:300]
        )
    )


@api_view(["GET", "PUT"])
@permission_classes([IsAdmin])
def panel_settings(request):
    if request.method == "PUT":
        changes = request.data if isinstance(request.data, dict) else {}
        errors, clean = {}, {}
        for name, value in changes.items():
            if name not in store.EDITABLE:
                errors[name] = ["This setting can't be changed here."]
                continue
            text = "" if value is None else str(value).strip()
            if isinstance(value, bool):
                text = "1" if value else "0"
            try:
                if text:
                    number = _cast(text, ENV_NAMES[name], name)
                    if ENV_NAMES[name] in (int, float) and number < 0 and name != "VAD_MIN_DB":
                        raise ValueError(f"{name} can't be negative")
                clean[name] = text
            except ValueError as exc:
                errors[name] = [str(exc)]
        if errors:
            raise ValidationError(errors)
        for name, value in clean.items():
            store.save_setting(name, value)
        if clean:
            record(request.user, "settings.updated", "settings", {"names": sorted(clean)})
    saved, effective = store.saved_settings(), store.load()
    by_env = {f.metadata["env"]: getattr(effective, f.name) for f in Settings.__dataclass_fields__.values()}
    return Response(
        [
            {
                "name": name,
                "secret": name in SECRET_NAMES,
                "type": ENV_NAMES[name].__name__,
                "source": "panel" if name in saved else "env",
                # A key is never shown again after saving.
                "value": bool(by_env[name]) if name in SECRET_NAMES else by_env[name],
            }
            for name in store.EDITABLE
        ]
    )
