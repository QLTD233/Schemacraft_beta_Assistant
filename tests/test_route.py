"""两套寻路的规则测试（用示意图构造的小图）。"""

from __future__ import annotations

from schemacraft_assistant.flow.route import Graph, State, choose_balanced, choose_full


def _line(prefix: int, count: int, kinds: list[str] | None = None) -> list[int]:
    return list(range(prefix, prefix + count))


def test_full_clear_goes_into_deepest_dead_end_first() -> None:
    # 战斗1---战斗2---战斗3---当前位置
    #                              |
    #                           战斗4（死路）
    graph = Graph()
    for node, kind in ((0, "current"), (1, "battle"), (2, "battle"), (3, "battle"), (4, "battle")):
        graph.add_node(node, kind)
    graph.link(0, 3)
    graph.link(3, 2)
    graph.link(2, 1)
    graph.link(0, 4)
    state = State(graph=graph, current=0)
    assert choose_full(state, 3) == 4


def test_balanced_heads_to_far_end_not_dead_end() -> None:
    graph = Graph()
    for node, kind in (
        (0, "current"),
        (1, "battle"),
        (2, "battle"),
        (3, "battle"),
        (4, "battle"),
        (5, "battle"),
    ):
        graph.add_node(node, kind)
    graph.link(0, 3)
    graph.link(3, 2)
    graph.link(2, 1)
    graph.link(1, 5)  # 非死路的那端还继续延伸
    graph.link(0, 4)  # 下面是死路
    state = State(graph=graph, current=0)
    assert choose_balanced(state, 3) == 1
    assert choose_balanced(State(graph=graph, current=0), 3) != 4


def test_balanced_advances_even_when_budget_impossible() -> None:
    graph = Graph()
    for node in range(11):
        graph.add_node(node, "battle")
    graph.kinds[0] = "current"
    for node in range(10):
        graph.link(node, node + 1)
    graph.boss = 10
    graph.kinds[10] = "boss"
    strict = State(graph=graph, current=0, throws_left=3, extra_throws=0)
    assert choose_balanced(strict, 3) == 3  # 即使后续全出 3 仍会超额，也要向前走
    relaxed = State(graph=graph, current=0, throws_left=3, extra_throws=0, slack=1)
    choice = choose_balanced(relaxed, 3)
    assert choice in {1, 2, 3}


def test_full_prefers_unvisited_and_avoids_events() -> None:
    graph = Graph()
    graph.add_node(0, "current")
    graph.add_node(1, "event")
    graph.add_node(2, "elite")
    graph.add_node(3, "battle")
    graph.link(0, 1)
    graph.link(0, 2)
    graph.link(0, 3)
    state = State(graph=graph, current=0)
    assert choose_full(state, 2) == 2  # 精锐 > 普通战斗 > 事件


def test_balanced_never_enters_boss_before_rest() -> None:
    graph = Graph()
    graph.add_node(0, "current")
    graph.add_node(1, "battle")
    graph.add_node(2, "rest")
    graph.add_node(3, "boss")
    graph.link(0, 1)
    graph.link(1, 2)
    graph.link(2, 3)
    graph.link(0, 3)  # 直连首领
    graph.boss = 3
    state = State(graph=graph, current=0)
    assert choose_balanced(state, 3) != 3
    state.rest_done = True
    assert choose_balanced(state, 3) == 3


def test_deep_branch_counts_as_correct_path() -> None:
    from schemacraft_assistant.flow.route import _path_bonus

    graph = Graph()
    for node in range(6):
        graph.add_node(node, "battle")
    for a, b in ((0, 1), (1, 2), (2, 3), (3, 4), (4, 5)):
        graph.link(a, b)
    # 从 2 往前是一条 3 格长的支路（死路深度 3）→ 正确道路，固定 6.0
    assert _path_bonus(graph, 2, {0, 1}) == 6.0
    # 从 5 出发没有新格子（深度 0）
    assert _path_bonus(graph, 5, {0, 1, 2, 3, 4}) == 0.0


