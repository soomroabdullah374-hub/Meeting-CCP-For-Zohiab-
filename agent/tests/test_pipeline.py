"""The real Pipecat pipeline with a fake page: text goes in, paced audio comes out, a stop cuts it."""

import asyncio

import pytest
from pipecat.workers.runner import WorkerRunner

from ccp_agent.audio.playout import Playout
from ccp_agent.clock import now
from ccp_agent.pipeline import build
from ccp_agent.providers.broker import Broker
from ccp_agent.providers.voice import Voice
from ccp_common.config import Settings


class FakePage:
    def __init__(self):
        self.sent = []

    async def send_voice(self, pcm):
        self.sent.append((now(), len(pcm)))
        return True


@pytest.fixture
async def running(redis, tmp_path):
    s = Settings(tts_replay=True)
    page, playout, heard = FakePage(), Playout(), []
    voice = Voice(s, Broker(redis, s), None, tmp_path, agent_name="Bolt")
    worker, page_in, brain = build(page, lambda *a: heard.append(a), voice, playout, now, print)
    runner = WorkerRunner(handle_sigint=False)
    await runner.add_workers(worker)
    task = asyncio.create_task(runner.run())
    for _ in range(300):
        if page_in._ready:
            break
        await asyncio.sleep(0.01)
    await asyncio.sleep(0.1)
    yield page, playout, heard, page_in, brain, voice
    await worker.cancel()
    await asyncio.wait_for(task, 5)


async def test_speech_is_paced_and_in_order(running):
    page, playout, _, _, brain, voice = running
    await brain.speak(voice.pick("ok"))
    await brain.speak("یہ ایک چھوٹا جملہ ہے۔")
    await asyncio.sleep(0.5)
    assert playout.speaking(now())
    assert [i.clip for i in playout.items] == ["ok", ""]
    total = playout.end - playout.items[0].start
    sent = sum(n for _, n in page.sent) / 48000
    assert sent < total, "audio must leave at playing speed, not all at once"
    await asyncio.sleep(max(0, playout.end - now()) + 0.3)
    assert sum(n for _, n in page.sent) / 48000 == pytest.approx(total, abs=0.15)
    assert [s.clip for s in playout.finished(now())] == ["ok", ""]


async def test_interruption_stops_within_300_ms_and_the_next_answer_works(running):
    page, playout, _, _, brain, _ = running
    await brain.speak("یہ ایک کافی لمبا جملہ ہے جو کئی سیکنڈ تک چلتا رہتا ہے اور ختم نہیں ہوتا۔")
    await brain.speak("یہ جملہ کبھی نہیں سنا جانا چاہیے۔")
    await asyncio.sleep(0.6)
    stopped = now()
    playout.interrupt(stopped)
    await brain.broadcast_interruption()
    await asyncio.sleep(0.6)
    assert max(t for t, _ in page.sent) - stopped < 0.3
    said = playout.finished(now())
    assert len(said) == 1 and said[0].cut
    page.sent.clear()
    await brain.speak("نیا جواب۔")
    await asyncio.sleep(0.4)
    assert page.sent


async def test_participant_audio_reaches_the_brain(running):
    _, _, heard, page_in, _, _ = running
    for i in range(5):
        await page_in.hear("abcd", i / 50, bytes([i]) * 640)
    await asyncio.sleep(0.1)
    assert [(h[0], h[2][0]) for h in heard] == [("abcd", i) for i in range(5)]
