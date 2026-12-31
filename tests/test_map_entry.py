from unittest.mock import Mock

import numpy as np

from schemacraft_assistant.flow import event, mapread, mapscan2, session


def test_map_panel_prevents_event_drag(monkeypatch):
    img = np.zeros((1440, 2560, 3), np.uint8)
    for row in event.ROWS:
        img[row-20:row+20, 1640:1850] = 150
    img[1192:1224, 2066:2107] = 180
    monkeypatch.setattr(event.rp, "_ocr_any", lambda _: "第1图式")
    assert event.read(img).action == "drag"
    img[1040:1110, 2220:2340] = (251, 149, 113)
    assert mapread.visible_panel(img)
    assert event.read(img).action == "stop"


def test_single_exit_step_ignores_unconnected_blue(monkeypatch):
    img = np.zeros((1440, 2560, 3), np.uint8)
    scan = mapscan2.MapScan(nodes=[
        mapscan2.MapNode(1348, 514, 56, "battle"),
        mapscan2.MapNode(1736, 1088, 15, "blue"),
    ], edges=[], step=693)
    monkeypatch.setattr(mapscan2, "_edge_score", lambda *_: 1)
    mapscan2.prepare_route_scan(img, scan, (1109, 498))
    assert scan.step == 239
    assert len(scan.nodes) == 2  # 无蓝色面积的背景候选已剔除
    assert scan.edges == [(1, 0)]


def test_zoom_immediately_on_every_plane_and_recheck(monkeypatch, tmp_path):
    monkeypatch.setenv("SCHEMACRAFT_RUN_DIR", str(tmp_path))
    clock = [0]
    calls = []
    progress = session.Progress(1)

    def grab(_):
        clock[0] += 1
        assert clock[0] < 40
        return clock[0]

    def step(window, frame, plane, log):
        calls.append((plane, frame))
        if len(calls) == 2:
            progress.plane = 2
        return int(len(calls) == 3)

    loop = Mock()
    loop.snapshot.return_value = {}
    zooms = []
    loop.zoom_out.side_effect = lambda _: zooms.append(clock[0])
    loop.step.side_effect = step
    monkeypatch.setattr(session, "MapLoop", Mock(return_value=loop))
    monkeypatch.setattr(session, "grab_game", grab)
    monkeypatch.setattr(session, "observe", lambda *_a, **_k: ("map", 0))
    monkeypatch.setattr(session.settlement, "read", lambda _: session.settlement.Reading())
    monkeypatch.setattr(session, "active_time", lambda: clock[0])
    monkeypatch.setattr(session.time, "sleep", lambda _: None)
    assert session.monitor(None, progress, "single", set(), print) == 1
    assert calls == [(1, 3), (1, 4), (2, 7)]
    assert zooms == [1, 5]


def test_return_wait_zoom_before_roll(monkeypatch, tmp_path):
    monkeypatch.setenv("SCHEMACRAFT_RUN_DIR", str(tmp_path))
    clock = [0]
    events = []
    loop = session.MapLoop(
        locate_fn=lambda _: ("current", 1280, 723, .9),
        wheel_fn=lambda _, n: events.append((clock[0], "wheel", n)),
        click_fn=lambda _, x, y: events.append((clock[0], "click", (x, y))),
        read_hud_fn=lambda _: mapread.MapReading("?", 4, 0),
    )

    def grab(_):
        clock[0] += 1
        assert clock[0] <= 13
        return clock[0]

    def observe(n, *_a, **_k):
        return {6: ("", 0), 7: ("pack", 0)}.get(n, ("map", 0))

    monkeypatch.setattr(session, "MapLoop", Mock(return_value=loop))
    monkeypatch.setattr(session, "grab_game", grab)
    monkeypatch.setattr(session, "observe", observe)
    monkeypatch.setattr(session.settlement, "read", lambda n: session.settlement.Reading(point=(1, 1))
                        if n == 13 else session.settlement.Reading())
    monkeypatch.setattr(session.settlement, "run", lambda *_: True)
    monkeypatch.setattr(session, "active_time", lambda: clock[0])
    monkeypatch.setattr(session.time, "sleep", lambda _: None)
    assert session.monitor(None, session.Progress(1, settled_plane=1), "single", set(), print) == 0
    assert events == [
        (1, "wheel", -3), (3, "click", (2135, 1110)),
        (8, "wheel", -3), (10, "click", (2135, 1110)),
    ]


