"""The twelve sinners, in the in-game order used by the selection screen."""

from __future__ import annotations

import re

SINNERS: tuple[str, ...] = (
    "李箱",
    "浮士德",
    "堂吉诃德",
    "良秀",
    "默尔索",
    "鸿璐",
    "希斯克利夫",
    "以实玛利",
    "罗佳",
    "辛克莱",
    "奥提斯",
    "格里高尔",
)

_SPACES = re.compile(r"\s+")


def sinner_name(index: int) -> str:
    """1-based sinner index → Chinese name."""

    if not 1 <= index <= len(SINNERS):
        raise ValueError(f"sinner index out of range: {index}")
    return SINNERS[index - 1]


def sign_region(index: int) -> str:
    """ROI name of the clickable sinner icon (``sinner_sign_3``)."""

    sinner_name(index)  # validates the range
    return f"sinner_sign_{index}"


def normalise(text: str) -> str:
    """Drop spaces and common OCR punctuation so names compare reliably."""

    return _SPACES.sub("", text).replace("·", "").replace("・", "")


def matches(text: str, expected: str) -> bool:
    """True when ``text`` OCRs to ``expected`` (names are 2–4 chars)."""

    got = normalise(text)
    want = normalise(expected)
    if not got or not want:
        return False
    return got == want or (len(want) >= 2 and want in got) or (len(got) >= 2 and got in want)


__all__ = ["SINNERS", "matches", "normalise", "sign_region", "sinner_name"]
