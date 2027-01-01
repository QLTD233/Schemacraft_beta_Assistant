"""MapLoop：投骰 → 缩放 → 决策 → 落点点击 → 记忆回写的纯逻辑测试。"""

from __future__ import annotations

from dataclasses import dataclass, field

from schemacraft_assistant.flow import maploop
from schemacraft_assistant.flow.maploop import MapLoop, cell_offset, shift_visited, strategy_for
from schemacraft_assistant.flow.mapread import MapReading
from schemacraft_assistant.flow.mapscan2 import MapNode, MapScan


@dataclass
class FakeWindow:
    name: str = "fake"


@dataclass
class Recorder:
    clicks: list[tuple[int, int]] = field(default_factory=list)
    wheels: list[tuple[int, int, int, int]] = field(default_factory=list)

    def click(self, window: object, x: int, y: int) -> None:
        self.clicks.append((int(x), int(y)))

    def wheel(self, window: object, delta: int, x: int = 0, y: int = 0) -> None:
        self.wheels.append((delta, int(x), int(y), 0))


def make_scan() -> MapScan:
    return MapScan(
        nodes=[
            MapNode(1000, 700, 110, "battle"),
            MapNode(1197, 700, 110, "battle"),
            MapNode(1000, 897, 110, "event"),
        ],
        edges=[(0, 1), (0, 2)],
        step=197.0,
    )


def make_loop(rec: Recorder, hud: MapReading, *, locate=None, scan=None, clock=None) -> MapLoop:
    now = [0.0]
    return MapLoop(
        route_mode="recommended",
        clock=clock or (lambda: now[0]),
        click_fn=rec.click,
        wheel_fn=rec.wheel,
        locate_fn=locate or (lambda bgr: ("current", 1000, 700, 0.9)),
        scan_fn=scan or (lambda bgr: make_scan()),
        prepare_fn=lambda bgr, s, current: None,
        read_hud_fn=lambda bgr: hud,
    )


def test_strategy_for_planes() -> None:
    assert strategy_for(1) == "full"
    assert strategy_for(3) == "full"
    assert strategy_for(4) == "balanced"
    assert strategy_for(5) == "balanced"


def test_short_roll_backtracks_only_toward_known_unvisited_branch() -> None:
    scan = MapScan(nodes=[MapNode(1000, 700, 110, "current"), MapNode(1000, 897, 110, "passed")],
                   edges=[(0, 1)], step=197.0)
    loop = MapLoop()
    loop.reset_plane(1)
    loop._visited.update({(0, 1), (1, 1)})
    loop._links.update({((0, 0), (0, 1)), ((0, 1), (1, 1)), ((1, 1), (1, 2))})
    restored = MapLoop()
    restored.resume(loop.snapshot(), 1)

    def choose():
        return restored.decide(None, plane=1, roll=1, throws_left=1, extra=0, current=(1000, 700),
                               step=197, plane5_target=None, scan=scan)

    decision = choose()
    assert decision and decision.offset == (0, 1)
    scan.edges.clear()
    assert choose() is None
    scan.edges.append((0, 1))
    restored._visited.add((1, 2))
    assert choose() is None


def test_cell_offset_and_shift_visited() -> None:
    node = MapNode(1200, 910, 100, "battle")
    assert cell_offset(node, (1000, 700), 197.0) == (1, 1)
    visited = {(0, 0), (1, 0), (-1, 0)}
    shifted = shift_visited(visited, (1, 0))
    assert shifted == {(0, 0), (-1, 0), (-2, 0)}


def test_decide_full_avoid_event() -> None:
    rec = Recorder()
    loop = make_loop(rec, MapReading("2", 4, 0))
    decision = loop.decide(
        bgr=None,
        plane=1,
        roll=2,
        throws_left=5,
        extra=0,
        current=(1000, 700),
        step=197.0,
        plane5_target=None,
    )
    assert decision is not None
    assert decision.kind == "battle"
    assert decision.offset == (1, 0)
    assert decision.x == 1197