def test_rest_branch_before_boss():
    from schemacraft_assistant.flow.route import plan_path

    graph = Graph(kinds={0: "rest", 1: "event", 2: "battle", 3: "boss", 4: "hint"}, boss=3)
    for a, b in [(0, 3), (0, 1), (1, 2)]:
        graph.link(a, b)
    state = State(graph, 0, throws_left=0, extra_throws=1)
    assert choose_full(state, 3) == 2
    assert choose_balanced(state, 3) == 3
    assert plan_path(graph, 0, "full", roll=3) == [2, 3]
    assert plan_path(graph, 0, "full", roll=2) == [2, 0, 3]
    assert plan_path(graph, 0, "full", roll=1) == [1, 2, 1, 0, 3]
    state.visited.add(2)
    assert choose_full(state, 3) == 3


def test_return_to_junction_and_skip_optional_event():
    from schemacraft_assistant.flow.route import plan_path

    graph = Graph(kinds={0: "current", 1: "rest", 2: "battle", 3: "boss", 4: "elite", 5: "special"}, boss=3)
    for n in (0, 2, 3, 4, 5):
        graph.link(1, n)
    assert plan_path(graph, 0, "full", roll=1) == [1, 4, 1, 2, 1, 3]
    assert plan_path(graph, 0, "full", roll=3) == [4, 2, 1, 3]
    assert plan_path(graph, 0, "balanced", roll=1) == [1, 3]


def test_sp1_scan_to_route(tmp_path, capsys):
    import json
    from pathlib import Path

    import pytest

    from schemacraft_assistant.cli import main
    from schemacraft_assistant.flow.route import parse_scan, plan_path

    path = Path(".agent_work/tools/shots/流程/地图相关/寻路/sp1/1.png")
    if not path.exists():
        pytest.skip("缺少 sp1 截图")
    output = tmp_path / "scan.json"
    assert main(["flow-mapscan", "--image", str(path), "--json", str(output)]) == 0
    graph, current = parse_scan(json.loads(output.read_text(encoding="utf8")))
    assert graph.kind(current) == "rest"
    assert {graph.kind(n) for n in graph.neighbours(current)} == {"event", "boss"}
    order = plan_path(graph, current, "full", roll=3)
    assert [graph.kind(n) for n in order] == ["battle", "boss"]
    for plane in (1, 2, 3, 4, 5):
        assert main(["route-plan", "--graph", str(output), "--plane", str(plane)]) == 0
        label = "full" if plane <= 3 else "balanced"
        assert f"{label} 连走" in capsys.readouterr().out


def test_temptation_is_between_ordinary_and_other_events():
    for choose in (choose_full, choose_balanced):
        for event in ("event", "special"):
            graph = Graph(kinds={0: "current", 1: event, 2: "temptation", 3: "battle", 4: "boss"}, boss=4)
            for node in (1, 2):
                graph.link(0, node)
                graph.link(node, 3)
            graph.link(3, 4)
            state = State(graph, 0)
            assert choose(state, 1) == 2
            assert choose(state, 2) == 3
            graph.kinds[2] = "battle"
            assert choose(state, 1) == 2


def test_temptation_exploration_and_budget():
    graph = Graph(kinds={0: "current", 1: "event", 2: "temptation", 3: "special"})
    for node in (1, 2, 3):
        graph.link(0, node)
    assert choose_full(State(graph, 0), 1) == 2
    assert choose_balanced(State(graph, 0), 1) == 2
    graph = Graph(kinds={0: "current", 1: "temptation", 2: "event", 3: "battle", 4: "rest", 5: "boss"}, boss=5)
    for i in range(5):
        graph.link(i, i + 1)
    assert choose_full(State(graph, 0), 2) == 1
    assert choose_balanced(State(graph, 0, throws_left=5), 2) == 1
    assert choose_balanced(State(graph, 0, throws_left=2), 2) == 2

def test_zero_throws_branch_vs_rest_and_boss():
    graph = Graph(kinds={0: "current", 1: "rest", 2: "elite", 3: "boss", 4: "event"}, boss=3)
    for n in (0, 2, 3, 4):
        graph.link(1, n)
    early = State(graph, 0, throws_left=0)
    late = State(graph, 0, throws_left=0)
    for target in (2, 1, 3):
        assert choose_full(early, 2) == target
        early.advance(target)
    for target in (1, 3):
        assert choose_balanced(late, 3) == target
        late.advance(target)


def test_balanced_returns_through_visited_junction_when_needed():
    graph = Graph(kinds={0: "current", 1: "battle", 2: "elite", 3: "rest", 4: "boss"}, boss=4)
    for a, b in ((0, 1), (0, 2), (1, 3), (3, 4)):
        graph.link(a, b)
    assert choose_balanced(State(graph, 0, visited={1}, throws_left=0), 1) == 1


