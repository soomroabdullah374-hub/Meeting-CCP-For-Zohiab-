"""Fixed words handled in code with no LLM call (section 6.6)."""

from __future__ import annotations

from ..wake.normalise import words

PHRASES = {
    "unmute": ["unmute", "awaz kholo", "bolna shuru karo", "ان میوٹ", "آواز کھولو", "بولنا شروع کرو"],
    "mute": ["mute", "chup ho jao", "chup raho", "awaz band karo", "میوٹ", "چپ ہو جاؤ", "چپ رہو", "آواز بند کرو"],
    "show_notes": ["show the notes", "show notes", "notes dikhao", "نوٹس دکھاؤ", "نوٹس دکھائیں"],
    "tidy": ["tidy the board", "clean the board", "board saaf karo", "board theek karo", "بورڈ صاف کرو", "بورڈ ٹھیک کرو"],
    "mode:whiteboard": ["whiteboard mode", "board kholo", "open the whiteboard", "وائٹ بورڈ کھولو", "بورڈ کھولو", "وائٹ بورڈ موڈ"],
    "mode:notes": ["notes mode", "sirf notes lo", "نوٹس موڈ", "صرف نوٹس لو"],
    "next_step": ["next step", "agla step", "اگلا سٹیپ", "اگلا اسٹیپ", "اگلا قدم"],
    "stop_showcase": ["stop sharing", "browser band karo", "شیئرنگ بند کرو", "براؤزر بند کرو"],
    "goodbye": ["goodbye", "allah hafiz", "khuda hafiz", "اللہ حافظ", "خدا حافظ"],
}  # fmt: skip
YES = {
    tuple(words(w))
    for w in [
        "yes",
        "haan",
        "ji",
        "ji haan",
        "kar do",
        "haan kar do",
        "theek hai",
        "ہاں",
        "جی",
        "جی ہاں",
        "کر دو",
        "ہاں کر دو",
        "ٹھیک ہے",
    ]
}
NO = {tuple(words(w)) for w in ["no", "nahi", "mat karo", "rehne do", "نہیں", "مت کرو", "رہنے دو"]}
_TABLE = [(tuple(words(p)), name) for name, phrases in PHRASES.items() for p in phrases]


def match(text: str) -> str | None:
    """`text` has the agent's name removed. Only the bare command counts, so that
    "mute button kahan rakhein" still goes to the LLM."""
    said = [w for w in words(text) if w not in ("please", "zara", "پلیز", "ذرا")]
    for phrase, name in _TABLE:
        if tuple(said) == phrase:
            return name
    return None


def answer(text: str) -> bool | None:
    said = tuple(words(text))
    if said in YES or (
        len(said) <= 4 and said[:1] and (said[:1] in YES) and not any(said[i:] in NO for i in range(len(said)))
    ):
        return True
    if any((w,) in NO for w in said) or said in NO:
        return False
    return None