def test_step_clicks_dice_then_waits_and_moves() -> None:
    rec = Recorder()
    now = [0.0]
    state = {"hud": MapReading("?", 4, 0)}
    loop = make_loop(rec, state["hud"], clock=lambda: now[0])
    loop.read_hud_fn = lambda bgr: state["hud"]

    # 骰面未投：点骰子一次，冷却期内不重复点。
    assert loop.step(FakeWindow(), None, 1) == 0
    assert rec.clicks == [maploop.DICE_CLICK]
    now[0] = 1.0
    state["hud"] = MapReading("?", 4, 0)
    assert loop.step(FakeWindow(), None, 1) == 0
    assert rec.clicks == [maploop.DICE_CLICK]

    # 骰面稳定为 1：第一帧只形成候选，第二帧才落点。
    now[0] = 3.0
    state["hud"] = MapReading("1", 3, 0)
    assert loop.step(FakeWindow(), None, 1) == 0
    assert rec.clicks == [maploop.DICE_CLICK]
    now[0] = 3.2
    assert loop.step(FakeWindow(), None, 1) == 0
    assert rec.clicks[-1] == (1197, 700)
    # 已有点击待确认时不会重复点击。
    now[0] = 4.0
    assert loop.step(FakeWindow(), None, 1) == 0
    assert len(rec.clicks) == 2

    # 离开地图页即确认落点成功，并平移已访问集合。
    loop.note_page("ordinary")
    assert loop.state_dict()["pending"] is None
    assert (-1, 0) in loop.state_dict()["visited"]


def test_step_not_found_current_zooms_out() -> None:
    rec = Recorder()
    now = [0.0]
    loop = make_loop(rec, MapReading("2", 3, 0), locate=lambda bgr: None, clock=lambda: now[0])
    loop.step(FakeWindow(), None, 1)
    assert rec.wheels and rec.wheels[0][0] == -1
    # 冷却期内不重复滚轮。
    loop.step(FakeWindow(), None, 1)
    assert len(rec.wheels) == 1


def test_zero_remaining_does_not_block_roll_or_landing() -> None:
    for plane in range(1, 6):
        rec = Recorder()
        loop = make_loop(rec, MapReading("?", 0, 0))
        loop.measure_fn = lambda *a, **kw: (None, "unknown")
        for _ in range(3):
            assert loop.step(FakeWindow(), None, plane) == 0
        assert rec.clicks == [maploop.DICE_CLICK]
        for dice in ("1", "?", "1", "1"):
            loop.read_hud_fn = lambda _, d=dice: MapReading(d, 0, 0)
            assert loop.step(FakeWindow(), None, plane) == 0
        assert rec.clicks == [maploop.DICE_CLICK, (1197, 700)]


def test_last_extra_is_not_an_overroll():
    rec = Recorder()
    logs = []
    loop = make_loop(rec, MapReading("?", 0, 1))
    loop.step(None, None, 4, logs.append)
    assert not any("超额" in line for line in logs)
    loop.read_hud_fn = lambda _: MapReading("1", 0, 0)
    for _ in range(2):
        loop.step(None, None, 4)
    assert rec.clicks == [maploop.DICE_CLICK, (1197, 700)]


def test_revisit_needs_two_reset_frames():
    rec = Recorder()
    loop = make_loop(rec, MapReading("?", 0, 0))
    loop.reset_plane(1)
    loop._visited.add((1, 0))
    loop._pending_move = {"offset": (1, 0), "kind": "battle", "at": 0}
    loop.step(None, None, 1)
    assert loop._pending_move
    loop.step(None, None, 1)
    assert loop._pending_move is None and (-1, 0) in loop._visited
    assert not rec.clicks


def test_pending_move_times_out() -> None:
    rec = Recorder()
    now = [0.0]
    state = {"hud": MapReading("1", 4, 0)}
    loop = make_loop(rec, state["hud"], clock=lambda: now[0])
    loop.read_hud_fn = lambda bgr: state["hud"]
    loop.step(FakeWindow(), None, 1)
    now[0] = 0.2
    loop.step(FakeWindow(), None, 1)
    assert loop.state_dict()["pending"] == "battle"
    now[0] = maploop.MOVE_TIMEOUT + 1
    # 超时后停止，避免重新点击同一落点。
    assert loop.step(FakeWindow(), None, 1) == 1
    assert loop.state_dict()["pending"] is None


