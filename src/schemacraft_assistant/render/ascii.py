"""Text renderers: the whole map, one decision screen, and a full replay.

The output is deliberately ASCII so it renders identically in a Windows
console, a CI log and a GitHub code block. It mirrors the in-game states:

* ``(b)`` current position        * ``<b>`` completed (black in game)
* ``{b}`` reachable (blue)        * ``[b]`` known but not reachable (grey)
* `` * `` not revealed yet
"""

from __future__ import annotations

from collections.abc import Collection, Iterable

from ..model.enums import NodeState, NodeType
from ..model.plane import Plane
from ..simulator import PlaneOutcome

CELL_W = 6
CELL_H = 3
TOKEN_W = 3


def _node_state(
    node_id: int,
    *,
    current: int | None,
    visited: Collection[int],
    reachable: Collection[int],
    known: Collection[int] | None,
) -> NodeState:
    if node_id == current:
        return NodeState.CURRENT
    if node_id in reachable:
        return NodeState.REACHABLE
    if node_id in visited:
        return NodeState.COMPLETED
    if known is None or node_id in known:
        return NodeState.KNOWN
    return NodeState.UNKNOWN


def _token(node_type: NodeType | None, state: NodeState, show_type: bool) -> str:
    glyph = node_type.glyph if (show_type and node_type is not None) else " "
    if state is NodeState.CURRENT:
        return f"({glyph})"
    if state is NodeState.REACHABLE:
        return f"{{{glyph}}}"
    if state is NodeState.COMPLETED:
        return f"<{glyph}>"
    if state is NodeState.KNOWN:
        return f"[{glyph}]"
    return " * "


def render_plane(
    plane: Plane,
    *,
    current: int | None = None,
    visited: Collection[int] = frozenset(),
    reachable: Collection[int] = frozenset(),
    known: Collection[int] | None = None,
    show_legend: bool = True,
    title: str | None = None,
    footer: str | None = None,
) -> str:
    """Render the plane as a lattice of diamonds.

    ``known=None`` means every node is revealed (full-information view).
    ``known=set()`` hides every type (pure silhouette, like the first frame
    before any roll).
    """
    graph = plane.graph
    cols = max(node.col for node in graph) + 1
    rows = max(node.row for node in graph) + 1
    width = (cols - 1) * CELL_W + TOKEN_W + 2
    height = (rows - 1) * CELL_H + 3
    canvas = [[" " for _ in range(width)] for _ in range(height)]

    def centers(node_id: int) -> tuple[int, int]:
        node = graph.node(node_id)
        return 2 + node.col * CELL_W, 1 + node.row * CELL_H

    undrawable: list[tuple[int, int]] = []
    for a, b in graph.edges:
        x1, y1 = centers(a)
        x2, y2 = centers(b)
        if y1 == y2 and abs(x1 - x2) == CELL_W:
            left, right = sorted((x1, x2))
            for x in range(left + TOKEN_W - 1, right - TOKEN_W + 2):
                canvas[y1][x] = "-"
        elif x1 == x2 and abs(y1 - y2) == CELL_H:
            top, bottom = sorted((y1, y2))
            for y in range(top + 1, bottom):
                canvas[y][x1] = "|"
        else:
            undrawable.append((a, b))

    for node in graph:
        state = _node_state(
            node.id,
            current=current,
            visited=visited,
            reachable=reachable,
            known=known,
        )
        show_type = state is not NodeState.UNKNOWN
        token = _token(node.type, state, show_type)
        x, y = centers(node.id)
        for offset, char in enumerate(token):
            canvas[y][x - 1 + offset] = char

    lines = ["".join(row).rstrip() for row in canvas]
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    header = title or (
        f"第{plane.index}图式  (节点 {len(graph)} / 边 {len(graph.edges)} / "
        f"首领距离 {plane.distance_to_boss})"
    )
    out = [header]
    out.extend(line.rjust(0) for line in lines)
    if undrawable:
        out.append(f"注意：{len(undrawable)} 条边不在相邻格点上，未绘制 {undrawable}")
    if footer:
        out.append(footer)
    if show_legend:
        out.extend(
            [
                "",
                "类型: " + "  ".join(f"{t.glyph}={t.label_zh}" for t in NodeType),
                "状态: (当前) {可前往} <已完成> [已知]     * 未知",
            ]
        )
    return "\n".join(out)


