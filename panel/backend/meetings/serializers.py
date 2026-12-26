from django.conf import settings
from rest_framework import serializers

from agents.models import AgentProfile
from budgets import store
from ccp_common.messages import ABILITIES

from .models import Meeting, MeetingFile, Note, Participant, TranscriptLine


class FileSerializer(serializers.ModelSerializer):
    readable = serializers.SerializerMethodField()

    class Meta:
        model = MeetingFile
        fields = ["id", "name", "readable"]

    def get_readable(self, obj):
        return bool(obj.extracted_text)


class ParticipantSerializer(serializers.ModelSerializer):
    name = serializers.CharField(read_only=True)
    is_guest = serializers.SerializerMethodField()

    class Meta:
        model = Participant
        fields = ["id", "name", "is_guest", "joined_at", "left_at"]

    def get_is_guest(self, obj):
        return obj.user_id is None


class LineSerializer(serializers.ModelSerializer):
    class Meta:
        model = TranscriptLine
        fields = ["id", "uid", "speaker", "text", "started_at", "ended_at", "is_agent", "is_late"]


class NoteSerializer(serializers.ModelSerializer):
    class Meta:
        model = Note
        fields = ["id", "uid", "type", "text", "owner_name", "due_date", "source_lines", "is_edited"]
        read_only_fields = ["uid", "source_lines", "is_edited"]


class MeetingSerializer(serializers.ModelSerializer):
    host_name = serializers.CharField(source="host.display_name", read_only=True)
    agent_name = serializers.CharField(source="agent.name", read_only=True)
    invite_link = serializers.SerializerMethodField()
    notes_waiting = serializers.SerializerMethodField()
    agent = serializers.PrimaryKeyRelatedField(queryset=AgentProfile.objects.all(), required=False)
    abilities = serializers.ListField(child=serializers.ChoiceField(choices=ABILITIES), required=False)
    starts_at = serializers.DateTimeField(required=False)
    max_minutes = serializers.IntegerField(min_value=5, required=False)

    class Meta:
        model = Meeting
        fields = [
            "id", "title", "agenda", "agent", "agent_name", "host_name", "abilities", "voice_mode", "mode",
            "status", "starts_at", "started_at", "ended_at", "max_minutes", "forecast_requests", "summary",
            "agent_status", "agent_seen_at", "agent_error", "agent_muted", "listening_paused",
            "budget_level", "echo_dropped", "invite_link", "notes_waiting",
        ]  # fmt: skip
        read_only_fields = [
            "mode", "status", "started_at", "ended_at", "forecast_requests", "summary", "agent_status",
            "agent_seen_at", "agent_error", "agent_muted", "listening_paused", "budget_level", "echo_dropped",
        ]  # fmt: skip

    def get_notes_waiting(self, obj):
        return bool(obj.notes_from)

    def get_invite_link(self, obj):
        return f"{settings.PANEL_URL}/invite/{obj.invite_code}"

    def validate_max_minutes(self, value):
        limit = store.load().max_meeting_minutes
        if value > limit:
            raise serializers.ValidationError(f"The longest meeting is {limit} minutes.")
        return value

    def validate_abilities(self, value):
        # Notes are always on (6.6).
        return [a for a in ABILITIES if a in value or a == "notes"]


class MeetingDetailSerializer(MeetingSerializer):
    files = FileSerializer(many=True, read_only=True)
    participants = ParticipantSerializer(many=True, read_only=True)
    has_board = serializers.SerializerMethodField()

    class Meta(MeetingSerializer.Meta):
        fields = MeetingSerializer.Meta.fields + ["files", "participants", "has_board"]

    def get_has_board(self, obj):
        return hasattr(obj, "board")
