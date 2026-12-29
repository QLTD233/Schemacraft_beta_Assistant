"""点击前持久化备份。只有最终确认可能已发出时才需要看游戏页面。"""
from __future__ import annotations

import json
import os
import time
from collections.abc import Callable
from copy import deepcopy
from functools import wraps
from pathlib import Path
from typing import Any, ParamSpec, TypeVar

from ..capture.recovery import current_guard, progress_lock
from ..waiting import polls
from . import state as storage
from .state import RunState, RunStateError

P = ParamSpec("P")
T = TypeVar("T")


def pending() -> Path:
    return storage.default_path().parent / "pending.json"


def _read(path: Path) -> str | None:
    return path.read_bytes().decode("utf8") if path.exists() else None


def _write(path: Path, text: str | None) -> None:
    if text is None:
        path.unlink(missing_ok=True)
        return
    tmp = path.with_suffix(".restoring")
    with tmp.open("wb") as f:
        f.write(text.encode("utf8"))
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(path)


def record() -> dict[str, Any]:
    return dict(json.loads(pending().read_text(encoding="utf8")))


@progress_lock()
def prepare(state: RunState, source: str) -> None:
    folder = storage.default_path().parent
    folder.mkdir(parents=True, exist_ok=True)
    if pending().exists():
        raise RunStateError("仍有待核对的预写，请从启动界面恢复")
    state.validate()
    before = _read(storage.default_path())
    team = _read(folder / "team_state.json")
    data = {"source": source, "stage": "prepared", "before": before, "team": team, "after": state.to_dict()}
    _write(folder / "current.before.json", before)
    _write(folder / "team_state.before.json", team)
    _write(pending(), json.dumps(data, ensure_ascii=False))


@progress_lock()
def sent(*, balance: int | None = None) -> None:
    data = record()
    data["stage"] = "sent"
    if balance is not None:
        data["balance"] = balance
    _write(pending(), json.dumps(data, ensure_ascii=False))


@progress_lock()
def finish(keep: bool, log: Callable[[str], None] = print) -> None:
    data = record()
    current = _read(storage.default_path())
    if current != data["before"] and (not current or json.loads(current) != data["after"]):
        raise RunStateError("本局存档已被其他操作修改，保留备份，拒绝覆盖")
    if keep:
        if not current or json.loads(current) != data["after"]:
            raise RunStateError("预写尚未完成，不能保留")
    else:
        _write(storage.default_path(), data["before"])
        _write(storage.default_path().parent / "team_state.json", data["team"])
    pending().unlink()
    log(f"{data['source']} 已完成" if keep else f"{data['source']} 未生效，已回滚编队和本局记录")


def guarded(fn: Callable[P, T]) -> Callable[P, T]:
    @wraps(fn)
    def run(*args: P.args, **kwargs: P.kwargs) -> T:
        if args and hasattr(args[0], "apply") and not args[0].apply:
            return fn(*args, **kwargs)
        if pending().exists():
            raise RunStateError("上次预写尚未核实，请重新启动监测")
        try:
            return fn(*args, **kwargs)
        finally:
            if pending().exists() and record()["stage"] == "prepared":
                finish(False)
    return run


