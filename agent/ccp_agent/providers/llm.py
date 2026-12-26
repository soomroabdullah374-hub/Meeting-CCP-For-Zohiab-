"""LLM calls. Gemini and Groq both speak the OpenAI chat format, so one small client serves both."""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from ccp_common.config import Settings

BASE_URLS = {
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    "groq": "https://api.groq.com/openai/v1",
}


class LLMError(RuntimeError):
    pass


class RateLimited(LLMError):
    pass


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: str = ""


@dataclass
class Reply:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    tokens: int = 0


def estimate_tokens(value) -> int:
    """A safe guess. Urdu script takes about one token for every two letters."""
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    latin = sum(1 for c in text if ord(c) < 128)
    return latin // 4 + (len(text) - latin) // 2 + 1


class HttpLLM:
    def __init__(self, settings: Settings, client: httpx.AsyncClient):
        self.s, self.client = settings, client

    async def stream(self, provider, model, messages, *, tools=None, json_mode=False, max_tokens=400) -> AsyncIterator:
        """Yield text pieces, then one Reply with everything."""
        key = getattr(self.s, f"{provider}_api_key", "")
        if not key or not model:
            raise LLMError(f"{provider} has no API key or model name")
        body = {
            "model": model,
            "messages": messages,
            "stream": True,
            "stream_options": {"include_usage": True},
            "max_tokens": max_tokens,
        }
        if tools:
            body["tools"] = tools
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        reply, calls = Reply(), {}
        try:
            async with self.client.stream(
                "POST",
                f"{BASE_URLS[provider]}/chat/completions",
                headers={"Authorization": f"Bearer {key}"},
                json=body,
                timeout=httpx.Timeout(30, connect=5),
            ) as response:
                if response.status_code == 429:
                    raise RateLimited(provider)
                if response.status_code != 200:
                    detail = (await response.aread())[:300].decode(errors="replace")
                    raise LLMError(f"{provider} answered {response.status_code}: {detail}")
                async for line in response.aiter_lines():
                    if not line.startswith("data:") or line.endswith("[DONE]"):
                        continue
                    chunk = json.loads(line[5:])
                    if chunk.get("usage"):
                        reply.tokens = chunk["usage"].get("total_tokens") or reply.tokens
                    for choice in chunk.get("choices") or []:
                        delta = choice.get("delta") or {}
                        for part in delta.get("tool_calls") or []:
                            # Gemini leaves out the index when it sends whole calls.
                            index = part.get("index", part.get("id") or len(calls))
                            call = calls.setdefault(index, ToolCall(part.get("id") or f"call_{index}", ""))
                            function = part.get("function") or {}
                            call.name = function.get("name") or call.name
                            call.arguments += function.get("arguments") or ""
                        if text := delta.get("content"):
                            reply.text += text
                            yield text
        except httpx.HTTPError as exc:
            raise LLMError(f"{provider} is unreachable: {type(exc).__name__}") from exc
        except json.JSONDecodeError as exc:
            raise LLMError(f"{provider} sent a broken stream") from exc
        reply.tool_calls = [c for c in calls.values() if c.name]
        reply.tokens = reply.tokens or estimate_tokens(messages) + estimate_tokens(reply.text)
        yield reply


class ReplayLLM:
    """Recorded replies (LLM_REPLAY=1). The first rule whose pattern is in the last message wins."""

    def __init__(self, fixture: Path | list[dict]):
        self.rules = fixture if isinstance(fixture, list) else json.loads(Path(fixture).read_text("utf-8"))
        self.calls: list[list[dict]] = []

    async def stream(self, provider, model, messages, *, tools=None, json_mode=False, max_tokens=400) -> AsyncIterator:
        self.calls.append(messages)
        last = messages[-1]
        rule = {"text": "ٹھیک ہے۔"}
        for candidate in self.rules:
            if candidate.get("role", "user") != last["role"] or candidate.get("json", False) != json_mode:
                continue
            if re.search(candidate.get("match", ""), str(last["content"]), re.I):
                rule = candidate
                break
        if rule.get("error") == 429:
            raise RateLimited(provider)
        if rule.get("note_rules"):
            rule = {**rule, "text": {**rule["text"], "notes": self._notes(rule["note_rules"], last["content"])}}
        names = {t["function"]["name"] for t in tools or []}
        text = rule["text"] if isinstance(rule.get("text", ""), str) else json.dumps(rule["text"], ensure_ascii=False)
        for piece in re.findall(r"\S+\s*", text):
            yield piece
        calls = [
            ToolCall(f"call_{i}", c["name"], json.dumps(c.get("arguments", {}), ensure_ascii=False))
            for i, c in enumerate(rule.get("tools", []))
            if c["name"] in names
        ]
        yield Reply(text, calls, estimate_tokens(messages) + estimate_tokens(text))

    @staticmethod
    def _notes(rules: list[dict], content: str) -> list[dict]:
        """One note for every transcript line that a rule matches."""
        return [
            {**rule["note"], "lines": [line["id"]]}
            for line in json.loads(content)["data"]["transcript"]
            for rule in rules
            if re.search(rule["match"], line["text"])
        ]


SENTENCE_END = re.compile(r"(?<=[۔؟!?])\s*|(?<=[^\d][.])\s+|\n+")


async def sentences(pieces: AsyncIterator, done: Callable[[Reply], None]) -> AsyncIterator[str]:
    """Group streamed text into sentences, so speech starts before the reply is finished."""
    buffer = ""
    async for piece in pieces:
        if isinstance(piece, Reply):
            done(piece)
            break
        buffer += piece
        while match := next((m for m in SENTENCE_END.finditer(buffer) if m.end() > 0), None):
            sentence, buffer = buffer[: match.start()].strip(), buffer[match.end() :]
            if sentence:
                yield sentence
            if not buffer:
                break
    if buffer.strip():
        yield buffer.strip()
