"""Subtitle words get the script's punctuation back (Edge-TTS drops it).

Run: python tests/test_subtitle_punctuation.py
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))
os.environ.setdefault("JWT_SECRET_KEY", "test-secret-0123456789abcdef")

from app.tts.tts_generator import restore_punctuation  # noqa: E402


def words(*ws):
    return [{"word": w, "start": i * 0.5, "end": i * 0.5 + 0.4} for i, w in enumerate(ws)]


def test_basic_punctuation():
    text = "Welcome back, students! Today we are decoding Gravitation."
    out = restore_punctuation(words("Welcome", "back", "students", "Today", "we", "are",
                                     "decoding", "Gravitation"), text)
    assert [w["word"] for w in out] == ["Welcome", "back,", "students!", "Today", "we", "are",
                                        "decoding", "Gravitation."]


def test_quotes_and_timing_kept():
    text = 'Isn\'t it "simple"? Yes.'
    src = words("Isn't", "it", "simple", "Yes")
    out = restore_punctuation(src, text)
    assert [w["word"] for w in out] == ["Isn't", "it", '"simple"?', "Yes."]
    assert [(w["start"], w["end"]) for w in out] == [(w["start"], w["end"]) for w in src]


def test_spelled_out_acronym():
    text = "According to N C E R T, gravitation is universal."
    out = restore_punctuation(words("According", "to", "N", "C", "E", "R", "T", "gravitation",
                                    "is", "universal"), text)
    assert [w["word"] for w in out][2:8] == ["N", "C", "E", "R", "T,", "gravitation"]
    assert out[-1]["word"] == "universal."


def test_unmatched_word_left_alone():
    text = "Force equals mass times acceleration."
    out = restore_punctuation(words("Force", "equals", "twelve", "mass", "times", "acceleration"), text)
    assert [w["word"] for w in out] == ["Force", "equals", "twelve", "mass", "times", "acceleration."]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
