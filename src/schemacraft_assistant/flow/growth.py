"""休息、通关奖励的同步成长页。固定槽号就是游戏罪人编号。"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

import cv2
import numpy as np

from ..app.config import SINNER_CODES
from ..app.options import IdentityChoice, load_choices
from . import clearance
from . import rewardpick as rp
from .labels import ui_matches


@dataclass(frozen=True)
class Layout:
    title: tuple[int, int, int, int]
    button: tuple[int, int, int, int]
    columns: tuple[int, ...]
    levels_y: tuple[int, int]
    name_offset: int


BOSS = Layout((273, 89, 598, 88), (2159, 1278, 290, 79), (290, 692, 1089, 1496, 1892, 2298), (626, 998), 86)
REST = Layout((256, 161, 344, 89), (2081, 1171, 309, 73), (392, 750, 1109, 1467, 1825, 2184), (541, 906), 104)


SHARDS = replace(REST, title=(255, 155, 416, 96), button=(2077, 1170, 329, 72))


# 休整实测卡面中心。等级和名称仍以各自的识别框为准。
REST_CENTERS = (
    (392, 462), (750, 462), (1112, 462), (1472, 462), (1829, 462), (2189, 462),
    (391, 831), (749, 831), (1108, 831), (1465, 831), (1827, 831), (2187, 831),
)


@dataclass(frozen=True)
class Card:
    sinner: str
    center: tuple[int, int]
    status: str
    level: int | None = None
    target: int | None = None
    identity_id: str = ""
    name: str = ""


def title_shift(bgr: Any, layout: Layout, reader: Any = None) -> int | None:
    scale = bgr.shape[1] / 2560
    x, y, w, h = layout.title
    title = "图式通关奖励" if layout == BOSS else "休息"
    for shift in ((0,) if layout == BOSS else (0, 144)):
        box = rp._scale_rect((x, y - shift, w, h), scale)
        text = rp._compact(rp._ocr_any(rp._crop(bgr, box), reader=reader))
        if layout == SHARDS:
            if ui_matches("使用泛用残片", text):
                return shift
        elif ui_matches(title, text) and ui_matches("成长", text):
            return shift
    return None


def on_page(bgr: Any, layout: Layout, reader: Any = None) -> bool:
    if title_shift(bgr, layout, reader) is None:
        return False
    scale = bgr.shape[1] / 2560
    button = "确认" if layout == BOSS else "选择"
    crop = rp._crop(bgr, rp._scale_rect(layout.button, scale))
    return button in clearance.read_button(crop, button, reader)


def has_warning(crop: Any) -> bool:
    """红底内有白色竖线及其正下方的点，避免把红色人物立绘当作警告。"""
    b, g, r = cv2.split(crop.astype(np.int16))
    red = (r > 70) & (r - np.maximum(b, g) > 36)
    white = (np.minimum(np.minimum(b, g), r) > 165).astype(np.uint8)
    stats = cv2.connectedComponentsWithStats(white)[2][1:]
    for x, y, w, h, _ in stats:
        if not (3 <= w <= 12 and 23 <= h <= 40 and abs(x + w / 2 - crop.shape[1] / 2) < 15):
            continue
        if red[y:y+h, x-28:x+w+28].mean() < 0.43:
            continue
        if any(3 <= dw <= 12 and 3 <= dh <= 12 and abs(dx-x) <= 4 and 1 <= dy-y-h <= 10
               for dx, dy, dw, dh, _ in stats):
            return True
    return False


def _identity(crop: Any, roster: list[IdentityChoice], reader: Any) -> IdentityChoice | None:
    pixels = crop.astype(np.int16)
    for threshold in (130, 140):
        mask = ((pixels.min(2) > threshold) & (np.ptp(pixels, axis=2) < 35)).astype(np.uint8) * 255
        padded = cv2.copyMakeBorder(mask, 6, 6, 6, 6, cv2.BORDER_CONSTANT)
        text = rp._ocr_any(cv2.cvtColor(cv2.resize(padded, None, fx=2, fy=2), cv2.COLOR_GRAY2BGR), reader=reader)
        matches = rp.match_identities(text, roster=roster, cutoff=0.78)
        if len(matches) == 1:
            return matches[0][0]
    text = rp._ocr_name(crop, reader=reader, lexicon=[c.name for c in roster])
    matches = rp.match_identities(text, roster=roster, cutoff=0.78)
    return matches[0][0] if len(matches) == 1 else None


def read_cards(bgr: Any, layout: Layout, *, reader: Any = None, names: bool = True) -> list[Card]:
    scale = bgr.shape[1] / 2560
    img = cv2.resize(bgr, (2560, 1440)) if scale != 1 else bgr
    roster = load_choices() if names else []
    cards = []
    for index, code in enumerate(SINNER_CODES):
        row, col = divmod(index, 6)
        x, y = layout.columns[col], layout.levels_y[row]
        cx, cy = REST_CENTERS[index] if layout != BOSS else (x, y - 72)
        center = (round(cx * scale), round(cy * scale))
        if has_warning(img[y-190:y-33, x-65:x+65]):
            cards.append(Card(code, center, "blocked"))
            continue
        arrow = img[y-15:y+15, x+31:x+63].astype(np.int16)
        if ((arrow[:, :, 0] > 140) & (arrow[:, :, 0] - arrow[:, :, 2] > 42)).sum() < 35:
            cards.append(Card(code, center, "unavailable"))
            continue
        old, _ = rp.read_sync_level(img[y-21:y+21, x-19:x+30])
        # 休整卡右侧金边可能被当作 IV 的第三笔，首领卡的等级文字则更靠右。
        right = x + (118 if layout == BOSS else 110)
        new, _ = rp.read_sync_level(img[y-21:y+21, x+69:right])
        valid = old is not None and new == old + 1
        top = y - layout.name_offset
        candidates = [c for c in roster if c.sinner == code]
        choice = _identity(img[top:top+67, x-129:x+129], candidates, reader) if names else None
        cards.append(Card(code, center, "ready" if valid else "unknown", old, new, choice.identity_id if choice else "",
                          choice.name if choice else ""))
    return cards


def choose(
    cards: Sequence[Card], priority: str, weights: Mapping[str, int], scores: Mapping[str, int],
    *, levels: Mapping[str, int], limit: int = 3, frontline: frozenset[str] = frozenset(),
) -> Card | None:
    """按记录的同步等级判断上限及同权重优先级。画面上的等级仅在选择后核对。"""
    available = [c for c in cards if c.identity_id and c.identity_id != "unknown"
                 and c.status in ("ready", "unknown") and levels.get(c.identity_id, 0) <= limit]
    if frontline:
        front = [c for c in available if c.sinner in frontline]
        if front:
            available = front
    for card in available:
        if card.sinner == priority:
            return card
    if len(available) == 1:
        return available[0]
    if not available or any(c.identity_id not in weights or c.identity_id not in scores for c in available):
        return None
    best = max(weights[c.identity_id] for c in available)
    tied = [c for c in available if weights[c.identity_id] == best]
    if all(c.identity_id in levels for c in tied):
        higher = [c for c in tied if levels[c.identity_id] in (2, 3)]
        if higher:
            tied = higher
    return max(tied, key=lambda c: scores[c.identity_id])


def level_matches(card: Card, recorded: int | None) -> bool:
    """记录缺失时只能核对画面内的升级关系，不能由 OCR 建立等级记录。"""
    if recorded is None:
        return card.status == "ready"
    return (recorded in (1, 2, 3) and card.level in (None, recorded)
            and card.target in (None, recorded + 1))


def shard_cards(frame: Any, roster: Mapping[str, tuple[str, str]], layout: Layout = SHARDS) -> list[Card] | None:
    """按固定罪人槽位检查整页。入场动画期间缺少已编入卡面，不能视为禁选。"""
    cards = read_cards(frame, layout, names=False)
    if not roster or any(c.status == "unavailable" and c.sinner in roster for c in cards):
        return None
    return [replace(c, identity_id=roster[c.sinner][0], name=roster[c.sinner][1])
            for c in cards if c.sinner in roster]
