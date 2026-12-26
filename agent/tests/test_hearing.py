import math

import numpy as np
import pytest

from ccp_agent.audio.barge_in import Action, BargeIn
from ccp_agent.audio.echo import EchoGate, TranscriptFilter, level_db
from ccp_agent.audio.floor import FloorManager
from ccp_agent.audio.segments import FRAME_BYTES, Segment, Segmenter

DT = 0.02
rng = np.random.default_rng(1)


def tone(db, seed=0):
    amp = 10 ** (db / 20) * math.sqrt(2) * 32768
    t = np.arange(FRAME_BYTES // 2) + seed * 320
    return (amp * np.sin(2 * np.pi * 220 * t / 16000)).astype(np.int16).tobytes()


def speech(seconds, db=-20, seed=1):
    """Speech-like frames: loudness wanders the way syllables do."""
    r = np.random.default_rng(seed)
    n = round(seconds / DT)
    curve = np.convolve(r.normal(0, 9, n + 8), np.ones(4) / 2, "same")[:n]
    return [tone(min(-3, db + float(np.clip(c, -14, 8))), i) for i, c in enumerate(curve)]


def talking(chunk):
    return 1.0 if level_db(chunk) > -55 else 0.0


def run(frames_by_speaker, gate=None, reference=(), start=100.0, **kw):
    """Feed everyone in step. Returns (closed segments, echo segments, peak speech_ms)."""
    gate = gate or EchoGate()
    opened, echoes, peak = [], [], {}
    segs = {
        who: Segmenter(who, talking, gate, on_open=opened.append, on_echo=echoes.append, **kw)
        for who in frames_by_speaker
    }
    n = max(len(f) for f in [*frames_by_speaker.values(), reference])
    quiet = tone(-80)
    for i in range(n + 40):
        at = start + i * DT
        gate.add_reference(at, reference[i] if i < len(reference) else quiet)
        for who, frames in frames_by_speaker.items():
            segs[who].feed(at, frames[i] if i < len(frames) else quiet)
            peak[who] = max(peak.get(who, 0), segs[who].speech_ms)
    return [s for s in opened if not s.dropped], echoes, peak


# Echo gate -------------------------------------------------------------------


@pytest.mark.parametrize("lag_ms", [60, 200, 400, 580])
def test_twenty_agent_turns_on_speakers_leave_no_echo(lag_ms):
    for turn in range(20):
        voice = speech(3, -18, seed=100 + turn)
        # The microphone hears it later, quieter and with room noise.
        lag = [tone(-80)] * (lag_ms // 20)
        heard = lag + [tone(level_db(f) - 9 + rng.normal(0, 1.0), i) for i, f in enumerate(voice)]
        kept, _, peak = run({"ali": heard}, reference=voice)
        assert kept == [] and peak["ali"] == 0, f"turn {turn}"


def test_a_real_person_is_heard_over_the_agent():
    voice = speech(4, -20, seed=5)
    person = [tone(-80)] * 50 + speech(1.6, -14, seed=77)
    kept, _, peak = run({"ali": person}, reference=voice)
    assert len(kept) >= 1 and peak["ali"] >= 700


def test_speech_must_be_louder_while_the_agent_talks():
    gate = EchoGate(tail_ms=500, boost_db=6)
    gate.add_reference(10.0, tone(-20))
    assert gate.threshold(10.4, -45) == -39
    assert gate.threshold(10.6, -45) == -45


def test_segments_end_after_silence_or_at_the_limit():
    kept, _, _ = run({"ali": speech(2) + [tone(-80)] * 40 + speech(1)})
    assert len(kept) == 2
    assert kept[0].duration == pytest.approx(2.5, abs=0.1)
    kept, _, _ = run({"ali": [tone(-20)] * 1000}, max_s=15)
    assert kept[0].duration == pytest.approx(15, abs=0.05)
    assert sum(s.duration for s in kept) >= 19.9  # nothing is lost at the cut


def test_text_filter():
    f = TranscriptFilter(70)
    f.agent_said(100, 104, "[excited] بس اتنا؟ ایک سیکنڈ، لو بورڈ دیکھو")
    assert f.is_echo(100.4, 104.3, "بس اتنا ایک سیکنڈ لو بورڈ دیکھو")
    assert f.is_echo(102.5, 104.3, "لو بورڈ دیکھو")
    assert not f.is_echo(102, 104, "نہیں مجھے یہ پسند نہیں آیا")
    assert not f.is_echo(100, 101, "ہاں")
    # Someone quoting the agent a little later is not an echo.
    assert not f.is_echo(108, 110, "بس اتنا ایک سیکنڈ لو بورڈ دیکھو")


# Barge-in --------------------------------------------------------------------


def play(steps, interim=None, b=None):
    b = b or BargeIn()
    out = []
    for ms in steps:
        if interim and ms >= interim[0] and b.interim != interim[1]:
            a = b.heard(interim[1])
            if a is not Action.NONE:
                out.append((ms, a))
        a = b.update(True, ms)
        if a is not Action.NONE:
            out.append((ms, a))
    return out


def test_a_cough_does_nothing():
    assert play([*range(0, 241, 20), 0, 0]) == []


def test_a_short_laugh_only_ducks():
    assert play([*range(0, 601, 20), 0]) == [(260, Action.DUCK), (0, Action.RESTORE)]


def test_a_real_interruption_ducks_then_stops():
    got = play(range(0, 1200, 20))
    assert got == [(260, Action.DUCK), (700, Action.STOP)]


def test_two_real_words_stop_early():
    assert play(range(0, 1200, 20), interim=(440, "nahi ruko"))[-1] == (440, Action.STOP)


@pytest.mark.parametrize("words", ["haan", "acha acha", "ہاں جی", "ٹھیک ہے"])
def test_back_channel_never_stops(words):
    got = play([*range(0, 1500, 20), 0], interim=(400, words))
    assert Action.STOP not in [a for _, a in got]
    assert got[-1][1] is Action.RESTORE


# Floor manager ---------------------------------------------------------------


def segment(who, start, seconds, closed=True, frames=None):
    frames = frames or speech(seconds, seed=hash(who) % 1000)
    return Segment(who, start, frames=frames, levels=[level_db(f) for f in frames], closed=closed)


def drive(floor, now, seconds, each=None):
    for _ in range(round(seconds / DT)):
        if each:
            each(now)
        floor.tick(now)
        now += DT
    return now


def order(floor):
    out = []
    for p in floor.map.places:
        if not out or out[-1] != p.segment.speaker:
            out.append(p.segment.speaker)
    return out


def test_people_talking_over_each_other_are_both_heard_with_names():
    pushed = []
    floor = FloorManager(pushed.append)
    floor.add(segment("ali", 100, 2))
    floor.add(segment("sara", 100.5, 2))
    drive(floor, 102, 4)
    assert floor.idle and order(floor) == ["ali", "sara"]
    a, b = floor.map.places
    assert floor.map.find(a.stream_start + 0.5, 1).segment.speaker == "ali"
    hit = floor.map.find(b.stream_start + 0.5, 1)
    assert hit.segment.speaker == "sara" and hit.real_time(b.stream_start + 0.5) == pytest.approx(101.0)
    assert b.stream_start - a.stream_end == pytest.approx(0.3)  # the gap that makes Azure finish
    assert len(pushed) == round((2 + 0.3 + 2 + 0.3) / DT)
    assert floor.speech_frames == 200


def test_priority_order():
    floor = FloorManager(lambda f: None, host="host")
    floor.answered("follow", 99.5)
    floor.woke("woke", 100.9)
    for who, start in [("guest", 100), ("host", 100.1), ("follow", 100.2), ("woke", 100.3)]:
        floor.add(segment(who, start, 0.5))
    drive(floor, 101, 5)
    assert order(floor) == ["woke", "follow", "host", "guest"]


def test_an_addressed_speaker_gets_the_stream_within_a_second():
    floor = FloorManager(lambda f: None)
    floor.answered("sara", 105)
    long_talk = segment("ali", 100, 0.1, closed=False)
    source = speech(12, seed=3)
    floor.add(long_talk)
    first_push = []

    def each(now):
        frame = source[min(len(source) - 1, len(long_talk.frames))]
        long_talk.frames.append(frame)
        long_talk.levels.append(level_db(frame))
        if now >= 106 and not first_push and not any(s.speaker == "sara" for s in floor.queue):
            if floor.current is None or floor.current.speaker != "sara":
                if not any(p.segment.speaker == "sara" for p in floor.map.places):
                    floor.add(segment("sara", 106, 1))
        if not first_push and any(p.segment.speaker == "sara" for p in floor.map.places):
            first_push.append(now)

    drive(floor, 100.1, 9, each)
    assert first_push and first_push[0] - 106 < 1.0
    drive(floor, 109.2, 6)
    # Ali's sentence was paused, not lost.
    assert order(floor)[:3] == ["ali", "sara", "ali"] and long_talk.unsent == 0


def test_a_ten_second_backlog_clears_in_five():
    floor = FloorManager(lambda f: None, fast_forward=2.2)
    floor.add(segment("ali", 90, 10))
    start = 100.0
    now = drive(floor, start, 5)
    assert floor.idle and now - start <= 5.01


def test_old_segments_go_last_and_are_marked_late():
    floor = FloorManager(lambda f: None, max_age_s=20)
    old, new = segment("ali", 100, 1), segment("sara", 124, 1)
    floor.add(old)
    floor.add(new)
    drive(floor, 125, 3)
    assert order(floor) == ["sara", "ali"]
    assert floor.is_late(old) and not floor.is_late(new)


def test_an_unclear_or_echo_segment_is_never_sent():
    floor = FloorManager(lambda f: None)
    waiting = segment("ali", 100, 1)
    waiting.cleared = False
    floor.add(waiting)
    drive(floor, 101, 1)
    assert floor.pushed_frames == 0
    waiting.dropped = True
    drive(floor, 102, 1)
    assert floor.pushed_frames == 0 and floor.idle


def test_pausing_forgets_what_is_waiting():
    floor = FloorManager(lambda f: None)
    floor.add(segment("ali", 100, 5))
    drive(floor, 100, 0.5)
    floor.clear()
    sent = floor.speech_frames
    drive(floor, 101, 2)
    assert floor.speech_frames == sent and floor.idle


def test_silero_gives_a_number_for_every_kind_of_sound():
    from ccp_agent.audio.hearing import silero

    confidence = silero()()
    r = np.random.default_rng(3)
    noise = (r.normal(0, 3000, 512)).astype(np.int16).tobytes()
    for window in (bytes(1024), noise, tone(-20) + tone(-20)[:384]):
        value = confidence(window)
        assert isinstance(value, float) and 0 <= value <= 1
