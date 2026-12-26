import httpx

from ccp_agent.providers import voice as voice_module
from ccp_agent.providers.broker import Broker
from ccp_agent.providers.voice import CLIPS, Voice
from ccp_common import voices
from ccp_common.config import Settings


def make(redis, tmp_path, monkeypatch, **kwargs):
    calls = []

    async def synthesize(s, provider, voice_id, text, client):
        calls.append((provider, text))
        if kwargs.get("broken") == provider:
            raise voices.VoiceError("down")
        yield b"\0\0" * 100

    monkeypatch.setattr(voice_module.voices, "synthesize", synthesize)
    s = Settings(elevenlabs_max_chars_per_meeting=kwargs.get("cap", 2500))
    switches = []
    v = Voice(
        s,
        Broker(redis, s),
        httpx.AsyncClient(),
        tmp_path,
        agent_name="Bolt",
        mode=kwargs.get("mode", "live"),
        elevenlabs_voice="v",
        on_switch=lambda *a: switches.append(a),
    )
    return v, calls, switches


async def say(v, text):
    return b"".join([c async for c in v.speak(text)])


async def test_cap_switches_to_azure_between_sentences_for_good(redis, tmp_path, monkeypatch):
    v, calls, switches = make(redis, tmp_path, monkeypatch, cap=30)
    for text in ["twelve chars", "twelve chars", "twelve chars", "hi"]:
        await say(v, text)
    assert [p for p, _ in calls] == ["elevenlabs", "elevenlabs", "azure", "azure"]
    assert len(switches) == 1
    assert not v.set_mode("live")  # never flips back in this meeting
    assert v.provider == "azure"


async def test_failed_elevenlabs_sentence_is_still_said(redis, tmp_path, monkeypatch):
    v, calls, _ = make(redis, tmp_path, monkeypatch, broken="elevenlabs")
    assert await say(v, "hello there")
    assert [p for p, _ in calls] == ["elevenlabs", "azure"]


async def test_clips_are_made_once_per_voice(redis, tmp_path, monkeypatch):
    v, calls, _ = make(redis, tmp_path, monkeypatch)
    text = v.pick("filler")
    await say(v, text)
    await say(v, text)
    assert len(calls) == 1
    v.set_mode("dev")
    await say(v, text)
    assert [p for p, _ in calls] == ["elevenlabs", "azure"]


def test_never_the_same_filler_twice_in_a_row(redis, tmp_path, monkeypatch):
    v, _, _ = make(redis, tmp_path, monkeypatch)
    picks = [v.pick("filler") for _ in range(50)]
    assert all(a != b for a, b in zip(picks, picks[1:], strict=False))


def test_the_hello_says_it_is_an_ai_and_takes_notes():
    assert all("AI" in t and "نوٹس" in t and "{name}" in t for t in CLIPS["hello"])
    assert all(3 <= len(CLIPS[k]) <= 5 for k in ("hello", "filler", "ok", "yes", "error", "goodbye"))
