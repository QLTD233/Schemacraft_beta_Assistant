"""主界面配置与启动命令。"""

from __future__ import annotations

from pathlib import Path

import pytest

from schemacraft_assistant.app.config import (
    AppConfig,
    ConfigError,
    TeamSlot,
    load_config,
    save_config,
)
from schemacraft_assistant.app.options import (
    build_flow_command,
    default_ego_order,
    default_identity_order,
    load_choices,
    load_egos,
    recommended_plan_text,
    release_seq,
    sinner_map,
    team_arg,
)


def _slot(sinner: str, name: str, cost: int, identity_id: str) -> TeamSlot:
    return TeamSlot(sinner=sinner, name=name, cost=cost, identity_id=identity_id)


def _team() -> list[TeamSlot]:
    return [
        _slot("03", "高级定制:: 黑派 品牌经理", 6, "10315"),
        _slot("02", "LCB 罪人", 0, "10201"),
        _slot("05", "LCB 罪人", 0, "10501"),
        _slot("10", "LCB 罪人", 0, "11001"),
    ]


def test_roundtrip(tmp_path: Path) -> None:
    path = tmp_path / "app_config.json"
    config = AppConfig(initial_team=_team(), priority=_team()[0], manual_boss_5=True)
    save_config(config, path)
    loaded = load_config(path)
    assert loaded == config


def test_duplicate_team_rejected() -> None:
    team = _team()
    team[1] = team[0]
    with pytest.raises(ConfigError):
        AppConfig(initial_team=team).validate()


def test_priority_must_be_in_team() -> None:
    outsider = _slot("04", "LCB 罪人", 0, "10401")
    with pytest.raises(ConfigError):
        AppConfig(initial_team=_team(), priority=outsider).validate()


def test_route_mode_and_partial_team() -> None:
    AppConfig(initial_team=_team()[:2]).validate(require_team=False)
    with pytest.raises(ConfigError):
        AppConfig(initial_team=_team()[:2]).validate(require_team=True)
    with pytest.raises(ConfigError):
        AppConfig(initial_team=_team(), route_mode="weird").validate()


def _sinners() -> list[TeamSlot]:
    return [_slot(sinner, "", 0, "") for sinner in ("03", "02", "05", "10")]


def test_team_arg() -> None:
    assert team_arg(_sinners()) == "03,02,05,10"
    assert team_arg(_team()) == "03:高级定制:: 黑派 品牌经理,02:LCB 罪人,05:LCB 罪人,10:LCB 罪人"


def test_build_flow_command() -> None:
    priority = _team()[0]
    command = build_flow_command(
        AppConfig(initial_team=_sinners(), priority=priority), python="python"
    )
    assert command[:4] == ["python", "-m", "schemacraft_assistant.cli", "flow-boot"]
    assert "--team" in command
    assert command[command.index("--team") + 1] == "03,02,05,10"
    assert "--priority" in command
    assert command[command.index("--priority") + 1].startswith("03:")
    # continuous runs must pass the selected route mode through to flow-boot
    continuous = build_flow_command(
        AppConfig(
            initial_team=_sinners(),
            priority=priority,
            run_mode="continuous",
            route_mode="custom",
        ),
        python="python",
    )
    assert continuous[continuous.index("--route-mode") + 1] == "custom"
    single = build_flow_command(
        AppConfig(
            initial_team=_sinners(),
            priority=priority,
            run_mode="single",
            route_mode="custom",
        ),
        python="python",
    )
    assert "--route-mode" not in single


def test_choices_and_grouping() -> None:
    choices = load_choices()
    assert len(choices) == 200
    ids = {choice.identity_id for choice in choices}
    assert {"10516", "11018"} <= ids
    grouped = sinner_map(choices)
    assert len(grouped) == 12
    assert grouped["03"][0].cost >= grouped["03"][-1].cost


def test_recommended_plan_text() -> None:
    text = recommended_plan_text()
    assert "第 1~3 图式" in text and "首领" in text
    assert "尽可能保证" in text and "按不同层图式位面" in text


def test_sinner_only_slots_allowed_for_save() -> None:
    team = [_slot("03", "", 0, ""), _slot("02", "", 0, "")]
    AppConfig(initial_team=team).validate(require_team=False)
    with pytest.raises(ConfigError):
        AppConfig(initial_team=team).validate(require_team=True)


def test_duplicate_sinner_rejected() -> None:
    team = [_slot("03", "", 0, ""), _slot("03", "LCB 罪人", 0, "10301")]
    with pytest.raises(ConfigError):
        AppConfig(initial_team=team).validate(require_team=False)


def test_require_team_needs_priority_identity() -> None:
    # 初始罪人只需 4 个罪人；优先人格必须已填
    with pytest.raises(ConfigError):
        AppConfig(initial_team=_sinners()).validate(require_team=True)
    with pytest.raises(ConfigError):
        AppConfig(initial_team=_sinners(), priority=_slot("03", "", 0, "")).validate(
            require_team=True
        )
    AppConfig(initial_team=_sinners(), priority=_team()[0]).validate(require_team=True)


def test_priority_sinner_must_be_one_of_four() -> None:
    outsider = _slot("04", "LCB 罪人", 0, "10401")
    with pytest.raises(ConfigError):
        AppConfig(initial_team=_sinners(), priority=outsider).validate()


def test_default_orders() -> None:
    choices = default_identity_order(load_choices())
    keys = [(-c.cost, -c.rarity, release_seq(c.identity_id), c.identity_id) for c in choices]
    assert keys == sorted(keys)
    assert release_seq("10117") == 17 and release_seq("bad") == 999
    egos = default_ego_order(load_egos())
    rank = {"zayin": 0, "teth": 1, "he": 2, "waw": 3}
    ekeys = [(e.ego_id.endswith("01"), -rank[e.rarity], release_seq(e.ego_id), e.ego_id) for e in egos]
    assert ekeys == sorted(ekeys)


@pytest.mark.parametrize("mode", ["single", "weekly", "continuous"])
def test_modes_replace_old_overrides(mode: str) -> None:
    cfg = AppConfig(initial_team=_team(), priority=_team()[0], run_mode=mode, manual_boss_5=True)
    data = dict(cfg.to_dict(), manual_boss_4=True, boss_pack_sinner_3="03", boss_pack_sinner_4="05")
    assert AppConfig.from_dict(data) == cfg
    cmd = build_flow_command(cfg)
    assert cmd[cmd.index("--run-mode") + 1] == mode
    assert "--manual-boss-4" not in cmd
    assert ("--manual-boss-5" in cmd) == (mode == "single")
    assert not any("boss-pack-sinner" in arg for arg in cmd)


def test_roster_cost_and_starters() -> None:
    assert all((c.cost == 0) == (c.name == "LCB 罪人") for c in load_choices())
    assert all(e.ego_id.endswith("01") for e in default_ego_order(load_egos())[-12:])
