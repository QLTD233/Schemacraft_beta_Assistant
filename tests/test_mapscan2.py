"""颜色掩膜版寻路扫描（用本地实机截图，缺失则跳过）。"""

from __future__ import annotations

from pathlib import Path

import pytest

from schemacraft_assistant.flow.mapscan2 import load_bgr, scan_map

SHOTS = Path(".agent_work/tools/shots/寻路")
CASES = {
    "20261213150227_1.jpg": {"hint": True, "boss": False, "min_blue": 4},
    "20261213150313_1.jpg": {"hint": True, "boss": False, "min_blue": 4},
    "20261213154203_1.jpg": {"hint": True, "boss": True, "min_blue": 5},
    "20261213162217_1.jpg": {"hint": True, "boss": True, "min_blue": 4},
}


@pytest.mark.parametrize("name", sorted(CASES))
def test_scan_finds_hint_boss_and_edges(name: str) -> None:
    path = SHOTS / name
    if not path.exists():
        path = SHOTS.parent / "流程/地图相关/寻路/布局" / name
    if not path.exists():
        pytest.skip(f"缺少本地截图 {path}")
    scan = scan_map(load_bgr(path))
    expect = CASES[name]
    blues = [node for node in scan.nodes if node.kind == "blue"]
    assert len(blues) >= expect["min_blue"]
    assert (scan.hint is not None) == expect["hint"]
    assert (scan.boss is not None) == expect["boss"]
    assert scan.edges, "至少要有一条蓝线"
    assert scan.step >= 100


def test_blue_state_on_live_frame() -> None:
    from pathlib import Path

    from schemacraft_assistant.flow.mapscan2 import blue_state, load_bgr

    path = Path(".agent_work/t60_live.png")
    if not path.exists():
        return
    state = blue_state(load_bgr(path))
    assert state["share"] > 1.0
    assert state["deep"] >= 100
    assert state["mean_b"] > state["mean_g"] > state["mean_r"]


def test_classify_node_finds_battle_and_event() -> None:
    from pathlib import Path

    import cv2

    from schemacraft_assistant.flow.mapscan2 import classify_node, load_bgr, scan_map
    from schemacraft_assistant.perception.icons import IconTemplates

    path = Path(".agent_work/t60_live.png")
    if not path.exists():
        return
    bgr = load_bgr(path)
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    templates = IconTemplates(".agent_work/tools/templates", state="blue")
    found: dict[tuple[int, int], str | None] = {}
    for node in scan_map(bgr).nodes:
        if node.kind != "blue":
            continue
        name, score = classify_node(gray, node, templates)
        found[(node.x, node.y)] = name if score >= 0.6 else None
    assert found[(765, 769)] == "blue_battle"
    assert found[(742, 970)] == "blue_event"


def test_special_event_red_node_not_boss() -> None:
    """12/15 实机：红底“?”特殊事件格应归为 special，而不是 boss。"""
    path = Path(".agent_work/t88/bluest.png")
    if not path.exists():
        pytest.skip(f"缺少本地截图 {path}")
    scan = scan_map(load_bgr(path))
    assert scan.special is not None
    assert scan.boss is None
    assert abs(scan.special.x - 1586) <= 12 and abs(scan.special.y - 716) <= 12
    assert scan.hint is not None
    assert any(node.kind == "special" for node in scan.nodes)


def test_special_only_frame() -> None:
    """12/15 晚间实机：无蓝格、只剩特殊事件格可走。"""
    path = Path(".agent_work/t89/now.png")
    if not path.exists():
        pytest.skip(f"缺少本地截图 {path}")
    scan = scan_map(load_bgr(path))
    assert scan.special is not None
    assert scan.boss is None
    assert scan.hint is not None
    assert abs(scan.special.x - 1475) <= 15 and abs(scan.special.y - 774) <= 15


def test_boss_sp_classification_and_refinement() -> None:
    import numpy as np

    from schemacraft_assistant.flow import mapscan2 as scanner

    template = load_bgr(scanner.MAP_TEMPLATE_DIR / "boss_sp.png")
    assert template.shape[:2] == (55, 55)
    frame = np.zeros((600, 1200, 3), dtype=np.uint8)
    frame[185:240, 938:993] = template
    assert scanner._red_kind(frame, scanner.MapNode(957, 217, 150)) == ("boss", 965, 212)
    hit = scanner.find_boss_around(frame, (965, 456), 197, [])
    assert hit is not None and hit[:2] == (965, 212)


def test_boss_sp_unconnected_is_only_a_hint() -> None:
    path = Path(".agent_work/boss_sp_check.png")
    if not path.exists():
        pytest.skip("缺少双首领截图")
    scan = scan_map(load_bgr(path))
    assert scan.hint and (scan.hint.x, scan.hint.y) == (2303, 882)
    assert scan.boss and (scan.boss.x, scan.boss.y) == (965, 206)
    assert scan.special is None


def test_area_gate_only_for_unclassified_blue_nodes():
    import numpy as np

    from schemacraft_assistant.flow.mapscan2 import MapNode, MapScan, _filter_blue_area

    image = np.zeros((160, 800, 3), dtype=np.uint8)
    image[40:120, 50:100] = (82, 50, 42)  # 4000 个暗蓝像素
    image[40:120, 250:300] = (82, 50, 42)
    image[40, 250] = 0
    image[:, 400:560] = (100, 80, 70)  # 背景灯光
    nodes = [MapNode(x, 80, 55) for x in (80, 280, 480)]
    nodes.append(MapNode(680, 80, 55, "rest"))
    scan = MapScan(nodes=nodes, edges=[(0, 1), (1, 2), (0, 3)])
    _filter_blue_area(image, scan)
    assert scan.nodes == [nodes[0], nodes[3]]
    assert scan.edges == [(0, 1)]
