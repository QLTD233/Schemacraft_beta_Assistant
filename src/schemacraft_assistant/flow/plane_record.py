"""图式层数记录（首领战报告退出时自动推进）。

游戏里图式每通一层，编队上限（最多出战 / 最多持有）就变成下一层的信息。
本模块负责在「首领战报告退出」后把本地记录的图式层数 +1，并让编队/精英等
流程从同一份记录里取当前图式。

记录来源（两处都写，存在才更新）：

* ``userdata/runs/current.json`` —— :class:`schemacraft_assistant.run.state.RunState`
  （一局的人格 / E.G.O. / 图式；编入上限取自 ``PLANE_CAPACITY``）。
* ``userdata/runs/team_state.json`` —— 编队流程的 :class:`~...flow.formation.TeamState`
  （``plane`` / ``formed_plane`` 等；这里只改 ``plane``，不动 ``formed_plane``）。

规则：

* 第 1~4 图式完成 → 层数 +1。
* 第 5 图式完成 → 本次图式构筑结束，不再增加（不会出现第 6 图式）。
* 重复调用（例如 report 已经推进过、flow-clearance 又调一次）保持幂等。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..run import state as run_state
from .formation import TEAM_LIMIT

DEFAULT_TEAM_NAME = "team_state.json"
LAST_PLANE = 5


def default_run_path() -> Path:
    """``userdata/runs/current.json``（支持 ``SCHEMACRAFT_RUN_DIR``）。"""

    return run_state.default_path()


def default_team_path() -> Path:
    """``userdata/runs/team_state.json``（与 run 状态同目录）。"""

    return run_state.default_dir() / DEFAULT_TEAM_NAME


def team_limit_for_plane(plane: int) -> int:
    """该图式「最多持有（编入上限）」人格数：5 / 7 / 9 / 11 / 12。"""

    if plane in TEAM_LIMIT:
        return int(TEAM_LIMIT[plane])
    cap = run_state.PLANE_CAPACITY.get(plane)
    return int(cap[1]) if cap else int(TEAM_LIMIT.get(LAST_PLANE, 12))


def team_limit_for_plane_record(plane: int) -> int:
    """同 :func:`team_limit_for_plane`（别名，语义更明确）。"""

    return team_limit_for_plane(plane)


def _read_team(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _write_team(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


@dataclass
class PlaneAdvance:
    """一次层数推进的结果。"""

    plane_before: int | None
    plane_after: int | None
    finished: bool
    run_updated: bool
    team_updated: bool
    message: str


def recorded_plane(
    *,
    run_path: Path | None = None,
    team_path: Path | None = None,
) -> int | None:
    """当前记录的图式层数：优先 ``current.json``，其次 ``team_state.json``。"""

    rp = Path(run_path) if run_path is not None else default_run_path()
    tp = Path(team_path) if team_path is not None else default_team_path()
    if rp.exists():
        try:
            return int(run_state.RunState.load(rp).plane)
        except (OSError, ValueError):
            pass
    team = _read_team(tp)
    if team is not None:
        try:
            return int(team.get("plane", 1))
        except (TypeError, ValueError):
            return None
    return None


def advance_plane_after_boss(
    completed_plane: int | None = None,
    *,
    run_path: Path | None = None,
    team_path: Path | None = None,
) -> PlaneAdvance:
    """首领战报告退出后把记录推进一层（幂等）。

    ``completed_plane`` 是刚打完的首领所在层；不传则取当前记录值。
    若记录已经推进到下一层（例如 flow-report 已推进、flow-clearance 又调一次），
    则不做任何修改。
    """

    rp = Path(run_path) if run_path is not None else default_run_path()
    tp = Path(team_path) if team_path is not None else default_team_path()

    run_obj: Any = None
    run_error: str | None = None
    if rp.exists():
        try:
            run_obj = run_state.RunState.load(rp)
        except (OSError, ValueError) as exc:  # 文件损坏时不阻塞流程
            run_error = str(exc)
    team_data = _read_team(tp)

    recorded: int | None = None
    if run_obj is not None:
        recorded = int(run_obj.plane)
    elif team_data is not None:
        try:
            recorded = int(team_data.get("plane", 1))
        except (TypeError, ValueError):
            recorded = None

    if recorded is None:
        msg = "未找到图式层数记录（current.json / team_state.json），未推进"
        if run_error:
            msg += f"；current.json 读取失败: {run_error}"
        return PlaneAdvance(None, None, False, False, False, msg)

    if completed_plane is None:
        completed_plane = recorded

    if completed_plane >= LAST_PLANE:
        return PlaneAdvance(
            recorded,
            recorded,
            True,
            False,
            False,
            f"第 {completed_plane} 图式已通关：本次图式构筑结束，层数不再增加（保持第 {recorded} 图式）",
        )

    target = completed_plane + 1
    if recorded >= target:
        return PlaneAdvance(
            recorded,
            recorded,
            False,
            False,
            False,
            f"图式层数记录已是第 {recorded} 图式（≥ 目标 {target}），无需推进",
        )

    run_updated = False
    team_updated = False

    if run_obj is not None and int(run_obj.plane) == completed_plane:
        try:
            run_obj.set_plane(target)
            run_obj.save(rp)
            run_updated = True
        except ValueError as exc:
            return PlaneAdvance(
                recorded, recorded, False, False, False, f"更新 current.json 失败: {exc}"
            )

    if team_data is not None:
        try:
            team_plane = int(team_data.get("plane", 1))
        except (TypeError, ValueError):
            team_plane = recorded
        if team_plane == completed_plane:
            team_data["plane"] = target
            _write_team(tp, team_data)
            team_updated = True

    after = target if (run_updated or team_updated) else recorded
    parts = [f"图式层数 {recorded} → {after}"]
    if run_updated:
        parts.append("current.json 已更新")
    if team_updated:
        parts.append("team_state.json 已更新")
    if not run_updated and not team_updated:
        return PlaneAdvance(recorded, recorded, False, False, False, "未实际更新任何记录文件")
    parts.append(f"当前编入上限 {team_limit_for_plane(after)}")
    return PlaneAdvance(recorded, after, False, run_updated, team_updated, "；".join(parts))


__all__ = [
    "DEFAULT_TEAM_NAME",
    "LAST_PLANE",
    "PlaneAdvance",
    "advance_plane_after_boss",
    "default_run_path",
    "default_team_path",
    "recorded_plane",
    "team_limit_for_plane",
    "team_limit_for_plane_record",
]
