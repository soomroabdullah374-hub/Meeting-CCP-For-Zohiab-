from datetime import timedelta

from django.utils import timezone

from budgets import store
from meetings.models import TranscriptLine
from usage.models import EgressLog

from .models import HandledEvent


def purge(now=None):
    """Delete transcripts after TRANSCRIPT_KEEP_DAYS. Notes and summaries stay."""
    now = now or timezone.now()
    keep = timedelta(days=store.load().transcript_keep_days)
    lines, _ = TranscriptLine.objects.filter(started_at__lt=now - keep).delete()
    EgressLog.objects.filter(created_at__lt=now - keep).delete()
    HandledEvent.objects.filter(created_at__lt=now - timedelta(days=7)).delete()
    return lines