def test_rest_pending_sets_rest_done() -> None:
    rec = Recorder()
    now = [0.0]
    loop = make_loop(rec, MapReading("1", 4, 0), clock=lambda: now[0])
    loop._pending_move = {"offset": (1, 0), "kind": "rest", "x": 1197, "y": 700, "at": 0.0}
    loop.note_page("formation")
    assert loop.state_dict()["rest_done"] is True
    assert loop.state_dict()["pending"] is None
    assert (-1, 0) in loop.state_dict()["visited"]


def test_slow_scans_different_indexes_same_cell():
    now = [0.0]
    rec = Recorder()
    loop = make_loop(rec, MapReading("3", 0, 0), clock=lambda: now[0])
    loop.step(FakeWindow(), None, 1)
    other = make_scan()
    other.nodes[1], other.nodes[2] = other.nodes[2], other.nodes[1]
    loop.scan_fn = lambda _: other
    now[0] = 6.2
    loop.step(FakeWindow(), None, 1)
    assert rec.clicks == [(1197, 700)]


def test_roll_timeout_and_mismatched_budget():
    now = [0.0]
    rec = Recorder()
    loop = make_loop(rec, MapReading("?", 4, 0), clock=lambda: now[0])
    for now[0] in (0, 4, 9):
        assert loop.step(FakeWindow(), None, 1) == 0
    now[0] = maploop.ROLL_TIMEOUT + 1
    assert loop.step(FakeWindow(), None, 1) == 1
    assert rec.clicks == [maploop.DICE_CLICK] * 2
    loop.read_hud_fn = lambda _: MapReading("2", 4, 0)
    for _ in range(2):
        loop.step(FakeWindow(), None, 1)
    assert rec.clicks == [maploop.DICE_CLICK] * 2


def test_zoom_limit():
    rec = Recorder()
    now = [0.0]
    loop = make_loop(rec, MapReading("2", 1, 0), clock=lambda: now[0], locate=lambda _: None)
    # 首次立即下滚，之后每五秒重试，满一分钟停止。
    for now[0] in range(60):
        assert loop.step(FakeWindow(), None, 1) == 0
    now[0] = 60
    assert loop.step(FakeWindow(), None, 1) == 1
    assert len(rec.wheels) == 12


def test_resume_before_rest_preserves_route():
    import json

    loop = MapLoop()
    loop.reset_plane(5)
    loop._pending_move = {"offset": (2, 1), "kind": "rest", "at": 0}
    restored = MapLoop()
    restored.resume(json.loads(json.dumps(loop.snapshot())), 5)
    restored.note_page("rest")
    assert restored.state_dict()["rest_done"]
    assert (-2, -1) in restored.state_dict()["visited"]
    assert restored._hint_shift == (2, 1)
    restored.resume(loop.snapshot(), 1)
    assert restored.state_dict()["visited"] == [(0, 0)]


def test_return_on_passed_cells_and_resume_pending_move() -> None:
    import json

    for roll in (1, 2):
        rec = Recorder()
        scan = MapScan(
            nodes=[MapNode(1000 + i * 197, 700, 110, "passed" if i else "current")
                   for i in range(roll + 1)],
            edges=[(i, i + 1) for i in range(roll)], step=197.0,
        )
        loop = make_loop(rec, MapReading(str(roll), 0, 0), scan=lambda _, scan=scan: scan)
        loop.reset_plane(1)
        loop._visited = {(0, 0), (1, 0), (2, 0)}
        loop._rest_done = True
        loop._rest_cell = (2, 0)
        loop._links = {((0, 0), (1, 0)), ((1, 0), (2, 0))}
        for _ in range(2):
            assert loop.step(FakeWindow(), None, 1, print) == 0
        assert rec.clicks == [(1000 + roll * 197, 700)]
        assert loop._rest_cell == (2, 0)
        restored = MapLoop()
        restored.resume(json.loads(json.dumps(loop.snapshot())), 1)
        restored.note_page("unknown")
        assert restored._rest_cell == (2 - roll, 0)
        assert restored._visited == {(i - roll, 0) for i in range(3)}
        assert ((-roll, 0), (1 - roll, 0)) in restored._links