def test_zoom_centers_cursor_and_scrolls_three_notches(monkeypatch):
    from types import SimpleNamespace

    from schemacraft_assistant.capture import input as mouse

    info = SimpleNamespace(hwnd=42, client_width=2560, client_height=1440, client_size=(2560, 1440))
    window = SimpleNamespace(info=info, refresh=lambda: info)
    api = Mock()
    api.GetAsyncKeyState.return_value = 0
    monkeypatch.setattr(mouse, "_target", lambda _: 42)
    moves = [(1, 2), (1440, 720), (1282, 722), (1275, 721), (1280, 720), (1280, 720)]
    monkeypatch.setattr(mouse, "_cursor", Mock(side_effect=moves))
    api.GetForegroundWindow.return_value = 42
    api.WindowFromPoint.return_value = 42
    monkeypatch.setattr(mouse, "_user32", lambda: api)
    monkeypatch.setattr(mouse, "focus", lambda _: None)
    monkeypatch.setattr(mouse, "to_screen", lambda _, x, y: (round(x), round(y)))
    monkeypatch.setattr(mouse.time, "sleep", lambda _: None)
    session.MapLoop().zoom_out(window)
    assert [c.args for c in api.SetCursorPos.call_args_list] == [(1280, 720), (2304, 144)]
    assert [c.args[3] for c in api.mouse_event.call_args_list] == [-120] * 3
    api.SetForegroundWindow.assert_not_called()


def test_revisit_requires_stable_entry_before_advancing(monkeypatch):
    events = []
    loop = Mock()
    loop.snapshot.return_value = {}
    loop.note_page.side_effect = lambda page: events.append(page)
    monkeypatch.setattr(session, "MapLoop", Mock(return_value=loop))
    monkeypatch.setattr(session.time, "sleep", lambda _: None)
    monkeypatch.setattr(session, "grab_game", Mock(side_effect=["unknown", "", "unknown", "unknown", "end"]))
    monkeypatch.setattr(session, "observe", lambda frame, *_a, **_k: (frame, 1))
    monkeypatch.setattr(session, "click", lambda _, x, y, **kw: events.append((x, y)))
    monkeypatch.setattr(session.settlement, "read", lambda frame: session.settlement.Reading(
        point=(1, 1) if frame == "end" else None))
    assert session.monitor(None, session.Progress(1), "single", set(), print,
                           execute_reward=lambda _: 0, until_map=True) == 0
    assert events == [(2248, 1290), "unknown"]


def test_map_resume_locates_marker_at_default_zoom(monkeypatch):
    img = np.zeros((1440, 2560, 3), np.uint8)
    monkeypatch.setattr(mapread, "visible_panel", lambda _: True)
    monkeypatch.setattr(mapread, "read_map_state", lambda _: mapread.MapReading("2", 0, None))
    marker = Mock(side_effect=[None, ("current", 768, 434, 0.87)])
    monkeypatch.setattr(session, "locate_current", marker)
    assert session.map_signature(img) == ["2", 0, None, "current", 1280, 723]
    assert marker.call_args.args[0].shape[:2] == (864, 1536)


def test_boss_under_current_is_start_and_blue_turn_is_recovered():
    img = np.zeros((1440, 2560, 3), np.uint8)
    for x, y in ((1369, 938), (1176, 934), (1158, 1117)):
        img[y-35:y+35, x-35:x+35, 0] = 255
    img[720:925, 1155:1162, 0] = 255
    img[916:923, 1158:1356, 0] = 255
    here = mapscan2.MapNode(1157, 717, 153, "boss")
    hint = mapscan2.MapNode(1786, 287, 159, "hint")
    scan = mapscan2.MapScan(nodes=[
        mapscan2.MapNode(1369, 938, 41), mapscan2.MapNode(1176, 934, 36),
        hint, here, mapscan2.MapNode(1158, 1117, 40),
    ], edges=[(3, 1), (3, 4)], step=193, hint=hint, boss=here)
    mapscan2.prepare_route_scan(img, scan, (1158, 723))
    assert scan.boss is None and scan.hint is hint
    assert (here.kind, here.x, here.y) == ("current", 1158, 723)
    assert set(scan.edges) == {(0, 1), (1, 3)}
    assert scan.step == 197


