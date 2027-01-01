"""主界面运行循环。共用单节点执行和整局监测。"""
from __future__ import annotations

import json
import os
import re
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from ..capture.input import click
from ..capture.recovery import active_time
from ..run import journal
from ..run.state import RunState, default_dir
from ..run.updates import battle, current
from . import (
    clearance,
    defense,
    elite,
    elitegrowth,
    event,
    formation,
    growth,
    mapread,
    pack,
    plane_record,
    report,
    rest,
    settlement,
    sinnerpack,
    temptation,
)
from . import rewardpick as rp
from .actions import WEEKLY_DONE
from .labels import ui_matches
from .maploop import MapLoop
from .mapmodel import locate_current

READY = "已进入局内监测"
PAUSED = 21


def pause_request(pid: int) -> Path:
    return default_dir() / f"pause-{pid}.request"


def checkpoint() -> Path:
    return default_dir() / "paused.json"


def grab_game(window: Any) -> Any:
    frame = window.grab()
    if not frame.pixels:
        raise ValueError(f"游戏客户区为 {frame.width}×{frame.height}，画面为空")
    rgb = np.frombuffer(frame.pixels, np.uint8).reshape(frame.height, frame.width, 3)
    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    if frame.width == 2560 and 1438 <= frame.height <= 1440:
        return bgr
    # 非 2560×1440 时统一缩放到分析基准尺寸；点击坐标由 _click_scaled 换算回真实客户区。
    if frame.width < 640 or frame.height < 360:
        raise ValueError(f"游戏客户区为 {frame.width}×{frame.height}，请设置窗口化 2560×1440")
    aspect = frame.width / frame.height
    if abs(aspect / (16 / 9) - 1) > 0.06:
        raise ValueError(f"游戏客户区为 {frame.width}×{frame.height}，请设置窗口化 2560×1440 或开启自动锁定")
    return cv2.resize(bgr, (2560, 1440), interpolation=cv2.INTER_LINEAR)


def _click_scaled(window: Any, x: float, y: float, **kwargs: Any) -> Any:
    """把 2560×1440 基准坐标换算成真实客户区坐标后点击。"""
    from ..capture.recovery import current_guard

    if current_guard() is not None:
        return click(window, x, y, **kwargs)
    info = getattr(window, "info", None)
    real_w = int(getattr(info, "client_width", 2560) or 2560)
    real_h = int(getattr(info, "client_height", 1440) or 1440)
    return click(window, x * real_w / 2560.0, y * real_h / 1440.0, **kwargs)


@dataclass
class Progress:
    plane: int
    encounter: str = ""
    waiting_clearance: bool = False
    last_retry: int = 3
    started: bool = False
    confirmed: bool = False
    boss_reward: bool = False
    route_memory: dict[str, Any] | None = None
    settled_plane: int = 0
    event_kind: str = ""



def preview(img: Any) -> Any:
    return cv2.resize(img, (160, 90), interpolation=cv2.INTER_AREA)


def map_signature(img: Any) -> list[Any] | None:
    """地图背景持续滚动。记录骰面、余量和灯徽，恢复时也检查队伍栏。"""
    if not mapread.visible_panel(img):
        return None
    hud = mapread.read_map_state(img)
    if hud.dice is None or hud.throws is None:
        return None
    here = locate_current(img)
    if here is None:
        # 重开游戏后地图会恢复默认放大比例。只为暂停校验缩放截图，
        # 实际选点仍由 monitor 先缩小地图，再读取原始画面。
        scale = 0.60
        reduced = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        hit = locate_current(reduced, threshold=0.70)
        if hit is None:
            return None
        here = (hit[0], round(hit[1] / scale), round(hit[2] / scale), hit[3])
    return [hud.dice, hud.throws, hud.extra, here[0], int(here[1]), int(here[2])]


def _formation_entry(img: Any) -> bool:
    return "开始编队" in rp._compact(rp._ocr_any(rp._crop(img, (2147, 1255, 202, 69))))


