from pathlib import Path

from budgets import store
from django.conf import settings
from django.db.models import Q
from django.shortcuts import get_object_or_404
from live import bus
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action, api_view, permission_classes, throttle_classes
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from accounts.views import IPThrottle
from agents.models import AgentProfile
from audit.models import record

from . import services
from .extract import extract_text
from .models import Meeting, MeetingFile, Note, Participant, Status
from .serializers import (
    FileSerializer,
    LineSerializer,
    MeetingDetailSerializer,
    MeetingSerializer,
    NoteSerializer,
)
from .tokens import join_url


def forecast_body(f):
    return {
        "llm_requests": f.llm_requests,
        "llm_left": int(f.llm_left),
        "stt_minutes": round(f.stt_minutes),
        "stt_left": round(f.stt_left),
        "ok": f.llm_ok and not f.stt_warn and not f.stt_empty,
        "warnings": services.forecast_warnings(f),
        "free_tier": store.load().llm_mode != "paid",
    }


class MeetingViewSet(
    mixins.CreateModelMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    """A user sees their own meetings; an admin sees all. Anything else is a 404."""

    http_method_names = ["get", "post", "patch", "delete"]
    lookup_value_regex = r"\d+"

    def get_queryset(self):
        qs = Meeting.objects.visible_to(self.request.user).select_related("host", "agent", "board")
        if self.action == "list":
            params = self.request.query_params
            if params.get("scope") != "all":
                qs = qs.filter(host=self.request.user)
            if q := params.get("q", "").strip():
                qs = qs.filter(Q(title__icontains=q) | Q(host__email__icontains=q) | Q(host__name__icontains=q))
            if status := params.get("status"):
                qs = qs.filter(status__in=status.split(","))
            return qs[:200]
        return qs

    def get_serializer_class(self):
        return MeetingSerializer if self.action == "list" else MeetingDetailSerializer

    def perform_create(self, serializer):
        s, data = store.load(), serializer.validated_data
        agent = data.get("agent") or AgentProfile.objects.filter(is_default=True).first()
        if agent is None:
            raise ValidationError("There is no default agent. An admin can set one on the Agents page.")
        minutes = data.get("max_minutes", min(60, s.max_meeting_minutes))
        services.check_user_limit(self.request.user, minutes)
        abilities = data.get("abilities", ["speak", "whiteboard", "notes"])
        serializer.save(
            host=self.request.user,
            agent=agent,
            max_minutes=minutes,
            abilities=abilities,
            voice_mode=data.get("voice_mode", s.voice_mode),
            forecast_requests=store.forecast(s, minutes, "speak" in abilities).llm_requests,
        )

    def perform_update(self, serializer):
        meeting = serializer.instance
        if meeting.status != Status.SCHEDULED:
            raise ValidationError("Only a meeting that hasn't started can be changed.")
        meeting = serializer.save()
        meeting.forecast_requests = store.forecast(
            store.load(), meeting.max_minutes, "speak" in meeting.abilities
        ).llm_requests
        meeting.save(update_fields=["forecast_requests"])

    @action(detail=True, methods=["get"])
    def forecast(self, request, pk=None):
        m = self.get_object()
        return Response(forecast_body(store.forecast(store.load(), m.max_minutes, "speak" in m.abilities)))

    @action(detail=True, methods=["post"])
    def join(self, request, pk=None):
        meeting = self.get_object()
        if meeting.host_id == request.user.pk:
            url, warnings = services.host_join(meeting.pk, request.user)
            return Response({"url": url, "warnings": warnings})
        # An admin opening someone else's meeting joins as a plain member and starts nothing.
        if meeting.status not in (Status.STARTING, Status.LIVE):
            raise ValidationError("The host hasn't started this meeting.")
        person, _ = Participant.objects.get_or_create(meeting=meeting, user=request.user)
        record(request.user, "meeting.joined", f"meeting:{meeting.pk}")
        return Response({"url": join_url(meeting, person, "member"), "warnings": []})

    @action(detail=True, methods=["post"])
    def end(self, request, pk=None):
        meeting = self.get_object()
        if services.end(meeting):
            record(request.user, "meeting.ended", f"meeting:{meeting.pk}")
        meeting.refresh_from_db()
        return Response(self.get_serializer(meeting).data)

    @action(detail=True, methods=["post"])
    def control(self, request, pk=None):
        services.control(self.get_object(), request.user, request.data.get("action"), request.data.get("value"))
        return Response(status=202)

    @action(detail=True, methods=["get"])
    def notes(self, request, pk=None):
        return Response(NoteSerializer(self.get_object().notes.exclude(text=""), many=True).data)

    @action(detail=True, methods=["get", "delete"])
    def transcript(self, request, pk=None):
        meeting = self.get_object()
        if request.method == "DELETE":
            count, _ = meeting.lines.all().delete()
            bus.save_state(meeting)
            record(request.user, "transcript.deleted", f"meeting:{meeting.pk}", {"lines": count})
            bus.push(meeting, "transcript.deleted", {})
            return Response(status=204)
        if meeting.host_id != request.user.pk:
            record(request.user, "transcript.opened", f"meeting:{meeting.pk}")
        return Response(LineSerializer(meeting.lines.all(), many=True).data)

    @action(detail=True, methods=["get"])
    def board(self, request, pk=None):
        meeting = self.get_object()
        if not hasattr(meeting, "board"):
            raise NotFound("No board was saved.")
        return Response({"scene": meeting.board.scene_json, "image": meeting.board.image})

    @action(detail=True, methods=["post"], parser_classes=[MultiPartParser])
    def files(self, request, pk=None):
        meeting = self.get_object()
        if meeting.status != Status.SCHEDULED:
            raise ValidationError("Add files before the meeting starts.")
        upload = request.FILES.get("file")
        if upload is None:
            raise ValidationError("Choose a file.")
        if upload.size > settings.MEETING_FILE_MAX_BYTES:
            raise ValidationError("The file is over 10 MB.")
        if meeting.files.count() >= 5:
            raise ValidationError("A meeting can hold 5 files.")
        text = extract_text(upload)
        upload.seek(0)
        saved = MeetingFile.objects.create(
            meeting=meeting, file=upload, name=Path(upload.name).name[:200], extracted_text=text
        )
        return Response(FileSerializer(saved).data, status=201)


@api_view(["GET"])
def forecast_preview(request):
    """The New meeting page asks before a meeting exists."""
    s = store.load()
    minutes = serializers.IntegerField(min_value=5, max_value=s.max_meeting_minutes).run_validation(
        request.query_params.get("max_minutes", 60)
    )
    body = forecast_body(store.forecast(s, minutes, request.query_params.get("speak", "1") == "1"))
    return Response(body | {"max_meeting_minutes": s.max_meeting_minutes, "voice_mode": s.voice_mode})


@api_view(["PATCH", "DELETE"])
def note(request, pk):
    meetings = Meeting.objects.visible_to(request.user)
    item = get_object_or_404(Note, pk=pk, meeting__in=meetings)
    if request.method == "DELETE":
        # Keep an empty edited note, so the agent can't add the same one again.
        item.text = ""
    else:
        serializer = NoteSerializer(item, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        item = serializer.save()
    item.edited_by, item.is_edited = request.user, True
    item.save()
    bus.save_state(item.meeting)
    data = NoteSerializer(item).data
    bus.push(item.meeting, "note.saved", data)
    return Response(data)


class InviteThrottle(IPThrottle):
    scope = "invite"


class JoinThrottle(IPThrottle):
    scope = "join"


def _invited(code):
    meeting = get_object_or_404(Meeting.objects.select_related("host", "agent"), invite_code=code)
    if meeting.status in (Status.ENDED, Status.FAILED):
        raise ValidationError("This meeting has ended.")
    return meeting


@api_view(["GET"])
@permission_classes([AllowAny])
@throttle_classes([InviteThrottle])
def invite(request, code):
    m = _invited(code)
    return Response(
        {
            "title": m.title,
            "host_name": m.host.display_name,
            "agent_name": m.agent.name,
            "starts_at": m.starts_at,
            "status": m.status,
            "abilities": m.abilities,
            "keep_days": store.load().transcript_keep_days,
            "your_name": request.user.display_name if request.user.is_authenticated else "",
        }
    )


@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([JoinThrottle])
def invite_join(request, code):
    meeting = _invited(code)
    if request.data.get("accept_ai") is not True:
        raise ValidationError({"accept_ai": ["Accept the AI notice to join."]})
    if request.user.is_authenticated:
        person, _ = Participant.objects.get_or_create(meeting=meeting, user=request.user)
    else:
        name = serializers.CharField(max_length=60).run_validation(request.data.get("name"))
        if "(ai)" in name.lower():
            raise ValidationError({"name": ["Only the agent's name may contain (AI)."]})
        person = Participant.objects.create(meeting=meeting, guest_name=name)
    return Response({"url": join_url(meeting, person, "member")})