def test_no_endless_overroll_between_old_nodes():
    graph = Graph(kinds={0: "current", 1: "battle"})
    graph.link(0, 1)
    for choose in (choose_full, choose_balanced):
        state = State(graph, 0, visited={0, 1}, throws_left=0)
        assert choose(state, 1) is None
        graph.add_node(2, "battle")
        graph.link(1, 2)
        assert choose(state, 1) == 1
        graph.edges[1].remove(2)


def test_clear_rest_branch_from_far_end() -> None:
    from schemacraft_assistant.flow.route import plan_path

    graph = Graph()
    for i, kind in enumerate(("rest", "elite", "battle", "boss", "current")):
        graph.add_node(i, kind)
    for a, b in ((0, 1), (1, 2), (0, 3), (4, 0)):
        graph.link(a, b)
    graph.boss = 3
    assert choose_full(State(graph, 4), 3) == 2
    assert plan_path(graph, 0, "full", roll=2) == [2, 1, 3]
    assert choose_balanced(State(graph, 0, throws_left=0), 2) == 3


def test_visit_deep_branch_then_near_card_then_rest_even_on_return():
    from schemacraft_assistant.flow.route import plan_path

    graph = Graph(kinds={0: "current", 1: "rest", 2: "elite", 3: "battle", 4: "boss"}, boss=4)
    for a, b in ((0, 1), (1, 2), (2, 3), (1, 4)):
        graph.link(a, b)
    assert plan_path(graph, 0, "full", roll=3) == [3, 2, 1, 4]
    assert choose_full(State(graph, 0), 2) == 2
    assert choose_full(State(graph, 0), 1) == 1
    assert choose_balanced(State(graph, 0, throws_left=0), 3) == 1


def test_branch_splits_before_rest():
    from schemacraft_assistant.flow.route import plan_path

    graph = Graph(kinds={0: "current", 1: "rest", 2: "elite", 3: "battle", 4: "boss"}, boss=4)
    for a, b in ((0, 1), (0, 2), (2, 3), (1, 4)):
        graph.link(a, b)
    assert plan_path(graph, 0, "full", roll=3) == [3, 2, 1, 4]


def test_equal_depth_prefers_elite_and_skips_temptation():
    graph = Graph(kinds={0: "current", 1: "battle", 2: "temptation", 3: "elite"})
    for n in (1, 2, 3):
        graph.link(0, n)
    for choose in (choose_full, choose_balanced):
        assert choose(State(graph, 0), 1) == 3
        assert choose(State(graph, 0, visited={3}), 1) == 1
    graph.kinds[0] = "rest"
    assert choose_full(State(graph, 0), 1) == 3
    graph.add_node(4, "battle")
    graph.link(1, 4)
    assert choose_full(State(graph, 0), 2) == 4


def test_late_floor_reserves_one_step_each_roll():
    graph = Graph(kinds={0: "current", 1: "battle", 2: "elite", 3: "rest", 4: "boss"}, boss=4)
    for n in range(4):
        graph.link(n, n+1)
    # 含已经投出的骰子。投出 3 后还剩 3 次，最差每次 1 也能多走两场战斗。
    assert choose_balanced(State(graph, 0, throws_left=4), 3) == 1
    assert choose_balanced(State(graph, 0, throws_left=3), 3) == 2
    assert choose_balanced(State(graph, 0, throws_left=2), 3) == 3
    assert choose_balanced(State(graph, 0, throws_left=2, extra_throws=2), 3) == 1
    assert choose_balanced(State(graph, 0, throws_left=2, rest_distances={0: 3, 1: 2, 2: 1}), 2) == 2


def test_late_rest_and_boss_line_hidden():
    from types import SimpleNamespace

    from schemacraft_assistant.flow.maploop import MapLoop

    scan = SimpleNamespace(nodes=[SimpleNamespace(x=x, y=y, kind=kind, size=55) for x, y, kind in (
        (1280, 917, "temptation"), (1477, 720, "boss"), (1280, 720, "rest"))], edges=[(0, 2)])
    for plane in (4, 5):
        decision = MapLoop().decide(None, plane=plane, roll=1, throws_left=1, extra=1, current=(1280, 720),
                                    step=197, plane5_target=None, scan=scan)
        assert decision.kind == "boss"
