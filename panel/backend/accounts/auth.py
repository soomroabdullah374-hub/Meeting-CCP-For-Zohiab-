from django.conf import settings
from django.contrib.auth import login
from django.db import transaction
from django.utils import timezone
from rest_framework.authentication import SessionAuthentication
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import BasePermission

from audit.models import record

from .models import Invite, Role, User


class SessionAuth(SessionAuthentication):
    """Session login that checks CSRF on every unsafe request, signed in or not.

    It also answers 401 rather than 403 when nobody is signed in.
    """

    def authenticate(self, request):
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            self.enforce_csrf(request)
        return super().authenticate(request)

    def authenticate_header(self, request):
        return "Session"


class IsAdmin(BasePermission):
    def has_permission(self, request, view):
        return request.user.is_authenticated and request.user.is_admin


@transaction.atomic
def sign_in(request, email, name="", invite_token=""):
    """Sign in a verified email. Sign-up is invite-only (D13)."""
    email = email.strip().lower()
    user = User.objects.filter(email=email).first()
    if user is None:
        if email in settings.ADMIN_EMAILS:
            user = User.objects.create_user(email, name, Role.ADMIN)
        else:
            invite = Invite.usable(email, invite_token)
            if invite is None:
                raise PermissionDenied(
                    "This email has no account. Ask an admin for an invite, then open its link."
                )
            user = User.objects.create_user(email, name, invite.role)
            invite.used_at = timezone.now()
            invite.save(update_fields=["used_at"])
        record(user, "user.created", f"user:{user.pk}", {"role": user.role})
    elif email in settings.ADMIN_EMAILS and not user.is_admin:
        user.role = Role.ADMIN
        user.save(update_fields=["role"])
    if user.is_blocked:
        raise PermissionDenied("This account is blocked. Ask an admin.")
    if name and not user.name:
        user.name = name
        user.save(update_fields=["name"])
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    return user