def evidence(source: str, frame: Any) -> str:
    from ..flow import elite, elitegrowth, growth, mapread, rest, session, sinnerpack, temptation
    from ..flow import rewardpick as rp
    from ..flow.replace import read_replace_dialog

    if frame is None or frame.size == 0:
        return ""
    if source == "entry":
        if "构筑开始" in rp._compact(rp._ocr_any(rp._crop(frame, (900, 1180, 660, 220)))):
            return "before"
    elif source == "rest_shards":
        stage = rest.page(frame, fifth=True)
        if stage == "rest_shards":
            return "before"
        if stage != "rest_start":
            return ""
        previous = record().get("balance")
        if previous is None:
            return "after"
        amount = rest.balance(frame, rest.PERSONAL)
        if amount is None or amount > previous:
            return ""
        return "before" if amount == previous else "after"
    elif source == "rest_growth":
        if growth.on_page(frame, growth.REST):
            return "before"
    elif source in ("boss_growth", "boss_pack"):
        if source == "boss_growth" and growth.on_page(frame, growth.BOSS):
            return "before"
        if source == "boss_pack" and sinnerpack.on_page(frame):
            return "before"
        # 第一层成长后直接开关键词包，后续三层开罪人包。均没有地图过渡。
        if sinnerpack.read_boss_header(frame):
            return "after"
        if not mapread.visible_panel(frame):
            return ""
    elif source == "temptation" and temptation.on_page(frame):
        return "before"
    elif source.startswith("pack_"):
        page = session.observe(frame)[0]
        if page == "reward":
            header = sinnerpack.read_header(frame)
            return "before" if header and "pack_" + header.layout.name == source else ""
        if page in ("elite", "clearance"):
            return "after"
    elif source.startswith("elite") and (elitegrowth.on_page(frame) or elite.is_replace_detail(frame)
            or read_replace_dialog(frame) or elite.read_elite_screen(frame).page_ok):
        return "before"
    if mapread.read_map_state(frame).dice is not None:
        return "after"
    if (source.startswith("elite")
            and "拆开卡包" in rp._compact(rp._ocr_any(rp._crop(frame, (2226, 1285, 212, 74))))
            and "刷新" in rp._compact(rp._ocr_any(rp._crop(frame, (118, 923, 300, 64))))):
        return "after"
    return ""


@progress_lock()
def remember_route(route: dict[str, Any]) -> None:
    data = record()
    if data["stage"] == "sent" and data["after"]["plane"] == route.get("plane"):
        data["route_memory"] = route
        _write(pending(), json.dumps(data, ensure_ascii=False))


def replacements(data: dict[str, Any]) -> dict[str, tuple[str, str]]:
    """按实际替换的目标 ID 计数。新编入、装备及分解都不产生替换确认。"""
    source = data["source"]
    if not (source.startswith("pack_") or source in ("elite_enlist", "temptation")) or not data["after"].get("events"):
        return {}
    event = data["after"]["events"][-1]
    if event["source"] != source:
        raise RunStateError("预写来源与最后一次决策不一致")
    result = {}
    for change in event["changes"]:
        action = change.get("action")
        if action == "replace_ego":
            kind, target = "ego", change["ego_id"]
        elif source == "temptation" or action == "replace" or (source == "elite_enlist" and change.get("old")):
            kind, target = "identity", change["id"]
        else:
            continue
        if target in result or target[1:3] != change["sinner"]:
            raise RunStateError("替换目标重复或罪人编号不符")
        result[target] = (kind, change["sinner"])
    return result


@progress_lock()
def _finish_sync_write() -> None:
    """若在更新预写和本局存档之间中断，继续完成同一次等级校正。"""
    data = record()
    if "sync_before" not in data:
        return
    current = json.loads(_read(storage.default_path()) or "null")
    if current == data["sync_before"]:
        _write(storage.default_path(), json.dumps(data["after"], ensure_ascii=False, indent=2))
    elif current != data["after"]:
        raise RunStateError("同步等级校正时存档已变化，保留预写")
    del data["sync_before"]
    _write(pending(), json.dumps(data, ensure_ascii=False))


def _record_temptation_level(data: dict[str, Any], dialog: Any, cid: str, log: Callable[[str], None]) -> None:
    level = dialog.new_level
    if level not in (1, 2, 3, 4):
        raise RunStateError("未确认诱惑替换右侧的同步等级")
    run = RunState.from_dict(deepcopy(data["after"]))
    slot = run.sinner(cid[1:3]).identity
    if slot.identity_id != cid:
        raise RunStateError("诱惑预写与目标人格不符")
    before = RunState.from_dict(json.loads(data["before"])).sinner(cid[1:3]).identity
    # 预写的 IV 级可能已清空残片。以弹窗右卡为准，从替换前的记录恢复余量。
    slot.sync = level
    slot.shards = 0 if level == 4 else before.shards
    change = run.events[-1]["changes"][0]
    change["sync"] = level
    change["old_sync"] = dialog.old_level
    log(f"诱惑替换 {cid[1:3]} {slot.identity}，右侧同步等级 {level}")
    data["sync_before"] = data["after"]
    data["after"] = run.to_dict()
    _write(pending(), json.dumps(data, ensure_ascii=False))
    _finish_sync_write()
    del data["sync_before"]


