"""图式层数记录（首领报告退出时 +1）的单元测试。"""

from __future__ import annotations

import json
from pathlib import Path

from schemacraft_assistant.flow.formation import TeamState
from schemacraft_assistant.flow.plane_record import (
    advance_plane_after_boss,
    recorded_plane,
    team_limit_for_plane,
)
from schemacraft_assistant.run.state import RunState


def _write_team(path: Path, plane: int) -> TeamState:
    state = TeamState(plane=plane, formed=True, formed_plane=plane, formed_front=5)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state.to_dict(), ensure_ascii=False), encoding="utf-8")
    return state


def test_recorded_plane_prefers_run_state(tmp_path: Path) -> None:
    run_path = tmp_path / "current.json"
    team_path = tmp_path / "team_state.json"
    assert recorded_plane(run_path=run_path, team_path=team_path) is None

    _write_team(team_path, 2)
    assert recorded_plane(run_path=run_path, team_path=team_path) == 2

    RunState.create(3).save(run_path)
    assert recorded_plane(run_path=run_path, team_path=team_path) == 3


def test_advance_updates_run_and_team_without_touching_formed_plane(tmp_path: Path) -> None:
    run_path = tmp_path / "current.json"
    team_path = tmp_path / "team_state.json"
    RunState.create(1).save(run_path)
    _write_team(team_path, 1)

    result = advance_plane_after_boss(run_path=run_path, team_path=team_path)
    assert result.plane_before == 1
    assert result.plane_after == 2
    assert result.finished is False
    assert result.run_updated is True
    assert result.team_updated is True
    assert "2" in result.message

    assert RunState.load(run_path).plane == 2
    team = json.loads(team_path.read_text(encoding="utf-8"))
    assert team["plane"] == 2
    # 不能动 formed_plane：跨层后首次超过新编队人数时仍要触发重排
    assert team["formed_plane"] == 1


def test_advance_is_idempotent_for_report_then_clearance(tmp_path: Path) -> None:
    run_path = tmp_path / "current.json"
    team_path = tmp_path / "team_state.json"
    RunState.create(1).save(run_path)
    _write_team(team_path, 1)

    first = advance_plane_after_boss(1, run_path=run_path, team_path=team_path)
    assert first.plane_after == 2 and first.run_updated and first.team_updated

    second = advance_plane_after_boss(1, run_path=run_path, team_path=team_path)
    assert second.plane_after == 2
    assert second.run_updated is False
    assert second.team_updated is False
    assert RunState.load(run_path).plane == 2
    assert json.loads(team_path.read_text(encoding="utf-8"))["plane"] == 2


def test_plane_five_finishes_without_advancing(tmp_path: Path) -> None:
    run_path = tmp_path / "current.json"
    team_path = tmp_path / "team_state.json"
    RunState.create(5).save(run_path)
    _write_team(team_path, 5)

    result = advance_plane_after_boss(run_path=run_path, team_path=team_path)
    assert result.plane_before == 5
    assert result.plane_after == 5
    assert result.finished is True
    assert result.run_updated is False
    assert result.team_updated is False
    assert RunState.load(run_path).plane == 5
    assert json.loads(team_path.read_text(encoding="utf-8"))["plane"] == 5


def test_no_records_is_safe(tmp_path: Path) -> None:
    result = advance_plane_after_boss(
        run_path=tmp_path / "current.json", team_path=tmp_path / "team_state.json"
    )
    assert result.plane_before is None
    assert result.plane_after is None
    assert result.run_updated is False
    assert result.team_updated is False
    assert "未找到" in result.message


def test_team_limit_table() -> None:
    assert [team_limit_for_plane(p) for p in (1, 2, 3, 4, 5)] == [5, 7, 9, 11, 12]
    assert team_limit_for_plane(6) == 12
