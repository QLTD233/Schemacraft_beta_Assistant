"""Tunable rules of the Schemacraft minigame.

Everything here is a *hypothesis* distilled from the beta build, the official
notice ("dice roll 1-3, from the sixth roll onward enemies are strengthened") and
the reference map screenshots. Keep every assumption configurable:
when the game changes, only this file (and maybe ``generator``) should change.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Rules:
    """Mechanical constants of the minigame."""

    min_roll: int = 1
    max_roll: int = 3
    throws_per_plane: int = 5
    planes: int = 5
    boss_gate_rest: bool = True
    """The boss can only be entered from the rest node (boss前必定是休息)."""
    allow_revisit: bool = True
    """Completed nodes may be used again (投掷后可以前往已经完成过的格子)."""
    event_extra_throw_prob: float = 0.0
    """Optional: an event node grants +1 extra throw with this probability."""
    special_extra_throw_prob: float = 0.0
    """Optional: a special node grants +1 extra throw with this probability."""
    allow_overthrow: bool = True
    """Rolls beyond the budget still happen (they trigger 图式扭曲 / stronger enemies)."""

    def __post_init__(self) -> None:
        if self.min_roll < 1:
            raise ValueError("min_roll must be >= 1: every throw moves at least one hop")
        if self.max_roll < self.min_roll:
            raise ValueError("max_roll must be >= min_roll")
        if self.throws_per_plane < 1:
            raise ValueError("throws_per_plane must be >= 1")
        if self.planes < 1:
            raise ValueError("planes must be >= 1")
        for name in ("event_extra_throw_prob", "special_extra_throw_prob"):
            value = getattr(self, name)
            if not 0.0 <= value <= 1.0:
                raise ValueError(f"{name} must be a probability in [0, 1]")

    @property
    def rolls(self) -> tuple[int, ...]:
        return tuple(range(self.min_roll, self.max_roll + 1))


DEFAULT_RULES = Rules()
