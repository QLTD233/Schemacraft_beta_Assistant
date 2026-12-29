"""蜘蛛巢之刃良秀的局内一次性防御设置。"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ..app import paths
from ..app.config import runtime_config
from ..capture.input import formation_click as click
from ..run.state import RunState
from ..run.updates import Update
from ..waiting import polls
from . import clearance
from . import rewardpick as rp
from .formation import has_counter_title, read_counter
from .labels import ui_matches

SOURCE = "ryoshu_defense"
DEFENSE = (1563, 1278, 216, 73)
FORMATION = (1303, 1276, 224, 75)
DISABLE = (1811, 302, 635, 100)
TITLE = (1910, 144, 590, 83)


def target(state: RunState) -> tuple[int, int] | None:
    if any(e.get("source") == SOURCE for e in state.events):
        return None
    members = sorted(state.enlisted, key=lambda m: int(m.sinner))
    for i, m in enumerate(members):
        if m.sinner == "04" and m.identity.identity_id == "10415":
            return (235, 509, 783, 1051, 1321, 1595)[i % 6], (514, 921)[i // 6]
    return None


def on_page(img: Any) -> bool:
    return (clearance.blue_state(rp._crop(img, DEFENSE))[0]
            and ui_matches("不使用", rp._ocr_any(rp._crop(img, DISABLE))))


def selected(img: Any) -> bool:
    return on_page(img) and "蜘蛛巢之刃良秀" in rp._compact(rp._ocr_any(rp._crop(img, TITLE)))


def disabled(img: Any) -> bool:
    # 选项只有边框高亮，覆盖率低于底部标签。
    return selected(img) and clearance.blue_state(rp._crop(img, DISABLE))[2] >= 0.08


def ensure(window: Any, state: RunState | None, log: Callable[[str], None]) -> bool:
    from .session import grab_game

    if not state or not (point := target(state)) or not runtime_config(paths.root()).guard_ryoshu:
        return True

    def wait(check: Callable[[Any], bool]) -> Any:
        for _ in polls(0.35):
            frame = grab_game(window)
            if check(frame):
                return frame
        return None

    def formation(img: Any) -> bool:
        return (clearance.blue_state(rp._crop(img, FORMATION))[0]
                and ui_matches("防御策略", rp._ocr_any(rp._crop(img, DEFENSE)))
                and (read_counter(img) is not None or has_counter_title(img)))

    frame = grab_game(window)
    if formation(frame):
        click(window, 1671, 1314)
        frame = wait(on_page)
    if frame is None or not on_page(frame):
        log("未核实防御策略页，停止编队")
        return False
    click(window, *point)
    frame = wait(selected)
    if frame is None:
        log("所选卡与蜘蛛巢之刃良秀不符，未更改防御策略")
        return False
    if not disabled(frame):
        click(window, 2128, 352)
        if wait(disabled) is None:
            log("未确认良秀的「不使用」高亮，停止编队")
            return False
    update = Update(state, SOURCE)
    update.changes.append({"sinner": "04", "identity_id": "10415", "defense": "off"})
    if not update.commit(log):
        return False
    click(window, 1415, 1313)
    if wait(formation) is None:
        log("未能返回编队页，停止")
        return False
    return True
