"""Panel settings and the shared Redis counters."""

import time
from datetime import UTC, datetime

import redis
from ccp_common import budget
from ccp_common.config import ENV_NAMES, SECRET_NAMES, Settings
from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings as django_settings
from django.db.models import Sum

from .models import BudgetDay, PanelSetting

# CCP_ENV decides whether the dev login exists, so it can only come from the server's .env.
EDITABLE = tuple(n for n in ENV_NAMES if n not in ("CCP_ENV", "SHOWCASE_MODE", "BUDGET_DAY_TZ"))
_client = None


def client():
    global _client
    if _client is None:
        _client = redis.Redis.from_url(django_settings.REDIS_URL, decode_responses=True)
    return _client


def _fernet():
    return Fernet(django_settings.FIELD_ENCRYPTION_KEY)


def saved_settings():
    values = {}
    for row in PanelSetting.objects.all():
        if row.name in SECRET_NAMES:
            try:
                values[row.name] = _fernet().decrypt(row.value.encode()).decode()
            except InvalidToken:
                continue  # FIELD_ENCRYPTION_KEY changed: fall back to .env until it is saved again
        else:
            values[row.name] = row.value
    return values


def save_setting(name, value):
    """An empty value removes the saved one, so .env applies again."""
    if value == "":
        PanelSetting.objects.filter(name=name).delete()
        return
    stored = _fernet().encrypt(value.encode()).decode() if name in SECRET_NAMES else value
    PanelSetting.objects.update_or_create(name=name, defaults={"value": stored})


def load():
    return Settings.load(saved_settings())


def used(s, provider):
    r, today = client(), budget.day(s)
    pipe = r.pipeline()
    pipe.zrangebyscore(budget.minute_key(provider), time.time() - 60, "+inf")
    pipe.get(budget.day_key(provider, "requests", today))
    pipe.get(budget.day_key(provider, "tokens", today))
    pipe.get(budget.day_key("dev", "requests", today))
    pipe.exists(budget.penalty_key(provider))
    *counts, penalty = pipe.execute()
    return budget.parse_used(*counts), bool(penalty)


def month_total(kind):
    return float(client().get(budget.month_key(kind, budget.month())) or 0)


def forecast(s, max_minutes, talk=True):
    return budget.forecast(
        s, max_minutes, used(s, s.llm_provider)[0], month_total("stt_seconds") / 60, talk=talk
    )


def overview(s):
    providers = []
    for role, name in (("main", s.llm_provider), ("fallback", s.llm_fallback_provider)):
        limit = budget.limits(s, name)
        now, penalty = used(s, name)
        providers.append(
            {
                "provider": name,
                "role": role,
                "level": budget.level(s, limit, now, penalty=penalty),
                "day_left": round(budget.day_left(s, limit, now), 3),
                "requests_day": now.requests_day,
                "requests_limit": _finite(limit.rpd),
                "tokens_day": now.tokens_day,
                "requests_minute": now.requests_minute,
                "minute_limit": _finite(limit.rpm),
            }
        )
    return {
        "providers": providers,
        "stt": {"used_minutes": month_total("stt_seconds") / 60, "limit_minutes": s.stt_monthly_minutes},
        "azure_tts": {"used": int(month_total("azure_tts_chars")), "limit": s.azure_tts_monthly_chars},
        "elevenlabs": {
            "used": int(month_total("elevenlabs_chars")),
            "limit": s.elevenlabs_monthly_credits,
            "reserve": elevenlabs_in_reserve(s),
        },
        "dev_cap": s.dev_llm_daily_cap if s.is_dev else None,
        "free_tier": s.llm_mode != "paid",
        "replay": {"llm": s.llm_replay, "stt": s.stt_mode == "replay", "tts": s.tts_replay},
    }


def _finite(value):
    return None if value == float("inf") else int(value)


def elevenlabs_in_reserve(s):
    left = s.elevenlabs_monthly_credits - month_total("elevenlabs_chars")
    return left < s.elevenlabs_monthly_credits * s.elevenlabs_reserve_pct / 100


def seed_counters():
    """After Redis loses its data, rebuild the month's and the day's totals from the ledger."""
    s, r, now = load(), client(), datetime.now(UTC)
    rows = BudgetDay.objects.filter(date__year=now.year, date__month=now.month)
    total = lambda provider, field: (  # noqa: E731
        rows.filter(provider=provider).aggregate(t=Sum(field))["t"] or 0
    )
    for kind, value in {
        "stt_seconds": total("azure_stt", "seconds"),
        "azure_tts_chars": total("azure_tts", "characters"),
        "elevenlabs_chars": total("elevenlabs", "characters"),
    }.items():
        r.set(budget.month_key(kind, budget.month(now)), value, nx=True, ex=40 * 86400)
    today = budget.day(s, now)
    for row in BudgetDay.objects.filter(date=today, provider__in=[s.llm_provider, s.llm_fallback_provider]):
        r.set(budget.day_key(row.provider, "requests", today), row.requests, nx=True, ex=2 * 86400)
        r.set(budget.day_key(row.provider, "tokens", today), row.tokens, nx=True, ex=2 * 86400)
