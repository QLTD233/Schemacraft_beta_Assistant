"""Point-map rendering: tokens, wires and the lattice layout."""

from __future__ import annotations

from schemacraft_assistant.model.enums import NodeState
from schemacraft_assistant.perception.mapscan import DetectedMap, MapNode
from schemacraft_assistant.render.pointmap import render_pointmap, token_for


def _graph() -> DetectedMap:
    nodes = (
        MapNode(0, 0.0, 0.0, 100, NodeState.CURRENT),
        MapNode(1, 300.0, 0.0, 100, NodeState.REACHABLE, "battle", 0.9),
        MapNode(2, 0.0, 300.0, 100, NodeState.REACHABLE, "event", 0.8),
        MapNode(3, 300.0, 300.0, 100, NodeState.REACHABLE, "rest", 0.7),
    )
    edges = frozenset({(0, 1), (1, 3), (2, 3)})
    return DetectedMap(2560, 1440, 300.0, nodes, edges)


def test_token_for_states_and_types() -> None:
    assert token_for(MapNode(0, 0, 0, 100, NodeState.CURRENT)) == "[@]"
    assert token_for(MapNode(0, 0, 0, 100, NodeState.REACHABLE, "battle")) == "[b]"
    assert token_for(MapNode(0, 0, 0, 100, NodeState.REACHABLE, "boss")) == "[!]"
    assert token_for(MapNode(0, 0, 0, 100, NodeState.REACHABLE)) == "[u]"


def test_render_contains_lines_and_tokens() -> None:
    text = render_pointmap(_graph(), title="第1图式", roll=3, moves_left=4)
    lines = [line for line in text.splitlines() if line.strip()]
    assert "第1图式" in lines[0] and "骰子 3" in lines[0] and "剩余投掷 4" in lines[0]
    body = "\n".join(lines[1:])
    assert "[@]" in body and "[b]" in body and "[?]" in body and "[+]" in body
    assert "─" in body and "│" in body
    assert "S 起点" in text


def test_cjk_tokens() -> None:
    text = render_pointmap(_graph(), cjk=True)
    assert "[当]" in text and "[战]" in text


def test_empty_map_mentions_nothing_found() -> None:
    text = render_pointmap(DetectedMap(2560, 1440, 0.0))
    assert "没有识别到节点" in text


def test_ascii_wires() -> None:
    text = render_pointmap(_graph(), ascii_only=True)
    assert "----" in text and "|" in text
