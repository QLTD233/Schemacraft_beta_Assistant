"""Reward screen reader: 战斗奖励「卡包选择」→ 拆开后的 7 张候选卡。

The reward screen always lays the cards on a fixed grid (5 identity cards and
2 E.G.O. cards at 2560×1440), so the geometry is a constant and only the text
inside each card has to be read.  Card names come from OCR (Windows OCR,
``zh-Hans``); the caller maps them onto the LCWA identity table.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

BASE_WIDTH = 2560
BASE_HEIGHT = 1440

# (x0, y0, x1, y1) at 2560×1440, measured on a real reward screen.
CARD_RECTS: tuple[tuple[int, int, int, int], ...] = (
    (153, 352, 405, 1008),
    (487, 352, 739, 1008),
    (821, 352, 1073, 1008),
    (1155, 352, 1407, 1008),
    (1488, 352, 1740, 1008),
    (1858, 352, 2110, 1008),
    (2154, 352, 2406, 1008),
)
IDENTITY_SLOTS = 5

# Bands inside a card, relative to its top-left (also at 2560×1440 scale).
SHARD_BAND = (0.0, 0.09)
NAME_BAND = (0.66, 0.81)
STATUS_BAND = (1.08, 1.20)

_SHARD_RE = re.compile(r"残片\+?(\d+)")
_STATUS_WORDS = ("已达编队上限", "选择1名现有编队人格移除", "已编入队", "编队")


@dataclass(frozen=True)
class RewardCard:
    """One candidate card on the reward screen."""

    index: int
    kind: str  # "identity" | "ego"
    rect: tuple[int, int, int, int]
    name: str = ""
    shard: int | None = None
    status: str = ""
    lines: tuple[str, ...] = field(default_factory=tuple)

    def describe(self) -> str:
        shard = f"残片+{self.shard}" if self.shard is not None else "残片?"
        return f"[{self.index}] {self.kind:<8} {self.name or '?':<16} {shard}  {self.status}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "kind": self.kind,
            "rect": list(self.rect),
            "name": self.name,
            "shard": self.shard,
            "status": self.status,
        }


@dataclass(frozen=True)
class RewardScreen:
    """All candidate cards found on the screen."""

    width: int
    height: int
    cards: tuple[RewardCard, ...]

    @property
    def identities(self) -> tuple[RewardCard, ...]:
        return tuple(card for card in self.cards if card.kind == "identity")

    @property
    def egos(self) -> tuple[RewardCard, ...]:
        return tuple(card for card in self.cards if card.kind == "ego")

    def to_dict(self) -> dict[str, Any]:
        return {
            "width": self.width,
            "height": self.height,
            "cards": [card.to_dict() for card in self.cards],
        }


def scaled_rects(width: int, height: int) -> tuple[tuple[int, int, int, int], ...]:
    """Card rects for a frame of the given size (assumes the same aspect)."""
    sx = width / BASE_WIDTH
    sy = height / BASE_HEIGHT
    rects = []
    for x0, y0, x1, y1 in CARD_RECTS:
        rects.append(
            (
                round(x0 * sx),
                round(y0 * sy),
                round(x1 * sx),
                round(y1 * sy),
            )
        )
    return tuple(rects)


def band(rect: tuple[int, int, int, int], band: tuple[float, float]) -> tuple[int, int, int, int]:
    """A horizontal band inside ``rect``; the factors are relative to its height."""
    x0, y0, x1, y1 = rect
    height = y1 - y0
    return (x0, y0 + int(height * band[0]), x1, y0 + int(height * band[1]))


def card_present(gray: Any, rect: tuple[int, int, int, int], *, min_std: float = 9.0) -> bool:
    """Card slots that are not used stay almost flat dark; real ones have art."""
    import numpy as np

    x0, y0, x1, y1 = rect
    patch = gray[y0:y1, x0:x1]
    if patch.size == 0:
        return False
    return float(np.std(patch)) >= min_std


def _ocr_lines(
    image: Any, ocr: Callable[[Any], Sequence[tuple[str, int, int, int, int]]]
) -> list[tuple[str, int, int, int, int]]:
    return list(ocr(image))


def _parse_card_lines(
    lines: Sequence[tuple[str, int, int, int, int]],
    rect: tuple[int, int, int, int],
    *,
    index: int,
    kind: str,
    height: int,
) -> RewardCard:
    """Pull name/shard/status out of OCR lines that belong to one card."""
    shard: int | None = None
    name = ""
    status = ""
    for position, line in enumerate(lines):
        text = line[0]
        compact = text.replace(" ", "")
        if shard is None and "残片" in compact:
            match = _SHARD_RE.search(compact)
            if match is not None:
                shard = int(match.group(1))
            else:
                for follow in lines[position + 1 : position + 3]:
                    digits = re.search(r"\+?(\d+)", follow[0].replace(" ", ""))
                    if digits is not None:
                        shard = int(digits.group(1))
                        break
        if not name:
            cy = (line[2] + line[4]) / 2 - rect[1]
            if height * NAME_BAND[0] <= cy <= height * NAME_BAND[1] and len(compact) >= 2:
                name = compact
        if not status and any(word in compact for word in _STATUS_WORDS):
            status = compact
    return RewardCard(
        index=index,
        kind=kind,
        rect=rect,
        name=name,
        shard=shard,
        status=status,
        lines=tuple(text for text, *_ in lines),
    )


def read_card(
    image: Any,
    rect: tuple[int, int, int, int],
    *,
    index: int,
    kind: str,
    ocr: Callable[[Any], Sequence[tuple[str, int, int, int, int]]],
) -> RewardCard:
    """OCR one card (bbox + a strip below it for the "编队上限" note)."""
    x0, y0, x1, y1 = rect
    bottom = min(image.shape[0], y1 + 180)
    card_image = image[y0:bottom, x0:x1]
    if card_image.size == 0:
        return RewardCard(index=index, kind=kind, rect=rect)
    lines = _ocr_lines(card_image, ocr)
    shifted = [(text, a, b + y0, c, d + y0) for text, a, b, c, d in lines]
    return _parse_card_lines(shifted, rect, index=index, kind=kind, height=y1 - y0)


def read_reward_screen(
    image: Any,
    *,
    ocr: Callable[[Any], Sequence[tuple[str, int, int, int, int]]] | None = None,
    min_std: float = 9.0,
) -> RewardScreen:
    """Read all candidate cards from a reward screen image (BGR or gray)."""

    height, width = image.shape[:2]
    gray = image if image.ndim == 2 else None
    if gray is None:
        import cv2

        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    if ocr is None:  # pragma: no cover - needs the WinRT stack
        from schemacraft_assistant.tools import windows_ocr

        ocr = windows_ocr.read_lines

    rects = scaled_rects(width, height)
    lines = _ocr_lines(image, ocr)
    cards: list[RewardCard] = []
    for index, rect in enumerate(rects):
        if not card_present(gray, rect, min_std=min_std):
            continue
        x0, y0, x1, y1 = rect
        inside = [
            line
            for line in lines
            if x0 - 10 <= (line[1] + line[3]) / 2 <= x1 + 10
            and y0 - 10 <= (line[2] + line[4]) / 2 <= y1 + 170
        ]
        kind = "identity" if index < IDENTITY_SLOTS else "ego"
        cards.append(
            _parse_card_lines(inside, rect, index=index, kind=kind, height=y1 - y0)
        )
    return RewardScreen(width=width, height=height, cards=tuple(cards))


__all__ = [
    "BASE_HEIGHT",
    "BASE_WIDTH",
    "CARD_RECTS",
    "IDENTITY_SLOTS",
    "RewardCard",
    "RewardScreen",
    "band",
    "card_present",
    "read_card",
    "read_reward_screen",
    "scaled_rects",
]
