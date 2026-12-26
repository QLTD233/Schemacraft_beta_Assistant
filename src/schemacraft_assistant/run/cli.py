"""``run`` 子命令：一局编队状态的读写。"""

from __future__ import annotations

import argparse
import contextlib
import json
import sys
from pathlib import Path
from typing import Any, cast

from . import journal
from .roster import base_ego
from .state import RunState, RunStateError


def _emit(text: str) -> None:
    stream = cast(Any, sys.stdout)
    with contextlib.suppress(Exception):
        stream.reconfigure(encoding="utf-8")
    print(text)


def _load(args: argparse.Namespace) -> RunState:
    return RunState.load(Path(args.run) if args.run else None)


def cmd_run(args: argparse.Namespace) -> int:
    target = Path(args.run) if getattr(args, "run", None) else None
    action = args.run_action
    if action == "recover":
        if not journal.pending().exists():
            _emit("没有待恢复的预写")
            return 0
        journal.finish(args.result == "applied", _emit)
        return 0
    if action != "show" and target is None and journal.pending().exists():
        raise RunStateError("待核实预写期间不能改写当前存档")
    if action == "new":
        state = RunState.create(args.plane)
        path = state.save(target)
        _emit(f"已创建运行状态：{path}")
        _emit(state.summary())
        return 0
    if action == "show":
        state = _load(args)
        if args.json:
            _emit(json.dumps(state.to_dict(), ensure_ascii=False, indent=2))
        else:
            _emit(state.summary())
        return 0
    state = _load(args)
    if action == "plane":
        state.set_plane(args.plane)
        state.save(target)
        _emit(f"第 {state.plane} 图式：最多出战 {state.squad_max}，最多持有 {state.own_max}")
        return 0
    if action == "enroll":
        base = base_ego(args.sinner)
        member = state.enrol(
            args.sinner,
            args.identity,
            identity_id=args.identity_id,
            sync=args.sync,
            base_ego=base[0] if base else None,
            cost=args.cost,
        )
        state.save(target)
        note = f"，槽 1 E.G.O. {member.ego(1).name}" if member.ego(1).filled else ""
        _emit(f"{args.sinner} 编入 {args.identity}（同步 {member.identity.sync}，余片 {member.identity.shards}{note}）")
        return 0
    if action == "drop":
        state.drop(args.sinner)
        state.save(target)
        _emit(f"已移除 {args.sinner}")
        return 0
    if action == "cost":
        state.set_cost(args.sinner, args.cost)
        state.save(target)
        _emit(f"{args.sinner} 的 cost = {args.cost}")
        return 0
    if action == "shard":
        slot = state.sinner(args.sinner).identity
        state.add_shards(args.sinner, args.add)
        state.save(target)
        message = f"残片 +{args.add}，余片 {slot.shards}"
        if slot.sync is not None:
            message += f"，同步 {slot.sync}"
        if slot.sync == slot.sync_cap:
            message = f"已达到同步{slot.sync_cap}级上限，不再记录残片"
        _emit(message)
        return 0
    if action == "promote":
        changed = state.promote(args.sinner)
        state.save(target)
        if changed:
            _emit(f"已升同步：{state.sinner(args.sinner).identity.sync}")
        else:
            _emit("残片不够或已满级，未升同步")
        return 0
    if action == "ego":
        state.set_ego(args.sinner, args.slot, args.name, args.rarity, args.level)
        state.save(target)
        _emit(f"已设置 E.G.O.：槽 {args.slot} = {args.name}（{args.rarity}，等级 {args.level}）")
        return 0
    raise RunStateError(f"未知的 run 子命令：{action}")