def save_pause(img: Any, progress: Progress, mode: str, manual: set[int]) -> None:
    path = checkpoint()
    state = RunState.load()
    data = {"run": state.run_id, "plane": state.plane, "progress": asdict(progress), "mode": mode,
            "manual": sorted(manual), "preview": preview(img).tolist()}
    data["map"] = map_signature(img)
    if data["map"] is None and img.shape[:2] == (1440, 2560) and _formation_entry(img):
        data["formation_entry"] = True
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data), encoding="utf8")
    tmp.replace(path)


def restore(img: Any, mode: str, manual: set[int]) -> Progress:
    data = json.loads(checkpoint().read_text(encoding="utf8"))
    state = RunState.load()
    progress = Progress(**data["progress"])
    if (state.run_id != data["run"] or state.plane != data["plane"]
            or data["mode"] != mode or (mode == "single" and (5 in data["manual"]) != (5 in manual))):
        raise ValueError("局次、层数或作战选项与暂停时不符，已保留暂停记录")
    diff = cv2.absdiff(preview(img), np.asarray(data["preview"], dtype=np.uint8))
    saved = data.get("map")
    if saved:
        now = map_signature(img)
        matches = (now is not None and now[:4] == saved[:4]
                   and max(abs(now[i] - saved[i]) for i in (4, 5)) <= 20
                   and diff[78:87, 5:92].mean() <= 6 and diff[5:10, 4:23].mean() <= 23)
    else:
        matches = diff.mean() <= 6 and (diff.max(axis=2) > 32).mean() <= 0.04
    if data.get("formation_entry"):
        # 地图背景持续滚动，只比较战斗详情和队伍栏，并复核按钮、遭遇战及可读楼层。
        page, floor = observe(img)
        matches = (_formation_entry(img) and page in ("ordinary", "boss") and floor in (0, state.plane)
                   and diff[4:51, 115:].mean() <= 7 and diff[78:87, 5:92].mean() <= 6)
    if not matches and progress.confirmed and progress.waiting_clearance:
        # 已提交的战报在停机期间可能联网成功。仅接续同局可验证的战后页面。
        matches = observe(img, after_battle=True)[0] in ("pack", "clearance")
    if not matches:
        raise ValueError("画面与暂停时不符，请回到原界面再继续，已保留暂停记录")
    checkpoint().unlink()
    return progress


def connecting(img: Any) -> bool:
    if not isinstance(img, np.ndarray):
        return False
    shape: tuple[int, ...] = img.shape
    if len(shape) != 3 or shape[2] != 3 or shape[0] < 188 or shape[1] < 2455:
        return False
    b, g, r = cv2.split(img[108:188, 2090:2455].astype(np.int16))
    orange = (r > 120) & (r-g > 32) & (g-b > 30)
    return bool(orange.sum() > 2500 and orange.any(axis=0).sum() >= 190)


