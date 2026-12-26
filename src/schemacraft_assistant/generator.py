"""Random plane generation for offline experiments.

The generator produces planes that obey the rules observed in game:

* a single start node, a single rest node and a single boss node;
* the boss is a leaf whose only neighbour is the rest node;
* shortest start->boss distance in ``[min_boss_distance, max_boss_distance]``
  (this is the number of throws needed by the safe policy);
* at least ``min_dead_ends`` dead ends (so mistakes are punished, exactly like
  the real maps which contain 死路 nodes);
* 战斗 / 精英 / 事件 / 特殊 nodes sampled with configurable weights.

The generator exists to answer the question "does the planner always clear the
plane within the throw budget?" without waiting for the game to hand us maps.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

from .model.enums import NodeType
from .model.graph import Graph, Node, canonical_edge
from .model.plane import Plane

Cell = tuple[int, int]

DEFAULT_TYPE_WEIGHTS: dict[NodeType, float] = {
    NodeType.BATTLE: 0.50,
    NodeType.EVENT: 0.22,
    NodeType.ELITE: 0.16,
    NodeType.SPECIAL: 0.12,
}


@dataclass(frozen=True, slots=True)
class GeneratorConfig:
    cols: int = 5
    rows: int = 5
    start_col: int = 2
    start_row: int = 4
    min_boss_distance: int = 3
    max_boss_distance: int = 5
    branch_prob: float = 0.62
    branch_length: tuple[int, int] = (1, 2)
    extra_edge_prob: float = 0.12
    min_dead_ends: int = 1
    type_weights: dict[NodeType, float] = field(default_factory=lambda: dict(DEFAULT_TYPE_WEIGHTS))
    max_attempts: int = 500

    def __post_init__(self) -> None:
        if self.min_boss_distance < 3:
            raise ValueError("the boss must stay at least 3 hops away from the start")
        if self.max_boss_distance < self.min_boss_distance:
            raise ValueError("max_boss_distance must be >= min_boss_distance")
        if not 0.0 <= self.branch_prob <= 1.0 or not 0.0 <= self.extra_edge_prob <= 1.0:
            raise ValueError("probabilities must be in [0, 1]")
        lo, hi = self.branch_length
        if lo < 1 or hi < lo:
            raise ValueError("branch_length must be a positive (min, max) pair")


class GenerationError(RuntimeError):
    """Raised when no valid plane was found in ``max_attempts`` tries."""


@dataclass(slots=True)
class _Draft:
    cells: dict[Cell, int] = field(default_factory=dict)
    edges: set[tuple[int, int]] = field(default_factory=set)
    next_id: int = 0

    def add(self, cell: Cell) -> int:
        node_id = self.next_id
        self.next_id += 1
        self.cells[cell] = node_id
        return node_id

    def id_of(self, cell: Cell) -> int | None:
        return self.cells.get(cell)

    def add_edge(self, a: int, b: int) -> None:
        self.edges.add(canonical_edge(a, b))


class PlaneGenerator:
    """Deterministic, seedable plane factory."""

    def __init__(self, config: GeneratorConfig | None = None, seed: int = 0) -> None:
        self.config = config or GeneratorConfig()
        self.seed = seed
        self._rng = random.Random(seed)

    # ------------------------------------------------------------------ public
    def generate(self, index: int = 1) -> Plane:
        last_error = ""
        for _ in range(self.config.max_attempts):
            try:
                plane = self._attempt(index)
            except _Rejected as exc:
                last_error = str(exc)
                continue
            return plane
        raise GenerationError(
            f"could not generate a valid plane in {self.config.max_attempts} attempts: {last_error}"
        )

    def generate_run(self, planes: int = 5) -> tuple[Plane, ...]:
        run_seed = self.seed
        rng = random.Random(run_seed)
        generated: list[Plane] = []
        for index in range(1, planes + 1):
            plane_seed = rng.randrange(1 << 31)
            generator = PlaneGenerator(self.config, seed=plane_seed)
            generated.append(generator.generate(index))
        return tuple(generated)

    # ----------------------------------------------------------------- internal
    def _attempt(self, index: int) -> Plane:
        cfg = self.config
        rng = self._rng
        start_cell: Cell = (cfg.start_col, cfg.start_row)
        boss_cells = self._boss_candidates(start_cell)
        if not boss_cells:
            raise _Rejected("no boss cell at the requested distance")
        rng.shuffle(boss_cells)

        for boss_cell in boss_cells:
            path_cells = self._monotone_path(start_cell, boss_cell)
            if path_cells is None:
                continue
            draft = self._build_draft(path_cells)
            self._add_branches(draft, path_cells)
            self._add_extra_edges(draft)
            try:
                return self._finalize(draft, path_cells, index)
            except _Rejected:
                continue
        raise _Rejected("no valid topology for any boss candidate")

    def _boss_candidates(self, start_cell: Cell) -> list[Cell]:
        cfg = self.config
        candidates: list[Cell] = []
        for col in range(cfg.cols):
            for row in range(cfg.rows):
                distance = abs(col - start_cell[0]) + abs(row - start_cell[1])
                if start_cell != (col, row) and cfg.min_boss_distance <= distance <= cfg.max_boss_distance:
                    candidates.append((col, row))
        return candidates

    def _monotone_path(self, start: Cell, boss: Cell) -> list[Cell] | None:
        cfg = self.config
        rng = self._rng
        path: list[Cell] = [start]
        current = start
        while current != boss:
            dist = abs(current[0] - boss[0]) + abs(current[1] - boss[1])
            options = []
            for dc, dr in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                nxt = (current[0] + dc, current[1] + dr)
                if not (0 <= nxt[0] < cfg.cols and 0 <= nxt[1] < cfg.rows):
                    continue
                if abs(nxt[0] - boss[0]) + abs(nxt[1] - boss[1]) != dist - 1:
                    continue
                if nxt in path:
                    continue
                options.append(nxt)
            if not options:
                return None
            current = rng.choice(options)
            path.append(current)
        return path

    def _build_draft(self, path_cells: list[Cell]) -> _Draft:
        draft = _Draft()
        previous_id: int | None = None
        for cell in path_cells:
            node_id = draft.add(cell)
            if previous_id is not None:
                draft.add_edge(previous_id, node_id)
            previous_id = node_id
        return draft

    def _add_branches(self, draft: _Draft, path_cells: list[Cell]) -> None:
        cfg = self.config
        rng = self._rng
        boss_cell = path_cells[-1]
        for root_cell in path_cells:
            if rng.random() >= cfg.branch_prob:
                continue
            length = rng.randint(*cfg.branch_length)
            branch: list[Cell] = []
            cursor = root_cell
            for _ in range(length):
                options = []
                for dc, dr in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    cell = (cursor[0] + dc, cursor[1] + dr)
                    if not (0 <= cell[0] < cfg.cols and 0 <= cell[1] < cfg.rows):
                        continue
                    if cell in draft.cells or cell in branch or cell == boss_cell:
                        continue
                    options.append(cell)
                if not options:
                    break
                cursor = rng.choice(options)
                branch.append(cursor)
            previous_id = draft.id_of(root_cell)
            assert previous_id is not None
            for cell in branch:
                node_id = draft.add(cell)
                draft.add_edge(previous_id, node_id)
                previous_id = node_id

    def _add_extra_edges(self, draft: _Draft) -> None:
        cfg = self.config
        rng = self._rng
        cells = list(draft.cells.items())
        for i, (cell_a, id_a) in enumerate(cells):
            for cell_b, id_b in cells[i + 1 :]:
                if abs(cell_a[0] - cell_b[0]) + abs(cell_a[1] - cell_b[1]) != 1:
                    continue
                edge = canonical_edge(id_a, id_b)
                if edge in draft.edges:
                    continue
                if rng.random() < cfg.extra_edge_prob:
                    draft.edges.add(edge)

    def _finalize(self, draft: _Draft, path_cells: list[Cell], index: int) -> Plane:
        cfg = self.config
        rng = self._rng
        start_cell = path_cells[0]
        boss_cell = path_cells[-1]
        rest_cell = path_cells[-2]
        start = draft.id_of(start_cell)
        boss = draft.id_of(boss_cell)
        rest = draft.id_of(rest_cell)
        assert start is not None and boss is not None and rest is not None

        # The boss must stay a leaf: drop accidental shortcut edges that touch
        # it, but keep the mandatory rest -> boss edge.
        boss_edge = canonical_edge(rest, boss)
        draft.edges = {e for e in draft.edges if boss not in e or e == boss_edge}
        draft.edges.add(boss_edge)

        nodes = []
        types: dict[int, NodeType] = {start: NodeType.START, boss: NodeType.BOSS, rest: NodeType.REST}
        weights = cfg.type_weights
        if not weights:
            raise _Rejected("empty type weights")
        keys = list(weights)
        probs = [weights[k] for k in keys]
        for cell, node_id in draft.cells.items():
            node_type = (
                types[node_id] if node_id in types else rng.choices(keys, weights=probs, k=1)[0]
            )
            nodes.append(Node(id=node_id, col=cell[0], row=cell[1], type=node_type))
        graph = Graph(nodes, draft.edges)
        if not graph.is_connected():
            raise _Rejected("generated graph is disconnected")
        boss_type = graph.node(boss).type
        if boss_type is not NodeType.BOSS:  # pragma: no cover - defensive
            raise _Rejected("boss type was overwritten")
        if graph.degree(boss) != 1 or graph.neighbors(boss) != (rest,):
            raise _Rejected("boss is not a leaf adjacent to the rest node")

        distance = graph.distance(start, boss)
        if distance is None or not (
            cfg.min_boss_distance <= distance <= cfg.max_boss_distance
        ):
            raise _Rejected(f"boss distance {distance} outside [{cfg.min_boss_distance}, {cfg.max_boss_distance}]")

        leaves = [n for n in graph.leaves() if n not in (start, boss, rest)]
        if len(leaves) < cfg.min_dead_ends:
            raise _Rejected(f"only {len(leaves)} dead ends, need {cfg.min_dead_ends}")

        plane = Plane(index=index, graph=graph, start=start, boss=boss, rest=rest, seed=self.seed)
        problems = plane.validate(
            min_boss_distance=cfg.min_boss_distance,
            max_boss_distance=cfg.max_boss_distance,
        )
        if problems:
            raise _Rejected("; ".join(problems))
        return plane


class _Rejected(Exception):
    """Internal rejection signal for the retry loop."""


def generate_plane(index: int = 1, seed: int = 0, config: GeneratorConfig | None = None) -> Plane:
    """Convenience wrapper around :class:`PlaneGenerator`."""
    return PlaneGenerator(config, seed=seed).generate(index)


def generate_run(planes: int = 5, seed: int = 0, config: GeneratorConfig | None = None) -> tuple[Plane, ...]:
    """Convenience wrapper that derives one independent plane per run slot."""
    return PlaneGenerator(config, seed=seed).generate_run(planes)
