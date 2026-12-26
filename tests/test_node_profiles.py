from __future__ import annotations

import json
from unittest.mock import Mock

import pytest

from schemacraft_assistant import cli
from schemacraft_assistant.app import strategy as st
from schemacraft_assistant.app.config import AppConfig
from schemacraft_assistant.flow import plane5, route, session
from schemacraft_assistant.flow.mapscan2 import MapNode, MapScan


def test_mixed_profiles(tmp_path):
    old = AppConfig.from_dict({"strategy": "old"})
    assert old.ego_strategy == old.pack_strategy == "default"
    base = st.default_weights("old", [("i", 8)], ["1", "2"])
    legacy = st.strategy_dir(tmp_path).parent / "old.json"
    st.save_weights(base, legacy)
    assert not st.list_strategies(tmp_path)
    assert not st.load_profiles(tmp_path, {"identities": "old"}, [], []).identities
    st.save_part(base, "identities", st.strategy_dir(tmp_path) / "old.json")
    base.identities[0].weight = 0
    base.egos.reverse()
    base.ego_priority = ["2"]
    base.packs = st.pack_order([st.PACK_NAMES[-1]])
    base.reserve_shards = True
    for kind in st.PARTS:
        file = st.strategy_dir(tmp_path, kind) / f"{kind}.json"
        st.save_part(base, kind, file)
        assert set(json.loads(file.read_text(encoding="utf8"))) == {"kind", "schema", "name", *st.PARTS[kind]}
    with pytest.raises(st.StrategyError):
        st.read_part(file, "egos", [], [])
    w = st.load_profiles(tmp_path, {"identities": "old", "egos": "egos", "packs": "packs"}, [], [])
    assert w.weight_of("i") == 8
    assert w.egos == ["2", "1"] and w.ego_priority == ["2"]
    assert w.packs == base.packs and w.reserve_shards


@pytest.mark.parametrize("page", ["event", "rest", "temptation", "elite", "reward"])
def test_until_map(page, monkeypatch, tmp_path):
    monkeypatch.setenv("SCHEMACRAFT_RUN_DIR", str(tmp_path))
    # 事件首次复核遇到空帧时跳过，直到连续两帧确认才执行。
    confirmation = [page] if page == "event" else []
    frames = iter(["map", "map", page, "", page, *confirmation, "map", "", "map", "map"])
    monkeypatch.setattr(session, "grab_game", lambda _: next(frames))
    monkeypatch.setattr(session, "observe", lambda img, **kw: (img, 0))
    monkeypatch.setattr(session.time, "sleep", lambda _: None)
    monkeypatch.setattr(session.settlement, "read", lambda _: session.settlement.Reading())
    dispatch = Mock(return_value=0)
    assert session.monitor(None, session.Progress(3), "single", set(), print, dispatch, until_map=True) == 0
    dispatch.assert_called_once_with(["flow-" + page] + (["--plane", "3"] if page == "rest" else []))
    assert list(frames) == []


def test_encounter_to_rewards(monkeypatch, tmp_path):
    monkeypatch.setenv("SCHEMACRAFT_RUN_DIR", str(tmp_path))
    frames = iter(["ordinary"]*2 + ["formation"]*2 + ["retry"]*2 + ["formation"]*2 +
                  ["victory"]*2 + ["pack", "reward", "elite", "map", "map"])
    monkeypatch.setattr(session, "grab_game", lambda _: next(frames))
    monkeypatch.setattr(session, "observe", lambda img, **kw: (img, 2 if img == "retry" else 0))
    monkeypatch.setattr(session.time, "sleep", lambda _: None)
    monkeypatch.setattr(session.settlement, "read", lambda _: session.settlement.Reading())
    monkeypatch.setattr(session, "battle", Mock())
    monkeypatch.setattr(session, "click", Mock())
    dispatch = Mock(return_value=0)
    assert session.monitor(None, session.Progress(3), "single", set(), print, dispatch, until_map=True) == 0
    assert [call.args[0][0] for call in dispatch.call_args_list] == [
        "flow-form", "flow-form", "flow-pack", "flow-reward", "flow-elite"
    ]
    assert session.click.call_count == 3
    assert session.battle.call_count == 2


def test_commands_parse(monkeypatch):
    parser = cli.build_parser()
    args = parser.parse_args(["flow-enter", "--plane", "3"])
    monkeypatch.setattr(cli, "main", lambda argv, **kw: parser.parse_args(argv))
    for name in ("pack", "elite", "event", "rest", "temptation", "form", "reward", "clearance"):
        command = ["flow-" + name]
        if name in ("form", "rest", "clearance"):
            command.extend(["--plane", "3"])
        parsed = cli._node_action(args, command)
        assert parsed.window == args.window


def test_pan_and_run_scope(tmp_path):
    def scan(dx, dy):
        return MapScan(nodes=[MapNode(x + dx, y + dy, 55) for x, y in [(0, 0), (197, 0), (0, 197)]])
    assert plane5.align_views(scan(0, 0), scan(-602, 5), 197) == (-602, 5)
    dual = MapScan(nodes=scan(0, 0).nodes + scan(591, 0).nodes)
    assert plane5.align_views(scan(0, 0), dual, 197) is None
    path = tmp_path / "plane.json"
    off = plane5.offset_from_centroids((0, 0), (197, 0), 197)
    plane5.record_plane5_hint(path, off, run_id="a")
    assert plane5.load_plane5_hint(path, run_id="b") is None
    assert plane5.record_plane5_hint(path, off, run_id="b")[0]


def test_direction_only():
    graph, start = route.parse_scan({
        "current": 0, "edges": [[0, 1], [0, 2]],
        "nodes": [{"i": i, "x": x, "y": 0} for i, x in enumerate([0, 197, -197])],
        "plane5_target": {"current_x": 0, "current_y": 0, "step": 197, "dcol": 6, "drow": 1},
    })
    assert graph.boss is None
    assert route.choose_balanced(route.State(graph, start), 1) == 1


def test_offscreen_measurement(monkeypatch):
    import numpy as np

    from schemacraft_assistant.flow import mapscan2

    frames = [np.zeros((1440, 2560, 3), np.uint8) for _ in range(2)]
    first = MapScan(nodes=[MapNode(x, y, 55) for x, y in [(1500, 400), (1500, 597), (1697, 400)]])
    second = MapScan(nodes=[MapNode(n.x-983, n.y, 55) for n in first.nodes],
                     hint=MapNode(1699, 597, 55, "hint"))
    monkeypatch.setattr(mapscan2, "scan_map", lambda img: first if img is frames[0] else second)
    monkeypatch.setattr(plane5, "_verified_boss", lambda img, scan: scan.hint)
    off, _ = plane5.measure_plane5(frames[0], current=(1303, 400), reader=lambda _: "第5图式", views=frames[1:])
    assert (off.dcol, off.drow) == (7, 1)
    second.hint.x -= 85
    off, _ = plane5.measure_plane5(frames[0], current=(1303, 400), reader=lambda _: "第5图式", views=frames[1:])
    assert off is None