def observe(img: Any, *, after_battle: bool = False, entry_kind: str = "") -> tuple[str, int]:
    # 离线复核、旧续跑及直接调用也可能传入原尺寸截图。
    if isinstance(img, np.ndarray) and tuple(map(int, img.shape[:2])) in {(900, 1600), (1080, 1920), (720, 1280)}:
        img = cv2.resize(img, (2560, 1440))
    if after_battle and pack.on_pack_page(img):
        return "pack", 0

    def text(box: tuple[int, int, int, int]) -> str:
        return rp._ocr_any(rp._crop(img, box))

    entrance = text((2147, 1255, 202, 69))
    # 从编队页退出后，已进入的战斗格会改为「开始编队」。避免与「开始战斗」模糊匹配。
    if ui_matches("进入表象", entrance) or "开始编队" in rp._compact(entrance):
        if entry_kind:
            return (entry_kind if entry_kind in ("ordinary", "boss") else "unknown"), 0
        title = text((1850, 73, 629, 58))
        floor = re.search(r"第([1-5])", text((55, 50, 360, 130)))
        kind = "boss" if ui_matches("首领", title) or ui_matches("头目", title) else "unknown"
        if title in ("普通遭遇战", "常规遭遇战", "精锐遭遇战"):
            kind = "ordinary"
        return kind, int(floor[1]) if floor else 0
    if ui_matches("开始战斗", text((2164, 1259, 238, 76))):
        pair = formation.read_counter(img)
        if pair is not None:
            return "formation", pair[1] if pair[0] == pair[1] else 0
        if formation.has_counter_title(img):
            return "formation", 0
    title = text((71, 49, 296, 103))
    if ui_matches("战斗报告", title) and ui_matches("确认", text((2100, 1245, 350, 110))):
        outcome = report.read_outcome(img)
        return outcome.action, outcome.remaining or 0
    if ui_matches("图式通关奖励", text(clearance.TITLE_BOX)) and clearance.read_clearance_screen(img).page_ok:
        return "clearance", 0
    if not after_battle and pack.on_pack_page(img):
        return "pack", 0
    if (ui_matches("刷新", rp.refresh_label(img))
            and ui_matches("确定", text(rp.SIGN_BOXES["confirm"]))):
        return "reward", 0
    if elite.page_title(img)[0] and ui_matches("确认", text(elite.PAGE_BOXES["confirm"])):
        return "elite", 0
    if elitegrowth.on_page(img):
        return "elite", 0
    if sinnerpack.on_page(img) or growth.on_page(img, growth.BOSS):
        return "clearance", 0
    if temptation.decline_dialog(img):
        return "temptation", 0
    if rest.page(img, fifth=True):
        return "rest", 0
    if temptation.on_page(img):
        return "temptation", 0
    if mapread.visible_panel(img):
        hud = mapread.read_map_state(img)
        if hud.dice is not None and hud.throws is not None:
            return "map", 0
        return "", 0
    if event.read(img, entry_kind).action in {"select", "drag", "confirm"}:
        return "event", 0
    return "", 0


def decide(p: Progress, seen: tuple[str, int], log: Callable[[str], None]) -> tuple[int, int] | None:
    page, n = seen
    if page in ("ordinary", "boss", "unknown"):
        p.boss_reward = False
        p.encounter = page
        p.last_retry, p.started, p.confirmed, p.waiting_clearance = 3, False, False, False
        if n:
            p.plane = n
    elif page == "formation":
        p.confirmed = p.waiting_clearance = False
        if not n:
            log("未核实满编，请手动编队")
        elif not p.started:
            p.started = True
            log("参战人数已满，开始战斗")
            return 2283, 1297
    elif page == "retry":
        if 0 < n < p.last_retry:
            p.last_retry, p.started = n, False
            log(f"点击重试，剩余 {n} 次")
            return 1860, 1314
    elif page in ("victory", "exhausted") and not p.confirmed:
        p.boss_reward = page == "victory" and p.encounter == "boss"
        p.waiting_clearance = page == "victory"
        p.confirmed, p.started, p.last_retry, p.encounter = True, False, 3, ""
        log("战斗通过，确认报告" if p.waiting_clearance else "重试耗尽，确认报告")
        return 2275, 1300
    elif page == "clearance" and p.waiting_clearance:
        log(plane_record.advance_plane_after_boss(completed_plane=p.plane).message)
        p.boss_reward = True
        p.plane = min(5, p.plane + 1)
        p.waiting_clearance = False
    return None


RewardHandler = Callable[[list[str]], int]


