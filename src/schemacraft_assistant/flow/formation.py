"""Battle formation planning: weight order, frontline/bench split, re-form triggers.

The script keeps a local record of the identities compiled into the run and decides
whether the in-battle formation page has to be rebuilt.  Weights are a placeholder
for the future user-configurable priority UI: ``priority`` (higher wins), then
``cost`` (higher wins), then the sinner number ascending.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from . import digits
from .labels import ui_matches

# 每一层可出战(前台)人数 / 可编入(总)人数
FRONTLINE = {1: 5, 2: 6, 3: 7, 4: 8, 5: 8}
TEAM_LIMIT = {1: 5, 2: 7, 3: 9, 4: 12, 5: 12}

SINNER_NAMES = {
    1: "李箱", 2: "浮士德", 3: "堂吉诃德", 4: "良秀", 5: "默尔索", 6: "鸿璐",
    7: "希斯克利夫", 8: "以实玛利", 9: "罗佳", 10: "辛克莱", 11: "奥提斯", 12: "格里高尔",
}


@dataclass
class Member:
    sinner: int
    cost: int = 0
    priority: int = 0
    name: str = ""

    def weight(self) -> tuple[int, int, int]:
        return (self.priority, self.cost, -self.sinner)

    def to_dict(self) -> dict[str, Any]:
        return {
            "sinner": self.sinner,
            "cost": self.cost,
            "priority": self.priority,
            "name": self.name or SINNER_NAMES.get(self.sinner, ""),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Member:
        return cls(
            sinner=int(data["sinner"]),
            cost=int(data.get("cost", 0)),
            priority=int(data.get("priority", 0)),
            name=str(data.get("name", "")),
        )


def frontline_count(plane: int) -> int:
    return FRONTLINE.get(plane, 8)


def team_limit(plane: int) -> int:
    return TEAM_LIMIT.get(plane, 12)


def desired_order(members: list[Member]) -> list[Member]:
    """高权重在前；同权重 cost 高在前；再按罪人编号升序。"""
    return sorted(members, key=lambda m: m.weight(), reverse=True)


def split_team(members: list[Member], plane: int) -> tuple[list[Member], list[Member]]:
    order = desired_order(members)
    front = frontline_count(plane)
    return order[:front], order[front:]


@dataclass
class TeamState:
    plane: int = 1
    formed: bool = False
    formed_plane: int = 0
    members: list[Member] = field(default_factory=list)
    order: list[int] = field(default_factory=list)
    formed_front: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "plane": self.plane,
            "formed": self.formed,
            "formed_plane": self.formed_plane,
            "members": [m.to_dict() for m in self.members],
            "order": list(self.order),
            "formed_front": self.formed_front,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TeamState:
        return cls(
            plane=int(data.get("plane", 1)),
            formed=bool(data.get("formed", False)),
            formed_plane=int(data.get("formed_plane", 0)),
            members=[Member.from_dict(m) for m in data.get("members", [])],
            order=[int(x) for x in data.get("order", [])],
            formed_front=int(data.get("formed_front", 0)),
        )


def should_reform(state: TeamState, members: list[Member], plane: int) -> tuple[bool, list[str]]:
    """依据本地记录判断是否需要重排编队，返回 (是否, 原因列表)。"""
    front = frontline_count(plane)
    if len(members) <= front:
        return False, []
    order = [m.sinner for m in desired_order(members)[:front]]
    if state.formed and state.order == order:
        return False, []
    return True, [
        f"第{plane}层超出编队人数({len(members)}>{front})",
        f"前排顺序 {state.order if state.formed else '未知'} → {order}",
    ]


def apply_formation(state: TeamState, members: list[Member], plane: int) -> TeamState:
    """按当前权重排好队并更新本地记录。"""
    front, _bench = split_team(members, plane)
    return TeamState(
        plane=plane,
        formed=True,
        formed_plane=plane,
        members=list(members),
        order=[m.sinner for m in front],
        formed_front=len(front),
    )


def on_formation(compact: dict[str, str]) -> bool:
    if ui_matches("开始战斗", compact.get("sign_ocr_2", "")) and parse_counter(compact.get("sign_ocr_4", "")):
        return True
    checks = (
        ui_matches("重置选择", compact.get("sign_ocr_1", "")),
        ui_matches("开始战斗", compact.get("sign_ocr_2", "")),
        ui_matches("参战人数", compact.get("sign_ocr_3", "")),
    )
    return sum(checks) >= 2


def has_counter_title(image: Any) -> bool:
    """10、12 人时计数区域变宽，左侧标题随之左移。"""
    from . import rewardpick as rp

    for box in ((1125, 85, 175, 74), (1154, 85, 182, 74)):
        if ui_matches("参战人数", rp._ocr_any(rp._crop(image, box)).replace("參", "参")):
            return True
    return False


@lru_cache(maxsize=1)
def _counter_templates() -> digits.DigitTemplates:
    engine = digits.DigitTemplates()
    engine.templates.update(digits.DigitTemplates(Path(__file__).parent / "assets" / "formation").templates)
    return engine


def _counter_digit(glyph: Any) -> int | None:
    engine = _counter_templates()
    digit, score = engine.read(glyph)
    if digit is None and score >= 0.90:
        # 0 和 8 的外轮廓几乎相同，用封闭空洞数复核接近的候选。
        contours, _ = cv2.findContours((glyph > 127).astype(np.uint8), cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        holes = sum(cv2.contourArea(c) > 30 for c in contours) - 1
        candidate = {1: 0, 2: 8}.get(holes)
        if (candidate is not None and candidate in engine.templates
                and digits._iou(glyph, engine.templates[candidate]) >= score):
            return candidate
    return digit


def read_counter(image: Any, text: str = "") -> tuple[int, int] | None:
    """模板读取编队顶部的 0/1 至 12/12。保留旧调用参数 text，不采用 OCR 猜测。"""
    h, w = image.shape[:2]
    roi = image[round(60*h/1440):round(174*h/1440), round(1260*w/2560):round(1550*w/2560)]
    if not roi.size:
        return None
    region = cv2.resize(roi, (290, 114))
    # 先隔离蓝色计数，兼容调用方传入 RGB 或 BGR。更高亮度阈值可拆开柔光粘连。
    peak = region.max(axis=2)
    color = np.abs(region[:, :, 0].astype(np.int16) - region[:, :, 2]) > 40
    soft = np.abs(region[:, :, 0].astype(np.int16) - region[:, :, 2]) > 24
    for pixels in ((peak > 130) & color, (peak > 180) & color, peak > 130, (peak > 100) & soft):
        result = _counter_pair(pixels.astype(np.uint8) * 255)
        if result is not None:
            return result
    return None


def _counter_pair(mask: Any) -> tuple[int, int] | None:
    stats = cv2.connectedComponentsWithStats(mask)[2]
    parts = sorted((x, y, w, h) for x, y, w, h, _ in stats[1:].tolist()
                   if 55 <= h <= 90 and 8 <= w <= 76)
    slash = digits._load_slash()
    if slash is None or not 3 <= len(parts) <= 5:
        return None

    def glyph(raw: Any) -> Any:
        return cv2.resize(raw, (digits.GLYPH_W, digits.GLYPH_H), interpolation=cv2.INTER_AREA)

    items = [mask[y:y+h, x:x+w] for x, y, w, h in parts]
    separators = [i for i, raw in enumerate(items) if raw.shape[1] <= 40 and digits._iou(glyph(raw), slash) >= 0.80]
    if len(separators) != 1:
        return None
    split = separators[0]

    def number(side: list[Any]) -> int | None:
        if len(side) == 2:
            if _counter_digit(glyph(side[0])) != 1:
                return None
            unit = _counter_digit(glyph(side[1]))
            return 10 + unit if unit in (0, 1, 2) else None
        if len(side) != 1:
            return None
        raw = side[0]
        width = raw.shape[1]
        if width <= 40:
            return _counter_digit(glyph(raw))
        # 10、11、12 连成一块时，尝试在两笔之间切分。两位必须分别通过模板校验。
        candidates = set()
        ink = (raw > 0).sum(axis=0)
        for cut in range(max(10, width-36), min(37, width-9)):
            end = start = cut
            while end > 8 and ink[end-1] < 6:
                end -= 1
            while start < width-8 and ink[start] < 6:
                start += 1
            if _counter_digit(glyph(raw[:, :end])) != 1:
                continue
            unit = _counter_digit(glyph(raw[:, start:]))
            if unit in (0, 1, 2):
                candidates.add(10 + unit)
        return candidates.pop() if len(candidates) == 1 else None

    left, right = number(items[:split]), number(items[split+1:])
    if left is None or right is None or not (0 <= left <= right and 1 <= right <= 12):
        return None
    return left, right


def parse_counter(text: str) -> tuple[int, int] | None:
    """把 '7 / 7' 或 '参战人数 8/8' 解析为 (7, 7) / (8, 8)。"""
    compact = "".join(text.split())
    match = re.search(r"(\d+)/(\d+)", compact)
    if not match:
        return None
    selected, total = int(match.group(1)), int(match.group(2))
    return (selected, total) if 0 <= selected <= total and 1 <= total <= 12 else None


def parse_team(spec: str) -> list[Member]:
    """'3:6,1:0,6:1' → [Member(3,6), Member(1,0), Member(6,1)]。"""
    members: list[Member] = []
    for part in spec.split(","):
        item = part.strip()
        if not item:
            continue
        if ":" in item:
            sinner, cost = item.split(":", 1)
            members.append(Member(sinner=int(sinner), cost=int(cost)))
        else:
            members.append(Member(sinner=int(item), cost=0))
    return members


def fill_order(
    points: list[tuple[int, int]], read: Callable[[], tuple[int, int] | None],
    click: Callable[[int, int], None], gap: float, log: Callable[[str], None],
) -> bool:
    """每一位都确认人数增加，避免漏点后后排提前进入前排。"""
    total = len(points)
    for index, point in enumerate(points):
        for attempt in range(3):
            if attempt:
                log(f"参战人数未变，补点第 {index+1} 位（{attempt}/2）")
            click(*point)
            time.sleep(gap)
            unchanged = 0
            for _ in range(11):
                pair = read()
                if pair == (index+1, total):
                    break
                unchanged = unchanged+1 if pair == (index, total) else 0
                time.sleep(0.45)
            else:
                if unchanged >= 2:
                    continue
                log(f"编队读数异常 {pair}，预期 {index+1}/{total}")
                return False
            break
        else:
            return False
    return bool(points) and read() == (total, total)
