"""精英关卡「精锐奖励：选择」页：读卡、按权重决定 替换/编入/成长/拒绝。

页面（2560×1440 基准，按宽度等比缩放）：

* 标题 ``精锐奖励：选择``（sign_ocr_2），右下 ``确认``（sign_ocr_1，选中后背景变蓝）；
* card_1：``替换人格``。上方 s1 是当前队伍里的那张卡，下面 1–3 张待选卡；
* card_2：``人格出战``（编入）。ocr1=罪人+人格名，ocr2=cost；面板可能出现
  ``已达编队上限`` 提示；
* card_3：``成长``（固定给已有罪人 3 残片）；card_4：``拒绝``。

决策：替换/编入带来的优先级提升取较大者；两者都无提升（或编队已满、编入人格
较差）时选成长。
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from ..app import paths
from ..app import strategy as strategy_mod
from ..app.options import IdentityChoice, load_choices, load_egos
from ..run.state import replacement_refund, sync_costs
from . import rewardpick as rp
from .labels import ui_matches

PAGE_BOXES: dict[str, tuple[int, int, int, int]] = {
    "title": (85, 209, 366, 71),
    "confirm": (2169, 1314, 156, 89),
    "replace": (78, 353, 559, 922),
    "enlist": (704, 353, 559, 922),
    "growth": (1330, 347, 559, 922),
    "refuse": (1949, 346, 559, 922),
}

# s1：folder1（2 张待选卡）与 folder2（3 张/1 张待选卡）的父框略有差异
S1_RECT_2 = (117, 501, 483, 222)
S1_RECT_3 = (111, 501, 494, 218)
S1_REF = (483, 222)
S1_REL: dict[str, tuple[int, int, int, int]] = {
    "cost": (452, 7, 23, 36),
    "name": (22, 134, 243, 60),
}

# 待选卡：以 folder1 的 g1（159×280）为参考；folder2 的卡片（150×279）等比缩放
G_SLOTS_2: tuple[tuple[int, int, int, int], ...] = (
    (200, 792, 159, 280),
    (361, 792, 159, 280),
)
G_SLOTS_3: tuple[tuple[int, int, int, int], ...] = (
    (126, 796, 150, 279),
    (288, 796, 150, 279),
    (449, 797, 150, 279),
)
G_REF = (159, 280)
G_REL: dict[str, tuple[int, int, int, int]] = {
    "cost": (130, 0, 26, 40),
    "name": (15, 166, 135, 68),
}

DETAIL_BOXES: dict[str, tuple[int, int, int, int]] = {
    "title": (315, 195, 420, 95),
    "confirm": (2085, 1300, 370, 125),
}
# 替换人格详情页的候选卡数量不固定（2 张 / 3 张，1 张极少见），不再写死卡框；
# 用卡片顶部亮边框在 y=478..512 的横向亮段来定位每张待选卡（2560 基准坐标）。
DETAIL_CARD_TOP_BAND = (478, 512)
DETAIL_CARD_Y = 481
DETAIL_CARD_H = 580
DETAIL_CARD_X_RANGE = (800, 2350)
DETAIL_CARD_MIN_RUN = 80

CARD2_TEXT = (787, 494, 412, 139)
CARD2_COST = (1126, 685, 52, 60)

# 成长选项固定给已有罪人 3 枚残片；累计消耗按人格费用计算
GROWTH_SHARDS = 3
def sync_asset_value(level: int | None, cost: int | None = None) -> int:
    """同步等级折算成累计升级价值（残片数）；未知等级按 0 计。"""

    if level is None:
        return 0
    return sum(sync_costs(cost)[:max(0, int(level) - 1)])


@dataclass
class EliteCard:
    slot: int
    rect: tuple[int, int, int, int]
    cost: int | None = None
    cost_score: float = 0.0
    name: str = ""
    candidates: list[IdentityChoice] = field(default_factory=list)
    score: float = 0.0
    valid: bool = False

    def chosen(self) -> IdentityChoice | None:
        return self.candidates[0] if len(self.candidates) == 1 else None

    @property
    def ambiguous(self) -> bool:
        return len(self.candidates) > 1

    def label(self) -> str:
        if not self.candidates:
            return f"unknown（{self.name}，跳过）"
        if len(self.candidates) == 1:
            c = self.candidates[0]
            return f"{c.sinner_zh}·{c.name}"
        return f"{self.name or '?'} 候选{len(self.candidates)}"


@dataclass
class EliteScreen:
    page_ok: bool = False
    title_text: str = ""
    confirm_text: str = ""
    confirm_blue: bool = False
    confirm_depth: float = 0.0
    confirm_frac: float = 0.0
    candidate_layout: str = ""
    common_sinner: str = ""
    current: EliteCard = field(default_factory=lambda: EliteCard(0, (0, 0, 0, 0)))
    replacements: list[EliteCard] = field(default_factory=list)
    enlist: EliteCard = field(default_factory=lambda: EliteCard(2, (0, 0, 0, 0)))
    enlist_limit: bool = False
    enlist_panel_text: str = ""
    compact_layout: bool = False

    def describe(self) -> list[str]:
        lines = [
            f"页面: {'精锐奖励选择' if self.page_ok else '未知'} "
            f"确认背景（仅供参考）: {'蓝' if self.confirm_blue else '灰'}",
            f"替换人格(待选{len(self.replacements)}张，布局={self.candidate_layout}"
            f"{'，罪人=' + self.common_sinner if self.common_sinner else ''}):",
            f"  s1: {self.current.label()} cost{self.current.cost}",
        ]
        lines.extend(f"  g{c.slot}: {c.label()} cost{c.cost}" for c in self.replacements)
        lines.append(
            f"第二项候选: {self.enlist.label()} cost{self.enlist.cost}"
            + (" [已达编队上限]" if self.enlist_limit else "")
        )
        return lines


def _scale(rect: tuple[int, int, int, int], scale: float) -> tuple[int, int, int, int]:
    return rp._scale_rect(rect, scale)


def _elite_name(text: str) -> str:
    # 实机精锐小卡及详情页的俄文字形误读。仍由候选罪人和本局记录区分同名人格。
    if rp._compact(text).casefold() in {"aebfitb协会北部3科", "aebb协会北部3"}:
        return "Девять协会 北部3科"
    return text


def _match_by_name(
    text: str, roster: Sequence[IdentityChoice], cost: int | None
) -> list[tuple[IdentityChoice, float]]:
    """名字模糊匹配（与奖励选择页同口径：名册词典 + SequenceMatcher，默认阈值 0.55）。

    cost 只用于在同名候选中优先筛选，不会把显示 cost 与名册不一致的候选过滤掉。
    """

    base = rp.match_identities(_elite_name(text), roster=list(roster))
    if not base:
        return []
    if cost is not None:
        same = [(c, s) for c, s in base if c.cost == cost]
        if same:
            return same
    return base


def _read_card(
    bgr: np.ndarray[Any, Any],
    rect_base: tuple[int, int, int, int],
    rel: dict[str, tuple[int, int, int, int]],
    ref: tuple[int, int],
    slot: int,
    roster: Sequence[IdentityChoice],
    lexicon: Sequence[str],
    reader: Any,
    scale: float,
) -> EliteCard:
    rect = _scale(rect_base, scale)
    cost_rect = rp._expand_rect(rp._sub_rect(rect, rel["cost"], ref), 10)
    cost, cost_score = rp.read_cost_digit(rp._crop(bgr, cost_rect))
    name_rect = rp._sub_rect(rect, rel["name"], ref)
    name = rp.read_card_name(bgr, name_rect, reader=reader, lexicon=lexicon)
    # 精锐奖励页卡面 cost 可能与名册登记不一致（例：剑契组杀手 显示3 / 名册1），
    # 因此先按名字匹配，cost 只在同名候选里做优先筛选，不做硬过滤。
    matches = _match_by_name(name, roster, cost)
    candidates = [c for c, _s in matches]
    score = matches[0][1] if matches else 0.0
    return EliteCard(
        slot=slot,
        rect=rect,
        cost=cost,
        cost_score=cost_score,
        name=name,
        candidates=candidates,
        score=score,
        valid=bool(candidates),
    )


def _read_replacements(
    bgr: np.ndarray[Any, Any],
    roster: Sequence[IdentityChoice],
    lexicon: Sequence[str],
    reader: Any,
    scale: float,
) -> tuple[str, list[EliteCard], tuple[int, int, int, int]]:
    """判定待选卡布局：3 张（folder2）、2 张（folder1）或 1 张（folder2 的 g2 位置）。"""

    cards3 = [
        _read_card(bgr, rect, G_REL, G_REF, i + 1, roster, lexicon, reader, scale)
        for i, rect in enumerate(G_SLOTS_3)
    ]
    # 卡面是否存在不能只看姓名能否匹配：名字 OCR 失败时 cost 仍能稳定读出
    # （真实卡位 cost 分数约 0.9+，错位读取约 0.5-0.77）。这样单张卡名读坏时
    # 也不会把 3 张误判成 1 张/2 张布局。
    def present(cards: Sequence[EliteCard]) -> list[EliteCard]:
        return [c for c in cards if c.valid or c.cost_score >= 0.85]

    valid3 = present(cards3)
    if len(valid3) >= 2:
        return "three", cards3, S1_RECT_3
    cards2 = [
        _read_card(bgr, rect, G_REL, G_REF, i + 1, roster, lexicon, reader, scale)
        for i, rect in enumerate(G_SLOTS_2)
    ]
    valid2 = present(cards2)
    if len(valid2) >= 2:
        return "two", cards2, S1_RECT_2
    if valid3 and len(valid3) == 1:
        return "one", valid3, S1_RECT_3
    if valid2:
        return "two", cards2, S1_RECT_2
    return "three", cards3, S1_RECT_3


def _filter_by_sinner(card: EliteCard, sinner: str) -> None:
    if not sinner or not card.candidates:
        return
    kept = [c for c in card.candidates if c.sinner_zh == sinner]
    if kept:
        card.candidates = kept


def resolve_current_from_team(screen: EliteScreen, team_ids: list[str]) -> bool:
    """用待选卡确认罪人，再以本局编队记录核对当前人格。"""
    candidates = [{c.sinner for c in card.candidates}
                  for card in screen.replacements if card.valid and card.candidates]
    common = set.intersection(*candidates) if candidates else set()
    if len(common) != 1:
        # 小卡偶尔把俄文识别成别的协会。需上方原人格匹配本局，且至少两张候选支持同一罪人。
        common = {c.sinner for c in screen.current.candidates if c.identity_id in team_ids
                  and sum(c.sinner in group for group in candidates) >= 2}
    if len(common) != 1:
        return False
    code = next(iter(common))
    held = [c for c in load_choices() if c.sinner == code and c.identity_id in team_ids]
    if len(held) != 1:
        return False
    current = held[0]
    screen.current.candidates = [current]
    screen.common_sinner = current.sinner_zh
    for card in screen.replacements:
        card.candidates = [c for c in card.candidates if c.sinner == code]
    return True


def _read_enlist(
    bgr: np.ndarray[Any, Any],
    roster: Sequence[IdentityChoice],
    lexicon: Sequence[str],
    reader: Any,
    scale: float,
) -> tuple[EliteCard, str]:
    name_rect = _scale(CARD2_TEXT, scale)
    text_crop = rp._crop(bgr, name_rect)
    from . import japanese

    sinner_hint = ""
    if japanese.enabled() and reader is None:
        lines = japanese.rows(text_crop, 145)
        if len(lines) >= 2:
            heading = japanese.raw(lines[0][2]).replace("フアウスト", "ファウスト")
            sinner_hint = next((zh for jp, zh in japanese.data()["罪人"].items() if heading.endswith(jp)), "")
            if sinner_hint:
                x, y, w, h = japanese.box(name_rect)
                offset = lines[0][1] + 1
                name_rect = (x, y + offset, w, h - offset)
                lexicon = [c.name for c in roster if c.sinner_zh == sinner_hint]
    text = rp.read_card_name(bgr, name_rect, reader=reader, lexicon=lexicon)
    cost_crop = rp._crop(bgr, rp._expand_rect(_scale(CARD2_COST, scale), 8))
    cost, cost_score = rp.read_cost_digit(cost_crop)
    matches = _match_by_name(text, roster, cost)
    sinner = sinner_hint or rp._find_sinner(text)
    if sinner and matches:
        kept = [(c, s) for c, s in matches if c.sinner_zh == sinner]
        if kept or sinner_hint:
            matches = kept
    candidates = [c for c, _s in matches]
    card = EliteCard(
        slot=2,
        rect=_scale(PAGE_BOXES["enlist"], scale),
        cost=cost,
        cost_score=cost_score,
        name=text,
        candidates=candidates,
        score=matches[0][1] if matches else 0.0,
        valid=bool(candidates),
    )
    return card, text


def _panel_ocr_text(
    bgr: np.ndarray[Any, Any],
    rect_base: tuple[int, int, int, int],
    reader: Any,
    scale: float,
) -> str:
    crop = rp._crop(bgr, _scale(rect_base, scale))
    if crop.size == 0:
        return ""
    texts = [
        rp._call_reader(reader, cv2.cvtColor(crop, cv2.COLOR_BGR2RGB)),
        rp._call_reader(reader, rp._white_rgb(crop)),
        rp._call_reader(reader, rp._gray_rgb(rp._bright_mask(crop))),
        rp._call_reader(reader, rp._gray_rgb((cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) > 85).astype(np.uint8) * 255)),
    ]
    best = ""
    for t in texts:
        if len(rp._compact(t)) > len(rp._compact(best)):
            best = t
    return best


def _confirm_blue(bgr: np.ndarray[Any, Any], scale: float) -> tuple[bool, float, float]:
    crop = rp._crop(bgr, _scale(PAGE_BOXES["confirm"], scale))
    if crop.size == 0:
        return False, 0.0, 0.0
    b, g, r = (crop[:, :, i].astype(np.int32) for i in range(3))
    depth = b - np.maximum(g, r)
    mean = float(depth.mean())
    frac = float((depth > 30).mean())
    return (mean >= 30.0 or frac >= 0.2), mean, frac


def retry_pair(
    grab: Callable[[], Any], same_page: Callable[[Any], bool],
    click: Callable[[int, int], None], card: tuple[int, int], confirm: tuple[int, int],
    log: Callable[[str], None],
) -> Callable[[], Any]:
    """首次确认后复用原等待时限。只补点，不重算奖励或重复预写。"""
    import time

    from ..capture.recovery import active_time
    from .replace import read_replace_dialog

    due = active_time() + 10

    def read() -> Any:
        nonlocal due
        frame = grab()
        if active_time() < due or not same_page(frame) or read_replace_dialog(frame):
            return frame
        log("精锐奖励仍在原页，重新点选原卡面并确认")
        next_attempt = active_time() + 5
        click(*card)
        time.sleep(.55)
        frame = grab()
        if same_page(frame) and not read_replace_dialog(frame):
            click(*confirm)
            time.sleep(.8)
            frame = grab()
        due = next_attempt
        return frame
    return read


def page_title(bgr: Any, reader: Any = None) -> tuple[str, bool]:
    x, y, w, h = PAGE_BOXES["title"]
    for shift in (0, 144):
        box = _scale((x, y - shift, w, h), bgr.shape[1] / 2560)
        text = rp._compact(rp._ocr_any(rp._crop(bgr, box), expected="精锐奖励", reader=reader))
        if ui_matches("精锐", text) or (ui_matches("奖励", text) and ui_matches("选择", text)):
            return text, bool(shift)
    return "", False


def panel_rect(rect: tuple[int, int, int, int], scale: float = 1.0) -> tuple[int, int, int, int]:
    x, y, w, h = rect
    return round(260 * scale + .8 * x), round(80 * scale + .8 * y), round(.8 * w), round(.8 * h)


def read_elite_screen(
    bgr: np.ndarray[Any, Any],
    *,
    roster: Sequence[IdentityChoice] | None = None,
    reader: Any = None,
) -> EliteScreen:
    """读一帧「精锐奖励：选择」界面。``bgr`` 为 OpenCV BGR 图像。"""

    if bgr is None or bgr.size == 0:
        return EliteScreen()
    _h, w = bgr.shape[:2]
    scale = w / 2560.0
    roster = list(roster) if roster is not None else load_choices()
    lexicon = [c.name for c in roster]

    screen = EliteScreen()
    screen.title_text, screen.compact_layout = page_title(bgr, reader)
    screen.confirm_text = rp._compact(
        rp._ocr_any(rp._crop(bgr, _scale(PAGE_BOXES["confirm"], scale)), expected="确认", reader=reader)
    )
    screen.page_ok = ((ui_matches("精锐", screen.title_text) or ui_matches("奖励", screen.title_text))
                      and ui_matches("确认", screen.confirm_text))
    screen.confirm_blue, screen.confirm_depth, screen.confirm_frac = _confirm_blue(bgr, scale)
    if not screen.page_ok:
        return screen

    # 新版只缩小四个奖励面板。先还原读卡坐标，再把点击框映回原画面。
    if screen.compact_layout:
        body = rp._crop(bgr, panel_rect((0, 0, w, _h), scale))
        bgr = cv2.resize(body, (w, _h), interpolation=cv2.INTER_CUBIC)
    layout_name, replacements, s1_rect = _read_replacements(bgr, roster, lexicon, reader, scale)
    screen.candidate_layout = layout_name
    screen.replacements = replacements
    screen.current = _read_card(bgr, s1_rect, S1_REL, S1_REF, 0, roster, lexicon, reader, scale)

    # 用 s1 + 待选卡候选人交集确定罪人（s1 OCR 可能只读出部分名字）
    sets = [
        {c.sinner_zh for c in card.candidates}
        for card in [screen.current, *[c for c in replacements if c.valid]]
        if card.candidates
    ]
    common = set.intersection(*sets) if sets else set()
    if len(common) == 1:
        screen.common_sinner = next(iter(common))
        _filter_by_sinner(screen.current, screen.common_sinner)
        for card in replacements:
            _filter_by_sinner(card, screen.common_sinner)

    screen.enlist, _enlist_raw = _read_enlist(bgr, roster, lexicon, reader, scale)
    panel_text = _panel_ocr_text(bgr, PAGE_BOXES["enlist"], reader, scale)
    compact_panel = rp._compact(panel_text)
    screen.enlist_panel_text = panel_text
    if screen.compact_layout:
        for card in [screen.current, screen.enlist, *screen.replacements]:
            card.rect = panel_rect(card.rect, scale)
    screen.enlist_limit = any(
        key in compact_panel for key in ("编队上限", "现有人格移除", "选择1名现有人格", "已达编队")
    )
    return screen


# --- 权重与决策 -----------------------------------------------------------


@dataclass
class EliteContext:
    scores: dict[str, int] = field(default_factory=dict)
    costs: dict[str, int] = field(default_factory=dict)
    team_ids: list[str] = field(default_factory=list)
    capacity: int | None = None
    sinners: dict[str, str] = field(default_factory=dict)
    weights: dict[str, int] = field(default_factory=dict)
    team_levels: dict[str, int] = field(default_factory=dict)
    growth_shards: int = GROWTH_SHARDS
    displayed_costs: dict[str, int] = field(default_factory=dict)
    plane: int = 0
    formation_order: tuple[str, ...] = ()

    def score(self, identity_id: str) -> int:
        if identity_id in self.scores:
            return self.scores[identity_id]
        cost = self.costs.get(identity_id)
        if cost is None:
            return -1_000_000
        return cost * 100_000 - 50_000

    def weight(self, identity_id: str) -> int | None:
        """人格权重（0-9）；用于残片/权重同单位的收益比较。"""

        if not identity_id:
            return None
        if identity_id in self.weights:
            return int(self.weights[identity_id])
        cost = self.costs.get(identity_id)
        if cost is not None:
            return int(cost)
        sc = self.scores.get(identity_id)
        if sc is None:
            return None
        return max(0, (int(sc) + 99_999) // 100_000)


def identity_scores(weights: Any) -> tuple[dict[str, int], dict[str, int]]:
    """把 PackWeights 的顺序转成 ``(score, weight)``：权重高优先，同权重按列表顺序。"""

    scores: dict[str, int] = {}
    weight_map: dict[str, int] = {}
    for idx, item in enumerate(weights.identities):
        scores[item.identity_id] = int(item.weight) * 100_000 - idx
        weight_map[item.identity_id] = int(item.weight)
    return scores, weight_map


def load_elite_weights(
    *,
    strategy_name: str | None = None,
    root: Path | None = None,
    weights_path: str | Path | None = None,
    acquisition: bool = True,
) -> strategy_mod.PackWeights:
    from ..app.config import runtime_config
    from ..run.state import RunState, default_path
    from .sinnerpack import make_plan

    root = Path(root) if root is not None else paths.root()
    cfg = runtime_config(root)
    pairs = [(c.identity_id, c.cost) for c in load_choices()]
    ego_ids = [e.ego_id for e in load_egos()]
    name = strategy_name or cfg.strategy
    if weights_path is not None:
        raw = strategy_mod.load_weights(weights_path, pairs, ego_ids)
    else:
        raw = strategy_mod.load_profiles(root, {
            "identities": name, "egos": cfg.ego_strategy, "packs": cfg.pack_strategy,
        }, pairs, ego_ids)
    if not acquisition:
        return raw
    state = RunState.load() if default_path().is_file() else None
    return make_plan(raw, cfg, state).effective(raw)


def build_context(
    *,
    weights: Any | None = None,
    team_ids: Sequence[str] = (),
    capacity: int | None = None,
    team_levels: dict[str, int] | None = None,
    growth_shards: int = GROWTH_SHARDS,
    plane: int = 0,
) -> EliteContext:
    weights = weights if weights is not None else load_elite_weights()
    roster = load_choices()
    scores, wmap = identity_scores(weights)
    return EliteContext(
        scores=scores,
        formation_order=getattr(weights, "formation_order", ()),
        costs={c.identity_id: c.cost for c in roster},
        team_ids=[str(x) for x in team_ids if str(x)],
        capacity=capacity,
        sinners={c.identity_id: c.sinner_zh for c in roster},
        weights=wmap,
        team_levels=dict(team_levels or {}),
        growth_shards=growth_shards,
        plane=plane,
    )


@dataclass
class EliteDecision:
    option: str = "growth"  # replace / enlist / growth / refuse
    target_slot: int = 0
    replace_id: str = ""
    enlist_id: str = ""
    replace_gain: int = 0
    enlist_gain: int = 0
    blocked_replace: str = ""
    blocked_enlist: str = ""
    # 编入（选项 2）替换当前人格时的残片/等级信息
    enlist_remove_id: str = ""
    enlist_old_level: int | None = None
    enlist_new_level: int | None = None
    enlist_refund: int | None = None
    enlist_shard_delta: int = 0
    enlist_upgrade: bool = False
    enlist_needs_dialog: bool = False
    reasons: list[str] = field(default_factory=list)

    def describe(self) -> list[str]:
        lines = [f"决策: {self.option} 原因: {'; '.join(self.reasons)}"]
        if self.option == "replace":
            lines.append(f"  替换为 slot {self.target_slot} {self.replace_id} (提升 {self.replace_gain})")
        elif self.option == "enlist":
            extra = ""
            if self.enlist_remove_id:
                extra = (
                    f"；换下 {self.enlist_remove_id}"
                    f"（等级 {self.enlist_old_level}→{self.enlist_new_level}，"
                    f"残片相对成长 {self.enlist_shard_delta:+d}）"
                )
            action = "替换为" if self.enlist_remove_id else "新增编入"
            lines.append(f"  第二项{action} {self.enlist_id} (提升 {self.enlist_gain}){extra}")
        replace_note = f"（不可选：{self.blocked_replace}）" if self.blocked_replace else ""
        enlist_note = f"（不可选：{self.blocked_enlist}）" if self.blocked_enlist else ""
        ls = [
            f"替换评估: 收益 {self.replace_gain}{replace_note}",
            f"编入评估: 收益 {self.enlist_gain}{enlist_note}",
        ]
        return lines + ls


def apply_display_cost(ctx: EliteContext, identity_id: str, displayed: int | None) -> None:
    """卡面实战 cost 与图鉴基础值不同：默认权重(=图鉴 cost)时以卡面显示值覆盖。"""

    if not identity_id or displayed is None:
        return
    ctx.displayed_costs[identity_id] = displayed
    base_cost = ctx.costs.get(identity_id)
    cur = ctx.weight(identity_id)
    if cur is not None and base_cost is not None and int(cur) != int(base_cost):
        return  # 用户自定义权重，不被卡面 cost 覆盖
    old = int(cur) if cur is not None else int(base_cost or 0)
    ctx.weights[identity_id] = int(displayed)
    if identity_id in ctx.scores and displayed != old:
        ctx.scores[identity_id] += (int(displayed) - old) * 100_000


def _apply_screen_costs(screen: EliteScreen, ctx: EliteContext) -> None:
    if screen.current.candidates:
        apply_display_cost(ctx, screen.current.candidates[0].identity_id, screen.current.cost)
    for card in screen.replacements:
        if card.candidates:
            apply_display_cost(ctx, card.candidates[0].identity_id, card.cost)
    if screen.enlist.candidates:
        apply_display_cost(ctx, screen.enlist.candidates[0].identity_id, screen.enlist.cost)


def _decide_enlist(
    screen: EliteScreen,
    ctx: EliteContext,
    d: EliteDecision,
    current_choice: IdentityChoice | None,
    cur_score: int | None,
    *,
    enlist_old_level: int | None,
    enlist_new_level: int | None,
) -> None:
    """选项 2（人格出战/编入）：可能直接加入，也可能触发替换弹窗分解旧人格。

    残片口径（与成长选项的 +3 残片比较）：
    - 替换旧人格：按旧同步等级计算返还量 ``refund``，新人格以 ``new_level`` 直接入队；
      相对成长的残片折合 = ``refund - growth_shards + U(new_level) - U(old_level)``；
    - 不替换直接加入：无分解残片，相对成长损失 ``growth_shards``，但新人格等级价值为 U(new_level)；
    按当前图式和新人格权重将权重差折为残片，独立预览缺少图式时按 1:1。
    """

    enlist_choice = (
        screen.enlist.candidates[0]
        if screen.enlist.valid and screen.enlist.candidates
        else None
    )
    if not enlist_choice:
        d.blocked_enlist = "未识别编入人格"
        return
    enlist_id = enlist_choice.identity_id
    d.enlist_id = enlist_id
    escore = ctx.score(enlist_id)
    w_new = ctx.weight(enlist_id)
    sinner = ctx.sinners.get(enlist_id, enlist_choice.sinner_zh)

    same = [x for x in ctx.team_ids if ctx.sinners.get(x) == sinner]
    full = ctx.capacity is not None and len(ctx.team_ids) >= ctx.capacity
    must_replace = bool(same) or screen.enlist_limit or (full and not same)
    victim = ""
    if same:
        victim = same[0]
    elif must_replace and ctx.team_ids:
        victim = min(ctx.team_ids, key=lambda x: ctx.score(x))
    if must_replace and not victim:
        d.blocked_enlist = "已达编队上限但无法确定要替换的人格"
        return

    if victim:
        d.enlist_remove_id = victim
        d.enlist_needs_dialog = True
        w_old = ctx.weight(victim)
        if w_new is None or w_old is None:
            d.blocked_enlist = "无法确定权重大小"
            return
        weight_gain = w_new - w_old
        old_level = enlist_old_level if enlist_old_level is not None else ctx.team_levels.get(victim)
        new_level = enlist_new_level
        d.enlist_old_level = old_level
        d.enlist_new_level = new_level
        if weight_gain <= 0:
            d.blocked_enlist = "编入人格较差"
            return
        d.enlist_upgrade = True
        if old_level is None or new_level is None:
            # 主页面看不到替换弹窗里的等级：先按可尝试提升处理，打开弹窗后再最终决定
            d.enlist_gain = ctx.score(enlist_id) - ctx.score(victim) + 100_000
            d.reasons.append("第二项为同罪人替换，需打开弹窗读取新旧等级")
            return
        old_cost = ctx.displayed_costs.get(victim, ctx.costs.get(victim))
        refund = replacement_refund(victim, old_cost, old_level)
        d.enlist_refund = refund
        if refund == 0:
            d.reasons.append("换下 I 级人格，返还 0 残片")
        shard_delta = (
            refund
            - ctx.growth_shards
            + sync_asset_value(new_level, ctx.displayed_costs.get(enlist_id, ctx.costs.get(enlist_id)))
            - sync_asset_value(old_level, old_cost)
        )
        d.enlist_shard_delta = shard_delta
        benefit = strategy_mod.upgrade_value(ctx.plane, weight_gain, w_new)
        net_units = benefit + shard_delta
        d.enlist_gain = ctx.score(enlist_id) - ctx.score(victim) + round((net_units - weight_gain) * 100_000)
        if net_units < 0:
            d.blocked_enlist = (
                f"替换收益不足(权重+{weight_gain}, 残片/等级折合{shard_delta:+d})"
            )
            d.enlist_gain = 0
        elif net_units == 0 and d.enlist_gain <= 0:
            d.enlist_gain = 1
        return

    # 不需要替换：直接加入编队（队伍未满 / 未提示上限）
    ref_id = ""
    if ctx.team_ids:
        ref_id = min(ctx.team_ids, key=lambda x: ctx.score(x))
    elif current_choice is not None:
        ref_id = current_choice.identity_id
    w_ref = ctx.weight(ref_id) if ref_id else None
    if w_new is None or (ref_id and w_ref is None):
        d.blocked_enlist = "无法确定权重大小"
        return
    weight_gain = w_new - (w_ref or 0)
    new_level = enlist_new_level
    d.enlist_new_level = new_level
    if weight_gain <= 0 and ctx.plane < 4:
        d.blocked_enlist = "编入人格较差"
        return
    d.enlist_upgrade = True
    new_cost = ctx.displayed_costs.get(enlist_id, ctx.costs.get(enlist_id))
    shard_delta = -ctx.growth_shards + sync_asset_value(new_level, new_cost)
    d.enlist_shard_delta = shard_delta
    benefit = strategy_mod.upgrade_value(ctx.plane, weight_gain, w_new)
    net_units = benefit + shard_delta
    base_score = escore - (ctx.score(ref_id) if ref_id else 0)
    d.enlist_gain = base_score + round((net_units - weight_gain) * 100_000)
    if net_units < 0:
        d.blocked_enlist = (
            f"编入收益不足(权重+{weight_gain}, 残片/等级折合{shard_delta:+d})"
        )
        d.enlist_gain = 0
    elif net_units == 0 and d.enlist_gain <= 0:
        d.enlist_gain = 1


def late_identity_key(cid: str, team: list[str], scores: dict[str, int], weight: int,
                      plane: int, position: dict[str, int]) -> tuple[int, int, int]:
    """team 是选取后的队伍。先比较目标权重，同档再看能否进前排和用户顺序。"""
    from .formation import frontline_count

    def rank(item: str) -> int:
        if item in position:
            return -position[item]
        return scores.get(item, -1_000_000)

    target = rank(cid)
    front = sum(rank(item) > target for item in team) < frontline_count(plane)
    return weight, int(front), scores.get(cid, -1_000_000)


def decide_elite(
    screen: EliteScreen,
    ctx: EliteContext,
    *,
    enlist_old_level: int | None = None,
    enlist_new_level: int | None = None,
) -> EliteDecision:
    """按权重 + 残片经济决定 替换人格 / 编入（可能替换）/ 成长 / 拒绝。

    * 选项 1「替换人格」是同罪人换人格，继承同步并结算返还，选择时只比较权重；
    * 选项 2「人格出战」可能触发替换弹窗：按旧人格费用和同步等级返还残片、新人格以弹窗等级加入；
      主页面阶段传 ``enlist_old_level``/``enlist_new_level`` 可在离线图片直接评估，
      实机流程会先打开弹窗读取等级后再用真实值重新决策。
    """

    d = EliteDecision()
    _apply_screen_costs(screen, ctx)
    current = screen.current
    current_choice = current.candidates[0] if current.candidates else None
    cur_score = ctx.score(current_choice.identity_id) if current_choice else None
    cur_name_l = rp.clean_name(current_choice.name).lower() if current_choice else ""

    # 1) 替换人格（继承同步，写入时结算返还）
    best_card: EliteCard | None = None
    best_choice: IdentityChoice | None = None
    best_score = -10**18
    for card in screen.replacements:
        if not card.valid or not card.candidates:
            continue
        choice = card.candidates[0]
        score = ctx.score(choice.identity_id)
        if score > best_score:
            best_score, best_card, best_choice = score, card, choice
    if not current_choice:
        d.blocked_replace = "当前人格未识别"
    elif "lcb" in cur_name_l:
        d.blocked_replace = "当前为 LCB 罪人"
    elif best_card is None or best_choice is None or best_score <= (cur_score or 0):
        d.blocked_replace = "没有更高优先度的可替换人格"
    else:
        d.replace_id = best_choice.identity_id
        d.target_slot = best_card.slot
        d.replace_gain = best_score - (cur_score or 0)
        if current_choice:
            new_w = ctx.weight(d.replace_id) or 0
            gain = new_w - (ctx.weight(current_choice.identity_id) or 0)
            d.replace_gain += round((strategy_mod.upgrade_value(ctx.plane, gain, new_w) - gain) * 100_000)

    # 2) 编入人格出战（可能替换当前人格）
    _decide_enlist(
        screen,
        ctx,
        d,
        current_choice,
        cur_score,
        enlist_old_level=enlist_old_level,
        enlist_new_level=enlist_new_level,
    )

    if ctx.plane >= 4:
        candidates = []
        if d.replace_gain > 0 and current_choice:
            candidates.append(("replace", d.replace_id, current_choice.identity_id))
        if d.enlist_id and d.enlist_upgrade:
            candidates.append(("enlist", d.enlist_id, d.enlist_remove_id))
        if candidates:
            positions = {cid: i for i, cid in enumerate(ctx.formation_order)}

            def key(item: tuple[str, str, str]) -> tuple[int, int, int]:
                _, cid, old = item
                team = [x for x in ctx.team_ids if x != old] + [cid]
                return late_identity_key(cid, team, ctx.scores, ctx.weight(cid) or 0, ctx.plane, positions)

            winner = max(candidates, key=key)
            d.option = winner[0]
            if d.option == "enlist":
                d.blocked_enlist = ""
            weight, front, _ = key(winner)
            d.reasons.append(f"后期优先目标权重 {weight}，预计{'前排' if front else '后排'}")
        else:
            d.reasons.append("没有可编入或可提升的人格，选择成长")
        return d

    # 两项都可提升人格时先比较目标权重，避免低权重新入队的差值盖过高权重替换。
    if d.replace_gain > 0 and d.enlist_id and d.enlist_upgrade:
        replacement = ctx.weight(d.replace_id)
        enlistment = ctx.weight(d.enlist_id)
        if replacement is not None and enlistment is not None and replacement != enlistment:
            d.option = "replace" if replacement > enlistment else "enlist"
            if d.option == "enlist":
                d.blocked_enlist = ""
            d.reasons.append(f"目标人格权重优先，替换 {replacement}，编入 {enlistment}")
            return d

    # 同权重或只有一项可提升时，沿用等级与残片收益判断。
    probe_enlist = (
        d.enlist_needs_dialog
        and bool(d.enlist_id)
        and not d.blocked_enlist
        and (d.enlist_old_level is None or d.enlist_new_level is None)
    )
    if probe_enlist:
        d.option = "enlist"
        d.reasons.append("编入有提升潜力，先打开替换弹窗读取等级再决定")
    elif d.replace_gain > 0 and d.replace_gain >= d.enlist_gain:
        d.option = "replace"
        d.reasons.append(f"替换人格提升更大(+{d.replace_gain})")
    elif d.enlist_gain > 0:
        d.option = "enlist"
        d.reasons.append(f"编入人格提升更大(+{d.enlist_gain})")
    else:
        d.option = "growth"
        d.reasons.append("替换/编入均无正面提升，选择成长(已有罪人+3残片)")
    return d


def target_center(screen: EliteScreen, decision: EliteDecision) -> tuple[int, int] | None:
    if decision.option == "replace":
        card = next((c for c in screen.replacements if c.slot == decision.target_slot), None)
        if card is None:
            return None
        x, y, w, h = card.rect
        return (x + w // 2, y + int(h * 0.55))
    if decision.option == "enlist":
        x, y, w, h = screen.enlist.rect
        return (x + w // 2, y + h // 2)
    return None


def is_replace_detail(bgr: np.ndarray[Any, Any], reader: Any = None) -> bool:
    """是否为「替换人格：X」详情页（主界面确认替换后进入的下一页）。"""

    if bgr is None or bgr.size == 0:
        return False
    scale = bgr.shape[1] / 2560.0
    x, y, w, h = DETAIL_BOXES["title"]
    for shift in (0, 144):
        box = _scale((x, y - shift, w, h), scale)
        if ui_matches("替换人格", rp._ocr_any(rp._crop(bgr, box), expected="替换人格", reader=reader)):
            return True
    return False


def replace_detail_candidates(bgr: np.ndarray[Any, Any]) -> list[tuple[int, int, int, int]]:
    """检测「替换人格」详情页右侧的待选卡框（按宽度分段，支持 2/3/1 张待选卡）。"""

    if bgr is None or bgr.size == 0:
        return []
    import cv2

    h, w = bgr.shape[:2]
    scale = w / 2560.0
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    y0 = max(0, int(DETAIL_CARD_TOP_BAND[0] * scale))
    y1 = min(h, max(y0 + 1, int(DETAIL_CARD_TOP_BAND[1] * scale)))
    x0 = max(0, int(DETAIL_CARD_X_RANGE[0] * scale))
    x1 = min(w, int(DETAIL_CARD_X_RANGE[1] * scale))
    if x1 <= x0:
        return []
    band = gray[y0:y1, x0:x1]
    if band.size == 0:
        return []
    on = band.max(axis=0) > 80
    min_run = max(10, int(DETAIL_CARD_MIN_RUN * scale))
    runs: list[tuple[int, int]] = []
    start: int | None = None
    for idx, val in enumerate(on):
        if val and start is None:
            start = idx
        elif not val and start is not None:
            if idx - start >= min_run:
                runs.append((start, idx))
            start = None
    if start is not None and len(on) - start >= min_run:
        runs.append((start, len(on)))
    cards: list[tuple[int, int, int, int]] = []
    for a, b in runs:
        ax = x0 + a
        bx = x0 + b
        cards.append(
            (
                round(ax / scale),
                DETAIL_CARD_Y,
                max(1, round((bx - ax) / scale)),
                DETAIL_CARD_H,
            )
        )
    return cards


def replace_detail_center(
    bgr: np.ndarray[Any, Any], slot: int, scale: float | None = None
) -> tuple[int, int] | None:
    cards = replace_detail_candidates(bgr)
    if not 1 <= slot <= len(cards):
        return None
    x, y, w, h = cards[slot - 1]
    if scale is None:
        scale = bgr.shape[1] / 2560.0
    return (round((x + w / 2) * scale), round((y + h * 0.5) * scale))


def read_detail_cards(bgr: Any, sinner: str, *, reader: Any = None) -> list[EliteCard]:
    """读「替换人格」详情页的待选卡（多套掩膜 + 名册词典纠错的模糊匹配）。

    详情页的文字可能比主页面更糊（例：``囟叶公司E.G，0：黄蜂〖变调〗``）。
    这里和主页面/奖励选择页一样用 ``_ocr_name(lexicon=...)`` 与默认 0.55 阈值；
    仍匹配不到时 ``valid=False``，由 :func:`detail_target_with_fallback` 按位置兜底。
    """
    boxes = replace_detail_candidates(bgr)
    if not sinner or not 1 <= len(boxes) <= 3:
        return []
    roster = [c for c in load_choices() if c.sinner_zh == sinner]
    if not roster:
        return []
    lexicon = [c.name for c in roster]
    scale = bgr.shape[1] / 2560.0
    cards: list[EliteCard] = []
    for index, box in enumerate(boxes):
        # The row is centred around x=1572. The cost diamond sits 157 px right.
        cx = round(1729 + (index - (len(boxes) - 1) / 2) * 444)
        x, _, width, _ = box
        if not x <= cx - 157 <= x + width:
            return []
        crop = rp._crop(bgr, _scale((cx - 51, 469, 102, 105), scale))
        cost, score = rp.read_cost_digit(cv2.resize(crop, (61, 63)))
        name_box = _scale((cx - 341, 794, 351, 93), scale)
        text = rp.read_card_name(bgr, name_box, reader=reader, lexicon=lexicon)
        matches = rp.match_identities(_elite_name(text), roster=roster)
        candidates = [c for c, _ in matches]
        cards.append(EliteCard(
            slot=index + 1, rect=_scale(box, scale), name=text, cost=cost, cost_score=score,
            candidates=candidates, score=matches[0][1] if matches else 0.0,
            valid=len(candidates) == 1,
        ))
    return cards


def verified_detail_target(
    screen: EliteScreen, decision: EliteDecision, cards: Sequence[EliteCard]
) -> tuple[int, int] | None:
    """Require the same set of unique identities and displayed costs, allowing reordering."""
    if decision.option != "replace" or not screen.common_sinner or not cards:
        return None

    def index_by_id(items: Sequence[EliteCard]) -> dict[str, EliteCard]:
        result: dict[str, EliteCard] = {}
        for card in items:
            choice = card.chosen()
            if (not card.valid or choice is None or choice.sinner_zh != screen.common_sinner
                    or card.cost is None or choice.identity_id in result):
                return {}
            result[choice.identity_id] = card
        return result

    before = index_by_id(screen.replacements)
    after = index_by_id(cards)
    if decision.replace_id not in before or before.keys() != after.keys():
        return None
    if any(card.cost != after[key].cost for key, card in before.items()):
        return None
    x, y, w, h = after[decision.replace_id].rect
    return x + w // 2, y + h // 2


def detail_target_with_fallback(
    screen: EliteScreen, decision: EliteDecision, cards: Sequence[EliteCard]
) -> tuple[tuple[int, int] | None, list[str]]:
    """详情页选卡目标：名字核对优先，核对不了就按主页面位置兜底。

    返回 ``(点击中心, 读取错误列表)``。读取错误只用于上报，调用方不应据此暂停流程：
    主页面第 i 张待选卡与详情页第 i 张卡是同一位置。即使详情页名字 OCR 失败
    （候选为空/歧义）或与主页面不一致，也按 ``decision.target_slot`` 的序号点对应位置。
    """

    errors: list[str] = []
    if decision.option != "replace":
        return None, errors
    by_slot = {card.slot: index for index, card in enumerate(screen.replacements)}
    target_index = by_slot.get(decision.target_slot)
    if target_index is None or target_index >= len(cards):
        errors.append(
            f"替换详情页缺少第 {decision.target_slot} 个位置（主页面 {len(screen.replacements)} 张，"
            f"详情页 {len(cards)} 张）"
        )
        return None, errors

    # 1) 能按名称/费用唯一核对时沿用原校验。
    strict = verified_detail_target(screen, decision, cards)
    if strict is not None:
        return strict, errors

    # 2) 核对失败的卡按位置采用主页面同一序号的候选。
    for index, main in enumerate(screen.replacements):
        if index >= len(cards):
            break
        detail = cards[index]
        main_choice = main.candidates[0] if main.candidates else None
        if main_choice is None:
            continue
        if detail.valid and len(detail.candidates) == 1:
            got = detail.candidates[0]
            if got.identity_id == main_choice.identity_id:
                continue
            errors.append(
                f"详情 {index + 1} 名称“{detail.name}”识别为 {got.identity_id}，"
                f"与主页 {index + 1}={main_choice.identity_id} 不一致，按位置采用主页"
            )
        elif detail.candidates:
            errors.append(
                f"详情 {index + 1} 名称“{detail.name}”候选不唯一，按位置采用主页 "
                f"{main_choice.identity_id}"
            )
        else:
            errors.append(
                f"详情 {index + 1} 名称“{detail.name}”未匹配到人格，按位置采用主页 "
                f"{main_choice.identity_id} {main_choice.name}"
            )
    x, y, w, h = cards[target_index].rect
    return (x + w // 2, y + h // 2), errors


def detail_confirm_center(scale: float = 1.0) -> tuple[int, int]:
    x, y, w, h = _scale(DETAIL_BOXES["confirm"], scale)
    return (x + w // 2, y + h // 2)


__all__ = [
    "CARD2_COST",
    "CARD2_TEXT",
    "DETAIL_BOXES",
    "G_REL",
    "G_SLOTS_2",
    "G_SLOTS_3",
    "PAGE_BOXES",
    "S1_REL",
    "EliteCard",
    "EliteContext",
    "EliteDecision",
    "EliteScreen",
    "build_context",
    "decide_elite",
    "detail_confirm_center",
    "detail_target_with_fallback",
    "identity_scores",
    "is_replace_detail",
    "load_elite_weights",
    "read_detail_cards",
    "read_elite_screen",
    "replace_detail_candidates",
    "replace_detail_center",
    "target_center",
    "verified_detail_target",
]