def monitor(window: Any, p: Progress, mode: str, manual: set[int], log: Callable[[str], None],
            execute_reward: RewardHandler | None = None, *, until_map: bool = False,
            route_mode: str = "recommended") -> int:
    log(f"{READY}，进入节点后自动处理编队、战报、奖励、事件与休整")
    handled = False
    since = active_time()
    map_frames = 0
    prepared_plane = 0
    request = pause_request(os.getpid())
    last = ("", 0)
    post_battle = p.waiting_clearance or p.boss_reward
    notice = since + 5
    connection_start = None
    next_retry = since + 5
    map_loop = MapLoop(
        route_mode=route_mode,
        click_fn=lambda w, x, y, **kw: _click_scaled(w, x, y, managed=True, **kw),
    )
    map_loop.resume(p.route_memory or {}, p.plane)
    while True:
        p.route_memory = map_loop.snapshot()
        img = grab_game(window)
        if request.exists():
            p.route_memory = map_loop.snapshot()
            save_pause(img, p, mode, manual)
            request.unlink()
            log("已暂停，保留当前画面即可继续")
            return PAUSED
        if post_battle and p.confirmed and isinstance(img, np.ndarray):
            # 右上角 CONNECTING 为橙色，战报联网时不重复点确认。
            if connecting(img) and ui_matches("战斗报告", rp._ocr_any(rp._crop(img, (71, 49, 296, 103)))):
                if connection_start is None:
                    connection_start = active_time()
                    log("战报正在连接服务器，暂停切页计时")
                if active_time() - connection_start > 300:
                    log("战报持续连接超过 5 分钟，保留续跑点")
                    return 1
                time.sleep(.6)
                continue
            if connection_start is not None:
                since = active_time()
                connection_start = None
        result = settlement.read(img)
        if request.exists():
            continue
        if result.point:
            if until_map:
                log("已到达结算，交还上层流程")
                return 0
            log("开始处理最终结算")
            log(settlement.describe(result))
            from ..app.diagnostics import settlement_frame
            settlement_frame(img, result.page)
            ok = settlement.run(result, lambda: grab_game(window), lambda x, y: _click_scaled(window, x, y), log)
            return 0 if ok else 1
        move = map_loop.snapshot().get("move")
        kind = move["kind"] if move else p.event_kind
        entry_kind = {"battle": "ordinary", "blue": "ordinary", "elite": "ordinary"}.get(kind, kind)
        # 已在地图且尚未点落点，骰面和次数清晰时无需逐页扫描奖励、休整等 OCR。
        quick_map = False
        if (map_frames and not move and not post_battle and not until_map
                and hasattr(img, "shape") and mapread.visible_panel(img)):
            hud = mapread.read_map_state(img)
            quick_map = (hud.dice in ("1", "2", "3") and hud.throws is not None
                         and hud.dice_score >= .78 and hud.throws_score >= .75)
        seen = ("map", 0) if quick_map else observe(img, after_battle=post_battle, entry_kind=entry_kind)
        if mode == "single" and 5 in manual:
            entrance = seen[0] in ("boss", "unknown")
            floor = (seen[1] or p.plane) if entrance else p.plane
            boss = seen[0] == "boss" or (
                seen[0] in ("unknown", "formation", "retry") and (entry_kind or p.encounter) == "boss"
            )
            if floor == 5 and boss:
                log("已到第五层首领战，任务结束，请手动接管")
                return 0
        if post_battle and p.confirmed and seen[0] == "victory" and not last[0]:
            last = seen
        if post_battle and (not seen[0] or seen == last):
            now = active_time()
            timeout = 180 if seen == last or (p.confirmed and seen[0] == "victory") else 60
            if now - since >= timeout:
                log(f"战后等待超过 {timeout} 秒，上一步 {last[0] or '恢复本局'}，停止并保留诊断")
                return 1
            if now >= notice:
                log(f"战后等待切页 {int(now - since)} 秒，上一步 {last[0] or '恢复本局'}，当前 {seen[0] or '未识别'}")
                notice = now + 10
        page = seen[0]
        # 点击进入后，地图上的楼层字样可能先于按钮消失，不能据此重复进入。
        entrances = ("ordinary", "boss", "unknown")
        if page in entrances and last[0] in entrances:
            seen = last
            page = last[0]
        display = "进入表象确认页" if page == "unknown" else page
        # 只重复已确认仍在原页的推进按钮，不重复记账或切换卡片。
        if seen == last and active_time() >= next_retry and active_time() - since < 60:
            repeat = None
            if page == "victory" and p.confirmed:
                repeat = (2275, 1300)
            elif page in entrances:
                repeat = (2248, 1290)
            elif page == "formation" and p.started and seen[1]:
                repeat = (2283, 1297)
            if repeat and not connecting(img):
                check = grab_game(window)
                if not connecting(check) and observe(check, entry_kind=entry_kind)[0] == page:
                    log(f"{display} 仍在原页，重新点击推进按钮")
                    _click_scaled(window, *repeat, managed=True)
                next_retry = active_time() + 5
                continue
        if last[0] in entrances and page in ("", *entrances) and active_time() - since >= 60:
            log("点击进入表象后 60 秒未确认节点页面，停止并保留诊断")
            return 1
        if page and seen != last:
            log(f"第 {p.plane} 层，识别页面 {display}")
        # 临时读不到骰面不代表离开地图。只在识别出其他页面后重新计时。
        if page and page != "map":
            prepared_plane = 0
        if page in ("formation", "ordinary", "boss", "unknown", "retry"):
            post_battle = False
        if page == "map" and not until_map and prepared_plane != p.plane:
            map_frames = 0
            if request.exists():
                continue
            log("已复核地图，移至游戏画面中心下滚三格，等待缩放完成")
            map_loop.zoom_out(window)
            p.settled_plane = prepared_plane = p.plane
            # 丢弃缩放前画面，重新取得两帧地图后再投骰或选点。
            time.sleep(0.8)
            continue
        if page and page not in ("ordinary", "boss", "unknown"):
            map_loop.note_page(page)
            if page == "map":
                p.event_kind = ""
        map_frames = map_frames + 1 if page == "map" else 0
        if until_map and map_frames >= 2 and handled:
            log("已确认返回地图")
            return 0
        if map_frames == 2 and not until_map:
            post_battle = False
            p.waiting_clearance = p.confirmed = p.boss_reward = p.started = False
            p.encounter = ""
            p.last_retry = 3
        if until_map and active_time() - since > (1800 if p.started else 60):
            log(f"节点未能确认退出，最后识别页面为 {last[0] or '未知'}，停止")
            return 1
        if map_frames == 1 or (until_map and page == "map"):
            time.sleep(0.55)
            continue
        if page and seen != last:
            # 操作前复读，避免在过渡帧误判重试耗尽或点击已经离开的界面。
            if page in ("formation", "victory", "exhausted", "retry", "event"):
                time.sleep(0.55)
                if request.exists() or observe(grab_game(window), entry_kind=entry_kind) != seen:
                    continue
            observed = seen
            if page == "unknown" and p.encounter in ("ordinary", "boss"):
                seen = (p.encounter, seen[1])
            if page != "map":
                since = active_time()
            reform = not seen[1]
            if page == "formation" and execute_reward:
                run = current()
                if defense.required(run):
                    reform = True
                    log("首次设置蜘蛛巢之刃良秀防御策略，先按优先级重新编队")
                elif run and seen[1]:
                    from ..run.updates import Update, recorded_team

                    team = recorded_team(run)
                    front = formation.frontline_count(p.plane)
                    if seen[1] not in {len(team.members), min(front, len(team.members))}:
                        log(f"满编人数 {seen[1]} 与本局记录不符，等待编队流程复核")
                        reform = True
                    else:
                        reform, reasons = formation.should_reform(team, team.members, p.plane)
                        if not reform:
                            reason = "全员可上场" if len(team.members) <= front else "前排顺序未变"
                            log(f"第 {p.plane} 层前排上限 {front}，{reason}，沿用现有编队")
                            if run.held_count <= front and run.active_count < run.held_count:
                                # 换层后原后排自动上场。只记录全员出战，不虚构手动排序。
                                update = Update(run, "formation_all")
                                for member in update.state.enlisted:
                                    member.identity.active = True
                                update.changes.append({"active": [m.sinner for m in run.enlisted]})
                                if not update.commit(log):
                                    return 1
                        else:
                            log("，".join(reasons))
            reward_plane = p.plane if p.waiting_clearance else p.plane - 1
            kind = p.encounter
            point = None
            if execute_reward and page == "formation" and reform:
                if not p.started:
                    if execute_reward(["flow-form", "--plane", str(p.plane), "--force"]):
                        log("编队未通过核对，停止")
                        return 1
                    p.started = True
                    p.confirmed = p.waiting_clearance = False
                    handled = True
            else:
                point = decide(p, seen, log)
            if execute_reward and page in ("ordinary", "boss", "unknown"):
                point = (2248, 1290)
                log("已核对进入表象，点击进入")
            if execute_reward and page in ("pack", "reward", "elite", "rest", "clearance", "event", "temptation"):
                command = ["flow-" + seen[0]]
                if page == "event" and kind in ("event", "special"):
                    command.extend(["--event-kind", kind])
                if seen[0] in ("pack", "reward") and p.boss_reward:
                    command.append("--boss-reward")
                if seen[0] in ("rest", "pack"):
                    command.extend(["--plane", str(p.plane)])
                if seen[0] == "clearance":
                    if not 1 <= reward_plane <= 4:
                        log("无法确定首领奖励层数，停止")
                        return 1
                    command.extend(["--plane", str(reward_plane)])
                if request.exists():
                    continue
                log(f"执行节点操作 {' '.join(command)}")
                if execute_reward(command):
                    if journal.pending().exists():
                        journal.remember_route(map_loop.snapshot())
                    log(f"{page} 操作中断，请核对本局记录，未自动重试")
                    return 1
                handled = True
                if page == "clearance":
                    p.boss_reward = True
                    log("首领奖励已确认，等待随机卡包，按左上等级、右下名额及卡面识别")
                if page in ("pack", "reward", "elite", "clearance"):
                    post_battle = True
                    since = active_time()
                    notice = since + 5
                if seen[0] == "reward":
                    p.boss_reward = False
            if point:
                if page in ("formation", "ordinary", "boss", "unknown", "retry", "victory"):
                    _click_scaled(window, *point, managed=True)
                else:
                    _click_scaled(window, *point)
                if page in ("boss", "ordinary", "unknown"):
                    p.event_kind = kind if kind in ("event", "special") else ""
                    map_loop.note_page(page)
                else:
                    handled = True
                if seen[0] in ("victory", "exhausted", "retry"):
                    battle(seen[0], seen[1], kind, log)
                    if page == "victory":
                        post_battle = True
                        since = active_time()
                        notice = since + 5
                        log("战报已确认，等待图式通关奖励或卡包选择")
            next_retry = active_time() + 5
            last = observed
        if page == "map" and not until_map:
            # 投骰 → 缩放 → 扫描/决策 → 落点；只在骰面/地图稳定后由 MapLoop 点击。
            if request.exists():
                continue
            loop_code = map_loop.step(window, img, p.plane, log)
            if loop_code:
                log("寻路循环要求停止")
                return loop_code
        time.sleep(0.55)