@progress_lock()
def confirm_replacement(dialog: Any, click: Callable[[int, int], None], log: Callable[[str], None]) -> bool:
    """同一弹窗只记一次，持续停留五秒后允许补点。跨重启保留已提交目标。"""
    data = record()
    targets = replacements(data)
    done = data.setdefault("replacement_clicks", [])
    queue = [cid for cid, (kind, _) in targets.items() if kind == dialog.kind]
    if not queue:
        return False
    remaining = [cid for cid in queue if cid not in done]
    signature = getattr(dialog, "signature", ())
    if not isinstance(signature, (tuple, list)):
        signature = ()
    previous = data.get("last_card", [])
    retry = (signature and len(previous) == len(signature) and data.get("last_kind") == dialog.kind
            and sum(abs(a-b) for a, b in zip(previous, signature, strict=True)) < 10 * len(signature))
    if retry:
        if time.time() - data.get("replacement_at", 0) < 5:
            return True
    elif not remaining:
        return True
    current = _read(storage.default_path())
    if not current or json.loads(current) != data["after"]:
        raise RunStateError("当前存档与替换计划不符，未点击")
    if retry:
        message = f"替换弹窗仍在，重试点击 {dialog.center}"
    else:
        cid = remaining[0]
        data.update(last_card=signature, last_kind=dialog.kind)
        if data["source"] == "temptation":
            _record_temptation_level(data, dialog, cid, log)
        done.append(cid)
        message = f"确认替换 {len(done)}/{len(targets)}，{dialog.title}，计划目标 {cid}"
    data["replacement_at"] = time.time()
    _write(pending(), json.dumps(data, ensure_ascii=False))
    log(message)
    click(*dialog.center)
    # 此弹窗由上面的卡面比对负责补点，避免通用重试同时点击。
    guard = current_guard()
    if guard and guard.previous:
        guard.previous.managed = True
    return True


def verify(grab: Callable[[], Any], log: Callable[[str], None],
           click: Callable[[int, int], None] | None = None) -> bool:
    from ..flow.replace import read_replace_dialog

    data = record()
    if "sync_before" in data:
        _finish_sync_write()
        data = record()
    if data["stage"] == "prepared":
        finish(False, log)
        return False
    if data["stage"] != "sent":
        raise RunStateError("未知的预写状态")
    targets = replacements(data)
    done = set(data.get("replacement_clicks", []))
    if targets:
        log(f"等待替换确认，已提交 {len(done)}/{len(targets)}")
    # 每次新提交的替换单独等待一分钟，旧弹窗停留不会延长时限。
    while True:
        previous = last = ""
        for _ in polls(0.8):
            frame = grab()
            if targets and (dialog := read_replace_dialog(frame)):
                previous = last = ""
                if dialog.kind == "unknown":
                    continue
                if data["source"] == "temptation" and dialog.kind == "identity" and not dialog.new_level:
                    continue
                if click is None or not confirm_replacement(dialog, click, log):
                    log(f"替换弹窗与计划不符，{dialog.title}，未点击，保留预写")
                    return False
                submitted = set(record().get("replacement_clicks", []))
                if submitted != done:
                    done = submitted
                    break
                continue
            status = evidence(data["source"], frame)
            if status == last == "after":
                if targets and done != set(targets):
                    log("已离开奖励页，但替换确认数量不符，保留预写供核对")
                    return False
                finish(True, log)
                return True
            previous, last = last, status
        else:
            if last == previous == "before" and not done:
                finish(False, log)
                return False
            log(f"无法核实确认结果，替换已提交 {len(done)}/{len(targets)}，保留预写及备份")
            return False
