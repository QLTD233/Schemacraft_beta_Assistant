"""Core value types shared by the simulator, the planner and the adapter seam.

The vocabulary mirrors the in-game UI (Schemacraft / 图式构筑):

``NodeType``
    The icon drawn inside a diamond. ``BATTLE`` is the sword, ``ELITE`` the
    hexagon (精锐遭遇战), ``EVENT`` the question mark, ``REST`` the plus,
    ``BOSS`` the red exclamation mark.
``NodeState``
    What the player can currently do with a node: unknown (not drawn yet),
    known (grey), reachable (blue after a roll), completed (black, revisit
    allowed) or current (the airship marker).
"""

from __future__ import annotations

from enum import StrEnum


class NodeType(StrEnum):
    """Encounter type of a map node."""

    START = "start"
    BATTLE = "battle"
    ELITE = "elite"
    EVENT = "event"
    REST = "rest"
    BOSS = "boss"
    SPECIAL = "special"

    @property
    def label_zh(self) -> str:
        return _TYPE_LABELS[self]

    @property
    def glyph(self) -> str:
        """Single terminal cell used by the ASCII renderer."""
        return _TYPE_GLYPHS[self]

    @property
    def is_fight(self) -> bool:
        return self in (NodeType.BATTLE, NodeType.ELITE, NodeType.BOSS)


class NodeState(StrEnum):
    """Player-facing state of a node on the current plane."""

    UNKNOWN = "unknown"
    KNOWN = "known"
    REACHABLE = "reachable"
    COMPLETED = "completed"
    CURRENT = "current"

    @property
    def label_zh(self) -> str:
        return _STATE_LABELS[self]

    @property
    def glyph(self) -> str:
        return _STATE_GLYPHS[self]


_TYPE_LABELS: dict[NodeType, str] = {
    NodeType.START: "起点",
    NodeType.BATTLE: "战斗",
    NodeType.ELITE: "精英",
    NodeType.EVENT: "事件",
    NodeType.REST: "休息",
    NodeType.BOSS: "首领",
    NodeType.SPECIAL: "特殊",
}

_TYPE_GLYPHS: dict[NodeType, str] = {
    NodeType.START: "S",
    NodeType.BATTLE: "b",
    NodeType.ELITE: "E",
    NodeType.EVENT: "?",
    NodeType.REST: "+",
    NodeType.BOSS: "!",
    NodeType.SPECIAL: "*",
}

_STATE_LABELS: dict[NodeState, str] = {
    NodeState.UNKNOWN: "未知",
    NodeState.KNOWN: "已知",
    NodeState.REACHABLE: "可前往",
    NodeState.COMPLETED: "已完成",
    NodeState.CURRENT: "当前",
}

_STATE_GLYPHS: dict[NodeState, str] = {
    NodeState.UNKNOWN: " ",
    NodeState.KNOWN: ".",
    NodeState.REACHABLE: "o",
    NodeState.COMPLETED: "x",
    NodeState.CURRENT: "@",
}


def parse_node_type(value: str) -> NodeType:
    """Parse the type names used in JSON snapshots (accepts a few aliases)."""
    key = value.strip().lower()
    aliases = {
        "fight": NodeType.BATTLE,
        "combat": NodeType.BATTLE,
        "battle": NodeType.BATTLE,
        "elite": NodeType.ELITE,
        "elite_battle": NodeType.ELITE,
        "event": NodeType.EVENT,
        "rest": NodeType.REST,
        "camp": NodeType.REST,
        "boss": NodeType.BOSS,
        "special": NodeType.SPECIAL,
        "start": NodeType.START,
    }
    if key in aliases:
        return aliases[key]
    try:
        return NodeType(key)
    except ValueError as exc:  # pragma: no cover - defensive
        raise ValueError(f"unknown node type: {value!r}") from exc