def test_boss_start_accepts_same_landing_across_blue_animation():
    rec = Recorder()
    frames = iter(("blue", "battle"))

    def scan(_):
        return MapScan(nodes=[MapNode(1000, 700, 150, "boss"), MapNode(1000, 897, 45, next(frames))],
                       edges=[(0, 1)], step=197)

    loop = make_loop(rec, MapReading("2", 4, 1), locate=lambda _: ("current_boss", 1000, 700, 0.68),
                     scan=scan)
    for _ in range(2):
        assert loop.step(FakeWindow(), None, 2, print) == 0
    assert rec.clicks == [(1000, 897)]


def test_keep_eye_when_second_frame_loses_icon():
    rec = Recorder()
    kinds = iter(["temptation", "blue"])

    def scan(_):
        return MapScan(nodes=[MapNode(1000, 700, 55, "current"),
                              MapNode(1197, 700, 55, next(kinds)), MapNode(1000, 897, 55, "battle")],
                       edges=[(0, 1), (0, 2)], step=197)

    loop = make_loop(rec, MapReading("1", 4, 1), scan=scan)
    for _ in range(2):
        assert loop.step(FakeWindow(), None, 3, print) == 0
    assert rec.clicks == [(1000, 897)]
    loop.note_page("ordinary")
    assert not loop._roll_kinds


def test_plane5_uses_linked_neighbours_without_boss_hint(monkeypatch, tmp_path):
    monkeypatch.setenv("SCHEMACRAFT_RUN_DIR", str(tmp_path))
    rec = Recorder()
    estimates = iter([262, 237])

    def scan(_):
        return MapScan(nodes=[
            MapNode(1280, 631, 55, "current"),
            MapNode(1475, 629, 59, "event"),
            MapNode(1674, 625, 42, "battle"),
            MapNode(1280, 822, 49, "battle"),
            MapNode(2069, 431, 153, "hint"),
        ], edges=[(0, 1), (1, 2), (0, 3)], step=next(estimates))

    loop = make_loop(rec, MapReading("2", 3, 1), locate=lambda _: ("current", 1280, 631, 0.84), scan=scan)
    loop.measure_fn = lambda *a, **kw: (None, "首领未入镜")
    loop.reset_plane(5)
    loop._zoom_count = 3
    for _ in range(2):
        assert loop.step(FakeWindow(), None, 5) == 0
    assert rec.wheels == []
    assert rec.clicks == [(1674, 625)]


def test_distant_hint_cannot_prove_map_is_zoomed_out():
    scan = MapScan(nodes=[MapNode(1000, 700, 55, "current"), MapNode(1197, 700, 80, "hint"),
                          MapNode(1000, 970, 55, "battle")], edges=[(0, 1), (0, 2)], step=270)
    assert maploop.local_step(scan, (1000, 700)) == 270


def test_relocate_pending_move_after_five_seconds():
    rec = Recorder()
    loop = make_loop(rec, MapReading("1", 4, 0))
    loop.reset_plane(5)
    loop._pending_move = {"offset": (1, 0), "kind": "battle", "x": 1197, "y": 647, "at": 0, "dice": "1", "budget": 4}
    for tick in (4, 5, 6):
        loop.clock = lambda now=tick: now
        loop.step(FakeWindow(), None, 5)
    assert rec.clicks == [(1197, 700)]
    loop.read_hud_fn = lambda _: MapReading("?", 4, 0)
    loop.clock = lambda: 11
    loop.step(FakeWindow(), None, 5)
    assert len(rec.clicks) == 1