def render_screen(
    plane: Plane,
    *,
    current: int,
    reachable: Collection[int] = frozenset(),
    visited: Collection[int] = frozenset(),
    roll: int | None = None,
    moves_left: int | None = None,
    extra: int = 0,
    title: str | None = None,
) -> str:
    """One 'screenshot' frame: masked map + the HUD numbers we care about.

    Only the current node, the completed nodes and the nodes the latest roll
    revealed (``reachable``) show their type — same information the bot gets.
    """
    known = set(visited) | set(reachable) | {current}
    body = render_plane(
        plane,
        current=current,
        visited=visited,
        reachable=reachable,
        known=known,
        show_legend=False,
        title=title or f"第{plane.index}图式",
    ).splitlines()
    hud = []
    if roll is not None:
        hud.append(f"骰子={roll}")
    if moves_left is not None:
        hud.append(f"剩余投掷次数={moves_left}")
    hud.append(f"额外投掷+{extra}")
    width = max([len(line) for line in body] + [len(" | ".join(hud))]) + 2
    top = "+" + "-" * (width - 2) + "+"
    lines = [top]
    lines.extend(f"|{line.ljust(width - 2)}|" for line in body)
    lines.append("+" + "-" * (width - 2) + "+")
    lines.extend(f"|{line.ljust(width - 2)}|" for line in [("HUD: " + " | ".join(hud))])
    lines.append(top)
    return "\n".join(lines)


def render_replay(
    plane: Plane,
    outcome: PlaneOutcome,
    *,
    limit: int | None = None,
    show_legend: bool = False,
) -> str:
    """Frame-by-frame replay: what the bot saw after each roll, and what it did."""
    steps = outcome.steps if limit is None else outcome.steps[:limit]
    visited: set[int] = {plane.start}
    blocks: list[str] = []
    for step in steps:
        frame = render_screen(
            plane,
            current=step.position_before,
            reachable=set(step.reachable),
            visited=set(visited),
            roll=step.roll,
            moves_left=step.moves_left,
            extra=step.extra_throws,
            title=(
                f"第{plane.index}图式 / 第{step.index}次投掷"
                f" / 剩余{step.moves_left} (+{step.extra_throws})"
            ),
        )
        choice = plane.graph.node(step.position_after)
        choice_label = choice.type.label_zh if choice.type is not None else "未知"
        blocks.append(
            "\n".join(
                [
                    frame,
                    f"  -> 选择节点 {step.position_after} ({choice_label}"
                    f"{'，首领！' if choice.id == plane.boss else ''})"
                    f" 移动{step.distance}格",
                    "" if step.reason == "" else f"  策略: {step.reason}",
                ]
            )
        )
        visited = set(visited) | {step.position_after}
    final = "通关" if outcome.cleared else "未通关"
    blocks.append(
        f"结果: {final} | 投掷 {outcome.rolls}/{outcome.budget} | 图式扭曲 {outcome.distortion}"
        + ("（未超投）" if outcome.distortion == 0 else "（超投！）")
    )
    if show_legend:
        blocks.append("状态: (当前) {可前往} <已完成> [已知]")
    return "\n\n".join(blocks)


def render_route_table(plane: Plane, outcome: PlaneOutcome) -> str:
    """Compact table of the taken route (ids, types, distances, rolls)."""
    lines = [f"{'#':>2} {'骰子':>4} {'从':>3} {'到':>3} {'类型':<4} {'步长':>4} {'剩余':>4}"]
    lines.append("-" * 30)
    lines.extend(
        f"{step.index:>2} {step.roll:>4} {step.position_before:>3} "
        f"{step.position_after:>3} {step.node_type.label_zh:<4} "
        f"{step.distance:>4} {step.moves_left:>4}"
        for step in outcome.steps
    )
    return "\n".join(lines)


def render_run_table(outcomes: Iterable[PlaneOutcome]) -> str:
    lines = [f"{'位面':>3} {'结果':<4} {'投掷':>4} {'预算':>4} {'扭曲':>4} {'路径'}"]
    lines.append("-" * 60)
    lines.extend(
        f"{outcome.plane:>3} {'通关' if outcome.cleared else '失败':<4} "
        f"{outcome.rolls:>4} {outcome.budget:>4} {outcome.distortion:>4} "
        f"{' -> '.join(str(n) for n in outcome.path)}"
        for outcome in outcomes
    )
    return "\n".join(lines)
