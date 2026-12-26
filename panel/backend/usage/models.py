from django.db import models


class UsageRecord(models.Model):
    meeting = models.ForeignKey("meetings.Meeting", null=True, on_delete=models.SET_NULL, related_name="usage")
    provider = models.CharField(max_length=20)
    kind = models.CharField(max_length=20)  # requests, tokens, stt_seconds, tts_chars
    units = models.FloatField()
    budget_level = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(db_index=True)


class EgressLog(models.Model):
    meeting = models.ForeignKey("meetings.Meeting", null=True, on_delete=models.CASCADE, related_name="egress")
    host = models.CharField(max_length=253)
    port = models.PositiveIntegerField()
    allowed = models.BooleanField()
    reason = models.CharField(max_length=120, blank=True)
    created_at = models.DateTimeField(db_index=True)

    class Meta:
        ordering = ["-id"]
