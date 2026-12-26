from django.conf import settings
from django.db import models


class AuditEvent(models.Model):
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    actor_name = models.CharField(max_length=120)  # stays readable for the agent and deleted users
    action = models.CharField(max_length=60)
    target = models.CharField(max_length=120)
    details = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-id"]


def record(actor, action, target, details=None):
    """actor is a User, or a plain name such as "agent"."""
    is_user = not isinstance(actor, str)
    return AuditEvent.objects.create(
        actor=actor if is_user else None,
        actor_name=actor.email if is_user else actor,
        action=action,
        target=target,
        details=details or {},
    )
