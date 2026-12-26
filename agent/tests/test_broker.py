import pytest

from ccp_agent.providers.broker import L0, L1, L2, L3, Broker
from ccp_common import budget
from ccp_common.config import Settings


@pytest.fixture
def make(redis):
    def build(**kwargs):
        base = {"ccp_env": "prod", "gemini_rpd": 100, "gemini_rpm": 1000, "groq_rpm": 1000, "llm_model": "m"}
        s = Settings(**(base | kwargs))
        events = []
        b = Broker(redis, s, lambda t, **d: events.append((t, d)), clock=lambda: b.time)
        b.time, b.events = 1_800_000_000.0, events
        return b

    return build


async def use(redis, b, provider, count):
    await redis.set(budget.day_key(provider, "requests", budget.day(b.s)), count)


async def test_ladder_falls_one_step_at_a_time(redis, make):
    b = make()
    limit = 90  # 100 a day times the 0.9 safety margin
    for used, level in [(0, L0), (limit * 0.5, L0), (limit * 0.7, L1), (limit * 0.9, L2), (limit * 0.97, L3)]:
        await use(redis, b, "gemini", int(used))
        assert await b.current_level() == level
    assert [d["level"] for t, d in b.events if t == "budget.level"] == [1, 2, 3]


async def test_what_each_level_allows(redis, make):
    b = make()
    assert (await b.talk(3000)).provider == "gemini"
    assert await b.background(3000)
    assert b.notes_interval_min() == 5
    await use(redis, b, "gemini", 65)
    assert (await b.talk(3000)).provider == "gemini"  # talk is unchanged at L1
    assert b.notes_interval_min() == 10
    await use(redis, b, "gemini", 80)
    grant = await b.talk(4000)
    assert (grant.provider, grant.short, grant.max_context) == ("groq", True, 2500)
    assert await b.background(3000) is None  # only at the end
    assert await b.background(3000, final=True)
    assert b.notes_interval_min() is None
    await use(redis, b, "gemini", 88)
    assert await b.talk(1000) is None
    assert await b.background(1000, final=True) is None


async def test_a_429_lowers_the_level_for_a_minute(redis, make):
    b = make()
    await b.rate_limited("gemini")
    assert b.level == L1
    assert 0 < await redis.ttl(budget.penalty_key("gemini")) <= 60


async def test_the_daily_limit_holds_for_all_agents_together(redis, make):
    one, two = make(gemini_rpd=20), make(gemini_rpd=20)
    granted = [await b.talk(10) for _ in range(30) for b in (one, two)]
    assert sum(1 for g in granted if g and g.provider == "gemini") <= 18


async def test_talk_cap_per_meeting(make):
    b = make(talk_max_per_meeting=3)
    assert [bool(await b.talk(10)) for _ in range(5)] == [True] * 3 + [False] * 2


async def test_background_leaves_room_in_the_minute_for_talk(make):
    b = make(gemini_rpm=10, gemini_rpd=1000)
    while await b.background(10):
        pass
    assert await b.talk(10)


async def test_fallback_respects_groqs_token_limit(make):
    b = make(groq_tpm=8000)
    grants = [await b.talk_fallback(2500) for _ in range(4)]
    assert [bool(g) for g in grants] == [True, True, False, False]
    b.time += 61
    assert await b.talk_fallback(2500)


async def test_dev_cap(make):
    b = make(ccp_env="dev", dev_llm_daily_cap=2)
    assert [bool(await b.talk(10)) for _ in range(3)] == [True, True, False]


async def test_stt_month(make):
    b = make(stt_monthly_minutes=1.0)
    assert await b.stt_seconds(50)
    assert not await b.stt_seconds(20)
    assert await make(stt_monthly_minutes=1.0, stt_payg=True).stt_seconds(1)
