"""Expression adapter: what each voice provider does with the LLM's emotion tags (6.5)."""

from __future__ import annotations

import re
from xml.sax.saxutils import escape, quoteattr

# [excited] or (laughs), up to three Latin words, as the prompt asks the LLM to write.
TAG = re.compile(r"\[\s*([A-Za-z][A-Za-z' -]{1,30})\s*\]|\(\s*([A-Za-z][A-Za-z' -]{1,30})\s*\)")

PROSODY = {
    "excited": ("+8%", "+6%"),
    "happy": ("+5%", "+4%"),
    "curious": ("+0%", "+5%"),
    "serious": ("-6%", "-4%"),
    "sad": ("-10%", "-6%"),
    "calm": ("-6%", "-2%"),
    "whispers": ("-8%", "-4%"),
}


def tags(text: str) -> list[str]:
    return [(a or b).strip().lower() for a, b in TAG.findall(text)]


def plain(text: str) -> str:
    """Text with every tag removed. Safe to speak, store and compare."""
    text = TAG.sub(" ", text)
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r" +([،۔؟,.!?])", r"\1", text).strip()


def for_elevenlabs(text: str) -> str:
    return TAG.sub(lambda m: f"[{(m[1] or m[2]).strip().lower()}]", text).strip()


def for_azure(text: str, voice: str) -> str:
    """SSML with plain text only. The first known tag sets a small rate and pitch change."""
    rate, pitch = next((PROSODY[t] for t in tags(text) if t in PROSODY), ("+0%", "+0%"))
    language = "-".join(voice.split("-")[:2])
    return (
        f'<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang={quoteattr(language)}>'
        f'<voice name={quoteattr(voice)}><prosody rate="{rate}" pitch="{pitch}">'
        f"{escape(plain(text))}</prosody></voice></speak>"
    )
