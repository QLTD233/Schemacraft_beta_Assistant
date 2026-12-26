"""Keep every detected node inside the usable part of the screen.

The game draws the map on a freely pannable canvas; after a roll the current
node is centred, but a node one row further away can end up half covered by
the party bar at the bottom (or by the title band at the top).  Because the
game only pans vertically for us (the horizontal centre is stable), the
helpers here compute how far the canvas has to move and whether any node is
actually clipped.
"""

from __future__ import annotations

from .mapscan import DetectedMap, MapNode

#: The title band covers the top of the canvas.
VIEW_TOP = 120.0
#: The party bar covers everything below this line.
VIEW_BOTTOM = 1160.0
#: Keep this many pixels between a node and the covered areas.
EDGE_MARGIN = 36.0
#: Do not bother panning for shifts smaller than this (map pixels).
MIN_SHIFT = 24.0


def clipped_nodes(
    detected: DetectedMap,
    *,
    top: float = VIEW_TOP,
    bottom: float = VIEW_BOTTOM,
    margin: float = EDGE_MARGIN,
) -> dict[int, str]:
    """Return ``{node_id: "top" | "bottom"}`` for nodes cut by the HUD."""
    clipped: dict[int, str] = {}
    for node in detected.nodes:
        half = node.size * 0.5
        if node.y - half < top + margin:
            clipped[node.id] = "top"
        elif node.y + half > bottom - margin:
            clipped[node.id] = "bottom"
    return clipped


def vertical_shift(
    detected: DetectedMap,
    *,
    top: float = VIEW_TOP,
    bottom: float = VIEW_BOTTOM,
    margin: float = EDGE_MARGIN,
) -> float:
    """Canvas shift (map pixels) needed to clear the HUD.

    A negative value means the canvas has to move *up* (so a node hidden at
    the bottom becomes visible); positive means it has to move down.
    """
    shift = 0.0
    for node in detected.nodes:
        half = node.size * 0.5
        above = top + margin - (node.y - half)
        if above > 0:
            shift = max(shift, above)
        below = bottom - margin - (node.y + half)
        if below < 0:
            shift = min(shift, below)
    return shift


def needs_pan(detected: DetectedMap, *, min_shift: float = MIN_SHIFT, **kwargs: float) -> float:
    """Return the shift to apply, or ``0`` when everything is visible."""
    shift = vertical_shift(detected, **kwargs)
    return shift if abs(shift) >= min_shift else 0.0


def visible_nodes(detected: DetectedMap) -> tuple[MapNode, ...]:
    """Nodes that are fully inside the usable canvas."""
    clipped = clipped_nodes(detected)
    return tuple(node for node in detected.nodes if node.id not in clipped)


__all__ = [
    "EDGE_MARGIN",
    "MIN_SHIFT",
    "VIEW_BOTTOM",
    "VIEW_TOP",
    "clipped_nodes",
    "needs_pan",
    "vertical_shift",
    "visible_nodes",
]
