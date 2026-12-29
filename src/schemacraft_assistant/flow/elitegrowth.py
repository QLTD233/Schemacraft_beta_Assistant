"""精锐奖励第三项。卡位只排列已编入人格，不能把卡号直接当罪人编号。"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import cv2
import numpy as np

from ..run.state import SINNERS, RunState
from . import clearance, pack
from . import rewardpick as rp
from .labels import ui_matches

TITLE = (294, 178, 524, 123)
BUTTON = (2116, 1317, 281, 85)
# 精锐成长单行。四人按五人、六人实拍约 375.5 px 的间距居中推算。
SINGLE_ROW = {
    4: (717, 1092, 1468, 1843),
    5: (529, 904, 1280, 1656, 2031),
    6: (341, 718, 1092, 1468, 1843, 2219),
}
CENTERS = (
    (340, 541), (722, 541), (1093, 541), (1473, 541), (1845, 541), (2218, 541),
    (340, 940), (721, 940), (1092, 940), (1473, 940), (1842, 940), (2220, 940),
)


@dataclass(frozen=True)
class Card:
    slot: int
    center: tuple[int, int]
    label: str
    code: str
    full: bool
    count: int | None
    recorded_code: str = ""
    identity_id: str = ""
    recorded_count: int | None = None
    sync: int | None = None

    @property
    def wastes_shards(self) -> bool:
        """III 升 IV 需要三枚，已有的部分会使本次 +3 溢出。"""
        held = self.count if self.count is not None else self.recorded_count
        return self.sync == 3 and held is not None and held > 0

    @property
    def mismatch(self) -> bool:
        return self.recorded_count is not None and self.count is not None and self.count != self.recorded_count


def button(frame: Any) -> Any:
    return rp._crop(frame, rp._scale_rect(BUTTON, frame.shape[1] / 2560))


def on_page(frame: Any) -> bool:
    x, y, w, h = TITLE
    for shift in (0, 144):
        box = rp._scale_rect((x, y - shift, w, h), frame.shape[1] / 2560)
        title = rp._compact(rp._ocr_any(rp._crop(frame, box)))
        if ui_matches("成长", title) and "残片+3枚" in title:
            return ui_matches("确认", clearance.read_button(button(frame), "确认"))
    return False


def _label(img: Any, x: int, y: int) -> tuple[str, str, bool]:
    for pad in (20, 22):
        crop = img[y-pad:y+pad, x-134:x+134]
        label = rp._compact(rp._ocr_any(cv2.resize(crop, None, fx=2, fy=2)))
        if ui_matches("持有的", label):
            label = label.replace("ヶ片", "残片")
        if ui_matches("泛用残片", label):
            return label, "", True
        for code, name in SINNERS:
            if name in label and ui_matches("残片", label):
                return label, code, False
    return label, "", False


def _count(crop: Any) -> int | None:
    mask = (crop.min(2) > 120).astype(np.uint8)
    glyph = pack._glyph_from_mask(mask)
    if glyph is None:
        return None
    digit, score = pack._match_digit(glyph)
    return digit if score >= 0.78 else None


def read_cards(frame: Any, state: RunState | None) -> list[Card]:
    scale = frame.shape[1] / 2560
    img = cv2.resize(frame, (2560, 1438))
    roster = sorted(state.enlisted, key=lambda m: m.sinner) if state else []
    cards = []
    if 1 <= len(roster) <= 6:
        # 单行以屏幕中心对齐。按标签核对左右居中与左对齐两种排列。
        n = len(roster)
        centered = SINGLE_ROW.get(n, tuple(round(1280 + (i - (n-1)/2)*375.5) for i in range(n)))
        best: list[Card] = []
        best_hits = -1
        for positions in dict.fromkeys((centered, SINGLE_ROW[6][:n])):
            row = []
            for i, enlisted in enumerate(roster):
                x = positions[i]
                y = 775
                text, code, full = _label(img, x, y)
                count = None if full else _count(img[y+21:y+88, x-30:x+30])
                identity = enlisted.identity
                row.append(Card(i+1, (round(x*scale), round(742*scale)), text, code, full, count,
                                enlisted.sinner, identity.identity_id or "",
                                identity.shards if identity.sync != 4 and not full else None, identity.sync))
            hits = sum(c.full or c.code == c.recorded_code for c in row)
            if hits == n:
                return row
            if hits > best_hits:
                best, best_hits = row, hits
        return best
    for i, (cx, cy) in enumerate(CENTERS):
        x = (341, 718, 1092, 1468, 1843, 2219)[i % 6]
        y = 575 if i < 6 else 976
        if np.count_nonzero(img[y-200:y-45, x-110:x+110].max(2) > 100) < 500:
            continue
        text, code, full = _label(img, x, y)
        count = None if full else _count(img[y+21:y+88, x-30:x+30])
        member = roster[i] if i < len(roster) else None
        slot = member.identity if member else None
        cards.append(Card(
            i+1, (round(cx*scale), round(cy*scale)), text, code, full, count,
            member.sinner if member else "", (slot.identity_id or "") if slot else "",
            slot.shards if slot and slot.sync != 4 and not full else None, slot.sync if slot else None,
        ))
    return cards


def choose(
    cards: list[Card], state: RunState | None, scores: Mapping[str, int], weights: Mapping[str, int],
) -> Card | None:
    """只在卡数、顺序和可选卡的罪人文字一致时使用人格权重。"""
    if not state or len(cards) != len(state.enlisted):
        return None
    eligible = []
    for i, card in enumerate(cards, 1):
        if card.slot != i or not card.recorded_code:
            return None
        if card.full:
            continue
        if card.code != card.recorded_code:
            return None
        if card.sync == 4 or state.sinner(card.code).identity.sync_cap == 3:
            continue
        if card.identity_id not in scores or card.identity_id not in weights:
            return None
        eligible.append(card)
    def rank(c: Card) -> tuple[int, bool, int]:
        return weights[c.identity_id], not c.wastes_shards, scores[c.identity_id]

    return max(eligible, key=rank) if eligible else None
