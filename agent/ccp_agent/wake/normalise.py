"""Make Urdu spellings comparable: one form per letter, no diacritics, no invisible marks."""

import re
import unicodedata

_LETTERS = str.maketrans(
    {
        "ي": "ی", "ى": "ی", "ې": "ی", "ئ": "ی",
        "ك": "ک", "ڪ": "ک",
        "ه": "ہ", "ة": "ہ", "ۃ": "ہ", "ۂ": "ہ", "ھ": "ہ",
        "أ": "ا", "إ": "ا", "ٱ": "ا", "آ": "ا",
        "ؤ": "و",
        "ۓ": "ے",
    }
)  # fmt: skip


def normalise(text: str) -> str:
    # Compose first: "ا" + madda becomes "آ", which the table then maps to "ا".
    text = unicodedata.normalize("NFKC", text).translate(_LETTERS).lower()
    # Mn: diacritics. Cf: zero-width and direction marks. "ـ" stretches a word.
    text = "".join(c for c in text if unicodedata.category(c) not in ("Mn", "Cf") and c != "ـ")
    text = "".join(c if c.isalnum() else " " for c in text)
    return re.sub(r"\s+", " ", text).strip()


def words(text: str) -> list[str]:
    return normalise(text).split()
