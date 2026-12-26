import pytest

from ccp_agent.wake.matcher import BackChannel, WakeMatcher
from ccp_agent.wake.normalise import normalise

ccp = WakeMatcher("CCP", ["C C P", "سی سی پی", "سیسیپی"])
noor = WakeMatcher("Kashif", ["کاشف"])


def test_urdu_and_arabic_letters_are_one():
    assert normalise("كيا يہ ٹھیک ہے؟") == normalise("کیا یہ ٹھیک ہے")
    assert normalise("مُحَمَّد") == "محمد"
    assert normalise("سی\u200cسی\u200f پی") == "سیسی پی"
    assert normalise("ه") == normalise("ہ") and normalise("آپ") == normalise("ا\u0653پ")


@pytest.mark.parametrize(
    "text",
    ["CCP, login flow bana do", "سی سی پی بورڈ کھولو", "اچھا سی سی پی، بتاؤ", "c.c.p. sun", "سيسيپي سنو", "arre CCP"],
)
def test_hears_the_name(text):
    assert ccp.find(text)


@pytest.mark.parametrize("text", ["ہم کل ملیں گے", "CCTV laga do", "copy kar do", "سی وی بھیجو", "", "PCP"])
def test_stays_quiet_otherwise(text):
    assert ccp.find(text) is None


def test_edit_distance_is_for_longer_names():
    assert noor.find("کاشت بتاؤ") and noor.find("kashef suno")
    assert noor.find("کتاب") is None
    assert noor.find("bashif suno") is None  # the first letter must match
    assert ccp.find("CCB") is None  # three letters: exact only


def test_near_misses_are_suggested_not_matched():
    assert ccp.near_miss("CCB bana do") == "ccb"
    assert ccp.near_miss("CCP bana do") is None
    assert ccp.near_miss("kal milte hain") is None
    assert WakeMatcher("CCP", ["CCB"]).find("CCB bana do")  # after approval


@pytest.mark.parametrize(
    "text,stop",
    [
        ("CCP stop", True),
        ("سی سی پی رکو", True),
        ("سی سی پی رک جاؤ بس", True),
        ("CCP, ruko!", True),
        ("CCP stop button bana do", True),
        ("stop", False),
        ("CCP bus stop dikhao", False),
        ("رکو ذرا", False),
    ],
)
def test_stop_phrase(text, stop):
    assert ccp.is_stop(text) is stop


def test_back_channel_words():
    b = BackChannel()
    assert b.is_only("haan") and b.is_only("ہاں، اچھا۔ ٹھیک ہے") and b.is_only("OK right")
    assert not b.is_only("") and not b.is_only("haan lekin")
    assert b.real_words("nahi ruko zara") == 3
