"""Optional matplotlib renderer for PNG artifacts (``pip install .[plot]``).

Used for the pictures committed under ``artifacts/``: the full plane, the masked
"what the bot sees after each roll" replay, and benchmark charts. The ASCII
renderer in :mod:`schemacraft_assistant.render.ascii` stays the fallback and is
the canonical output.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from pathlib import Path
from typing import Any

from ..model.enums import NodeType
from ..model.plane import Plane
from ..simulator import PlaneOutcome

_STATE_STYLE: dict[str, dict[str, Any]] = {
    "current": {"face": "#111827", "edge": "#3f7cff", "text": "#ffffff", "lw": 2.6},
    "reachable": {"face": "#3f7cff", "edge": "#9db6ff", "text": "#ffffff", "lw": 2.2},
    "completed": {"face": "#6a5acd", "edge": "#a89bff", "text": "#ffffff", "lw": 1.6},
    "known": {"face": "#dcdcdc", "edge": "#555555", "text": "#111111", "lw": 1.2},
    "unknown": {"face": "#8f8f8f", "edge": "#8f8f8f", "text": "#2b2b2b", "lw": 1.0},
}


def _pyplot() -> Any:
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError as exc:  # pragma: no cover - optional dependency
        raise RuntimeError(
            "matplotlib is required for PNG artifacts: pip install 'schemacraft-assistant[plot]'"
        ) from exc
    matplotlib.rcParams["font.sans-serif"] = [
        "Microsoft YaHei",
        "SimHei",
        "Noto Sans CJK SC",
        "DejaVu Sans",
    ]
    matplotlib.rcParams["axes.unicode_minus"] = False
    return plt


def _legend_text() -> str:
    """One-line type legend shared by every PNG artifact."""
    return "   ".join(f"{node_type.glyph}={node_type.label_zh}" for node_type in NodeType)


def _node_state(
    node_id: int,
    *,
    current: int | None,
    visited: Collection[int],
    reachable: Collection[int],
    known: Collection[int] | None,
) -> str:
    if node_id == current:
        return "current"
    if node_id in reachable:
        return "reachable"
    if node_id in visited:
        return "completed"
    if known is None or node_id in known:
        return "known"
    return "unknown"


def draw_plane(
    ax: Any,
    plane: Plane,
    *,
    current: int | None = None,
    reachable: Collection[int] = (),
    visited: Collection[int] = (),
    known: Collection[int] | None = None,
    title: str | None = None,
) -> None:
    """Draw one plane on an existing axis. Coordinates are grid (col, -row)."""
    graph = plane.graph
    pos = {node.id: (float(node.col), -float(node.row)) for node in graph}
    for a, b in graph.edges:
        (x1, y1), (x2, y2) = pos[a], pos[b]
        both_visited = a in visited and b in visited
        edge_color = "#8a7bff" if both_visited else "#9a9a9a"
        width = 3.0 if both_visited else 1.6
        ax.plot(
            [x1, x2], [y1, y2], color=edge_color, linewidth=width, zorder=1, solid_capstyle="round"
        )

    for node in graph:
        x, y = pos[node.id]
        state = _node_state(
            node.id, current=current, visited=visited, reachable=reachable, known=known
        )
        palette = _STATE_STYLE[state]
        ax.scatter(
            [x],
            [y],
            marker="D",
            s=1500,
            facecolor=palette["face"],
            edgecolor=palette["edge"],
            linewidth=palette["lw"],
            zorder=3,
        )
        glyph = node.type.glyph if (node.type is not None and state != "unknown") else "?"
        ax.text(
            x,
            y,
            glyph,
            ha="center",
            va="center",
            color=palette["text"],
            fontsize=11,
            fontweight="bold",
            zorder=4,
        )
        if node.id == current:
            ax.scatter([x], [y], marker="D", s=2150, facecolor="none", edgecolor="#3f7cff",
                       linewidth=1.0, alpha=0.55, zorder=2)

    ax.set_aspect("equal")
    ax.margins(0.16)
    ax.axis("off")
    if title:
        ax.set_title(title, fontsize=11)


def save_plane_png(
    path: str | Path,
    plane: Plane,
    *,
    current: int | None = None,
    reachable: Collection[int] = (),
    visited: Collection[int] = (),
    known: Collection[int] | None = None,
    title: str | None = None,
    dpi: int = 150,
) -> Path:
    """Render a single plane (optionally masked) to ``path``."""
    plt = _pyplot()
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(figsize=(7, 7))
    draw_plane(
        ax,
        plane,
        current=current,
        reachable=reachable,
        visited=visited,
        known=known,
        title=title or f"第{plane.index}图式",
    )
    fig.text(0.5, 0.012, _legend_text(), ha="center", va="bottom", fontsize=8, color="#444444")
    fig.text(0.5, 0.045, "图例状态：深色=当前 蓝=可前往 紫=已完成 灰=已知 浅灰=未知",
             ha="center", va="bottom", fontsize=8, color="#666666")
    fig.tight_layout(rect=(0, 0.07, 1, 1))
    fig.savefig(target, dpi=dpi)
    plt.close(fig)
    return target


def save_replay_png(
    path: str | Path,
    plane: Plane,
    outcome: PlaneOutcome,
    *,
    max_steps: int = 6,
    dpi: int = 150,
) -> Path:
    """Render the per-throw masked frames (what the bot could see) as one PNG."""
    plt = _pyplot()
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    steps = list(outcome.steps[:max_steps])
    cols = 3
    rows = max(1, (len(steps) + cols - 1) // cols)
    fig, axes = plt.subplots(rows, cols, figsize=(5.2 * cols, 5.2 * rows))
    flat = list(getattr(axes, "flat", [axes]))
    visited: set[int] = {plane.start}
    for index, step in enumerate(steps):
        ax = flat[index]
        # Faithful fog: at the moment of this roll the bot knew the nodes it
        # already stood on, the nodes the roll just revealed, and the target
        # (the boss is always shown as a fortress on the map).
        known = visited | set(step.reachable) | {plane.boss}
        draw_plane(
            ax,
            plane,
            current=step.position_before,
            reachable=step.reachable,
            visited=visited,
            known=known,
            title=f"投掷{step.index}: 骰子={step.roll} 剩余={step.moves_left}"
            f" -> 节点{step.position_after}({step.node_type.label_zh})",
        )
        visited = visited | {step.position_after}
    for unused in flat[len(steps) :]:
        unused.axis("off")
    status = "通关" if outcome.cleared else "未通关"
    fig.suptitle(
        f"第{plane.index}图式 蒙版回放 | {status} | 投掷 {outcome.rolls}/{outcome.budget}"
        f" | 图式扭曲 {outcome.distortion}",
        fontsize=13,
    )
    fig.text(0.5, 0.008, _legend_text(), ha="center", va="bottom", fontsize=8, color="#444444")
    fig.tight_layout(rect=(0, 0.035, 1, 0.95))
    fig.savefig(target, dpi=dpi)
    plt.close(fig)
    return target


def save_benchmark_png(
    path: str | Path,
    results: Sequence[tuple[str, float, float]],
    *,
    dpi: int = 150,
) -> Path:
    """Bar chart: ``(policy, success_rate, avg_rolls)`` rows."""
    plt = _pyplot()
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(figsize=(8, 4.5))
    names = [row[0] for row in results]
    rates = [row[1] * 100.0 for row in results]
    rolls = [row[2] for row in results]
    color = "#3f7cff"
    bars = ax.bar(range(len(names)), rates, color=color, width=0.6)
    ax.set_xticks(range(len(names)), names)
    ax.set_ylabel("成功率 (%)")
    ax.set_ylim(0, 108)
    ax2 = ax.twinx()
    ax2.plot(range(len(names)), rolls, color="#d94f4f", marker="o", linewidth=2)
    ax2.set_ylabel("平均投掷次数")
    for bar, value in zip(bars, rates, strict=True):
        ax.text(bar.get_x() + bar.get_width() / 2, value + 2, f"{value:.0f}%", ha="center", fontsize=9)
    ax.set_title("策略基准（同一批位面）")
    fig.tight_layout()
    fig.savefig(target, dpi=dpi)
    plt.close(fig)
    return target
