"""Render a scanned map as the compact "dot map" the bot prints after a roll.

Layout follows the game grid: nodes sit on lattice points and are joined only
vertically or horizontally, so the text is easy to compare with the screen.
"""

from __future__ import annotations

import math

from ..model.enums import NodeState, NodeType
from ..perception.mapscan import DetectedMap, MapNode

_CELL_W = 7
_ASCII_TOKENS = {
    NodeType.START: "S",
    NodeType.BATTLE: "b",
    NodeType.ELITE: "E",
    NodeType.EVENT: "?",
    NodeType.REST: "+",
    NodeType.BOSS: "!",
    NodeType.SPECIAL: "*",
    None: "u",
}
_CJK_TOKENS = {
    NodeType.START: "起",
    NodeType.BATTLE: "战",
    NodeType.ELITE: "精",
    NodeType.EVENT: "事",
    NodeType.REST: "休",
    NodeType.BOSS: "首",
    NodeType.SPECIAL: "特",
    None: "?",
}
_LEGEND = (
    "S 起点  b 战斗  E 精英  ? 事件  + 休整  ! 首领  * 特殊  @ 当前位置  x 已通过  u 未知"
)


def token_for(node: MapNode, *, cjk: bool = False) -> str:
    """Return the bracketed token printed for ``node``."""
    if node.state is NodeState.CURRENT:
        return "[@]" if not cjk else "[当]"
    if node.state is NodeState.COMPLETED:
        return "[x]" if not cjk else "[已]"
    glyph = (_CJK_TOKENS if cjk else _ASCII_TOKENS).get(_type_of(node), "u")
    return "[" + glyph + "]"


def _type_of(node: MapNode) -> NodeType | None:
    if node.icon is None:
        return None
    try:
        return NodeType(node.icon)
    except ValueError:
        aliases = {"battle": NodeType.BATTLE, "event": NodeType.EVENT}
        return aliases.get(node.icon)


def render_pointmap(
    detected: DetectedMap,
    *,
    title: str = "",
    roll: int | None = None,
    moves_left: int | None = None,
    cjk: bool = False,
    ascii_only: bool = False,
) -> str:
    """Render ``detected`` as a lattice point map."""
    nodes = detected.nodes
    if not nodes:
        header = _header(title, roll, moves_left)
        return header + "\n(没有识别到节点)"
    cells = detected.cells()
    cols = [cell[0] for cell in cells.values()]
    rows = [cell[1] for cell in cells.values()]
    width = max(cols) + 1
    height = max(rows) + 1
    grid: list[list[str]] = [[" "] * (width * _CELL_W) for _ in range(height * 2 - 1)]

    by_cell: dict[tuple[int, int], MapNode] = {}
    for node in nodes:
        cell = cells[node.id]
        by_cell[cell] = node

    for (col, row), node in by_cell.items():
        token = token_for(node, cjk=cjk)
        start = col * _CELL_W + (_CELL_W - len(token)) // 2
        y = row * 2
        for i, char in enumerate(token):
            grid[y][start + i] = char

    h_line = "-" if ascii_only else "─"
    v_line = "|" if ascii_only else "│"
    for a, b in detected.edges:
        if a not in cells or b not in cells:
            continue
        (ca, ra), (cb, rb) = cells[a], cells[b]
        if ra == rb and abs(ca - cb) == 1:
            left, right = min(ca, cb), max(ca, cb)
            # draw only in the gap between the two tokens
            start = left * _CELL_W + (_CELL_W + 3) // 2
            stop = right * _CELL_W + (_CELL_W - 3) // 2
            for x in range(start, stop):
                grid[ra * 2][x] = h_line
        elif ca == cb and abs(ra - rb) == 1:
            top = min(ra, rb)
            centre = ca * _CELL_W + _CELL_W // 2
            grid[top * 2 + 1][centre] = v_line
    body = "\n".join("".join(row).rstrip() for row in grid)
    return _header(title, roll, moves_left) + "\n" + body + "\n" + _LEGEND


def _header(title: str, roll: int | None, moves_left: int | None) -> str:
    parts: list[str] = []
    if title:
        parts.append(title)
    if roll is not None:
        parts.append(f"骰子 {roll}")
    if moves_left is not None:
        parts.append(f"剩余投掷 {moves_left}")
    return "  ".join(parts)


def pointmap_scale(detected: DetectedMap) -> float:
    """Lattice step in pixels (0.0 when unknown)."""
    if detected.step > 0:
        return detected.step
    values = sorted(
        math.hypot(a.x - b.x, a.y - b.y) for i, a in enumerate(detected.nodes) for b in detected.nodes[i + 1 :]
    )
    return values[len(values) // 4] if values else 0.0
