import asyncio
import io
import wave

import httpx
from django.db import transaction
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import serializers, viewsets
from rest_framework.decorators import action, api_view
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from accounts.auth import IsAdmin
from audit.models import record
from budgets import store
from ccp_common import budget, expression, voices

from . import demo
from .models import AgentProfile, AllowedSite, DemoScript, WakeVariant, script_of


class VariantSerializer(serializers.ModelSerializer):
    class Meta:
        model = WakeVariant
        fields = ["id", "agent", "text", "script", "source", "approved", "times_heard"]
        read_only_fields = ["script", "source", "times_heard"]


class AgentSerializer(serializers.ModelSerializer):
    variants = VariantSerializer(many=True, read_only=True)

    class Meta:
        model = AgentProfile
        fields = [
            "id", "name", "character_prompt", "language", "voice_provider", "voice_id", "talkativeness",
            "humour", "affiliation", "is_default", "variants",
        ]  # fmt: skip
        # The view moves the default from one agent to another, so the one_default check can't run first.
        validators = []
        extra_kwargs = {"is_default": {"validators": []}}


class DemoSerializer(serializers.ModelSerializer):
    class Meta:
        model = DemoScript
        fields = ["id", "name", "start_url", "steps", "is_active"]

    def validate_steps(self, value):
        try:
            demo.check(value)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc)) from exc
        return value


class SiteSerializer(serializers.ModelSerializer):
    class Meta:
        model = AllowedSite
        fields = ["id", "host", "port", "allow_private"]

    def validate_host(self, value):
        host = value.strip().lower().rstrip(".")
        if not host or any(c in host for c in "/:@?#* \t"):
            raise serializers.ValidationError("Write one exact host name, such as example.com.")
        return host


class AuditedViewSet(viewsets.ModelViewSet):
    permission_classes = [IsAdmin]
    http_method_names = ["get", "post", "patch", "delete"]
    label = ""

    def perform_create(self, serializer):
        self._log("created", serializer.save(), serializer)

    def perform_update(self, serializer):
        self._log("updated", serializer.save(), serializer)

    def perform_destroy(self, instance):
        record(
            self.request.user,
            f"{self.label}.deleted",
            f"{self.label}:{instance.pk}",
            {"name": str(self._name(instance))},
        )
        instance.delete()

    def _name(self, obj):
        return getattr(obj, "name", None) or getattr(obj, "host", None) or getattr(obj, "text", "")

    def _log(self, verb, obj, serializer):
        record(
            self.request.user,
            f"{self.label}.{verb}",
            f"{self.label}:{obj.pk}",
            {"name": str(self._name(obj)), "fields": sorted(serializer.validated_data)},
        )


class AgentAdmin(AuditedViewSet):
    serializer_class = AgentSerializer
    queryset = AgentProfile.objects.prefetch_related("variants")
    label = "agent"

    def _save(self, serializer, verb):
        with transaction.atomic():
            if serializer.validated_data.get("is_default"):
                AgentProfile.objects.filter(is_default=True).update(is_default=False)
            elif serializer.validated_data.get("is_default") is False and getattr(
                serializer.instance, "is_default", False
            ):
                raise ValidationError("Make another agent the default instead.")
            self._log(verb, serializer.save(), serializer)

    def perform_create(self, serializer):
        self._save(serializer, "created")

    def perform_update(self, serializer):
        self._save(serializer, "updated")

    def perform_destroy(self, instance):
        if instance.is_default:
            raise ValidationError("Make another agent the default first.")
        if instance.meetings.exists():
            raise ValidationError("This agent has meetings, so it can't be deleted.")
        super().perform_destroy(instance)

    @action(detail=True, methods=["post"], url_path="test-voice")
    def test_voice(self, request, pk=None):
        agent, s = self.get_object(), store.load()
        text = serializers.CharField(max_length=200).run_validation(
            request.data.get("text") or "السلام علیکم! میں آپ کی AI ساتھی ہوں۔"
        )
        provider = agent.voice_provider
        voice = agent.voice_id or (s.azure_tts_voice if provider == "azure" else s.elevenlabs_voice_id)

        async def run():
            async with httpx.AsyncClient(timeout=20) as client:
                return b"".join([c async for c in voices.synthesize(s, provider, voice, text, client)])

        try:
            pcm = asyncio.run(run())
        except voices.VoiceError as exc:
            raise ValidationError(str(exc)) from exc
        if not s.tts_replay:
            from live.handlers import add_usage

            chars = len(expression.plain(text))
            ledger = "azure_tts" if provider == "azure" else "elevenlabs"
            key = budget.month_key(f"{ledger}_chars", budget.month())
            store.client().incrby(key, chars)
            add_usage(ledger, "tts_chars", chars, timezone.now())
        out = io.BytesIO()
        with wave.open(out, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(voices.SAMPLE_RATE)
            w.writeframes(pcm)
        return HttpResponse(out.getvalue(), content_type="audio/wav")


class VariantAdmin(AuditedViewSet):
    serializer_class = VariantSerializer
    queryset = WakeVariant.objects.all()
    label = "wake-variant"

    def perform_create(self, serializer):
        variant = serializer.save(source="admin", script=script_of(serializer.validated_data["text"]))
        self._log("created", variant, serializer)


class DemoAdmin(AuditedViewSet):
    serializer_class = DemoSerializer
    queryset = DemoScript.objects.all()
    label = "demo"


class SiteAdmin(AuditedViewSet):
    serializer_class = SiteSerializer
    queryset = AllowedSite.objects.all()
    label = "site"


@api_view(["GET"])
def choices(request):
    """The agents a host can pick on the New meeting page."""
    return Response(list(AgentProfile.objects.values("id", "name", "is_default")))
