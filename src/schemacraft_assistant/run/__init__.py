"""一局运行的编队状态。"""

from __future__ import annotations

from .state import (
    COST_RANGE,
    DEFAULT_DIR,
    EGO_LEVELS,
    MAX_EGO_SLOTS,
    PLANE_CAPACITY,
    RARITIES,
    SHARD_COST,
    SINNER_NAMES,
    SINNERS,
    SYNC_LEVELS,
    EgoSlot,
    IdentitySlot,
    RunState,
    RunStateError,
    SinnerState,
    check_cost,
    default_dir,
    default_path,
)

__all__ = [
    "COST_RANGE",
    "DEFAULT_DIR",
    "EGO_LEVELS",
    "MAX_EGO_SLOTS",
    "PLANE_CAPACITY",
    "RARITIES",
    "SHARD_COST",
    "SINNERS",
    "SINNER_NAMES",
    "SYNC_LEVELS",
    "EgoSlot",
    "IdentitySlot",
    "RunState",
    "RunStateError",
    "SinnerState",
    "check_cost",
    "default_dir",
    "default_path",
]
