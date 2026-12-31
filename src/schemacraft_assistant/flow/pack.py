"""Card-pack selection screen: read 3 front + 3 back packs, choose & refresh.

Layout is fixed at 2560x1440 (coordinates scale with frame width):
- front cards at x = 383 / 1019 / 1655, y = 302 / 297 / 294, 498x599
  * level (blue digit, top-left diamond), keyword (text),
    persona / EGO counts (white digits, bottom);
  * dual format: 人格 at rel (95,455) and E.G.O. at rel (320,455);
    single-category format: centered 人格 or E.G.O.
- back cards at x = 108 / 335 / 558, y = 1064, 198x114 (the new UI
  layout shifts this whole bottom block down by 144 px and moves the
  title ~136 px up; ``layout_shift()`` tells both variants apart)
  * level (blue digit at rel 33,21,25,39), keyword (text rel 75,15),
    labels above counts, categories inferred from blue glyphs.
- refresh buttons: c1 (479,926,321,41), c2 (1135,926,321,41), c3 (1758,932,321,41)
- refresh counter label (128,923,300,64): "刷新次数 1/1".
- "拆开卡包" button: sign_ocr_2 (2226,1285,212,74).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from . import japanese
from .labels import ui_matches

MAP_ASSETS = Path(__file__).parent / "assets" / "map"
DIGIT_ASSETS = Path(__file__).parent / "assets" / "digits"

FRONT_RECTS = ((383, 302, 498, 599), (1019, 297, 498, 599), (1655, 294, 498, 599))
BACK_RECTS = ((108, 1064, 198, 114), (335, 1064, 198, 114), (558, 1064, 198, 114))
REFRESH_BUTTONS = ((479, 926, 321, 41), (1135, 926, 321, 41), (1758, 932, 321, 41))
CONFIRM_BUTTON = (2226, 1285, 212, 74)

# 7 attribute (罪孽/状态) keywords; the rest are faction / sinner keywords.
ATTR_KEYWORDS = frozenset({"烧伤", "流血", "震颤", "破裂", "沉沦", "呼吸法", "充能"})

FRONT_LIMIT = {1: 5, 2: 6, 3: 7, 4: 8, 5: 8}


@dataclass
class Pack:
    slot: int
    back: bool
    level: int | None = None
    keyword: str = ""
    personas: int | None = None
    egos: int | None = None

    counts_known: bool = True

    def has_ego(self) -> bool:
        return (self.egos or 0) > 0

    def is_attr(self) -> bool:
        return self.keyword in ATTR_KEYWORDS

    def score(self) -> tuple[int, int, int]:
        """纯 E.G.O 包按低两级比较，实际拆包等级保持不变。"""
        penalty = 2 if self.counts_known and self.personas == 0 and self.has_ego() else 0
        return ((self.level or 0) - penalty, self.personas or 0, int(self.is_attr()))

    def priority(self, ranks: dict[str, int]) -> tuple[int, int, int, int]:
        level, n, attr = self.score()
        return level, n, ranks.get(clean_keyword(self.keyword).casefold(), -len(ranks)), attr

    def describe(self) -> str:
        if not self.counts_known:
            return f"{'后' if self.back else '前'}{self.slot}: Lv{self.level} {self.keyword} 数量未知或空位"
        ego = "无" if not self.has_ego() else str(self.egos)
        return f"{'后' if self.back else '前'}{self.slot}: Lv{self.level} {self.keyword} 人格{self.personas} EGO{ego}"


@dataclass
class PackScreen:
    fronts: list[Pack] = field(default_factory=list)
    backs: list[Pack] = field(default_factory=list)
    refresh_left: int | None = None
    refresh_total: int | None = None
    layout_shift: int = 0

    def best(self, order: list[str] | None = None) -> Pack | None:
        eligible = [p for p in self.fronts if p.counts_known and p.level]
        ranks = {clean_keyword(name).casefold(): -i for i, name in enumerate(order or [])}
        return max(eligible, key=lambda p: p.priority(ranks)) if eligible else None

    def front_max_level(self) -> int:
        return max((p.level or 0) for p in self.fronts)

    def back_max_level(self) -> int:
        return max((p.level or 0) for p in self.backs)


# ---------------------------------------------------------------- digit reading

_DIGIT_TEMPLATES: dict[int, list[np.ndarray[Any, Any]]] | None = None


def _load_digit_templates() -> dict[int, list[np.ndarray[Any, Any]]]:
    global _DIGIT_TEMPLATES
    if _DIGIT_TEMPLATES is not None:
        return _DIGIT_TEMPLATES
    out: dict[int, list[np.ndarray[Any, Any]]] = {}
    sources: list[tuple[int, Path]] = []
    for p in sorted(MAP_ASSETS.glob("*.png")):
        stem = p.stem
        digit: int | None = None
        if stem.startswith("throws_") and stem[7:].isdigit():
            digit = int(stem[7:])
        elif stem.startswith("dice_") and stem[5:].isdigit():
            digit = int(stem[5:])
        elif stem == "extra_1":
            digit = 1
        if digit is not None:
            sources.append((digit, p))
    sources.extend((int(p.stem), p) for p in sorted(DIGIT_ASSETS.glob("*.png")) if p.stem.isdigit())
    for digit, p in sources:
        img = cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_GRAYSCALE)
        if img is None:
            continue
        _, binary = cv2.threshold(img, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        small = cv2.resize(binary, (32, 48), interpolation=cv2.INTER_NEAREST) > 0
        out.setdefault(digit, []).append(small)
    _DIGIT_TEMPLATES = out
    return out


def _match_digit(glyph: np.ndarray[Any, Any]) -> tuple[int | None, float]:
    best_d: int | None = None
    best_s = 0.0
    for digit, templates in _load_digit_templates().items():
        for t in templates:
            union = int(np.logical_or(glyph, t).sum())
            if union == 0:
                continue
            s = float(np.logical_and(glyph, t).sum()) / union
            if s > best_s:
                best_s, best_d = s, digit
    return best_d, best_s


LAYOUT_SHIFT_NEW = 144


def layout_shift(bgr: Any) -> int:
    """Return 0 for the original pack layout, 144 for the shifted one.

    The blue "刷新次数 x/y" counter lives at y=932 in the old layout and at
    y=1076 in the new one.  Counting saturated blue pixels is cheaper and
    more reliable than OCR here and also works when a custom reader is
    injected by tests.
    """
    scale = bgr.shape[1] / 2560
    counts: list[int] = []
    for shift in (0, LAYOUT_SHIFT_NEW):
        crop = _crop(bgr, (230, 932 + shift, 102, 49), scale)
        if crop.size == 0:
            counts.append(0)
            continue
        data = crop.astype(np.int16)
        blue, green, red = data[:, :, 0], data[:, :, 1], data[:, :, 2]
        counts.append(int(((blue > 150) & (blue - np.maximum(green, red) > 30)).sum()))
    return LAYOUT_SHIFT_NEW if counts[1] > counts[0] else 0


def on_pack_page(bgr: Any) -> bool:
    """只读固定文字，避开刷新计数和按钮悬停造成的干扰。两种纵向布局都认。"""
    from . import clearance, rewardpick

    scale = bgr.shape[1] / 2560
    labels = (
        rewardpick._ocr_any(_crop(bgr, (128, 937, 110, 38), scale), expected="刷新次数"),
        rewardpick._ocr_any(_crop(bgr, (128, 937 + LAYOUT_SHIFT_NEW, 110, 38), scale), expected="刷新次数"),
    )
    if not any(ui_matches("刷新", label) for label in labels):
        return False
    button = clearance.read_button(_crop(bgr, CONFIRM_BUTTON, scale), "拆开卡包")
    if ui_matches("拆开卡包", button):
        return True
    for rect in ((80, 166, 650, 110), (80, 30, 700, 150)):
        title = rewardpick._ocr_any(_crop(bgr, rect, scale), expected="卡包选择")
        if ui_matches("卡包选择", title):
            return True
    return False


def _crop(bgr: np.ndarray[Any, Any], rect: tuple[int, int, int, int], scale: float) -> np.ndarray[Any, Any]:
    x, y, w, h = rect
    x, y, w, h = (round(v * scale) for v in (x, y, w, h))
    return bgr[max(0, y):y + h, max(0, x):x + w]


def _glyph_from_mask(mask: np.ndarray[Any, Any]) -> np.ndarray[Any, Any] | None:
    """Largest bright component -> 32x48 glyph (noise blobs must not inflate bbox)."""
    n, labels, stats, _cent = cv2.connectedComponentsWithStats(  # type: ignore[call-overload]
        (mask > 0).astype(np.uint8), 8
    )
    best: tuple[int, int, int, int, int, int] | None = None
    for k in range(1, n):
        x0, y0, w0, h0, area = (int(v) for v in stats[k])
        if area < 15:
            continue
        if best is None or area > best[0]:
            best = (area, x0, y0, w0, h0, k)
    if best is None:
        return None
    _area, x0, y0, w0, h0, k = best
    sub = (labels[y0:y0 + h0, x0:x0 + w0] == k).astype(np.uint8) * 255
    out: np.ndarray[Any, Any] = cv2.resize(sub, (32, 48), interpolation=cv2.INTER_NEAREST) > 0
    return out


def _blue_digit(bgr: np.ndarray[Any, Any], rect: tuple[int, int, int, int], scale: float) -> tuple[int | None, float]:
    crop = _crop(bgr, rect, scale)
    if crop.size == 0:
        return None, 0.0
    b, g, r = (crop[:, :, i].astype(np.int32) for i in range(3))
    depth = b - np.maximum(g, r)
    best: tuple[int | None, float] = (None, 0.0)
    for contrast, brightness in ((30, 90), (20, 72)):
        mask = ((depth > contrast) & (b > brightness)).astype(np.uint8) * 255
        if contrast == 20 and (mask > 0).mean() > 0.65:
            continue
        glyph = _glyph_from_mask(mask)
        if glyph is not None:
            digit, score = _match_digit(glyph)
            if score > best[1]:
                best = digit, score
            if score >= DIGIT_THRESHOLD:
                break
    return best


def _lit_level(crop: np.ndarray[Any, Any]) -> tuple[int | None, float]:
    """高等级包有蓝色光晕，按字芯亮度分离笔画，避免整块背景匹配成 3。"""
    if not crop.size:
        return None, 0.0
    blue, green, red = cv2.split(crop.astype(np.int16))
    tint = blue - red > 10
    peak = np.percentile(green[tint].astype(np.float64), 95) if tint.any() else 0
    if peak < 90:
        return None, 0.0
    glyph = _glyph_from_mask(tint & (green >= peak * 0.8))
    if glyph is None or glyph.mean() > 0.86:
        return None, 0.0
    digit, score = _match_digit(glyph)
    return (digit, score) if digit in (3, 4, 5, 6) and score >= 0.80 else (None, 0.0)


def reward_level(frame: Any) -> tuple[int | None, float]:
    """拆包页菱形底纹也偏蓝，按亮度分离浅色数字，再与原蓝色掩膜择优。"""
    from . import rewardpick as rp

    rect = rp.SIGN_BOXES["pack_level"]
    scale = frame.shape[1] / 2560
    crop = _crop(frame, rect, scale)
    if not crop.size:
        return None, 0.0
    green = crop[:, :, 1]
    # 整块底纹如果都满足蓝色阈值，会像实心的数字 1，不能参与比较。
    blue = crop[:, :, 0].astype(np.int16)
    coverage = ((blue - np.maximum(green, crop[:, :, 2]) > 30) & (blue > 90)).mean()
    best = _blue_digit(frame, rect, scale) if coverage < 0.65 else (None, 0.0)
    if int(green.max()) - int(green.min()) < 45:
        return best
    _, mask = cv2.threshold(green, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    _, _, w, h = cv2.boundingRect(mask)
    if not (0.60 <= h / crop.shape[0] <= 0.93 and 0.16 <= w / crop.shape[1] <= 0.80):
        return best
    glyph = _glyph_from_mask(mask)
    if glyph is not None:
        level, score = _match_digit(glyph)
        if level in (1, 2, 3, 4, 5, 6) and score > best[1]:
            return level, score
    return best


DIGIT_THRESHOLD = 0.55


def _as_digit(d: int | None, s: float, allow_six_guess: bool = False) -> int | None:
    if d is not None and s >= DIGIT_THRESHOLD:
        return d
    return None


# Independent label search bands and number bands in client coordinates.
# Each row uses the three card x anchors. The back row can have a single
# label at the left, even when the front row uses centered single labels.
FRONT_LABEL = (66, 757, 384, 59)
FRONT_COUNT = (66, 816, 384, 79)
BACK_LABEL = (71, 1121, 112, 25)
BACK_COUNT = (71, 1145, 112, 32)
PACK_COUNTER = (230, 932, 102, 49)
REWARD_COUNTER = (565, 1119, 140, 59)
PACK_ASSETS = DIGIT_ASSETS.parent / "pack"


@cache
def _asset(name: str) -> np.ndarray[Any, Any]:
    data = np.fromfile(str(PACK_ASSETS / f"{name}.png"), np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)
    if img is None:
        raise ValueError(f"无效模板 {name}")
    return img


def _band(bgr: Any, x: int, rect: tuple[int, int, int, int]) -> Any:
    dx, y, w, h = rect
    crop = _crop(bgr, (x + dx, y, w, h), bgr.shape[1] / 2560)
    return cv2.resize(crop, (w, h)) if crop.size else None


def read_counts(bgr: Any, x: int, *, back: bool, shift: int = 0) -> tuple[int | None, int | None]:
    """(personas, egos). Zero means absent, None means incomplete/empty."""
    dx, y, w, h = BACK_LABEL if back else FRONT_LABEL
    label = _band(bgr, x, (dx, y + shift, w, h))
    dx, y, w, h = BACK_COUNT if back else FRONT_COUNT
    nums = _band(bgr, x, (dx, y + shift, w, h))
    if label is None or nums is None:
        return None, None
    blue, green, _ = cv2.split(label.astype(np.int16))
    mask = ((blue > 72) & (blue - green > 17)).astype(np.uint8) * 255
    row = "back" if back else "front"
    hits: list[tuple[int, int]] = []
    for index, kind in enumerate(("persona", "ego")):
        tpl = _asset(f"{row}_{kind}")
        _, score, _, loc = cv2.minMaxLoc(cv2.matchTemplate(mask, tpl, cv2.TM_CCOEFF_NORMED))
        if score >= 0.56:
            hits.append((loc[0] + tpl.shape[1] // 2, index))
    # A missing second label must never turn a dual card into a single.
    if not hits or (len(hits) == 1 and not back and abs(hits[0][0] - 195) > 48):
        return None, None
    if len(hits) == 2 and hits[1][0] - hits[0][0] < (38 if back else 155):
        return None, None
    white = (cv2.cvtColor(nums, cv2.COLOR_BGR2GRAY) > 150).astype(np.uint8)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(white)
    counts = [0, 0]
    for k in range(1, n):
        left, top, w, h, _area = map(int, stats[k])
        if h < (19 if back else 40) or w < (4 if back else 8):
            continue
        center = left + w // 2
        matches = [i for anchor, i in hits if abs(center - anchor - (0 if back else 23)) < (18 if back else 32)]
        if len(matches) != 1 or counts[matches[0]]:
            return None, None
        part = labels[top:top+h, left:left+w] == k
        glyph = cv2.resize(part.astype(np.uint8), (32, 48), interpolation=cv2.INTER_NEAREST)
        digit, score = _match_digit(glyph > 0)
        if digit not in (1, 2, 3) or score < DIGIT_THRESHOLD:
            return None, None
        counts[matches[0]] = digit
    if any(not counts[i] for _, i in hits):
        return None, None
    return counts[0], counts[1]


def match_counter_digit(glyph: np.ndarray[Any, Any]) -> tuple[int | None, float]:
    digit, score = _match_digit(glyph)
    for d, template in ((7, _asset("7") > 0), (8, _asset("8") > 0), (8, _asset("8_small") > 0),
                        (9, _asset("9") > 0)):
        iou = float((glyph & template).sum() / (glyph | template).sum())
        if iou > score:
            digit, score = d, iou
    return digit, score


def read_counter(bgr: Any, rect: tuple[int, int, int, int], reader: Any = None) -> tuple[int | None, int | None]:
    """Read blue remaining/total. Keep 7–9 separate from the cost alphabet."""
    crop = _band(bgr, 0, rect)
    if crop is None:
        return None, None
    for threshold in (195, 175, 155):
        mask = (crop[:, :, 0] > threshold).astype(np.uint8)
        n, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
        parts = sorted((tuple(map(int, stats[k][:4])), k) for k in range(1, n) if stats[k, 3] >= 22)
        text = ""
        for (x, y, w, h), k in parts:
            part = labels[y:y+h, x:x+w] == k
            # Slash descends below the baseline and slopes to the left.
            if (h > w and part[-4:, :w//2].any() and part[:4, w//2:].any()
                    and part.mean() < 0.46 and h == max(box[3] for box, _ in parts)):
                text += "/"
                continue
            glyph = cv2.resize(part.astype(np.uint8), (32, 48), interpolation=cv2.INTER_NEAREST) > 0
            digit, score = match_counter_digit(glyph)
            if score < 0.68 or digit is None:
                text = ""
                break
            text += str(digit)
        if re.fullmatch(r"[0-9]+/[0-9]+", text):
            left, total = map(int, text.split("/"))
            if left <= total:
                return left, total
    if reader is not None:
        raw = _read_ocr(reader, bgr, rect, bgr.shape[1] / 2560)
        if re.fullmatch(r"[0-9]+/[0-9]+", raw):
            left, total = map(int, raw.split("/"))
            if left <= total:
                return left, total
    return None, None


_KEYWORD_JUNK = re.compile(r"[^0-9A-Za-zし\u4e00-\u9fff]+")


def clean_keyword(text: str) -> str:
    t = _KEYWORD_JUNK.sub("", text)
    # OCR often prefixes a leading 一/工/丨
    t = t.strip("一丨工")
    if t[:1].islower() and len(t) > 1 and t[1:2].isupper():
        t = t[0].upper() + t[1:]
    if t.endswith("协会") and ui_matches("Seven", t[:-2]):
        t = "Seven协会"
    if t == "血":
        t = "流血"
    if t == "燃烧":
        t = "烧伤"
    # 小字号标签 OCR 会把「震颤」认成「宸号人 / 震号人」。
    if t in {"宸号人", "震号人", "振号人", "宸号", "震号", "振号"}:
        t = "震颤"
    return t


def _read_ocr(
    reader: Any,
    bgr: np.ndarray[Any, Any],
    rect: tuple[int, int, int, int],
    scale: float,
    expected: str = "",
) -> str:
    crop = _crop(bgr, rect, scale)
    if crop.size == 0:
        return ""
    if japanese.enabled() and rect[2:] in ((320, 76), (120, 45)):
        return japanese.keyword(crop)
    rgb = cv2.cvtColor(crop, cv2.COLOR_BGR2RGB)
    try:
        return str(reader(rgb, expected=expected)).replace(" ", "")
    except TypeError:
        try:
            return str(reader(rgb)).replace(" ", "")
        except Exception:
            return ""


def read_pack_screen(
    bgr: np.ndarray[Any, Any],
    *,
    reader: Any | None = None,
) -> PackScreen:
    """Read the pack selection screen from a BGR frame.

    ``reader`` should accept ``(rgb_crop, expected=...)`` and return text
    (``flow.ocr.read_region``).  Coordinates are fixed at 2560 wide.
    """
    _h, w = bgr.shape[:2]
    scale = w / 2560.0
    if reader is None:
        from .ocr import read_region

        reader = read_region

    shift = layout_shift(bgr)
    screen = PackScreen(layout_shift=shift)
    for idx, (cx, cy, _cw, _ch) in enumerate(FRONT_RECTS, start=1):
        level, ls = _blue_digit(bgr, (cx + 46, cy + 27, 51, 71), scale)
        # 选中卡包会上移，蓝色光效也会与数字相连。单独匹配亮色字形。
        bright = _crop(bgr, (cx + 43, cy + 10, 64, 94), scale)
        lit, score = _lit_level(bright)
        if lit is not None:
            level, ls = lit, score
        elif bright.size:
            blue, green, red = cv2.split(bright.astype(np.int16))
            glyph = _glyph_from_mask((blue > 155) & (green > 75) & (blue - red > 20))
            if glyph is not None:
                digit, confidence = _match_digit(glyph)
                if digit in (1, 2, 3, 4, 5, 6) and confidence >= 0.80:
                    level, ls = digit, confidence
        keyword = clean_keyword(_read_ocr(reader, bgr, (cx + 137, cy + 25, 320, 76), scale))
        per_d, ego_d = read_counts(bgr, cx, back=False)
        pack = Pack(idx, False, _as_digit(level, ls), keyword, per_d, ego_d, per_d is not None)
        screen.fronts.append(pack)

    for idx, (bx, by, _bw, _bh) in enumerate(BACK_RECTS, start=1):
        rect = (bx + 33, by + 21 + shift, 25, 39)
        level, ls = _lit_level(_crop(bgr, rect, scale))
        if level is None:
            level, ls = _blue_digit(bgr, rect, scale)
        keyword = clean_keyword(_read_ocr(reader, bgr, (bx + 70, by + 12 + shift, 120, 45), scale))
        per_d, ego_d = read_counts(bgr, bx, back=True, shift=shift)
        screen.backs.append(Pack(idx, True, _as_digit(level, ls), keyword, per_d, ego_d, per_d is not None))

    screen.refresh_left, screen.refresh_total = read_counter(bgr, (230, 932 + shift, 102, 49), reader)
    return screen


# ---------------------------------------------------------------- strategy

def can_refresh(plane: int, level: int, left: int | None, total: int | None, *, boss: bool = False) -> bool:
    """包外与包内共用余额。首领奖励按已通关阶段处理。"""
    if not (1 <= plane <= 5 and 3 <= level <= 6 and left and total and 0 < left <= total):
        return False
    if level == 3:
        return left > 15
    if plane < 4 and not boss:
        return False
    reserve = 5 if plane == 4 and not boss and level < 6 else 0
    return left > reserve


def refresh_plan(
    screen: PackScreen, plane: int, already_refreshed: set[int] | None = None,
    order: list[str] | None = None, *, boss: bool = False,
) -> list[int]:
    """只追比现有最佳包更好的后排目标。保护前排最佳包，每次只执行第一步。"""
    best = screen.best(order)
    if not best or not best.level:
        return []
    ranks = {clean_keyword(k).casefold(): -i for i, k in enumerate(order or [])}

    def quality(p: Pack) -> tuple[int, int, int, int]:
        return p.priority(ranks)

    # 3 级的余额例外仅用于包内；外层只追 4 级及以上的人格包。
    targets = [p for p in screen.backs if p.counts_known and p.level and p.level >= 4 and p.personas
               and (p.level > best.score()[0] or (p.level == best.score()[0] and
                    (not best.personas or (p.level > 4 and p.personas > best.personas)
                     or (order and quality(p) > quality(best)))))]
    if not targets or not can_refresh(plane, max(p.level or 0 for p in targets),
                                      screen.refresh_left, screen.refresh_total, boss=boss):
        return []
    # 刷新替换的是卡包，槽位本身可重复使用。旧调用方传入的历史槽位不参与排名。
    return [p.slot for p in sorted(screen.fronts, key=quality)
            if p.counts_known and p.level and p.slot != best.slot]


def pick_pack(screen: PackScreen, order: list[str] | None = None) -> Pack | None:
    return screen.best(order)


def parse_refresh_counter(text: str) -> tuple[int, int] | None:
    compact = "".join(text.split())
    m = re.search(r"(\d+)/(\d+)", compact)
    if not m:
        return None
    return int(m.group(1)), int(m.group(2))


# ---------------------------------------------------------------- live flow


def pack_center(slot: int) -> tuple[int, int]:
    x, y, w, h = FRONT_RECTS[slot - 1]
    return x + w // 2, y + h // 2


def refresh_center(slot: int) -> tuple[int, int]:
    x, y, w, h = REFRESH_BUTTONS[slot - 1]
    return x + w // 2, y + h // 2


def button_center() -> tuple[int, int]:
    x, y, w, h = CONFIRM_BUTTON
    return x + w // 2, y + h // 2


def identify_drawn_back(new_front: Pack, old_backs: list[Pack]) -> int | None:
    """Return the back slot that moved up to the front (match level + keyword)."""
    for b in old_backs:
        if b.level is None:
            continue
        if b.level == new_front.level and b.keyword and b.keyword == new_front.keyword:
            return b.slot
    for b in old_backs:
        if (
            b.level is not None
            and b.level == new_front.level
            and new_front.keyword
            and (new_front.keyword in b.keyword or b.keyword in new_front.keyword)
        ):
            return b.slot
    return None


def describe_screen(screen: PackScreen, order: list[str] | None = None) -> list[str]:
    lines = [f"刷新次数 {screen.refresh_left}/{screen.refresh_total}"]
    lines.extend(p.describe() for p in screen.fronts)
    lines.extend(p.describe() for p in screen.backs)
    best = screen.best(order)
    if best is not None:
        lines.append(f"选择: {best.describe()}")
    return lines


def reward_ready(frame: Any) -> bool:
    """拆包后核对内容页文字和左上等级，过渡黑屏不算成功。"""
    from . import rewardpick as rp

    if frame is None or not frame.size:
        return False
    scale = frame.shape[1] / 2560
    level, score = reward_level(frame)
    return (bool(level) and score >= 0.70
            and ui_matches("刷新", rp._ocr_any(_crop(frame, rp.SIGN_BOXES["refresh_probability"], scale)))
            and ui_matches("确定", rp._ocr_any(_crop(frame, rp.SIGN_BOXES["confirm"], scale))))


def _wait_for_pack_update(grab: Any, check: Any, sleep: Any, log: Any, target: str) -> bool:
    from ..capture.recovery import active_time

    started = active_time()
    notice = 2.0
    while True:
        sleep(0.5)
        frame = grab()
        if frame is not None and check(frame):
            return True
        elapsed = active_time() - started
        if elapsed >= 60:
            log(f"等待{target}超时，停止并保留现场")
            return False
        if elapsed >= notice:
            log(f"等待{target}，已等待 {elapsed:.0f} 秒")
            notice = elapsed + 10


def run_pack_flow(
    grab_bgr: Any,
    click_xy: Any,
    *,
    plane: int,
    sleep: Any,
    log: Any,
    dry_run: bool = False,
    max_refresh: int = 3,
    boss: bool = False,
    order: list[str] | None = None,
    still_on_page: Any | None = None,
) -> dict[str, Any]:
    """Read the pack screen, optionally refresh, pick the best card and click it.

    Returns a dict describing what happened.  ``click_xy`` / ``sleep`` are
    injected so the flow can be tested without a game window.
    """
    frame = grab_bgr()
    screen = read_pack_screen(frame)
    for line in describe_screen(screen, order):
        log(line)
    refreshed: list[int] = []
    drawn: dict[int, int | None] = {}
    while len(refreshed) < max_refresh and not dry_run:
        plan = refresh_plan(screen, plane, order=order, boss=boss)
        if not plan:
            break
        slot = plan[0]
        old_backs = list(screen.backs)
        previous = screen.refresh_left
        x, y = refresh_center(slot)
        log(f"刷新前排第 {slot} 个卡包 → ({x},{y})")
        click_xy(x, y)

        def refreshed_once(image: Any, previous: int | None = previous, slot: int = slot) -> bool:
            nonlocal screen
            if previous is None or (still_on_page and not still_on_page(image)):
                return False
            candidate = read_pack_screen(image)
            if candidate.refresh_left != previous - 1 or len(candidate.fronts) < slot:
                return False
            if not candidate.fronts[slot - 1].level or not candidate.fronts[slot - 1].counts_known:
                return False
            screen = candidate
            return True

        sleep(0.5)
        if not _wait_for_pack_update(grab_bgr, refreshed_once, sleep, log, "刷新次数减少 1"):
            return {"ok": False, "refreshed": refreshed, "picked": None}
        refreshed.append(slot)
        new_front = screen.fronts[slot - 1]
        drawn[slot] = identify_drawn_back(new_front, old_backs)
        log(f"刷新后: {new_front.describe()}（来自后排 {drawn[slot]}）")
        for line in describe_screen(screen, order):
            log(line)
        if (new_front.level or 0) >= 4:
            log("已刷出高等级卡包，重新比较前后排")
    best = screen.best(order)
    if best is None:
        log("没有可选的卡包")
        return {"ok": False, "screen": screen, "picked": None, "refreshed": refreshed, "drawn": drawn}
    log(f"选择前排第 {best.slot} 个卡包: {best.describe()}")
    if dry_run:
        return {"ok": True, "screen": screen, "picked": best, "refreshed": refreshed, "drawn": drawn, "dry_run": True}
    x, y = pack_center(best.slot)
    log(f"点击卡包 ({x},{y})")
    click_xy(x, y)
    sleep(0.6)
    bx, by = button_center()
    log(f"点击「拆开卡包」 ({bx},{by})")
    click_xy(bx, by)
    log("已提交拆包，等待卡包内容页")
    from ..capture.recovery import active_time
    from .session import connecting

    retry_at = active_time() + 5
    reselect = False

    def opened(frame: Any) -> bool:
        nonlocal retry_at, reselect
        if reward_ready(frame):
            return True
        if active_time() >= retry_at and not connecting(frame) and on_pack_page(frame):
            if reselect:
                log("仍在选包页，重新点击目标卡包")
                click_xy(x, y)
            else:
                log("仍在选包页，重试拆开卡包")
                click_xy(bx, by)
            reselect = not reselect
            retry_at = active_time() + 5
        return False

    ready = _wait_for_pack_update(grab_bgr, opened, sleep, log, "卡包内容页")
    if ready:
        log("已核对卡包内容页和等级")
    return {"ok": ready, "screen": screen, "picked": best, "refreshed": refreshed, "drawn": drawn}

