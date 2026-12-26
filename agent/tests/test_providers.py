import json

import httpx
import pytest

from ccp_agent.providers.llm import HttpLLM, LLMError, RateLimited, Reply, sentences
from ccp_agent.providers.stt import ReplaySTT
from ccp_common.config import Settings

S = Settings(gemini_api_key="k", groq_api_key="g")


def llm(handler):
    return HttpLLM(S, httpx.AsyncClient(transport=httpx.MockTransport(handler)))


def sse(*chunks):
    return "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"


async def collect(client, **kwargs):
    return [p async for p in client.stream("gemini", "model", [{"role": "user", "content": "x"}], **kwargs)]


async def test_stream_text_tools_and_usage():
    def handler(request):
        assert request.headers["authorization"] == "Bearer k" and b'"stream":true' in request.content.replace(b" ", b"")
        return httpx.Response(
            200,
            text=sse(
                {"choices": [{"delta": {"content": "ہیلو "}}]},
                {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "a", "function": {"name": "add_note", "arguments": '{"ty'}}]}}]},
                {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": 'pe": 1}'}}]}}]},
                {"choices": [], "usage": {"total_tokens": 42}},
            ),
        )  # fmt: skip

    *text, reply = await collect(llm(handler), tools=[{}])
    assert text == ["ہیلو "] and reply.tokens == 42
    assert (reply.tool_calls[0].name, reply.tool_calls[0].arguments) == ("add_note", '{"type": 1}')


async def test_errors_are_named():
    with pytest.raises(RateLimited):
        await collect(llm(lambda r: httpx.Response(429)))
    with pytest.raises(LLMError, match="500"):
        await collect(llm(lambda r: httpx.Response(500, text="oops")))


async def test_sentences_come_out_early():
    async def pieces():
        for p in ["ٹھیک", " ہے۔ ور", "ژن 2.5 اچھا ہے. Next", " one? ", "end"]:
            yield p
        yield Reply("all")

    done = []
    out = [s async for s in sentences(pieces(), done.append)]
    assert out == ["ٹھیک ہے۔", "ورژن 2.5 اچھا ہے.", "Next one?", "end"] and done[0].text == "all"


def test_replay_stt_gives_one_line_per_segment():
    finals, interims = [], []
    stt = ReplaySTT(["پہلی بات یہ ہے", "دوسری بات"], lambda *a: interims.append(a), lambda *a: finals.append(a))
    loud, quiet = b"\x00\x20" * 320, bytes(640)
    for _ in range(2):
        for _ in range(50):
            stt.push(loud)
        for _ in range(15):
            stt.push(quiet)
    assert [f[0] for f in finals] == ["پہلی بات یہ ہے", "دوسری بات"]
    assert finals[1][1] == pytest.approx(1.3, abs=0.03)
    assert len(interims) == 2
