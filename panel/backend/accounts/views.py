from django.conf import settings
from django.contrib.auth import logout
from django.http import Http404
from django.middleware.csrf import get_token
from rest_framework import serializers, viewsets
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.exceptions import AuthenticationFailed, ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle

from audit.models import record

from .auth import IsAdmin, sign_in
from .models import Invite, Role, User


class IPThrottle(SimpleRateThrottle):
    """Limits by IP address, whether or not the caller is signed in."""

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


class LoginThrottle(IPThrottle):
    scope = "login"


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "email", "name", "role", "is_blocked", "monthly_minutes_limit", "created_at"]
        read_only_fields = ["email", "created_at"]


@api_view(["GET"])
@permission_classes([AllowAny])
def config(request):
    """What the login page needs, and the CSRF cookie."""
    return Response(
        {
            "csrf": get_token(request),
            "google_client_id": settings.GOOGLE_CLIENT_ID,
            "dev_login": settings.CCP_ENV == "dev",
        }
    )


@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([LoginThrottle])
def google(request):
    if not settings.GOOGLE_CLIENT_ID:
        raise ValidationError("Google login is not set up: GOOGLE_CLIENT_ID is empty.")
    from google.auth.exceptions import GoogleAuthError
    from google.auth.transport.requests import Request
    from google.oauth2 import id_token

    try:
        claims = id_token.verify_oauth2_token(
            str(request.data.get("credential", "")), Request(), settings.GOOGLE_CLIENT_ID
        )
    except (ValueError, GoogleAuthError) as exc:
        raise AuthenticationFailed("Google could not confirm this login. Try again.") from exc
    if not claims.get("email_verified"):
        raise AuthenticationFailed("Google has not verified this email address.")
    user = sign_in(request, claims["email"], claims.get("name", ""), request.data.get("invite", ""))
    return Response(UserSerializer(user).data)


@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([LoginThrottle])
def dev_email(request):
    """The last login fallback in section 5.1. It does not exist outside development."""
    if settings.CCP_ENV != "dev":
        raise Http404
    field = serializers.EmailField()
    email = field.run_validation(request.data.get("email"))
    return Response(UserSerializer(sign_in(request, email, "", request.data.get("invite", ""))).data)


@api_view(["POST"])
def sign_out(request):
    logout(request)
    return Response(status=204)


@api_view(["GET", "PATCH"])
def me(request):
    if request.method == "PATCH":
        name = serializers.CharField(max_length=80).run_validation(request.data.get("name"))
        request.user.name = name
        request.user.save(update_fields=["name"])
    return Response(UserSerializer(request.user).data)


class UserAdmin(viewsets.ModelViewSet):
    permission_classes = [IsAdmin]
    serializer_class = UserSerializer
    queryset = User.objects.order_by("email")
    http_method_names = ["get", "patch"]

    def perform_update(self, serializer):
        me = self.request.user
        if serializer.instance.pk == me.pk and (
            serializer.validated_data.get("role", me.role) != Role.ADMIN
            or serializer.validated_data.get("is_blocked")
        ):
            raise ValidationError("You can't block yourself or remove your own admin role.")
        user = serializer.save()
        record(me, "user.updated", f"user:{user.pk}", dict(serializer.validated_data))


class InviteSerializer(serializers.ModelSerializer):
    class Meta:
        model = Invite
        fields = ["id", "email", "role", "created_at", "expires_at", "used_at"]
        read_only_fields = ["created_at", "expires_at", "used_at"]


class InviteAdmin(viewsets.ModelViewSet):
    permission_classes = [IsAdmin]
    serializer_class = InviteSerializer
    queryset = Invite.objects.all()
    http_method_names = ["get", "post", "delete"]

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data["email"].lower()
        if User.objects.filter(email=email).exists():
            raise ValidationError({"email": ["This person already has an account."]})
        invite, token = Invite.issue(email, serializer.validated_data.get("role", Role.USER))
        record(request.user, "invite.created", f"invite:{invite.pk}", {"email": email})
        data = self.get_serializer(invite).data
        data["link"] = f"{settings.PANEL_URL}/login?invite={token}"
        return Response(data, status=201)

    def perform_destroy(self, instance):
        record(self.request.user, "invite.deleted", f"invite:{instance.pk}", {"email": instance.email})
        instance.delete()
