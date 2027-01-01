"""选人界面（4_1）的实机操作：切罪人 → 找卡 → 点卡 → 校验。

只依赖已经验证过的三样东西：

* ``flow/screens`` 的画面判定与 ROI；
* ``flow/digits`` 读「剩余经费 X/6」「构筑开始 N/4」；
* Windows OCR 读卡面名字，再用名册做模糊匹配（名字 → cost）。

点卡前必须同时满足：目标名字相似度够高、卡在面板可见区域、当前界面是 4_1。
点完必须看到「构筑开始」+1、「剩余经费」减去 cost，未生效先补点，仍不一致则清空重选。
"""

from __future__ import annotations

import difflib
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from ..capture.input import InputError, click
from ..capture.recovery import active_time
from ..waiting import PAGE_TIMEOUT
from . import japanese
from .digits import DigitTemplates, find_pairs
from .labels import ui_matches
from .ocr import OcrUnavailable, read_lines, read_region
from .screens import ScreenBook, ScreenSpec
from .sinners import sinner_name

PANEL = (1400, 250, 2560, 1430)  # 卡面区域的搜索范围（2560x1440 坐标系）
CARD_PITCH = 220  # 列间距
CARD_WIDTH = 207
CARD_HEIGHT = 337
NAME_OFFSET_Y = 240  # 名字条相对卡顶
COLUMNS = 4
COL_X0 = 1476
COL_PITCH = 220
PANEL_X0 = 1400
START_SEARCH = (900, 1180, 1560, 1400)
START_THRESHOLD = 0.55
START_READY = Path(__file__).with_name("assets") / "start_ready.png"
CLICK_OFFSET_Y = 0  # 点击点相对名字条中心（落在卡面中上部）
MIN_RATIO = 0.6
BLUE_BAND = (900, 1180, 1660, 260)  # 底部整条：4/4 时按钮整块变蓝
BLUE_MIN = 15000  # 亮蓝像素数阈值（4/4 约 4.6 万，未满 < 3.3k）
PANEL_SCALES = (1.0, 1.6, 2.2)

__all__ = [
    "PANEL",
    "CardCandidate",
    "SelectError",
    "Selector",
    "match_name",
]

def _compact(text: Any) -> str:
    """去掉所有空白，供名字/OCR 文本比较。"""

    return "".join(str(text).split()).replace("：", ":")


def _overlap(text: str, expected: str) -> int:
    compact = _compact(text)
    return sum(1 for ch in expected if ch in compact)


def match_name(target: str, names: list[str] | tuple[str, ...]) -> tuple[str, float]:
    """把 OCR 到的名字匹配到名册：返回 ``(名字, 相似度)``，低于阈值给空串。"""

    want = _compact(target)
    best_name = ""
    best_ratio = 0.0
    for name in names:
        ratio = difflib.SequenceMatcher(None, want, _compact(name)).ratio()
        if ratio > best_ratio:
            best_name, best_ratio = name, ratio
    if best_ratio < MIN_RATIO:
        return "", best_ratio
    return best_name, best_ratio


def loose_name(text: str, names: list[str] | tuple[str, ...]) -> tuple[str, float]:
    """OCR 行可能把相邻卡名连在一起：按“名字字符是否按序出现”给覆盖率。"""

    haystack = _compact(text)
    best_name = ""
    best_cov = 0.0
    for name in names:
        needle = _compact(name)
        if len(needle) < 6:
            continue
        matcher = difflib.SequenceMatcher(None, needle, haystack)
        matched = sum(block.size for block in matcher.get_matching_blocks())
        coverage = matched / len(needle)
        if coverage > best_cov:
            best_name, best_cov = name, coverage
    return (best_name, best_cov) if best_cov >= 0.85 else ("", best_cov)


class SelectError(RuntimeError):
    """选人流程失败（画面不对、卡找不到、校验不符）。"""


@dataclass
class CardCandidate:
    """面板上读到的一张卡。"""

    name: str
    ratio: float
    box: tuple[int, int, int, int]
    cost: int | None = None
    loose: bool = False

    @property
    def center(self) -> tuple[int, int]:
        x, y, w, h = self.box
        return x + w // 2, y + h // 2