def supervise(window: Any, start: Callable[[], int], mode: str, manual: set[int], log: Callable[[str], None],
              execute_reward: RewardHandler | None = None, *, route_mode: str = "recommended") -> int:
    try:
        while True:
            img = grab_game(window)
            if journal.pending().exists():
                pending = journal.record()
                source = pending["source"]
                kept = journal.verify(
                    lambda: grab_game(window), log, lambda x, y: _click_scaled(window, x, y)
                )
                if journal.pending().exists() or (source == "entry" and not kept):
                    return 1
                p = Progress(RunState.load().plane, route_memory=pending.get("route_memory"),
                             boss_reward=kept and source in ("boss_growth", "boss_pack"))
                if p.route_memory:
                    p.settled_plane = p.plane
                log("已恢复本局监测，保留原有卡位选择，不自动清空")
            elif checkpoint().exists():
                p = restore(img, mode, manual)
                log("已核对暂停画面，继续本局")
            else:
                code = start()
                if code == WEEKLY_DONE:
                    return 0
                if code:
                    return code
                p = Progress(1)
            code = 1
            try:
                code = monitor(window, p, mode, manual, log, execute_reward, route_mode=route_mode)
            finally:
                if code == 1 and not journal.pending().exists() and not checkpoint().exists():
                    try:
                        save_pause(grab_game(window), p, mode, manual)
                        log("已保存本局中断续跑点")
                    except Exception as exc:
                        log(f"无法保存续跑点，{exc}")
            if code or mode == "single":
                return code
            if mode == "weekly" and os.getenv("SCHEMACRAFT_HOLD_AFTER_ROUND") == "1":
                log("本局结算结束，等待手动停止，不再开始下一局")
                time.sleep(600)
                return 0
            log("已返回首页，准备下一局")
    except (OSError, KeyError, TypeError, ValueError, cv2.error) as exc:
        log(f"无法继续运行，{exc}")
        return 1

