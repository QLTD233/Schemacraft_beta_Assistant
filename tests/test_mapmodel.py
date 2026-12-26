"""地图模型：网格与可达计算。"""

from __future__ import annotations

from schemacraft_assistant.flow.mapmodel import GridNode, MapModel
from schemacraft_assistant.flow.mapscan2 import MapNode, MapScan


def _node(index: int, x: int, y: int, kind: str = "blue") -> MapNode:
    return MapNode(kind=kind, x=x, y=y, size=40)


def test_build_model_grid_and_bfs() -> None:
    scan = MapScan(
        nodes=[_node(0, 100, 100), _node(1, 300, 100), _node(2, 300, 300)],
        edges=[(0, 1), (1, 2)],
        step=200,
    )
    model = MapModel(step=200)
    from schemacraft_assistant.flow.mapmodel import build_model

    model = build_model(scan)
    assert [(n.col, n.row) for n in model.nodes] == [(0, 0), (1, 0), (1, 1)]
    model.current = 0
    assert model.distance_map(0) == {0: 0, 1: 1, 2: 2}
    assert model.reachable(1) == [1]
    assert sorted(model.reachable(2)) == [1, 2]


def test_current_snaps_to_nearest_node() -> None:
    from schemacraft_assistant.flow.mapmodel import build_model

    scan = MapScan(nodes=[_node(0, 100, 100), _node(1, 400, 100)], edges=[(0, 1)], step=300)
    model = build_model(scan, current=(130, 120))
    assert model.current == 0


def test_missing_current_means_no_reachability() -> None:
    scan = MapScan(nodes=[_node(0, 100, 100)], edges=[], step=196)
    from schemacraft_assistant.flow.mapmodel import build_model

    model = build_model(scan)
    assert model.reachable(3) == []
    assert isinstance(model.nodes[0], GridNode)


def test_infer_boss_from_rest_leaf() -> None:
    from schemacraft_assistant.flow.mapmodel import GridNode, MapModel, infer_boss

    model = MapModel(step=196)
    model.nodes = [
        GridNode(0, "battle", 0, 0, 90, 0, 0),
        GridNode(1, "rest", 196, 0, 90, 1, 0),
        GridNode(2, "battle", 392, 0, 90, 2, 0),
    ]
    model.edges = {(0, 1), (1, 2)}
    model.current = 0
    # 2 是休息格 1 的叶子邻居（3 不是叶子），推断为首领
    model.nodes[2].kind = "battle"
    assert infer_boss(model) == 2
    assert model.nodes[2].kind == "boss"