def test_wheel_failure_rechecks_scale_before_rolling():
    rec = Recorder()
    now = [0.]
    attempts = []
    def wheel(window, delta):
        attempts.append(now[0])
        if len(attempts) == 1:
            raise maploop.InputError("未能确认滚轮目标为游戏窗口")

    loop = make_loop(rec, MapReading("?", 4, 2), clock=lambda: now[0],
                     locate=lambda img: ("current", 1280, 720, .95) if img else None)
    loop.wheel_fn = wheel
    loop.reset_plane(5)
    loop.zoom_out(FakeWindow())
    for t in range(11):
        now[0] = float(t)
        assert loop.step(FakeWindow(), False, 5) == 0
        assert not rec.clicks
    assert attempts == [0., 5., 10.]
    now[0] = 11.
    assert loop.step(FakeWindow(), True, 5) == 0
    assert rec.clicks == [maploop.DICE_CLICK]


def test_boss_after_roll_late_visibility(monkeypatch, tmp_path):
    import numpy as np

    from schemacraft_assistant.run.state import RunState

    monkeypatch.setenv("SCHEMACRAFT_RUN_DIR", str(tmp_path))
    RunState.create(2).save()
    loop = make_loop(Recorder(), MapReading("?", 4, 0))
    loop.reset_plane(2)
    img = np.zeros((1440, 2560, 3), dtype=np.uint8)
    boss = MapNode(2510, 720, 153, "hint")
    scan = MapScan(nodes=[boss], edges=[], hint=boss)
    calls = []
    monkeypatch.setattr(maploop.plane5, "_verified_boss", lambda *_: calls.append(1) or boss)
    loop.step(FakeWindow(), img, 2)
    assert not calls
    assert loop._boss_target(img, 2, (1280, 720), 197, scan, None) is None
    assert not (tmp_path / "plane2_hint.json").exists()
    loop._hint_shift = (2, -1)
    boss.x = 1674
    target = loop._boss_target(img, 2, (1280, 720), 197, scan, None)
    assert (target["dcol"], target["drow"]) == (2, 0)
    loop._hint_shift = (1, 0)
    assert loop._boss_target(img, 2, (1280, 720), 197, scan, None)["dcol"] == 1
    assert len(calls) == 2


def test_replan_off_grid_blue_after_resume():
    rec = Recorder()

    def scan(_):
        return MapScan(nodes=[MapNode(1000, 700, 55, "current"), MapNode(849, 983, 55, "blue"),
                              MapNode(1000, 897, 55, "battle")], edges=[(0, 2), (1, 2)], step=197)

    loop = make_loop(rec, MapReading("3", 1, 1), scan=scan)
    loop.reset_plane(2)
    loop._pending_move = {"offset": (-1, 1), "kind": "blue", "at": 0, "dice": "3", "budget": 2}
    for tick in (5, 10, 11, 12):
        loop.clock = lambda now=tick: now
        assert loop.step(FakeWindow(), None, 2) == 0
    assert rec.clicks == [(1000, 897)]
    assert loop._pending_move["at"] == 0
    assert ((-1, 1), (0, 1)) not in loop._links


def test_missing_boss_edge_probe_rechecks_map(monkeypatch):
    rec = Recorder()
    now = [0.]
    def scan(_):
        return MapScan(nodes=[MapNode(1000, 700, 55, "current"), MapNode(1000, 493, 55, "boss")],
                       edges=[], step=197.)
    loop = make_loop(rec, MapReading("1", 0, 0), scan=scan, clock=lambda: now[0])
    monkeypatch.setattr(loop, "_boss_target", lambda *_: None)
    loop.reset_plane(2)
    for _ in range(2):
        assert loop.step(None, None, 2) == 0
    assert not rec.clicks
    loop.note_page("rest")
    for _ in range(2):
        assert loop.step(None, None, 2) == 0
    assert rec.clicks == [(1000, 503)]
    assert loop.snapshot()["move"]["probe"]
    now[0] = 5.1
    assert loop.step(None, None, 2) == 0
    assert not loop.snapshot()["move"]
    assert loop._visited == {(0, 0)}
    for _ in range(2):
        assert loop.step(None, None, 2) == 0
    assert rec.clicks == [(1000, 503)] * 2
    loop.note_page("boss")
    assert loop._visited == {(0, 0), (0, 1)}
