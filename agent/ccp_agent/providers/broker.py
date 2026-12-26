"""The budget broker meters every provider call with counters all agents share (section 6.8)."""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass

from ccp_common import budget
from ccp_common.budget import L0, L1, L2, L3
from ccp_common.config import Settings

PENALTY_S = 60


@dataclass(frozen=True)
class Grant:
    """Permission for one LLM call."""

    provider: str
    model: str
    max_context: int
    level: int
    short: bool = False


class Broker:
    def __init__(
        self,
        redis,
        settings: Settings,
        emit: Callable[..., None] = lambda *a, **k: None,
        *,
        talk_used: int = 0,
        clock: Callable[[], float] = time.time,
    ):
        self.redis, self.s, self.emit, self.clock = redis, settings, emit, clock
        self.level = L0
        self.talk_used = talk_used
        self.requests = 0

    # LLM ----------------------------------------------------------------------

    async def _used(self, provider: str):
        now, today = self.clock(), budget.day(self.s)
        pipe = self.redis.pipeline()
        pipe.zremrangebyscore(budget.minute_key(provider), "-inf", now - 60)
        pipe.zrangebyscore(budget.minute_key(provider), now - 60, "+inf")
        pipe.get(budget.day_key(provider, "requests", today))
        pipe.get(budget.day_key(provider, "tokens", today))
        pipe.get(budget.day_key("dev", "requests", today))
        pipe.exists(budget.penalty_key(provider))
        _, *counts, penalty = await pipe.execute()
        return budget.parse_used(*counts), bool(penalty)

    async def current_level(self) -> int:
        used, penalty = await self._used(self.s.llm_provider)
        level = budget.level(self.s, budget.limits(self.s, self.s.llm_provider), used, penalty=penalty)
        if level != self.level:
            self.level = level
            self.emit("budget.level", level=level, name=budget.LEVEL_NAMES[level])
        return level

    async def talk(self, tokens: int) -> Grant | None:
        """A grant for the talk lane, or None when it must stay silent."""
        level = await self.current_level()
        if self.talk_used >= self.s.talk_max_per_meeting or level == L3:
            return None
        if level < L2:
            grant = await self._reserve(self.s.llm_provider, level, min(tokens, self.s.talk_max_context_tokens))
            if grant:
                self.talk_used += 1
                return grant
        return await self.talk_fallback(tokens, level)

    async def talk_fallback(self, tokens: int, level: int | None = None) -> Grant | None:
        grant = await self._reserve(
            self.s.llm_fallback_provider,
            self.level if level is None else level,
            min(tokens, self.s.talk_fallback_context_tokens),
            fallback=True,
        )
        if grant:
            self.talk_used += 1
        return grant

    async def background(self, tokens: int, *, final: bool = False) -> Grant | None:
        """Notes and grouping. Talk wins: this lane leaves room in the current minute."""
        level = await self.current_level()
        if level == L3 or (level == L2 and not final):
            return None
        return await self._reserve(
            self.s.llm_provider,
            level,
            min(tokens, self.s.background_max_context_tokens),
            minute_share=1.0 if final else 0.6,
        )

    def notes_interval_min(self) -> float | None:
        """Minutes between background runs at this level. None means only at the end."""
        return {L0: self.s.notes_interval_min, L1: self.s.notes_interval_min * 2}.get(self.level)

    async def _reserve(self, provider, level, tokens, *, fallback=False, minute_share=1.0) -> Grant | None:
        limit = budget.limits(self.s, provider)
        used, _ = await self._used(provider)
        if self.s.is_dev and self.s.dev_llm_daily_cap and used.dev_requests_day >= self.s.dev_llm_daily_cap:
            return None
        if (
            used.requests_minute + 1 > limit.rpm * minute_share
            or used.tokens_minute + tokens > limit.tpm * minute_share
            or used.requests_day + 1 > limit.rpd
            or used.tokens_day + tokens > limit.tpd
        ):
            return None
        # Count first, then check again: two agents may ask at the same moment.
        today, day_key = budget.day(self.s), budget.day_key
        pipe = self.redis.pipeline()
        pipe.incr(day_key(provider, "requests", today))
        pipe.expire(day_key(provider, "requests", today), 2 * 86400)
        if self.s.is_dev:
            pipe.incr(day_key("dev", "requests", today))
            pipe.expire(day_key("dev", "requests", today), 2 * 86400)
        # Tokens are estimated now and corrected in `spent`.
        pipe.zadd(budget.minute_key(provider), {f"{uuid.uuid4().hex}:{tokens}": self.clock()})
        pipe.expire(budget.minute_key(provider), 120)
        count = (await pipe.execute())[0]
        if count > limit.rpd:
            await self.redis.decr(day_key(provider, "requests", today))
            return None
        self.requests += 1
        self.emit("usage", provider=provider, kind="requests", units=1, level=level, day=today)
        model = self.s.llm_fallback_model if fallback else self.s.llm_model
        context = self.s.talk_fallback_context_tokens if fallback else self.s.talk_max_context_tokens
        return Grant(provider, model, context, level, short=fallback)

    async def spent(self, grant: Grant, tokens: int) -> None:
        today = budget.day(self.s)
        key = budget.day_key(grant.provider, "tokens", today)
        await self.redis.incrby(key, tokens)
        await self.redis.expire(key, 2 * 86400)
        self.emit("usage", provider=grant.provider, kind="tokens", units=tokens, level=grant.level, day=today)

    async def rate_limited(self, provider: str) -> None:
        """A 429 lowers the level for 60 seconds."""
        await self.redis.set(budget.penalty_key(provider), "1", ex=PENALTY_S)
        await self.current_level()

    # Speech -------------------------------------------------------------------

    async def _month(self, kind: str, units: float = 0) -> float:
        key = budget.month_key(kind, budget.month())
        if not units:
            return float(await self.redis.get(key) or 0)
        total = float(await self.redis.incrbyfloat(key, units))
        await self.redis.expire(key, 40 * 86400)
        return total

    async def stt_seconds(self, seconds: float) -> bool:
        """Record STT time. False means the month is used up and listening must stop."""
        total = await self._month("stt_seconds", seconds)
        if seconds:
            self.emit("usage", provider="azure_stt", kind="stt_seconds", units=round(seconds, 2), level=self.level)
        return self.s.stt_payg or total < self.s.stt_monthly_minutes * 60

    async def tts_chars(self, provider: str, chars: int) -> float:
        """Record characters and return this month's total. provider: azure or elevenlabs."""
        ledger = "azure_tts" if provider == "azure" else provider
        if chars:
            self.emit("usage", provider=ledger, kind="tts_chars", units=chars, level=self.level)
        return await self._month(f"{ledger}_chars", chars)


__all__ = ["Broker", "Grant", "L0", "L1", "L2", "L3"]
