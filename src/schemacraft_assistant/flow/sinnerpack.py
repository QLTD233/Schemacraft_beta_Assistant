"""图式通关奖励的罪人卡包。卡位按游戏编号，持有情况只查本局记录。"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any

import cv2
import numpy as np

from ..app.config import SINNER_CODES, AppConfig
from ..app.options import load_choices
from ..app.strategy import IdentityWeight, PackWeights
from ..run.roster import resolve
from ..run.state import RARITIES, RunState, RunStateError
from . import clearance, japanese, pack
from . import rewardpick as rp
from .labels import label_key, ui_matches

TITLE = (259, 83, 768, 97)
CONFIRM = (2133, 1279, 331, 77)
CARD_BOXES = {
    code: (x, 223 if i < 6 else 582, 289, 230)
    for i, (code, x) in enumerate(zip(
        SINNER_CODES, (227, 581, 944, 1314, 1667, 2033, 227, 581, 945, 1318, 1670, 2033), strict=True
    ))
}


def center(box: tuple[int, int, int, int], scale: float) -> tuple[int, int]:
    x, y, w, h = rp._scale_rect(box, scale)
    return x + w // 2, y + h // 2


def on_page(frame: Any, reader: Any = None) -> bool:
    if frame is None or not frame.size:
        return False
    scale = frame.shape[1] / 2560
    title = rp._compact(rp._ocr_any(rp._crop(frame, rp._scale_rect(TITLE, scale)), reader=reader))
    if not ui_matches("图式通关奖励", title) or not ui_matches("罪人卡包", title):
        return False
    button = rp._crop(frame, rp._scale_rect(CONFIRM, scale))
    return ui_matches("确认", clearance.read_button(button, "确认", reader))


@dataclass(frozen=True)
class Plan:
    priority: str
    targets: tuple[IdentityWeight, ...]
    sinners: dict[str, str]
    owned: frozenset[str]
    selected: dict[int, str]

    def choose(self, plane: int) -> str | None:
        """返回固定罪人编号。第 2、3 层看目标人格 ID，不能用同罪人其他人格代替。"""
        if len(self.targets) != 3:
            return None
        fourth, a, b = self.targets
        if plane == 4:
            return self.sinners[fourth.identity_id]
        if plane not in (2, 3):
            return None
        first, second = self.sinners[a.identity_id], self.sinners[b.identity_id]
        have_a, have_b = a.identity_id in self.owned, b.identity_id in self.owned
        if have_a != have_b:
            return second if have_a else first
        if have_a:
            return first if a.weight <= b.weight else second
        if plane == 3 and self.selected.get(2, first) == first:
            return second
        return first

    def effective(self, weights: PackWeights) -> PackWeights:
        """选包前同权重让位。选过该罪人的包或对应层已结束后恢复。"""
        deferred = set()
        for index, item in enumerate(self.targets):
            code = self.sinners[item.identity_id]
            planes = (4,) if index == 0 else (2, 3)
            if code in self.selected.values():
                continue
            if any(p not in self.selected for p in planes):
                deferred.add(item.identity_id)
        return weights.ranked(self.priority, frozenset(deferred))


def make_plan(weights: PackWeights, cfg: AppConfig, state: RunState | None) -> Plan:
    roster = load_choices()
    sinners = {c.identity_id: c.sinner for c in roster}
    priority = state.priority_identity_id if state else ""
    if not priority and cfg.priority:
        priority = cfg.priority.identity_id or next(
            (c.identity_id for c in roster if c.sinner == cfg.priority.sinner and c.name == cfg.priority.name), ""
        )
    targets = weights.distinct_targets(priority, sinners)
    owned: set[str] = set()
    if state:
        for member in state.enlisted:
            identity = member.identity
            if identity.identity_id:
                owned.add(identity.identity_id)
            else:
                owned.update(c.identity_id for c in roster if c.sinner == member.sinner and c.name == identity.identity)
    return Plan(priority, tuple(targets), sinners, frozenset(owned),
                dict(state.boss_pack_choices) if state else {})


# 普通包按上一步的选包结果核对名额。首领随机包和中途恢复时可从画面推断布局。
QUOTA = (2332, 1265, 175, 108)


@dataclass(frozen=True)
class Header:
    level: int
    layout: rp.RewardLayout
    picked_identity: int
    picked_ego: int

    def same_selection(self, other: Header) -> bool:
        return (self.layout == other.layout and self.picked_identity == other.picked_identity
                and self.picked_ego == other.picked_ego)

    def report(self) -> dict[str, Any]:
        return {
            "pack_level": self.level, "layout": self.layout.name,
            "required_identity": self.layout.required_identity, "required_ego": self.layout.required_ego,
            "picked_identity": self.picked_identity, "picked_ego": self.picked_ego,
        }


def parse_quota(text: str, level: int, *, dual: bool, layout: rp.RewardLayout | None = None) -> Header | None:
    raw = rp._compact(unicodedata.normalize("NFKC", text)).upper().replace(".", "")
    # 只提取斜杠相邻的数字。标签中的 O 常读成 0，边框也会读出额外字符。
    pairs = [(int(a), int(b)) for a, b in re.findall(r"([0-3])/([1-3])", raw)]
    if len(pairs) != (2 if dual else 1) or raw.count("/") != len(pairs) or any(a > b for a, b in pairs):
        return None
    if dual:
        (chosen, total), (chosen_ego, total_ego) = pairs
    else:
        count, limit = pairs[0]
        if layout:
            ego_only = not layout.required_identity
        elif limit == 3 or ui_matches("人格", raw):
            ego_only = False
        elif "EG" in label_key(raw):
            ego_only = True
        else:
            return None
        chosen, total = (0, 0) if ego_only else (count, limit)
        chosen_ego, total_ego = (count, limit) if ego_only else (0, 0)
    observed = rp.layout_for(total, total_ego)
    if observed is None:
        return None
    return Header(level, observed, chosen, chosen_ego)


def read_header(frame: Any, expected: Header | None = None) -> Header | None:
    scale = frame.shape[1] / 2560
    level, confidence = pack.reward_level(frame)
    if level is None or level < 1 or confidence < 0.70:
        return None
    crop = rp._crop(frame, rp._scale_rect(QUOTA, scale))
    if not crop.size:
        return None
    img = cv2.resize(crop, (175, 108))
    # 单项居中，双项分上下两行。丢失一行的 OCR 不能当成单项包。
    # 未点选时上行灰字较暗。两行都存在且中间留白才允许双项，再与 OCR 名额互证。
    top, middle, bottom = (np.count_nonzero(img[y:y+16, :, 0] > 155) > limit
                           for y, limit in ((19, 220), (46, 350), (67, 220)))
    if top != bottom or top == middle:
        return None
    layout = expected.layout if expected else None
    if not layout and not top:
        # 没有上一步记录时，单排人格标签字高约 32，E.G.O 约 23。
        mask = (img[30:78, 7:91, 0] > 170).astype(np.uint8)
        heights = [h for _, _, _, h, area in cv2.connectedComponentsWithStats(mask)[2][1:] if area > 35]
        if len(heights) >= 2:
            if sum(h >= 29 for h in heights) >= 2:
                layout = rp.LAYOUTS["2sinner"]
            elif 19 <= max(heights) <= 26:
                layout = rp.LAYOUTS["2ego"]
    if japanese.enabled():
        header = parse_quota(japanese.quota(img, bool(top)), level, dual=bool(top), layout=layout)
        if header:
            return header
    # 若边框干扰数字，缩进两侧再读。
    inset = max(1, round(5 * scale))
    for area in (crop, crop[:, inset:-inset]):
        if not area.size:
            continue
        width = round(350 * area.shape[1] / crop.shape[1])
        for region in (cv2.resize(area, (width, 216)), area):
            header = parse_quota(rp._ocr_any(region), level, dual=bool(top), layout=layout)
            if header:
                return header
    return None


def read_boss_header(frame: Any) -> Header | None:
    """首领包没有固定布局，名额确定布局后复核相应卡位，避免过渡帧误认。"""
    header = read_header(frame)
    if not header:
        return None
    scale = frame.shape[1] / 2560
    layout = header.layout
    levels = 0
    for rect in layout.identity_rects:
        card = rp._scale_rect(rect, scale)
        box = rp._sub_rect(card, rp.IDENTITY_REL["level"], rp.IDENTITY_REF)
        level, _ = rp.read_sync_level(rp._crop(frame, box))
        levels += int(level is not None)
    if levels * 2 < len(layout.identity_rects):
        return None
    # 混合包已用人格卡位置核对排布，不依赖稀有度小字全部可读。
    if not layout.identity_rects:
        for rect in layout.ego_rects:
            card = rp._scale_rect(rect, scale)
            box = rp._sub_rect(card, rp.EGO_REL["rarity"], rp.EGO_REF)
            if rp.read_rarity(rp._crop(frame, box)):
                break
        else:
            return None
    return header


def named_sinner(frame: Any, keyword: str = "") -> str:
    """从选包名称或拆包页标题确定专属包；不从几张随机同罪人卡推断。"""
    names = {c.sinner_zh: c.sinner for c in load_choices()}
    code = names.get(pack.clean_keyword(keyword).removesuffix("卡包"))
    if code:
        return code
    crop = rp._crop(frame, rp._scale_rect((223, 74, 630, 96), frame.shape[1]/2560))
    if not crop.size:
        return ""
    title = pack.clean_keyword(rp._ocr_any(crop))
    return names.get(title.removesuffix("卡包"), "")


def ego_options(
    screen: rp.RewardScreen, weights: PackWeights, count: int, draft: RunState | None = None,
) -> list[tuple[int, str]]:
    """先按顶栏校正预写副本。无存档的预览将所有可替换栏位视为未知。"""
    if not count:
        return []
    ranks = {eid: (not weights.is_ego_priority(eid), i) for i, eid in enumerate(weights.egos)}
    observed: dict[tuple[str, int], bool] = {}
    choices: list[tuple[int, int, int, str, tuple[str, int]]] = []
    for card in screen.egos:
        item = card.chosen
        if not item or item.ego_id not in ranks:
            continue
        eid = item.ego_id
        normal, rank = ranks[eid]
        rarity = RARITIES.index(item.rarity) + 1
        key = (item.sinner, rarity)
        if observed.setdefault(key, card.has_buttons) != card.has_buttons:
            raise RunStateError("同一罪人同稀有度的 E.G.O 替换按钮识别不一致")
        previous = draft.sinner(item.sinner).ego(rarity) if draft else None
        if not card.has_buttons:
            if previous:
                previous.clear()
            choices.append((1 if normal else 0, rank, card.slot, "equip", key))
            continue

        # 诱惑后有按钮仅能证明已占用，不能推断原卡的优先度。
        prior = ""
        if previous and previous.filled:
            prior = resolve(item.sinner, previous.name or "", rarity=item.rarity) or ""
        elif previous and not previous.unknown:
            previous.mark_unknown()
        if not normal and prior != eid:
            choices.append((0, rank, card.slot, "replace_ego", key))
        elif prior in ranks and ranks[eid] < ranks[prior]:
            choices.append((2, rank, card.slot, "replace_ego", key))
        choices.append((3, -rarity, card.slot, "ego_shards", key))

    result: list[tuple[int, str]] = []
    occupied: set[tuple[str, int]] = set()
    for _, _, slot, action, key in sorted(choices):
        if any(selected == slot for selected, _ in result):
            continue
        if action != "ego_shards":
            if key in occupied:
                continue
            occupied.add(key)
        result.append((slot, action))
        if len(result) == count:
            break
    return result


def recommendations(header: Header, screen: rp.RewardScreen, weights: PackWeights) -> dict[str, list[int]]:
    """按既有策略给出唯一识别的卡位。已有预选时无法判断具体卡位，不重复推荐。"""
    result: dict[str, list[int]] = {"identity_slots": [], "ego_slots": []}
    if not screen.page_ok or screen.layout != header.layout.name or header.picked_identity or header.picked_ego:
        return result
    ranks = {item.identity_id: i for i, item in enumerate(weights.identities)}
    ids = [(ranks[c.chosen.identity_id], c.slot) for c in screen.identities
           if c.chosen and c.chosen.identity_id in ranks and c.shard_verified is not False]
    result["identity_slots"] = [slot for _, slot in sorted(ids)[:header.layout.required_identity]]
    result["ego_slots"] = [slot for slot, _ in ego_options(screen, weights, header.layout.required_ego)]
    return result
