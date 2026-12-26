"""Random generator: validity, determinism and the observed shape of a plane."""

from __future__ import annotations

from schemacraft_assistant.generator import PlaneGenerator, generate_plane, generate_run
from schemacraft_assistant.model.enums import NodeType


def test_many_planes_are_valid() -> None:
    for seed in range(40):
        plane = PlaneGenerator(seed=seed).generate(seed % 5 + 1)
        plane.assert_valid()
        assert 3 <= plane.distance_to_boss <= 5


def test_generation_is_deterministic() -> None:
    first = PlaneGenerator(seed=7).generate_run(5)
    second = PlaneGenerator(seed=7).generate_run(5)
    assert [plane.to_dict() for plane in first] == [plane.to_dict() for plane in second]


def test_run_has_five_indexed_planes() -> None:
    planes = PlaneGenerator(seed=1).generate_run(5)
    assert len(planes) == 5
    assert [plane.index for plane in planes] == [1, 2, 3, 4, 5]
    assert all(plane.validate() == () for plane in planes)


def test_every_node_has_a_type_and_special_nodes_are_unique() -> None:
    for plane in PlaneGenerator(seed=3).generate_run(5):
        assert all(node.type is not None for node in plane.graph)
        rests = [node.id for node in plane.graph if node.type is NodeType.REST]
        bosses = [node.id for node in plane.graph if node.type is NodeType.BOSS]
        assert rests == [plane.rest]
        assert bosses == [plane.boss]
        assert plane.graph.node(plane.start).type is NodeType.START


def test_planes_have_branches_and_dead_ends() -> None:
    planes = [PlaneGenerator(seed=seed).generate(1) for seed in range(20)]
    assert all(len(plane.graph) >= 4 for plane in planes)
    assert sum(len(plane.graph) for plane in planes) > 20 * 4  # branching happens
    assert any(any(plane.graph.degree(n.id) >= 3 for n in plane.graph) for plane in planes)
    assert all(plane.graph.leaves() for plane in planes)


def test_convenience_functions() -> None:
    first = generate_plane(index=2, seed=11)
    assert first.index == 2
    assert generate_plane(index=2, seed=11).to_dict() == first.to_dict()
    run = generate_run(planes=3, seed=11)
    assert len(run) == 3
    assert [plane.index for plane in run] == [1, 2, 3]
    assert all(plane.validate() == () for plane in run)
