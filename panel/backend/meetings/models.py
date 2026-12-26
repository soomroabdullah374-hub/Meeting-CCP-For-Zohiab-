import secrets
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone


def new_room():
    return f"ccp-{secrets.token_hex(12)}"


def new_code():
    return secrets.token_urlsafe(16)


class Status(models.TextChoices):
    SCHEDULED = "scheduled"
    STARTING = "starting"
    LIVE = "live"
    ENDED = "ended"
    FAILED = "failed"


RUNNING = (Status.STARTING, Status.LIVE)


class MeetingQuerySet(models.QuerySet):
    def visible_to(self, user):
        return self if user.is_admin else self.filter(host=user)

    def running(self):
        return self.filter(status__in=RUNNING)


class Meeting(models.Model):
    host = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="meetings")
    title = models.CharField(max_length=120)
    room_name = models.CharField(max_length=40, unique=True, default=new_room)
    invite_code = models.CharField(max_length=32, unique=True, default=new_code)
    agenda = models.TextField(blank=True, max_length=4000)
    agent = models.ForeignKey("agents.AgentProfile", on_delete=models.PROTECT, related_name="meetings")
    abilities = models.JSONField(default=list)
    voice_mode = models.CharField(max_length=5, choices=[("dev", "Azure"), ("live", "ElevenLabs")], default="dev")
    mode = models.CharField(max_length=12, default="notes")
    status = models.CharField(max_length=10, choices=Status, default=Status.SCHEDULED, db_index=True)
    starts_at = models.DateTimeField(default=timezone.now)
    started_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    max_minutes = models.PositiveSmallIntegerField(default=60)
    forecast_requests = models.PositiveIntegerField(default=0)
    summary = models.TextField(blank=True)
    # The agent's own state, separate from the meeting: people can carry on without it.
    agent_status = models.CharField(max_length=10, default="off")  # off starting joined lost left failed
    agent_seen_at = models.DateTimeField(null=True, blank=True)
    agent_error = models.CharField(max_length=300, blank=True)
    agent_muted = models.BooleanField(default=False)
    listening_paused = models.BooleanField(default=False)
    budget_level = models.PositiveSmallIntegerField(default=0)
    echo_dropped = models.PositiveIntegerField(default=0)
    # The first line the final notes did not cover, when the AI budget ran out (6.8, L3).
    notes_from = models.CharField(max_length=40, blank=True)

    objects = MeetingQuerySet.as_manager()

    class Meta:
        ordering = ["-starts_at", "-id"]

    @property
    def group(self):
        return f"meeting.{self.pk}"

    @property
    def planned_end(self):
        return (self.started_at or max(self.starts_at, timezone.now())) + timedelta(minutes=self.max_minutes)

    @property
    def minutes_used(self):
        if not self.started_at:
            return 0
        return (min(self.ended_at or timezone.now(), self.planned_end) - self.started_at).total_seconds() / 60


class MeetingFile(models.Model):
    meeting = models.ForeignKey(Meeting, on_delete=models.CASCADE, related_name="files")
    file = models.FileField(upload_to="meeting-files/%Y/%m/")
    name = models.CharField(max_length=200)
    extracted_text = models.TextField(blank=True)


class Participant(models.Model):
    meeting = models.ForeignKey(Meeting, on_delete=models.CASCADE, related_name="participants")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    guest_name = models.CharField(max_length=60, blank=True)
    jitsi_id = models.CharField(max_length=40, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    joined_at = models.DateTimeField(null=True, blank=True)
    left_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(fields=["meeting", "user"], condition=Q(user__isnull=False), name="user_once")
        ]

    @property
    def name(self):
        return self.user.display_name if self.user else self.guest_name

    @property
    def token_id(self):
        """The id inside the meeting token. The agent sends it back with each line."""
        return f"p_{self.pk}"


class TranscriptLine(models.Model):
    meeting = models.ForeignKey(Meeting, on_delete=models.CASCADE, related_name="lines")
    participant = models.ForeignKey(Participant, null=True, blank=True, on_delete=models.SET_NULL)
    uid = models.CharField(max_length=40)  # the agent's id, which notes point at
    speaker = models.CharField(max_length=60)
    text = models.TextField()
    started_at = models.DateTimeField()
    ended_at = models.DateTimeField()
    is_agent = models.BooleanField(default=False)
    is_late = models.BooleanField(default=False)

    class Meta:
        ordering = ["started_at", "id"]
        constraints = [models.UniqueConstraint(fields=["meeting", "uid"], name="line_once")]


class NoteType(models.TextChoices):
    DECISION = "decision"
    TASK = "task"
    QUESTION = "question"
    POINT = "point"


class Note(models.Model):
    meeting = models.ForeignKey(Meeting, on_delete=models.CASCADE, related_name="notes")
    uid = models.CharField(max_length=40)
    type = models.CharField(max_length=10, choices=NoteType)
    text = models.TextField(max_length=2000)
    owner_name = models.CharField(max_length=60, blank=True)
    due_date = models.DateField(null=True, blank=True)
    source_lines = models.JSONField(default=list)
    edited_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    # Kept apart from edited_by, so an edit still counts after its author is deleted.
    is_edited = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = [F("due_date").asc(nulls_last=True), "id"]
        constraints = [models.UniqueConstraint(fields=["meeting", "uid"], name="note_once")]


class BoardSnapshot(models.Model):
    meeting = models.OneToOneField(Meeting, on_delete=models.CASCADE, related_name="board")
    scene_json = models.JSONField()
    image = models.TextField(blank=True)  # PNG data URL
    created_at = models.DateTimeField(auto_now=True)
