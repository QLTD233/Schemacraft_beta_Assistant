"""卡包内容（拆开卡包后的奖励选择）页：读卡、切换人格/残片与 EGO/残片。

模板根：``flow/assets/scenarios/奖励获取相关/卡包内容``。
布局（2560×1440，按宽度缩放）：

* ``1sinner1ego``：3 张人格卡（x=442/781/1108, y=351, 339×731）
  + 2 张 EGO 卡（x=1477/1818, y=351, 339×731），选 1 人格 + 1 EGO；
* ``2sinner``：5 张人格卡（x=472/805/1139/1472/1806, y=350, 321×729），
  选 2 人格（``3sinner`` 暂未标注模板）。

子框取 ``card_s1``（339×731）和 ``sp_ego/card_e1``（317×733）的相对位置，
按实际父框大小等比缩放。

页面判定：``sign_ocr_1`` =「刷新概率」，``sign_ocr_2`` =「确定」。
``sign_ocr_3`` 的蓝字数字是卡包等级；``sp_ocr_1`` 是底部“所选项目”的说明文字
（单击卡面后会出现“编入X / 替换X的人格 / 装备X的E.G.O …”）。
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from functools import lru_cache
from typing import Any

import cv2
import numpy as np

from ..app import paths
from ..app.options import EgoChoice, IdentityChoice, load_choices, load_egos
from . import japanese, pack
from .labels import label_key, normalize_ego, ui_matches
from .ocr import read_region

# --- 固定框（2560 基准） -------------------------------------------------

SIGN_BOXES: dict[str, tuple[int, int, int, int]] = {
    "refresh_probability": (211, 1130, 120, 40),
    "confirm": (2187, 1290, 115, 64),
    "pack_level": (145, 85, 48, 73),
    "selected_text": (262, 1190, 431, 55),
}

IDENTITY_REF = (339, 731)
EGO_REF = (317, 733)

# 相对 card_s1 的子框（像素，以 339×731 为基准）
IDENTITY_REL: dict[str, tuple[int, int, int, int]] = {
    "label": (0, 0, 190, 55),          # 编队 / 替换人格（顶栏左）
    "shard": (140, 10, 192, 44),       # 残片 / 泛用残片 +N（顶栏右）
    "name": (26, 454, 290, 81),        # SEASON + 白色人格名
    "level": (195, 537, 58, 41),       # 同步 + 黄色罗马数字竖条
    "cost": (272, 97, 34, 42),         # 菱形 cost 数字
    "refresh": (58, 682, 238, 36),     # 刷新按钮
}

# --- 六套卡包布局（2560×1440 基准） ---------------------------------------
IDENTITY_RECTS_1S2E: tuple[tuple[int, int, int, int], ...] = (
    (121, 350, 310, 723),
    (462, 350, 310, 723),
)
EGO_RECTS_1S2E: tuple[tuple[int, int, int, int], ...] = (
    (829, 350, 310, 723),
    (1162, 350, 310, 723),
    (1494, 350, 310, 723),
    (1830, 350, 310, 723),
    (2160, 350, 310, 723),
)
EGO_RECTS_2E: tuple[tuple[int, int, int, int], ...] = (
    (463, 350, 324, 721),
    (800, 353, 324, 721),
    (1132, 353, 324, 721),
    (1469, 353, 324, 721),
    (1801, 353, 324, 721),
)
IDENTITY_RECTS_2S1E: tuple[tuple[int, int, int, int], ...] = (
    (121, 352, 313, 729),
    (455, 352, 313, 729),
    (790, 352, 313, 729),
    (1124, 352, 313, 729),
    (1457, 352, 313, 729),
)
EGO_RECTS_2S1E: tuple[tuple[int, int, int, int], ...] = (
    (1827, 352, 313, 729),
    (2160, 352, 313, 729),
)
IDENTITY_RECTS_3S: tuple[tuple[int, int, int, int], ...] = (
    (137, 348, 324, 729),
    (469, 348, 324, 729),
    (801, 348, 324, 729),
    (1133, 348, 324, 729),
    (1465, 348, 324, 729),
    (1802, 348, 324, 729),
    (2143, 348, 324, 729),
)

# 相对 sp_ego/card_e1 的子框（317×733）
EGO_REL: dict[str, tuple[int, int, int, int]] = {
    "replace": (28, 18, 117, 37),      # 替换E.G.O
    "shard": (169, 18, 117, 37),       # E.G.O残片+N
    "rarity": (193, 90, 116, 42),      # ZAYIN / TETH / HE / WAW
    "name": (14, 465, 288, 112),       # SEASON + 白色 EGO 名
    "refresh": (40, 682, 245, 41),     # 刷新
}

IDENTITY_RECTS_1S1E: tuple[tuple[int, int, int, int], ...] = (
    (442, 351, 339, 731),
    (781, 351, 339, 731),
    (1108, 351, 339, 731),
)
EGO_RECTS_1S1E: tuple[tuple[int, int, int, int], ...] = (
    (1477, 351, 339, 731),
    (1818, 351, 339, 731),
)
IDENTITY_RECTS_2S: tuple[tuple[int, int, int, int], ...] = (
    (472, 350, 321, 729),
    (805, 350, 321, 729),
    (1139, 350, 321, 729),
    (1472, 350, 321, 729),
    (1806, 350, 321, 729),
)

RARITIES = ("zayin", "teth", "he", "waw")
_RARITY_OCR_HINT = {
    "ZAYIN": ("ZAYIN", "ZAYlN", "ZAY1N"),
    "TETH": ("TETH", "IETH", "TETI"),
    "HE": ("HE",),
    "WAW": ("WAW",),
}
_PUNCT = re.compile(r"[\s·．.,，。:：;；!！?？、\-_—…()（）\[\]【】\"'“”‘’]+")
_CJK_ALNUM = re.compile(r"[^0-9A-Za-z\u4e00-\u9fff]+")


@dataclass(frozen=True)
class RewardLayout:
    name: str
    required_identity: int
    required_ego: int
    identity_rects: tuple[tuple[int, int, int, int], ...]
    ego_rects: tuple[tuple[int, int, int, int], ...] = ()


LAYOUTS: dict[str, RewardLayout] = {
    "1sinner1ego": RewardLayout("1sinner1ego", 1, 1, IDENTITY_RECTS_1S1E, EGO_RECTS_1S1E),
    "1sinner2ego": RewardLayout("1sinner2ego", 1, 2, IDENTITY_RECTS_1S2E, EGO_RECTS_1S2E),
    "2ego": RewardLayout("2ego", 0, 2, (), EGO_RECTS_2E),
    "2sinner": RewardLayout("2sinner", 2, 0, IDENTITY_RECTS_2S, ()),
    "2sinner1ego": RewardLayout("2sinner1ego", 2, 1, IDENTITY_RECTS_2S1E, EGO_RECTS_2S1E),
    "3sinner": RewardLayout("3sinner", 3, 0, IDENTITY_RECTS_3S, ()),
}

# (可选人格数, 可选 EGO 数) → 布局名。3ego 等未标注入的布局直接返回 None。
_LAYOUT_BY_COUNTS: dict[tuple[int, int], str] = {
    (1, 1): "1sinner1ego",
    (1, 2): "1sinner2ego",
    (0, 2): "2ego",
    (2, 0): "2sinner",
    (2, 1): "2sinner1ego",
    (3, 0): "3sinner",
}


def layout_for(identities: int | None, egos: int | None) -> RewardLayout | None:
    """按前一步卡包数量选布局；未录入的（如 3ego）返回 None。"""

    name = _LAYOUT_BY_COUNTS.get((int(identities or 0), int(egos or 0)))
    return LAYOUTS.get(name) if name else None


# --- 小工具 ---------------------------------------------------------------

def _scale_rect(rect: tuple[int, int, int, int], scale: float) -> tuple[int, int, int, int]:
    return tuple(round(v * scale) for v in rect)  # type: ignore[return-value]


def _crop(bgr: np.ndarray[Any, Any], rect: tuple[int, int, int, int]) -> np.ndarray[Any, Any]:
    x, y, w, h = japanese.box(rect)
    return bgr[max(0, y):y + max(0, h), max(0, x):x + max(0, w)]


def _sub_rect(
    card: tuple[int, int, int, int],
    rel: tuple[int, int, int, int],
    ref: tuple[int, int],
) -> tuple[int, int, int, int]:
    """把参考框（ref_w, ref_h）里的相对框缩放到实际卡框。"""

    x, y, w, h = card
    rx, ry, rw, rh = rel
    rw0, rh0 = ref
    sx, sy = w / rw0, h / rh0
    return (
        x + round(rx * sx),
        y + round(ry * sy),
        max(1, round(rw * sx)),
        max(1, round(rh * sy)),
    )


def _call_reader(
    reader: Any,
    rgb: np.ndarray[Any, Any],
    expected: str = "",
) -> str:
    if reader is None:
        reader = read_region
    try:
        text = reader(rgb, expected=expected)
    except TypeError:
        text = reader(rgb)
    return "".join(str(text).split())


def _gray_rgb(mask: np.ndarray[Any, Any]) -> np.ndarray[Any, Any]:
    return cv2.cvtColor(mask.astype(np.uint8), cv2.COLOR_GRAY2RGB)


def _bright_mask(
    crop_bgr: np.ndarray[Any, Any],
    *,
    base: int = 95,
    frac: float = 0.72,
    sat_max: int = 110,
) -> np.ndarray[Any, Any]:
    """白字掩膜：用 HSV 的 V/S，对暗化（不可选）的卡也适用。"""

    if crop_bgr.size == 0:
        return np.zeros((1, 1), np.uint8)
    hsv = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2HSV)
    v = hsv[:, :, 2].astype(np.int32)
    s = hsv[:, :, 1].astype(np.int32)
    th = max(base, int(v.max() * frac))
    return ((v > th) & (s < sat_max)).astype(np.uint8) * 255


def _white_rgb(crop_bgr: np.ndarray[Any, Any]) -> np.ndarray[Any, Any]:
    """更严格的白色文字掩膜（高亮且低饱和），用于明亮卡面的名称。"""

    if crop_bgr.size == 0:
        return np.zeros((1, 1, 3), np.uint8)
    b, g, r = (crop_bgr[:, :, i].astype(np.int32) for i in range(3))
    mn = np.minimum(np.minimum(b, g), r)
    mx = np.maximum(np.maximum(b, g), r)
    m = ((mn > 125) & (mx - mn < 95)).astype(np.uint8) * 255
    return _gray_rgb(m)


def _lexicon_best(text: str, names: Sequence[str] | None) -> float:
    """OCR 文本与名册名称词典的最高相似度（词典纠错兜底用）。"""

    if not names:
        return 0.0
    compact = _compact(text)
    if not compact:
        return 0.0
    best = 0.0
    for name in names:
        score = _similarity(compact, name)
        if score > best:
            best = score
    return best


def _choose_name_candidate(candidates: Sequence[str], lexicon: Sequence[str] | None = None) -> str:
    """从多套掩膜的 OCR 结果里挑最可信的一条。

    有词典时按“与名册名称的最高相似度”选（不再选最长文本——失败掩膜往往
    会多出噪声字符）；没有词典时退回按有效字数最长选。
    """

    best_text = ""
    best_key: tuple[float, int] = (-1.0, -1)
    for raw in candidates:
        compact = _compact(raw)
        if not compact:
            continue
        core = _CJK_ALNUM.sub("", compact)
        if len(core) < 2:
            continue
        score = _lexicon_best(compact, lexicon) if lexicon else 0.0
        key = (score, len(core))
        if key > best_key:
            best_key = key
            best_text = compact
    return best_text


def _ocr_name(
    crop_bgr: np.ndarray[Any, Any],
    *,
    reader: Any = None,
    lexicon: Sequence[str] | None = None,
) -> str:
    """读人格/EGO 的白色名称（去掉蓝色 SEASON 行）。

    多套掩膜各 OCR 一次；给出名册词典时挑“最像名册名字”的结果，
    避免先到的失败掩膜（例如白色掩膜读成“右浪于队老大”）直接占位。
    """

    if crop_bgr.size == 0:
        return ""
    if japanese.enabled() and reader is None:
        return japanese.card(crop_bgr, lexicon) if lexicon else japanese.read(crop_bgr)
    texts: list[str] = [
        _call_reader(reader, _white_rgb(crop_bgr)),
        _call_reader(reader, _gray_rgb(_bright_mask(crop_bgr))),
    ]
    gray = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2GRAY)
    th = max(85, int(gray.max() * 0.72))
    texts.append(_call_reader(reader, _gray_rgb((gray > th).astype(np.uint8) * 255)))
    best = _choose_name_candidate(texts, lexicon)
    if lexicon and _lexicon_best(best, lexicon) >= 0.90:
        return best
    if lexicon:
        # 矮卡姓名下沿紧贴裁剪边界。白字补黑边，避免扩大原框引入同步行。
        padded = cv2.copyMakeBorder(_white_rgb(crop_bgr), 15, 15, 20, 20, cv2.BORDER_CONSTANT)
        texts.append(_call_reader(reader, padded))
        best = _choose_name_candidate(texts, lexicon)
        if _lexicon_best(best, lexicon) >= 0.90:
            return best
    # 兜底：原图 / 2 倍放大再 OCR（用于白字细、压暗或选中态的卡）
    texts.append(_call_reader(reader, cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2RGB)))
    try:
        scaled = cv2.resize(crop_bgr, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)
        texts.append(_call_reader(reader, _white_rgb(scaled)))
        sgray = cv2.cvtColor(scaled, cv2.COLOR_BGR2GRAY)
        texts.append(
            _call_reader(reader, _gray_rgb((sgray > max(85, int(sgray.max() * 0.72))).astype(np.uint8) * 255))
        )
    except cv2.error:  # pragma: no cover - 极小图才会走到
        pass
    return _choose_name_candidate(texts, lexicon)


def read_card_name(
    bgr: Any, rect: tuple[int, int, int, int], *, lexicon: Sequence[str], reader: Any = None,
    extended: Any = None,
) -> str:
    """先读原框。失败时仅向上下各借 5 像素，并按白字行顺序合并。"""
    x, y, w, h = japanese.box(rect)
    original = bgr[max(0, y):max(0, y+h), max(0, x):max(0, x+w)]
    retry = bgr[max(0, y-5):max(0, y+h+5), max(0, x):max(0, x+w)]
    if japanese.enabled() and reader is None:
        return japanese.card(original, lexicon, retry=retry, extended=extended)
    first = _ocr_name(original, reader=reader, lexicon=lexicon)
    if first and (not lexicon or _lexicon_best(first, lexicon) >= .90):
        return first
    second = _ocr_name(retry, reader=reader, lexicon=lexicon)
    choices = [first, second]
    if retry.size and _lexicon_best(second, lexicon) < .90:
        # 单独送入 OCR，避免行距过大时只留下较长的一行。
        lines = japanese.rows(_white_rgb(retry), 145)
        if 2 <= len(lines) <= 3:
            choices.append("".join(_call_reader(reader, cv2.copyMakeBorder(
                line, 8, 8, 12, 12, cv2.BORDER_CONSTANT)) for _, _, line in lines))
    return _choose_name_candidate(choices, lexicon)


def _compact(text: str) -> str:
    return "".join(str(text).split())


def clean_name(text: str) -> str:
    """规范化 OCR 名称：全角转半角、去空白/标点、常见误识别、去 SEASON 行。"""

    t = normalize_ego(str(text))
    t = _compact(t)
    t = re.sub(r"SEASON\s*\d+", "", t, flags=re.IGNORECASE)
    t = t.replace("。", ".").replace("·", "").replace("•", "")
    t = t.replace("°C", "O").replace("°c", "O").replace("℃", "O")
    # E.G.O / E.G.O:: 的常见 OCR 变体（E.G.0、E.G．0、E.G℃、EG.O 等）
    t = re.sub(r"E[.．]?G[.．]?[0O℃°][.．]?(?:[:：]+)?", "E.G.O::", t, flags=re.IGNORECASE)
    t = t.replace("垴", "脑").replace("恼叶公司", "脑叶公司")
    t = t.replace("纟定放", "绽放").replace("纟扁", "编").replace("編", "编")
    t = t.replace("seVen", "seven").replace("seven协会", "Seven协会")
    t = t.replace("zwei协会", "Zwei协会").replace("ZWEI协会", "Zwei协会").replace("Zwe1协会", "Zwei协会")
    for bad in ("L协会", "l协会", "b协会", "B协会", "C协会", "c协会", "｜协会", "丨协会", "1协会", "I协会"):
        if t.startswith(bad):
            t = "し协会" + t[len(bad):]
            break
    t = _PUNCT.sub("", t)
    t = t.strip("一丨工")
    return t


@lru_cache(maxsize=4096)
def _name_key(text: str) -> str:
    return clean_name(text).lower().replace(".", "")


def _similarity(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    a2, b2 = _name_key(a), _name_key(b)
    if not a2 or not b2:
        return 0.0
    if a2 == b2:
        return 1.0
    if a2 in b2 or b2 in a2:
        return 0.92
    return float(SequenceMatcher(None, a2, b2).ratio())


@lru_cache(maxsize=1)
def _unknown_cost_ids() -> frozenset[str]:
    """名册里 cost 为 null 的人格 id（这些条目不能按 cost 过滤掉）。"""

    out: set[str] = set()
    for path in paths.roster_dir().glob("*.json"):
        try:
            data = json.loads(path.read_text("utf-8"))
        except (OSError, ValueError):
            continue
        for item in data.get("items", []):
            if isinstance(item, dict) and item.get("cost") is None:
                out.add(str(item.get("id") or ""))
    return frozenset(out)


@lru_cache(maxsize=4)
def _card_template(name: str) -> Any:
    from pathlib import Path

    path = Path(__file__).parent / "assets" / "cards" / f"{name}.png"
    if not path.is_file():
        return None
    return cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_GRAYSCALE)


def devyat_name(card: Any, text: str = "") -> bool:
    """按阅读顺序匹配俄文混排名称的白色字形，不据此判断罪人。"""
    tpl = _card_template("devyat_name")
    if not card.size or tpl is None:
        return False
    # 2 人格等布局的卡框较窄，按固定宽度拉伸会改变俄文的字距。
    # 以俄文前缀为锚点，独立核对「协会」「北部3」「科」。实际换行间距有 35 和 48 像素。
    width = round(card.shape[1] * IDENTITY_REF[1] / card.shape[0])
    for w in dict.fromkeys((width, IDENTITY_REF[0])):
        if w < tpl.shape[1]:
            continue
        band = cv2.resize(card, (w, IDENTITY_REF[1]))[395:564]
        mask = cv2.threshold(cv2.cvtColor(band, cv2.COLOR_BGR2GRAY), 145, 255, cv2.THRESH_BINARY)[1]
        _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(mask, tpl[:34, :114], cv2.TM_CCOEFF_NORMED))
        if score < 0.76:
            continue
        for dx, top, bottom, glyph in (
            (114, -3, 3, tpl[:34, 114:174]),
            (178, -3, 3, tpl[:34, 178:]),
            (110, 32, 51, tpl[35:, 110:155]),
        ):
            h, gw = glyph.shape
            area = mask[max(0, y+top):y+bottom+h, x+dx-10:x+dx+gw+10]
            if area.shape[0] < h or area.shape[1] < gw:
                break
            if cv2.matchTemplate(area, glyph, cv2.TM_CCOEFF_NORMED).max() < 0.70:
                break
        else:
            return True
    # 字号改变时可能整行显示或在「协会」后换行。保留纵横比，
    # 俄文前缀与中文后缀必须同时成立，不能只凭「北部3科」猜人格。
    if width < 150 or width > 600:
        return False
    region = cv2.resize(card, (width, IDENTITY_REF[1]))[384:562]
    gray = cv2.cvtColor(region, cv2.COLOR_BGR2GRAY)
    suffix = "协会北部3科" in clean_name(text)
    for factor in (1., .95, .90, .85, .80, .75, 1.05, 1.10, 1.15, 1.20):
        scaled = cv2.resize(gray, None, fx=1 / factor, fy=1 / factor)
        mask = cv2.threshold(scaled, 145, 255, cv2.THRESH_BINARY)[1]
        _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(mask, tpl[:34, :114], cv2.TM_CCOEFF_NORMED))
        if score < .72:
            continue
        if suffix:
            return True
        # 按阅读顺序检查三段，允许任意两段之间换行。
        end = x + 114
        for part in (tpl[:34, 114:174], tpl[:34, 178:], tpl[35:, 110:155]):
            _, confidence, _, (left, top) = cv2.minMaxLoc(cv2.matchTemplate(mask, part, cv2.TM_CCOEFF_NORMED))
            if confidence < .69 or not ((abs(top-y) <= 5 and -12 <= left-end <= 28) or top >= y + part.shape[0] - 6):
                break
            end, y = left + part.shape[1], top
        else:
            return True
    return False


def match_identities(
    text: str,
    *,
    roster: list[IdentityChoice] | None = None,
    cost: int | None = None,
    cutoff: float = 0.55,
) -> list[tuple[IdentityChoice, float]]:
    """按 OCR 名称（+cost 过滤）在名册中找候选人格，按相似度降序。"""

    if not text:
        return []
    choices = roster if roster is not None else load_choices()
    unknown = _unknown_cost_ids()
    scored: list[tuple[IdentityChoice, float]] = []
    for choice in choices:
        if cost is not None and choice.identity_id not in unknown and choice.cost != cost:
            continue
        s = _similarity(text, choice.name)
        if s < 1 and any(_name_key(text) == _name_key(n) for n in choice.aliases):
            s = 1.0
        if s >= cutoff:
            scored.append((choice, s))
    scored.sort(key=lambda item: (-item[1], item[0].sinner, item[0].identity_id))
    if not scored and cost is not None:
        # 卡片被选中/压暗时 cost 可能读错；退回不按 cost 过滤再试一次。
        return match_identities(text, roster=choices, cost=None, cutoff=cutoff)
    if not scored:
        return []
    best = scored[0][1]
    return [item for item in scored if item[1] >= max(cutoff, best - 0.07)]


def match_egos(
    text: str,
    *,
    roster: list[EgoChoice] | None = None,
    rarity: str = "",
    cutoff: float = 0.55,
) -> list[tuple[EgoChoice, float]]:
    if not text:
        return []
    choices = roster if roster is not None else load_egos()
    want = rarity.lower()
    scored: list[tuple[EgoChoice, float]] = []
    for choice in choices:
        if want and choice.rarity.lower() != want:
            continue
        s = _similarity(text, choice.name)
        if s < 1 and any(_name_key(text) == _name_key(n) for n in choice.aliases):
            s = 1.0
        if s >= cutoff:
            scored.append((choice, s))
    scored.sort(key=lambda item: (-item[1], item[0].sinner, item[0].ego_id))
    if not scored:
        return []
    best = scored[0][1]
    return [item for item in scored if item[1] >= max(cutoff, best - 0.07)]


# --- 字段读取 -------------------------------------------------------------

def read_sync_level(crop_bgr: np.ndarray[Any, Any]) -> tuple[int | None, list[int]]:
    """读“同步”后的黄色罗马数字竖条，返回 (1-4, 连通域面积列表)。

    I/II/III 是 1/2/3 根窄竖条；IV 是 I + V（两块，但 V 明显更宽）。
    """

    if crop_bgr.size == 0:
        return None, []
    b, g, r = (crop_bgr[:, :, i].astype(np.int32) for i in range(3))
    mask = ((r > 80) & (g > 48) & (r - b > 32) & (r - g < 145)).astype(np.uint8) * 255
    n, _lab, stats, _cent = cv2.connectedComponentsWithStats(mask, 8)  # type: ignore[call-overload]
    comps: list[tuple[int, int, int]] = []
    for k in range(1, n):
        _x0, _y0, w0, h0, area = (int(v) for v in stats[k])
        if area >= 8 and h0 >= 12:
            comps.append((w0, h0, area))
    if not comps:
        return None, []
    areas = [c[2] for c in comps]
    # 竖条通常宽度 3-7px；V 会更宽
    if len(comps) == 2 and max(c[0] for c in comps) >= 10:
        return 4, areas
    if len(comps) == 1 and comps[0][0] >= 10:
        return 4, areas
    level = len(comps)
    if 1 <= level <= 3:
        return level, areas
    return None, areas


def _expand_rect(rect: tuple[int, int, int, int], pad: int) -> tuple[int, int, int, int]:
    x, y, w, h = rect
    return (x - pad, y - pad, w + pad * 2, h + pad * 2)


def _digit_components(mask: np.ndarray[Any, Any]) -> list[np.ndarray[Any, Any]]:
    """从二值图里挑出像数字的连通域，各自归一化成 32x48 字形。"""

    height, width = mask.shape[:2]
    n, labels, stats, _cent = cv2.connectedComponentsWithStats((mask > 0).astype(np.uint8), 8)  # type: ignore[call-overload]
    glyphs: list[np.ndarray[Any, Any]] = []
    for k in range(1, n):
        x, y, w, h, area = (int(v) for v in stats[k])
        if area < 40 or h < 14 or h > 60 or w < 3 or w > 50:
            continue
        if w > width * 0.9 or h > height * 0.95:
            continue
        ratio = h / max(1, w)
        if ratio < 0.9 or ratio > 3.6:
            continue
        sub = (labels[y : y + h, x : x + w] == k).astype(np.uint8) * 255
        glyphs.append(cv2.resize(sub, (32, 48), interpolation=cv2.INTER_NEAREST) > 0)
    return glyphs


def read_cost_digit(crop_bgr: np.ndarray[Any, Any]) -> tuple[int | None, float]:
    """读 cost 菱形里的数字（0-6）。

    出错来源：ROI 偏一点把数字切掉一截、卡片压暗后数字变深蓝、蓝色菱形底/COST
    字样把高亮阈值带偏。这里多种颜色掩膜（灰度/蓝通道/HSV V/蓝优势/白色）+ 只收
    像数字的连通域，逐个与 0-6 模板比 IoU，取最高分。
    """

    if crop_bgr.size == 0:
        return None, 0.0
    b, g, r = (crop_bgr[:, :, i].astype(np.int32) for i in range(3))
    gray = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2GRAY)
    hsv = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2HSV)
    v = hsv[:, :, 2].astype(np.int32)
    masks: list[np.ndarray[Any, Any]] = []
    # 压暗卡片的深蓝数字亮度很低，阈值必须密一点（步长 3~4），否则只剩部分笔画
    masks.extend((gray > th).astype(np.uint8) * 255 for th in range(40, 216, 3))
    masks.extend((b > th).astype(np.uint8) * 255 for th in range(40, 216, 4))
    masks.append(((v > max(60, int(v.max() * 0.6)))).astype(np.uint8) * 255)
    masks.append((((b - np.maximum(g, r)) > 18) & (b > 45)).astype(np.uint8) * 255)
    masks.append(((np.minimum(np.minimum(b, g), r) > 110)).astype(np.uint8) * 255)
    best_digit: int | None = None
    best_score = -1.0
    for mask in masks:
        for glyph in _digit_components(mask):
            digit, score = pack._match_digit(glyph)
            if score > best_score:
                best_digit, best_score = digit, float(score)
    if best_score < 0:
        return None, 0.0
    return (best_digit if best_score >= pack.DIGIT_THRESHOLD else None), best_score


def read_shard_count(crop_bgr: np.ndarray[Any, Any], *, reader: Any = None) -> int | None:
    return read_shard_info(crop_bgr, reader=reader)[0]


def read_shard_info(crop_bgr: np.ndarray[Any, Any], *, reader: Any = None) -> tuple[int | None, bool | None]:
    """同一次 OCR 读取残片数量和类型。数值另与卡面罗马数字交叉验证。"""
    if japanese.enabled() and reader is None:
        # 日语卡的左右边缘会混入交换按钮和圆角，避免把 +2 连读为 +29。
        width = crop_bgr.shape[1]
        for left, right in ((.18, .87), (.15, .90), (0., 1.)):
            band = crop_bgr[:, int(width * left):int(width * right)]
            match = re.fullmatch(r"(汎用)?欠片[+:]?([1-4])", japanese.raw(band))
            if match:
                return int(match[2]), bool(match[1])
        return None, None
    text = _compact(_ocr_any(crop_bgr, reader=reader)).replace("＋", "+")
    generic = True if ui_matches("泛用残片", text) else False if text.startswith("残片") else None
    match = re.search(r"(?:残片|残|片)\+?(\d+)", text) or re.search(r"\+(\d+)", text)
    if match and len(match[1]) > 1 and reader is None:
        # 右侧圆角可能被读作额外一位；仅当内框独立读出单个数字才采用。
        width = crop_bgr.shape[1]
        inner = crop_bgr[:, round(width * .16):round(width * .83)]
        retry = _compact(_ocr_any(inner)).replace("＋", "+")
        single = re.fullmatch(r"(?:泛用)?残片[+]?([1-4])", retry)
        if single:
            return int(single[1]), generic
    return (int(match[1]) if match else None), generic


def _ocr_any(
    crop_bgr: np.ndarray[Any, Any],
    *,
    expected: str = "",
    reader: Any = None,
) -> str:
    if crop_bgr.size == 0:
        return ""
    raw = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2RGB)
    return _call_reader(reader, raw, expected=expected)


def refresh_label(bgr: Any, scale: float = 1., reader: Any = None) -> str:
    box = SIGN_BOXES["refresh_probability"]
    label = _ocr_any(_crop(bgr, _scale_rect(box, scale)), expected="刷新概率", reader=reader)
    if not ui_matches("刷新", label) and "概率" in label:
        x, y, w, h = box
        expanded = (x-5, y-6, w+10, h+12)
        return _ocr_any(_crop(bgr, _scale_rect(expanded, scale)), expected="刷新概率", reader=reader)
    return label


def _ocr_mask_expected(
    mask: np.ndarray[Any, Any],
    *,
    expected: str = "",
    reader: Any = None,
) -> str:
    return _call_reader(reader, _gray_rgb(mask), expected=expected)


def read_rarity(crop_bgr: np.ndarray[Any, Any], *, reader: Any = None) -> str:
    """EGO 稀有度：TETH/HE/ZAYIN/WAW。多次阈值 OCR，取与四个词的模糊匹配。"""

    if crop_bgr.size == 0:
        return ""
    # 两个字母经常被 OCR 忽略；同名 E.G.O 可能有不同稀有度，先核对字形。
    tpl = _card_template("rarity_he") if reader is None else None
    if tpl is not None:
        height, width = crop_bgr.shape[:2]
        crop = (cv2.resize(crop_bgr, (round(width * 42 / height), 42))
                if height < tpl.shape[0] else crop_bgr)
        if crop.shape[1] >= tpl.shape[1]:
            scores = cv2.matchTemplate(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY), tpl, cv2.TM_CCOEFF_NORMED)
            if scores.max() >= 0.88:
                return "he"
    gray = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2GRAY)
    texts: list[str] = []
    # 原始与灰度/阈值
    texts.append(_ocr_any(crop_bgr, expected="TETH", reader=reader))
    texts.extend(
        _ocr_mask_expected((gray > th).astype(np.uint8) * 255, expected="TETH", reader=reader)
        for th in (130, 140, 150, 160, 170)
    )
    # 被压暗（不可选）的卡：相对阈值
    gmax = int(gray.max())
    texts.extend(
        _ocr_mask_expected((gray > max(45, int(gmax * frac))).astype(np.uint8) * 255, expected="TETH", reader=reader)
        for frac in (0.70, 0.80, 0.88)
    )
    # 黄色/亮色文字
    b, g, r = (crop_bgr[:, :, i].astype(np.int32) for i in range(3))
    texts.extend(
        _ocr_mask_expected(mask.astype(np.uint8) * 255, expected="TETH", reader=reader)
        for mask in (
            ((g > 150) & (r > 170)),
            ((g > 170) & (r > 180)),
            ((r + g - 2 * b) > 150),
        )
    )
    best_rarity = ""
    best_score = 0.0
    for text in texts:
        compact = label_key(text)
        if not compact:
            continue
        for rarity, hints in _RARITY_OCR_HINT.items():
            for hint in hints:
                s = float(SequenceMatcher(None, compact, hint).ratio())
                if hint in compact or compact in hint:
                    s = max(s, 0.9)
                if s > best_score:
                    best_score, best_rarity = s, rarity.lower()
    return best_rarity if best_score >= 0.60 else ""


def read_ego_top_labels(
    crop_replace: np.ndarray[Any, Any],
    crop_shard: np.ndarray[Any, Any],
    *,
    reader: Any = None,
) -> tuple[str, str, bool]:
    """EGO 顶栏两个按钮：返回 (左文字, 右文字, 是否有按钮)。"""

    def read(crop: np.ndarray[Any, Any], expected: str) -> str:
        if crop.size == 0:
            return ""
        best = ""
        # 原始 + 自适应白掩膜 + 灰度阈值
        raw = _call_reader(reader, cv2.cvtColor(crop, cv2.COLOR_BGR2RGB), expected=expected)
        hv = _call_reader(reader, _gray_rgb(_bright_mask(crop)), expected=expected)
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        th = max(90, int(gray.max() * 0.70))
        gv = _call_reader(
            reader,
            _gray_rgb((gray > th).astype(np.uint8) * 255),
            expected=expected,
        )
        for t in (raw, hv, gv):
            if len(_compact(t)) > len(_compact(best)):
                best = t
        return _compact(best)

    left = read(crop_replace, "替换E.G.O")
    right = read(crop_shard, "E.G.O残片")
    # 文字 OCR 可能把 E.G.O 读成乱码，双按钮仍有明显的白色字形。
    def white(crop: np.ndarray[Any, Any]) -> float:
        return float((crop.min(axis=2) > 115).mean()) if crop.size else 0.0

    buttons = ui_matches("替换", left) or ui_matches("残片", right) or (
        white(crop_replace) > 0.08 and white(crop_shard) > 0.05)
    return left, right, buttons


def read_confirm_blue(bgr: np.ndarray[Any, Any], scale: float) -> tuple[bool, float, float]:
    """“确定”按钮是否变蓝：返回 (is_blue, mean_depth, frac_depth>30)。"""

    crop = _crop(bgr, _scale_rect(SIGN_BOXES["confirm"], scale))
    if crop.size == 0:
        return False, 0.0, 0.0
    b, g, r = (crop[:, :, i].astype(np.int32) for i in range(3))
    depth = b - np.maximum(g, r)
    mean = float(depth.mean())
    frac = float((depth > 30).mean())
    return (mean >= 30.0 or frac >= 0.2), mean, frac


# --- 页面与卡面 -----------------------------------------------------------

@dataclass
class IdentityCard:
    slot: int
    rect: tuple[int, int, int, int]
    label: str = ""          # 编队 / 替换人格
    shard: int | None = None
    shard_raw: int | None = None
    shard_verified: bool | None = None
    name: str = ""
    level: int | None = None
    level_areas: list[int] = field(default_factory=list)
    cost: int | None = None
    cost_score: float = 0.0
    candidates: list[IdentityChoice] = field(default_factory=list)
    candidate_score: float = 0.0
    replace: bool = False
    selected: bool = False
    generic: bool | None = False

    @property
    def chosen(self) -> IdentityChoice | None:
        return self.candidates[0] if len(self.candidates) == 1 else None

    @property
    def ambiguous(self) -> bool:
        return len(self.candidates) > 1

    def describe(self) -> str:
        name = (
            f"{self.candidates[0].sinner_zh}·{self.candidates[0].name}"
            if len(self.candidates) == 1
            else (self.name if self.ambiguous else f"unknown（{self.name}，跳过）")
        )
        extra = f" 候选{len(self.candidates)}" if self.ambiguous else ""
        return (
            f"人格{self.slot}: {name}{extra} Lv{self.level} cost{self.cost} "
            f"{'替换' if self.replace else '编队'} "
            + ("类型未知的" if self.generic is None else "泛用" if self.generic else "")
            + (f"残片+{self.shard}" if self.shard_verified else f"残片未验证(读数={self.shard_raw})")
        )


@dataclass
class EgoCard:
    slot: int
    rect: tuple[int, int, int, int]
    has_buttons: bool = False
    replace_label: str = ""
    shard_label: str = ""
    rarity: str = ""
    name: str = ""
    shard: int | None = None
    candidates: list[EgoChoice] = field(default_factory=list)
    candidate_score: float = 0.0
    selected: bool = False

    @property
    def chosen(self) -> EgoChoice | None:
        return self.candidates[0] if len(self.candidates) == 1 else None

    @property
    def ambiguous(self) -> bool:
        return len(self.candidates) > 1

    def describe(self) -> str:
        name = (
            f"{self.candidates[0].sinner_zh}·{self.candidates[0].name}"
            if len(self.candidates) == 1
            else (self.name or "?")
        )
        extra = f" 候选{len(self.candidates)}" if self.ambiguous else ""
        return (
            f"EGO{self.slot}: {name}{extra} {self.rarity.upper()} "
            + ("有顶栏" if self.has_buttons else "无顶栏(新EGO)")
        )


@dataclass
class RewardScreen:
    layout: str = ""
    page_ok: bool = False
    refresh_text: str = ""
    refresh_left: int | None = None
    refresh_total: int | None = None
    confirm_text: str = ""
    pack_level: int | None = None
    confirm_blue: bool = False
    confirm_depth: float = 0.0
    confirm_frac: float = 0.0
    identities: list[IdentityCard] = field(default_factory=list)
    egos: list[EgoCard] = field(default_factory=list)
    selected_text: str = ""
    sinner_code: str = ""

    def describe(self) -> list[str]:
        lines = [
            f"页面: {'奖励选择' if self.page_ok else '未知'} 卡包等级: {self.pack_level} "
            f"确定背景（仅供参考）: {'蓝' if self.confirm_blue else '灰'}",
            f"刷新次数 {self.refresh_left}/{self.refresh_total}",
            f"所选项目: {self.selected_text or '（空）'}",
        ]
        lines.extend(c.describe() for c in self.identities)
        lines.extend(c.describe() for c in self.egos)
        return lines


def read_reward_screen(
    bgr: np.ndarray[Any, Any],
    *,
    layout: RewardLayout | None = None,
    reader: Any = None,
    roster: list[IdentityChoice] | None = None,
    egos: list[EgoChoice] | None = None,
    skip_names: bool = False,
    read_selection: bool = True,
    sinner_code: str = "",
    cached: RewardScreen | None = None,
    changed: frozenset[int] = frozenset(),
) -> RewardScreen:
    """读一帧奖励选择页。``bgr`` 是 OpenCV BGR 图像。"""

    if bgr is None or bgr.size == 0:
        return RewardScreen()
    _h, w = bgr.shape[:2]
    scale = w / 2560.0
    screen = RewardScreen(layout=layout.name if layout else "", sinner_code=sinner_code)

    t1 = refresh_label(bgr, scale, reader)
    t2 = _ocr_any(_crop(bgr, _scale_rect(SIGN_BOXES["confirm"], scale)), expected="确定", reader=reader)
    screen.refresh_text = _compact(t1)
    screen.refresh_left, screen.refresh_total = pack.read_counter(bgr, pack.REWARD_COUNTER, reader or read_region)
    screen.confirm_text = _compact(t2)
    screen.page_ok = (ui_matches("刷新", t1) or "刷新概率" in t1) and (ui_matches("确定", t2))
    level, _ls = pack.reward_level(bgr)
    screen.pack_level = level
    screen.confirm_blue, screen.confirm_depth, screen.confirm_frac = read_confirm_blue(bgr, scale)
    if read_selection:
        screen.selected_text = _ocr_selected_text(
            _crop(bgr, _scale_rect(SIGN_BOXES["selected_text"], scale)), reader=reader
        )

    if layout is None:
        return screen
    if cached is not None:
        if (cached.layout != layout.name or cached.pack_level != screen.pack_level
                or len(cached.identities) != len(layout.identity_rects)
                or len(cached.egos) != len(layout.ego_rects)):
            screen.page_ok = False
            return screen
        screen.sinner_code = cached.sinner_code
    roster = roster if roster is not None else load_choices()
    egos = egos if egos is not None else load_egos()
    if screen.sinner_code:
        roster = [c for c in roster if c.sinner == screen.sinner_code]
        egos = [e for e in egos if e.sinner == screen.sinner_code]
    identity_lexicon = [c.name for c in roster]
    ego_lexicon = [e.name for e in egos]

    for slot, card_rect in enumerate(layout.identity_rects, start=1):
        if cached is not None and slot not in changed:
            screen.identities.append(cached.identities[slot-1])
            continue
        rect = _scale_rect(card_rect, scale)
        card = IdentityCard(slot=slot, rect=rect)
        label_crop = _crop(bgr, _sub_rect(rect, IDENTITY_REL["label"], IDENTITY_REF))
        card.label = _compact(_ocr_name(label_crop, reader=reader))
        card.replace = ui_matches("替换", card.label)
        shard_crop = _crop(bgr, _sub_rect(rect, IDENTITY_REL["shard"], IDENTITY_REF))
        card.shard_raw, card.generic = read_shard_info(shard_crop, reader=reader)
        level_crop = _crop(bgr, _sub_rect(rect, IDENTITY_REL["level"], IDENTITY_REF))
        card.level, card.level_areas = read_sync_level(level_crop)
        if card.shard_raw is not None and card.level is not None:
            card.shard_verified = card.shard_raw == card.level
            if card.shard_verified:
                card.shard = card.shard_raw
        if not skip_names:
            extended = None
            if japanese.enabled() and reader is None:
                extended = _crop(bgr, _sub_rect(rect, (12, 395, 315, 144), IDENTITY_REF))
            card.name = read_card_name(bgr, _sub_rect(rect, IDENTITY_REL["name"], IDENTITY_REF),
                                       reader=reader, lexicon=identity_lexicon, extended=extended)
            cost_crop = _crop(
                bgr, _expand_rect(_sub_rect(rect, IDENTITY_REL["cost"], IDENTITY_REF), round(8 * scale))
            )
            card.cost, card.cost_score = read_cost_digit(cost_crop)
            if not japanese.enabled() and devyat_name(_crop(bgr, rect), card.name):
                card.name = "Девять协会 北部3科"
            matches = match_identities(card.name, roster=roster, cost=card.cost)
            card.candidates = [c for c, _s in matches]
            if matches:
                card.candidate_score = matches[0][1]
        screen.identities.append(card)

    if cached is not None:
        screen.egos = cached.egos.copy()
        return screen
    for slot, card_rect in enumerate(layout.ego_rects, start=1):
        rect = _scale_rect(card_rect, scale)
        ecard = EgoCard(slot=slot, rect=rect)
        rep_crop = _crop(bgr, _sub_rect(rect, EGO_REL["replace"], EGO_REF))
        sh_crop = _crop(bgr, _sub_rect(rect, EGO_REL["shard"], EGO_REF))
        ecard.replace_label, ecard.shard_label, ecard.has_buttons = read_ego_top_labels(
            rep_crop, sh_crop, reader=reader
        )

        if not skip_names:
            ecard.name = read_card_name(bgr, _sub_rect(rect, EGO_REL["name"], EGO_REF),
                                        reader=reader, lexicon=ego_lexicon)
            rar_crop = _crop(bgr, _sub_rect(rect, EGO_REL["rarity"], EGO_REF))
            ecard.rarity = read_rarity(rar_crop, reader=reader)
            ematches = match_egos(ecard.name, roster=egos, rarity=ecard.rarity)
            ecard.candidates = [c for c, _s in ematches]
            if ematches:
                ecard.candidate_score = ematches[0][1]
                # HE 短标签有时没有 OCR 输出。只在精确命名且候选一致时补全。
                if not ecard.rarity and ecard.candidate_score == 1.0:
                    rarities = {e.rarity.lower() for e in ecard.candidates}
                    if len(rarities) == 1:
                        ecard.rarity = rarities.pop()
        screen.egos.append(ecard)
    return screen


# --- 点击/验证 ------------------------------------------------------------

def identity_center(slot: int, scale: float = 1.0, layout: RewardLayout | None = None) -> tuple[int, int]:
    lay = layout or LAYOUTS["1sinner1ego"]
    x, y, w, h = lay.identity_rects[slot - 1]
    return x + w // 2, y + int(h * 0.30)


def ego_center(slot: int, scale: float = 1.0, layout: RewardLayout | None = None) -> tuple[int, int]:
    lay = layout or LAYOUTS["1sinner1ego"]
    x, y, w, h = lay.ego_rects[slot - 1]
    return x + w // 2, y + int(h * 0.32)


def identity_shard_center(slot: int, scale: float = 1.0, layout: RewardLayout | None = None) -> tuple[int, int]:
    lay = layout or LAYOUTS["1sinner1ego"]
    rect = _sub_rect(lay.identity_rects[slot - 1], IDENTITY_REL["shard"], IDENTITY_REF)
    x, y, w, h = rect
    return x + w // 2, y + h // 2


def ego_shard_center(slot: int, scale: float = 1.0, layout: RewardLayout | None = None) -> tuple[int, int]:
    lay = layout or LAYOUTS["1sinner1ego"]
    rect = _sub_rect(lay.ego_rects[slot - 1], EGO_REL["shard"], EGO_REF)
    x, y, w, h = rect
    return x + w // 2, y + h // 2


def confirm_center() -> tuple[int, int]:
    x, y, w, h = SIGN_BOXES["confirm"]
    return x + w // 2, y + h // 2


_DEFAULT_SINNERS = (
    "李箱", "浮士德", "堂吉诃德", "良秀", "默尔索", "鸿璐",
    "希斯克利夫", "以实玛利", "罗佳", "辛克莱", "奥提斯", "格里高尔",
)

# OCR 常见误字的罪人别名（精确子串命中后归一到标准名）。
_SINNER_ALIASES: dict[str, str] = {
    "里箱": "李箱", "李相": "李箱",
    "浮士得": "浮士德", "浮土德": "浮士德",
    "堂吉河德": "堂吉诃德", "堂吉柯德": "堂吉诃德", "堂吉珂德": "堂吉诃德",
    "良绣": "良秀",
    "默尔素": "默尔索",
    "鸿路": "鸿璐", "鸿露": "鸿璐", "鸿鹿": "鸿璐",
    "希斯克里夫": "希斯克利夫", "希斯克利大": "希斯克利夫",
    "以实马力": "以实玛利", "以实玛莉": "以实玛利", "以实马利": "以实玛利",
    "罗加": "罗佳", "罗嘉": "罗佳",
    "辛克来": "辛克莱", "辛克菜": "辛克莱",
    "奥提丝": "奥提斯", "奥缇斯": "奥提斯",
    "格里高儿": "格里高尔", "格里高耳": "格里高尔", "格里高而": "格里高尔",
}


def _detect_action(part: str) -> str:
    compact = _compact(part)
    up = label_key(compact)
    # 未编入的罪人显示“保存辛克莱的E.G.O”，末尾 O 在蓝色底栏常识别成 ℃。
    if ((ui_matches("保存", compact) or ui_matches("保管", compact))
            and "的EG" in up and not ui_matches("残片", compact)):
        return "save_ego"
    if ui_matches("装备", compact) or ("装" in compact and "备" in compact):
        return "equip_ego"
    has_replace = ui_matches("替换", compact) or ("替" in compact and "换" in compact)
    if has_replace and ui_matches("人格", compact):
        return "replace_persona"
    if has_replace and ("E.G" in up or "EGO" in up or "EG" in up):
        return "replace_ego"
    if ui_matches("编入", compact) or ("编" in compact and "入" in compact):
        return "enlist"
    if ui_matches("残片", compact) or ("残" in compact and "片" in compact):
        return "shard"
    return "unknown"


def _find_sinner(part: str) -> str:
    """从一段文字里找罪人：标准名/别名子串优先，再对滑动窗口做模糊匹配兜底。"""

    text = _PUNCT.sub("", _compact(part))
    for name in _DEFAULT_SINNERS:
        if name in text:
            return name
    for alias, canonical in _SINNER_ALIASES.items():
        if alias in text:
            return canonical
    if len(text) < 2:
        return ""
    best_ratio = 0.0
    best_name = ""
    text_len = len(text)
    for name in _DEFAULT_SINNERS:
        name_len = len(name)
        for width in (name_len - 1, name_len, name_len + 1, name_len + 2):
            if width < 2 or width > text_len:
                continue
            for start in range(text_len - width + 1):
                window = text[start:start + width]
                if len(_CJK_ALNUM.sub("", window)) < 2:
                    continue
                ratio = SequenceMatcher(None, window, name).ratio()
                if ratio > best_ratio:
                    best_ratio = ratio
                    best_name = name
    return best_name if best_ratio >= 0.62 else ""


def parse_selected_actions(text: str) -> list[tuple[str, str]]:
    """把“所选项目”文字拆成 [(动作, 罪人中文), ...]（按出现顺序）。

    动作：enlist（编入）/ replace_persona（替换人格）/ equip_ego（装备E.G.O）/ save_ego（保存E.G.O）
    / replace_ego（替换E.G.O）/ shard（残片）/ unknown。
    OCR 文字会带空格/误字，这里先全半角归一、去空格，再用别名+模糊匹配纠罪人名。
    """

    t = normalize_ego(str(text))
    t = _compact(t)
    t = t.replace("纟扁", "编").replace("編", "编").replace("裝備", "装备").replace("裝備", "装备")
    t = t.replace("替換", "替换").replace("殘片", "残片").replace("殘", "残")
    parts = [p for p in re.split(r"[，,；;、]", t) if p]
    return [(_detect_action(part), _find_sinner(part)) for part in parts]


def parse_selected_text(text: str) -> tuple[str, str]:
    """从“所选项目”文字提取 (动作, 罪人中文)；多项时取最后一项（刚点的那张卡）。"""

    actions = parse_selected_actions(text)
    if not actions:
        return "unknown", ""
    return actions[-1]


def _ocr_selected_text(crop_bgr: np.ndarray[Any, Any], *, reader: Any = None) -> str:
    """多套掩膜 OCR 底部“所选项目”，挑解析结果最可信的一条（有罪人/动作优先）。"""

    if crop_bgr.size == 0:
        return ""
    if japanese.enabled() and reader is None:
        return japanese.read(crop_bgr)
    gray = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2GRAY)
    texts = [
        _call_reader(reader, _white_rgb(crop_bgr)),
        _call_reader(reader, _gray_rgb(_bright_mask(crop_bgr))),
        _call_reader(reader, cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2RGB)),
        _call_reader(reader, _gray_rgb((gray > max(85, int(gray.max() * 0.72))).astype(np.uint8) * 255)),
    ]
    try:
        scaled = cv2.resize(crop_bgr, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)
        texts.append(_call_reader(reader, _white_rgb(scaled)))
        texts.append(_call_reader(reader, cv2.cvtColor(scaled, cv2.COLOR_BGR2RGB)))
    except cv2.error:  # pragma: no cover
        pass
    best_text = ""
    best_score = -1
    for raw in texts:
        compact = _compact(raw)
        if not compact:
            continue
        action, sinner = parse_selected_text(compact)
        score = (10 if sinner else 0) + (4 if action != "unknown" else 0) + min(len(compact), 30)
        if score > best_score:
            best_score = score
            best_text = compact
    return best_text


def read_selected_sinner(
    bgr: np.ndarray[Any, Any],
    *,
    reader: Any = None,
) -> tuple[str, str, str]:
    """读底部“所选项目”文字，返回 (原文, 动作, 罪人)。"""

    _h, w = bgr.shape[:2]
    scale = w / 2560.0
    crop = _crop(bgr, _scale_rect(SIGN_BOXES["selected_text"], scale))
    if crop.size and crop.max() < 100:
        crop = cv2.convertScaleAbs(crop, alpha=5)
    if japanese.enabled() and reader is None:
        wide = _crop(bgr, (262, 1190, 1060, 55))
        if re.search(r"[,，、]", japanese.raw(crop)):
            crop = wide
    text = _ocr_selected_text(crop, reader=reader)
    action, sinner = parse_selected_text(text)
    return text, action, sinner


# --- 实机流程辅助（点击注入，便于测试） ------------------------------------

def recheck_conflicts(
    frame: Any, screen: RewardScreen, layout: RewardLayout, grab_bgr: Any,
    *, sleep: Any, log: Any, reader: Any = None,
    read_selection: bool = True,
) -> tuple[Any, RewardScreen, bool]:
    """冲突卡共用一次重拍。缺少残片读数不触发重拍，也不取消已有等级。"""
    conflicts = [c for c in screen.identities if c.shard_verified is False]
    if not screen.page_ok or not conflicts:
        return frame, screen, screen.page_ok
    log(f"同步等级与残片冲突，重新截图核对卡位 {[c.slot for c in conflicts]}")
    sleep(0.35)
    fresh = grab_bgr()
    if fresh is None or fresh.shape != frame.shape:
        log("重拍失败或分辨率发生变化，停止操作")
        return frame, screen, False
    # 检查立绘中部，避开残片特效和卡框。防止把刷新后的卡当成原卡。
    for c in screen.identities:
        rect = _sub_rect(c.rect, (45, 155, 240, 230), IDENTITY_REF)
        diff = cv2.absdiff(_crop(frame, rect), _crop(fresh, rect))
        if not diff.size or diff.mean() > 15:
            log(f"卡位 {c.slot} 画面已变化，停止操作")
            return frame, screen, False
    current = read_reward_screen(fresh, layout=layout, reader=reader, read_selection=read_selection,
                                 cached=screen, changed=frozenset(c.slot for c in conflicts))
    if not current.page_ok:
        log("重拍后奖励界面已变化，停止操作")
        return fresh, current, False
    for original in conflicts:
        card = current.identities[original.slot - 1]
        if card.shard_verified is not True:
            log(f"卡位 {card.slot} 重拍后仍未验证，不采用残片读数，停止操作")
            return fresh, current, False
    if any(card.shard_verified is False for card in current.identities):
        log("重拍后其他卡位出现冲突，停止操作")
        return fresh, current, False
    log("重拍后同步等级与残片数量一致")
    return fresh, current, True


def run_reward_flow(
    grab_bgr: Any,
    click_xy: Any,
    *,
    layout: RewardLayout,
    sleep: Any,
    log: Any,
    dry_run: bool = False,
    reader: Any = None,
    click_plan: Any | None = None,
) -> dict[str, Any]:
    """读取奖励选择页并执行给定的点击计划。

    ``click_plan(frame_no, screen)`` 返回要点击的坐标列表 [(x, y, 说明), ...]；
    为 ``None`` 时只读不点。``click_xy``/``sleep`` 注入以支持离线测试。
    """

    frame = grab_bgr()
    screen = read_reward_screen(frame, layout=layout, reader=reader)
    frame, screen, verified = recheck_conflicts(
        frame, screen, layout, grab_bgr, sleep=sleep, log=log, reader=reader,
    )
    for line in screen.describe():
        log(line)
    if not screen.page_ok:
        log("不在卡包内容选择页")
        return {"ok": False, "screen": screen, "clicks": []}
    if not verified:
        return {"ok": False, "screen": screen, "clicks": []}
    if dry_run or click_plan is None:
        return {"ok": True, "screen": screen, "clicks": [], "dry_run": dry_run}
    if any(c.ambiguous for c in screen.identities) or any(e.ambiguous for e in screen.egos):
        from . import rewardprobe, sinnerpack

        header = sinnerpack.read_header(frame)
        if header is None or header.layout != layout:
            return {"ok": False, "screen": screen, "clicks": []}
        rewardprobe.resolve(frame, header, screen, grab_bgr, click_xy, log)
    clicks: list[tuple[int, int, str]] = list(click_plan(0, screen) or [])
    for x, y, note in clicks:
        log(f"点击 {note} ({x},{y})")
        click_xy(x, y)
        sleep(0.6)
    after = grab_bgr()
    screen_after = read_reward_screen(after, layout=layout, reader=reader)
    _, screen_after, verified = recheck_conflicts(
        after, screen_after, layout, grab_bgr, sleep=sleep, log=log, reader=reader,
    )
    for line in screen_after.describe():
        log(line)
    return {"ok": verified, "screen": screen, "after": screen_after, "clicks": clicks}


__all__ = [
    "EGO_RECTS_1S1E",
    "EGO_REL",
    "IDENTITY_RECTS_1S1E",
    "IDENTITY_RECTS_2S",
    "IDENTITY_REL",
    "LAYOUTS",
    "SIGN_BOXES",
    "EgoCard",
    "IdentityCard",
    "RewardLayout",
    "RewardScreen",
    "clean_name",
    "confirm_center",
    "ego_center",
    "ego_shard_center",
    "identity_center",
    "identity_shard_center",
    "layout_for",
    "match_egos",
    "match_identities",
    "parse_selected_text",
    "read_confirm_blue",
    "read_cost_digit",
    "read_ego_top_labels",
    "read_rarity",
    "read_reward_screen",
    "read_selected_sinner",
    "read_shard_count",
    "read_shard_info",
    "read_sync_level",
    "run_reward_flow",
]
