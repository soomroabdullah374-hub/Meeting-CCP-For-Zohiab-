"""Budget rules shared by the agent's broker and the panel's forecast (section 6.8).

Only arithmetic and key names live here, so both sides always agree.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from .config import Settings

L0, L1, L2, L3 = range(4)
LEVEL_NAMES = ("Normal", "Tight", "Low", "Empty")
STT_SPEECH_SHARE = 0.6
STT_WARN_MINUTES = 60


@dataclass(frozen=True)
class Limits:
    rpm: float
    rpd: float
    tpm: float
    tpd: float


def limits(s: Settings, provider: str) -> Limits:
    """Limits after the safety margin. Unknown (0) limits become infinity."""

    def get(kind):
        value = getattr(s, f"{provider}_{kind}", 0)
        return value * s.llm_safety_margin if value else math.inf

    return Limits(get("rpm"), get("rpd"), get("tpm"), get("tpd"))


@dataclass(frozen=True)
class Used:
    requests_minute: int = 0
    requests_day: int = 0
    tokens_minute: int = 0
    tokens_day: int = 0
    dev_requests_day: int = 0


def day_left(s: Settings, limit: Limits, used: Used) -> float:
    """Share of today's budget that is left, from 0 to 1. The tightest limit wins."""
    shares = [1 - used.requests_day / limit.rpd, 1 - used.tokens_day / limit.tpd]
    if s.is_dev and s.dev_llm_daily_cap:
        shares.append(1 - used.dev_requests_day / s.dev_llm_daily_cap)
    return max(0.0, min(shares))


def level(s: Settings, limit: Limits, used: Used, *, penalty: bool = False) -> int:
    left = day_left(s, limit, used)
    if left < 0.05:
        result = L3
    elif left <= 0.20:
        result = L2
    elif left <= 0.40:
        result = L1
    else:
        result = L0
    minute = max(used.requests_minute / limit.rpm, used.tokens_minute / limit.tpm)
    if minute > 0.8:
        result = max(result, L1)
    if penalty:
        result = min(L3, result + 1)
    return result


@dataclass(frozen=True)
class Forecast:
    llm_requests: int
    llm_left: float
    llm_ok: bool
    stt_minutes: float
    stt_left: float
    stt_warn: bool
    stt_empty: bool


def forecast_requests(s: Settings, max_minutes: float, *, talk: bool = True) -> int:
    talk_requests = s.talk_max_per_meeting if talk else 0
    return talk_requests + math.ceil(max_minutes / s.notes_interval_min) + 3


def forecast(
    s: Settings, max_minutes: float, used: Used, stt_used_minutes: float, *, talk: bool = True
) -> Forecast:
    limit = limits(s, s.llm_provider)
    requests = forecast_requests(s, max_minutes, talk=talk)
    # "Covered at L1" means the day never drops into L2, which starts at 20 % left.
    left = limit.rpd * 0.8 - used.requests_day
    if s.is_dev and s.dev_llm_daily_cap:
        left = min(left, s.dev_llm_daily_cap * 0.8 - used.dev_requests_day)
    stt_left = max(0.0, s.stt_monthly_minutes - stt_used_minutes)
    stt_needed = max_minutes * STT_SPEECH_SHARE
    return Forecast(
        llm_requests=requests,
        llm_left=max(0, left) if math.isfinite(left) else 1e9,
        llm_ok=requests <= left,
        stt_minutes=stt_needed,
        stt_left=stt_left,
        stt_warn=not s.stt_payg and (stt_left < STT_WARN_MINUTES or stt_needed > stt_left),
        stt_empty=stt_left <= 0 and not s.stt_payg,
    )


# Redis keys -----------------------------------------------------------------


def day(s: Settings, now: datetime | None = None) -> str:
    return (now or datetime.now(UTC)).astimezone(ZoneInfo(s.budget_day_tz)).strftime("%Y-%m-%d")


def month(now: datetime | None = None) -> str:
    return (now or datetime.now(UTC)).strftime("%Y-%m")


def day_key(provider: str, kind: str, day_: str) -> str:
    return f"ccp:budget:{provider}:{kind}:{day_}"


def minute_key(provider: str) -> str:
    """A sorted set of the last minute's calls: member "<id>:<tokens>", score = time."""
    return f"ccp:budget:{provider}:minute"


def penalty_key(provider: str) -> str:
    return f"ccp:budget:{provider}:penalty"


def month_key(kind: str, month_: str) -> str:
    """kind is stt_seconds, elevenlabs_chars or azure_tts_chars."""
    return f"ccp:budget:month:{kind}:{month_}"


def parse_used(minute_members, requests_day, tokens_day, dev_requests_day) -> Used:
    tokens = 0
    for member in minute_members:
        text = member.decode() if isinstance(member, bytes) else member
        tokens += int(text.rsplit(":", 1)[1])
    return Used(
        requests_minute=len(minute_members),
        requests_day=int(requests_day or 0),
        tokens_minute=tokens,
        tokens_day=int(tokens_day or 0),
        dev_requests_day=int(dev_requests_day or 0),
    )