def test_route_keeps_real_boss_separate_from_old_boss_at_start():
    from schemacraft_assistant.flow.route import State, choose_full, parse_scan

    data = {"current": 0, "nodes": [{"i": i, "kind": k} for i, k in enumerate(
        ["boss", "battle", "rest", "boss"])], "edges": [[0, 1], [1, 2], [2, 3]]}
    graph, start = parse_scan(data)
    assert graph.boss == 3 and graph.kind(start) == "current"
    assert choose_full(State(graph, start), 1) == 1
    assert graph.distance_map(start, stop_at_boss=True)[3] == 3


def test_rest_by_boss_recovers_from_unclassified_blue_and_no_shortcuts():
    from pathlib import Path

    import pytest

    path = Path(".agent_work/tools/shots/寻路/20261213154203_1.jpg")
    if not path.exists():
        pytest.skip("缺少本地地图")
    frame = mapscan2.load_bgr(str(path))
    scan = mapscan2.scan_map(frame)
    mapscan2.prepare_route_scan(frame, scan, (1362, 813))
    rest = next(i for i, n in enumerate(scan.nodes) if n.kind == "rest")
    boss = scan.nodes.index(scan.boss)
    assert abs(scan.nodes[rest].x - 966) < 12
    assert [set(e) for e in scan.edges if boss in e] == [{rest, boss}]


def test_temptation_and_elite_in_dim_map():
    from pathlib import Path

    import cv2
    import pytest

    path = Path(".agent_work/tools/模板/地图/原始图片/blue_temptation_best.png")
    if not path.exists():
        pytest.skip("缺少本地诱惑格截图")
    img = mapscan2.load_bgr(str(path))
    for frame in (img, cv2.GaussianBlur(img, (0, 0), 1.2)):
        scan = mapscan2.scan_map(frame)
        mapscan2.prepare_route_scan(frame, scan, (1477, 327))
        expected = {(1280, 719): "temptation", (1477, 718): "elite", (1477, 518): "battle"}
        for (x, y), kind in expected.items():
            assert any(n.kind == kind and abs(n.x-x) < 10 and abs(n.y-y) < 10 for n in scan.nodes)


def test_fork_skips_eye_even_when_elite_line_fades():
    from pathlib import Path

    import cv2
    import pytest

    path = Path(".agent_work/tools/模板/地图/原始图片/blue_temptation_best.png")
    if not path.exists():
        pytest.skip("缺少本地诱惑格截图")
    source = mapscan2.load_bgr(str(path))
    board = np.zeros_like(source)
    cv2.line(board, (1276, 722), (1473, 722), (240, 132, 105), 10)
    cv2.line(board, (1473, 525), (1473, 919), (240, 132, 105), 10)
    for y, u, v in [(722, 1477, 518), (525, 1477, 718), (919, 1280, 719)]:
        board[y-78:y+78, 1395:1551] = source[v-78:v+78, u-78:u+78]
    clicks = []
    loop = session.MapLoop(click_fn=lambda _, x, y: clicks.append((x, y)),
                           wheel_fn=Mock(), locate_fn=lambda _: ("current_boss", 1276, 722, 0.82),
                           read_hud_fn=lambda _: mapread.MapReading("2", 4, 1))
    for frame in (board, cv2.GaussianBlur(board, (0, 0), 1.1)):
        assert loop.step(None, frame, 3, print) == 0
    assert clicks == [(1473, 525)]
    assert loop.snapshot()["pending"] == "elite"





def test_special_glow_covers_line_ends_but_not_center():
    for horizontal in (False, True):
        img = np.zeros((1440, 2560, 3), np.uint8)
        view = img.transpose(1, 0, 2) if horizontal else img
        view[565:637, 499:502] = (195, 83, 71)
        other = (701, 500) if horizontal else (500, 701)
        node = mapscan2.MapNode(*other, 65, "special")
        here = mapscan2.MapNode(500, 500, 55, "current")
        scan = mapscan2.MapScan(nodes=[node])
        assert mapscan2._edge_score(mapscan2._masks(img, relaxed=True)[0], here, node) < .75
        mapscan2.prepare_route_scan(img, scan, (500, 500))
        assert (1, 0) in scan.edges
        view[590:610, 499:502] = 0
        assert not mapscan2._special_line(img, here, node, 197)


def test_special_line_does_not_bridge_distant_or_diagonal_nodes():
    img = np.full((600, 600, 3), (195, 83, 71), np.uint8)
    here = mapscan2.MapNode(100, 100, 55, "current")
    for x, y, kind in [(494, 100, "special"), (297, 297, "special"), (297, 100, "blue")]:
        assert not mapscan2._special_line(img, here, mapscan2.MapNode(x, y, 55, kind), 197)
