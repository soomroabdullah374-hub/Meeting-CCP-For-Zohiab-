import math
from datetime import UTC, datetime

import pytest

from ccp_common import budget, expression, messages, voices
from ccp_common.budget import L0, L1, L2, L3, Used
from ccp_common.config import Settings

S = Settings(ccp_env="prod")


def level(requests_day=0, **kw):
    return budget.level(S, budget.limits(S, "gemini"), Used(requests_day=requests_day, **kw))


def test_ladder_levels():
    # 500 a day x 0.9 = 450 usable.
    assert [level(n) for n in (0, 269, 271, 359, 361, 427, 428, 450, 999)] == [L0, L0, L1, L1, L2, L2, L3, L3, L3]


def test_a_busy_minute_is_tight():
    assert level(requests_minute=10) == L0  # 10 of 13.5
    assert level(requests_minute=11) == L1


def test_a_429_lowers_the_level():
    limit = budget.limits(S, "gemini")
    assert budget.level(S, limit, Used(), penalty=True) == L1
    assert budget.level(S, limit, Used(requests_day=440), penalty=True) == L3


def test_dev_cap_only_in_dev():
    used = Used(dev_requests_day=100)
    assert budget.level(S, budget.limits(S, "gemini"), used) == L0
    dev = Settings(ccp_env="dev")
    assert budget.level(dev, budget.limits(dev, "gemini"), used) == L3


def test_unknown_limits_never_block():
    s = Settings(gemini_rpd=0, gemini_rpm=0)
    limit = budget.limits(s, "gemini")
    assert limit.rpd == math.inf and budget.level(s, limit, Used(requests_day=10**6)) == L0


def test_forecast():
    f = budget.forecast(S, 60, Used(), 0)
    assert f.llm_requests == 75 and f.llm_requests < 80 and f.llm_ok
    assert f.stt_minutes == 36 and not f.stt_warn
    assert budget.forecast(S, 60, Used(), 245).stt_warn
    assert budget.forecast(S, 60, Used(), 300).stt_empty
    assert not budget.forecast(Settings(stt_payg=True), 60, Used(), 300).stt_empty
    assert budget.forecast_requests(S, 60, talk=False) == 15


def test_the_budget_day_follows_googles_reset():
    assert budget.day(S, datetime(2026, 12, 26, 7, 59, tzinfo=UTC)) == "2026-12-25"
    assert budget.day(S, datetime(2026, 12, 26, 8, 0, tzinfo=UTC)) == "2026-12-26"


@pytest.mark.parametrize(
    "text", ["[excited] بس اتنا؟ (laughs) main nahi bhoolta.", "(curious)Waise, [short pause] kahan?", "[EXCITED]"]
)
def test_no_tag_ever_reaches_azure(text):
    ssml = expression.for_azure(text, "ur-PK-UzmaNeural")
    for tag in ("excited", "laughs", "curious", "pause", "[", "]", "("):
        assert tag not in ssml.lower()


def test_expression_keeps_ordinary_text():
    assert expression.plain("API (version 2) <b>") == "API (version 2) <b>"
    assert "&lt;b&gt;" in expression.for_azure("<b> & co", "ur-PK-UzmaNeural")
    assert expression.for_elevenlabs("(Laughs) theek") == "[laughs] theek"
    assert 'rate="+8%"' in expression.for_azure("[excited] چلو", "ur-PK-UzmaNeural")


def test_settings_layers():
    s = Settings.load({"GEMINI_RPD": "20", "LLM_REPLAY": "1"}, {"GEMINI_RPD": ""})
    assert s.gemini_rpd == 20 and s.llm_replay is True
    with pytest.raises(ValueError, match="GEMINI_RPD"):
        Settings.load({"GEMINI_RPD": "lots"})


def test_messages_round_trip():
    m = messages.envelope("agent.say", 7, {"text": "سلام"})
    assert messages.decode(messages.encode(m)) == m
    with pytest.raises(ValueError):
        messages.decode({"m": "{}"})


def test_placeholder_is_pcm():
    assert len(voices.placeholder("سلام")) % 2 == 0