class Selector:
    """4_1 选人界面的控制器。"""

    def __init__(
        self,
        book: ScreenBook,
        window: Any,
        *,
        scenario: str = "入口+初始",
        step: str = "4_1",
        log: Any = None,
    ) -> None:
        self.book = book
        self.window = window
        self.scenario = scenario
        self.step = step
        self._log = log or (lambda _message: None)
        self.digits = DigitTemplates()
        self.key = f"{scenario}/{step}"
        self._client_size = (2560, 1440)

    # ---- 画面 -------------------------------------------------------
    def grab(self) -> tuple[np.ndarray[Any, Any], ScreenSpec]:
        frame = self.window.grab()
        if not frame.pixels or frame.width <= 0 or frame.height <= 0:
            raise SelectError("截图没有像素")
        # Frame.pixels 已经是 RGB（windows.capture 出口就是 RGB），不要再反一次。
        rgb: np.ndarray[Any, Any] = np.frombuffer(frame.pixels, np.uint8).reshape(frame.height, frame.width, 3)
        # 初始编队的数字、罪人标、卡面及垃圾桶统一使用模板坐标，仅在输入边界换算。
        self._client_size = (frame.width, frame.height)
        if self._client_size != (2560, 1440):
            rgb = cv2.resize(rgb, (2560, 1440), interpolation=cv2.INTER_LINEAR)
        spec = self.book.spec(self.key)
        return rgb, spec

    def _box(self, spec: ScreenSpec, name: str, rgb: np.ndarray[Any, Any]) -> tuple[int, int, int, int]:
        scale = rgb.shape[1] / max(1, spec.width)
        item = next((s for s in spec.texts if s.name == name), None)
        if item is None:
            raise SelectError(f"{spec.key} 没有文本区 {name}")
        x, y, w, h = item.box
        return int(x * scale), int(y * scale), int(w * scale), int(h * scale)

    def _crop(self, rgb: np.ndarray[Any, Any], spec: ScreenSpec, name: str) -> np.ndarray[Any, Any]:
        x, y, w, h = self._box(spec, name, rgb)
        return rgb[y : y + h, x : x + w]

    def _click(self, x: int, y: int) -> None:
        try:
            width, height = self._client_size
            click(self.window, round(x * width / 2560), round(y * height / 1440), managed=True)
        except InputError as exc:  # pragma: no cover - 需要真窗口
            raise SelectError(f"点击失败 ({x},{y}): {exc}") from exc

    def _ocr(self, rgb: np.ndarray[Any, Any], expected: str = "") -> str:
        try:
            if expected:
                return read_region(rgb, expected=expected)
            lines = read_lines(rgb)
        except OcrUnavailable as exc:  # pragma: no cover
            raise SelectError(str(exc)) from exc
        return " ".join(text.strip() for text, *_ in lines if text.strip())

    # ---- 底部数字 ---------------------------------------------------
    def read_state(self) -> tuple[int | None, int | None]:
        return self._numbers(self.grab()[0])

    def _numbers(self, rgb: np.ndarray[Any, Any]) -> tuple[int | None, int | None]:
        hits = find_pairs(rgb, self.digits)
        if not hits:
            return None, None
        if len(hits) == 1:
            return None, hits[0].first
        left = min(hits, key=lambda hit: hit.x)
        right = max(hits, key=lambda hit: hit.x)
        slots = right.first if right.second == 4 else None
        return slots, left.first

    def button_lit(self) -> bool:
        """「构筑开始」按钮整块变蓝 = 4/4（此时数字与按钮粘连，读数不可靠）。"""

        return self._start_lit(self.grab()[0])

    @staticmethod
    def _start_lit(rgb: np.ndarray[Any, Any]) -> bool:
        x, y, w, h = BLUE_BAND
        band = rgb[y : y + h, x : x + w].astype("int16")
        if band.size == 0:
            return False
        mask = (band[..., 2] - band[..., 0] > 29) & (band[..., 2] > 78)
        return int(mask.sum()) >= BLUE_MIN

    def read_slots(self) -> tuple[int | None, int | None]:
        """读「构筑开始 N/4」；4/4 时数字粘连，用按钮蓝底兜底。"""

        slots, budget = self.read_state()
        if slots is None and self.button_lit():
            slots = 4
        return slots, budget

    # ---- 面板 -------------------------------------------------------
    def read_panel(self, names: list[str] | tuple[str, ...]) -> list[CardCandidate]:
        """OCR 卡面名字（整页多尺度 + 粘连行按卡位重切），返回卡框。"""

        rgb, spec = self.grab()
        scale = rgb.shape[1] / max(1, spec.width)
        x0, y0, x1, y1 = (int(v * scale) for v in PANEL)
        crop = rgb[y0:y1, x0:x1]
        columns = [int((COL_X0 + COL_PITCH * k - PANEL_X0) * scale) for k in range(COLUMNS)]
        found: list[CardCandidate] = []
        if japanese.enabled():
            for cx in columns:
                band = crop[:, cx:cx + round(CARD_WIDTH * scale), ::-1]
                for name, score, center in japanese.panel(band, names):
                    box = (x0 + cx, y0 + center - round(NAME_OFFSET_Y * scale),
                           round(CARD_WIDTH * scale), round(CARD_HEIGHT * scale))
                    found.append(CardCandidate(name=name, ratio=score, box=box, loose=False))
            return found
        seen: dict[tuple[str, int], int] = {}
        for factor in PANEL_SCALES:
            view = crop if factor == 1.0 else cv2.resize(crop, None, fx=factor, fy=factor)
            raw = [
                (str(text), round(bx / factor), round(by / factor), round(right / factor))
                for text, bx, by, right, _bottom in read_lines(view)
                if str(text).strip()
            ]
            raw.sort(key=lambda item: (item[2], item[1]))
            for text, bx, by, end_x in raw:
                cells: list[tuple[str, int, int]] = []
                # OCR 返回右下角坐标，先还原到原图再按卡列重切粘连的名字。
                hit = [cx for cx in columns if min(end_x, cx + CARD_WIDTH * scale) - max(bx, cx) > 15 * scale]
                if len(hit) >= 2:
                    for cx in hit:
                        left = max(0, cx)
                        right = min(crop.shape[1], cx + round(CARD_WIDTH * scale))
                        top = max(0, by - round(8 * scale))
                        bottom = min(crop.shape[0], by + round(50 * scale))
                        band = crop[top:bottom, left:right]
                        if band.size == 0:
                            continue
                        band = cv2.resize(band, None, fx=3.0, fy=3.0)
                        words = read_lines(band)
                        cell_text = "".join(word.replace(" ", "") for word, *_ in words)
                        if cell_text:
                            cells.append((cell_text, cx, by))
                else:
                    cells.append((text, hit[0] if hit else bx, by))
                for cell_text, card_x, name_y in cells:
                    name, ratio = match_name(cell_text, names)
                    loose = False
                    if not name:
                        name, ratio = loose_name(cell_text, names)
                        loose = True
                    if not name:
                        continue
                    box = (x0 + card_x, y0 + name_y - round(NAME_OFFSET_Y * scale),
                           round(CARD_WIDTH * scale), round(CARD_HEIGHT * scale))
                    key = (_compact(name), card_x)
                    candidate = CardCandidate(name=name, ratio=ratio, box=box, loose=loose)
                    if key in seen:
                        if ratio > found[seen[key]].ratio:
                            found[seen[key]] = candidate
                        continue
                    seen[key] = len(found)
                    found.append(candidate)
        return found
    def find_card(self, name: str, names: list[str] | tuple[str, ...]) -> CardCandidate:
        """在当前屏找卡（按用户要求不做翻页：优先选的高费卡都在第一屏）。"""

        for card in self.read_panel(names):
            if _compact(card.name) == _compact(name) and card.ratio >= 0.72:
                self._log(f"  找到「{card.name}」{card.center}（{card.ratio:.2f}）")
                return card
        raise SelectError(f"当前屏找不到「{name}」（未开启翻页）")

    _full_budget: int | None = None

    def start_ready(self) -> tuple[int, int] | None:
        """人数已满时直接用按钮中心，数字模糊时保留模板兜底。"""

        rgb, spec = self.grab()
        scale = rgb.shape[1] / max(1, spec.width)
        slots, budget = self._numbers(rgb)
        if slots == 4 or (slots is None and budget is not None and budget == self._full_budget):
            return round(1168 * scale), round(1308 * scale)
        if slots is not None:
            return None
        if japanese.enabled():
            if ui_matches("构筑开始", japanese.read(rgb[1278:1344, 989:1211, ::-1])):
                return 1168, 1308
            return None
        template = cv2.imread(str(START_READY), cv2.IMREAD_GRAYSCALE)
        if template is None:
            return None
        x0, y0, x1, y1 = (int(value * scale) for value in START_SEARCH)
        crop = cv2.cvtColor(rgb[y0:y1, x0:x1], cv2.COLOR_RGB2GRAY)
        if crop.shape[0] < template.shape[0] or crop.shape[1] < template.shape[1]:
            return None
        result = cv2.matchTemplate(crop, template, cv2.TM_CCOEFF_NORMED)
        _, score, _, location = cv2.minMaxLoc(result)
        if score < START_THRESHOLD:
            return None
        return (
            x0 + location[0] + template.shape[1] // 2,
            y0 + location[1] + template.shape[0] // 2,
        )

    def enter(self, *, timeout: float = PAGE_TIMEOUT) -> bool:
        """点「构筑开始」进入构筑。"""

        point = self.start_ready()
        if point is None:
            self._log("未确认选满 4 人，先不点")
            return False
        self._click(*point)
        self._log(f"点击「构筑开始」{point}")
        retry_at = active_time() + 5
        remaining = 2
        deadline = active_time() + timeout
        while active_time() < deadline:
            time.sleep(0.6)
            if self.read_slots() == (None, None):
                self._log("已离开选人界面，进入构筑")
                return True
            if remaining and active_time() >= retry_at and self.start_ready() == point:
                self._click(*point)
                remaining -= 1
                retry_at = active_time() + 5
        self._log("点了「构筑开始」但界面没变（可能还在加载）")
        return False

    def click_sinner(self, index: int) -> str:
        """点罪人编号图标，返回标题处 OCR 到的名字（含加载重试）。"""

        if not 1 <= index <= 12:
            raise SelectError(f"罪人编号必须在 1..12，收到 {index}")
        rgb, spec = self.grab()
        name = f"sinner_sign_{index}"
        sign = next((item for item in spec.signs if item.name == name), None)
        if sign is None:
            raise SelectError(f"{spec.key} 没有 {name}")
        x, y, w, h = sign.box
        expected = sinner_name(index)
        text = ""
        for _attempt in range(3):
            self._click(x + w // 2, y + h // 2)
            for _ in range(3):
                time.sleep(0.5)
                rgb, spec = self.grab()
                text = self._ocr(self._crop(rgb, spec, "sign_ocr6"), expected=expected)
                if text and _overlap(text, expected) >= 2:
                    self._log(f"  罪人标题读到「{text}」（{_overlap(text, expected)} 字符合）")
                    return text
        return text

    def selection_page(self) -> str:
        """先看右侧两排罪人按钮，不要求当前罪人与计划首选一致。"""
        rgb, spec = self.grab()
        slots, budget = self._numbers(rgb)
        if budget is None or (slots is None and not self._start_lit(rgb)):
            return ""
        rows = [0, 0]
        for sign in spec.signs:
            if not sign.name.startswith("sinner_sign_"):
                continue
            x, y, w, h = sign.box
            tile = rgb[y:y+h, x:x+w]
            if np.count_nonzero(tile.max(axis=2) > 120) >= 400:
                index = int(sign.name.rsplit("_", 1)[1])
                rows[0 if index <= 6 else 1] += 1
        if min(rows) >= 5:
            return "list"
        if max(rows) == 0:
            label = self._ocr(rgb[1250:1370, 1710:2040], expected="选择出战人格")
            if ui_matches("选择出战人格", _compact(label)):
                return "manual"
        return ""

    def ensure_list(self) -> None:
        """只在连续确认手动编队页时补点入口，防止点击列表下方的人格。"""
        manual = 0
        attempts = 0
        next_click = active_time()
        for _ in range(32):
            page = self.selection_page()
            if page == "list":
                return
            manual = manual + 1 if page == "manual" else 0
            if manual >= 2 and attempts < 3 and active_time() >= next_click:
                self._log("仍在手动编队页，补点「选择出战人格」")
                self._click(1854, 1319)
                attempts += 1
                manual = 0
                next_click = active_time() + 5
            time.sleep(0.5)
        raise SelectError("未确认选人页两排罪人按钮")

    @staticmethod
    def trash_point(rgb: np.ndarray[Any, Any]) -> tuple[int, int] | None:
        """3_2 手动编队与 4_1 选人页有各自的清空按钮，不能交叉使用。"""
        if not 2556 <= rgb.shape[1] <= 2560 or not 1438 <= rgb.shape[0] <= 1440:
            return None
        tab = rgb[60:120, 1160:1400].astype(np.int16)
        manual = np.count_nonzero(tab[..., 2] - tab[..., 0] > 30) > 4000
        x, y = (2275, 184) if manual else (1318, 340)
        band = rgb[y-30:y+30, x-53:x+53].astype(np.int16)
        red = (band[..., 0] > 48) & (band[..., 0] - band[..., 1] > 18)
        return (x, y) if np.count_nonzero(red) >= 100 else None

    def clear_team(self, attempts: int = 3) -> None:
        """只在初始编队的红色总垃圾桶可见时清空，等待读数归零。"""
        for _ in range(attempts):
            slots, _ = self.read_slots()
            if slots == 0:
                return
            rgb, _spec = self.grab()
            point = self.trash_point(rgb)
            if slots is None or point is None:
                time.sleep(0.6)
                continue
            self._log("点击队伍右上角垃圾桶，清空已有选择")
            self._click(*point)
            for _ in range(9):
                time.sleep(0.6)
                if self.read_slots()[0] == 0:
                    return
        raise SelectError("未确认队伍已清空，不继续选人")

    def pick_card(
        self,
        card: CardCandidate,
        *,
        expect_slots: int,
        expect_budget: int,
        cost: int | None = None,
    ) -> None:
        """点卡并校验「构筑开始 +1」「剩余经费 -cost」。"""

        cx, cy = card.center
        slots: int | None = None
        budget: int | None = None
        for attempt in range(3):
            if attempt:
                self._log(f"  {card.name} 人数和经费均未变化，补点第 {attempt} 次")
            self._click(cx, cy)
            unchanged = 0
            for _ in range(9):
                time.sleep(0.6)
                slots, budget = self.read_state()
                if slots is None and expect_slots == 4 and (
                        (cost and budget == expect_budget) or self.button_lit()):
                    slots = 4
                    self._log("  经费变化或按钮蓝底符合，判定 4/4")
                if (slots, budget) == (expect_slots, expect_budget):
                    break
                if cost is not None and (slots, budget) == (expect_slots-1, expect_budget+cost):
                    unchanged += 1
                else:
                    unchanged = 0
            if unchanged < 2:
                break
        self._log(f"  校验：构筑开始 {slots}/4，剩余经费 {budget}")
        if slots != expect_slots:
            raise SelectError(f"点完「{card.name}」构筑开始应为 {expect_slots}，读到 {slots}")
        if budget is None:
            raise SelectError(f"点完「{card.name}」读不到剩余经费")
        if budget != expect_budget:
            raise SelectError(f"点完「{card.name}」剩余经费应为 {expect_budget}，读到 {budget}")
        self._full_budget = budget if expect_slots == 4 else None

