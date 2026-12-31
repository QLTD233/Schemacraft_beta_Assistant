"""图式构筑寻路内核 / Schemacraft pathfinding core.

The package is deliberately split along the interface that the future
screenshot-driven script needs:

* :mod:`schemacraft_assistant.model` — pure data (graph, plane, observation)
* :mod:`schemacraft_assistant.engine` — the true game state machine
* :mod:`schemacraft_assistant.generator` — random but valid plane geometry
* :mod:`schemacraft_assistant.policies` — decision makers (only see observations)
* :mod:`schemacraft_assistant.simulator` — mask/fog + run loop + metrics

Nothing here touches the screen. ``docs/INTEGRATION.md`` describes how a
capture adapter turns frames into :class:`Observation` objects and how actions
turn decisions into clicks.
"""

from __future__ import annotations

__version__ = "0.1.11.0"

from .config import DEFAULT_RULES, Rules
from .engine import Engine, IllegalMoveError, MoveEvent, RollEvent
from .exporter import PayloadError, load_planes, planes_to_payload
from .generator import GenerationError, PlaneGenerator
from .model.enums import NodeState, NodeType, parse_node_type
from .model.graph import Graph, Node
from .model.observation import NodeView, Observation
from .model.plane import Plane
from .policies import (
    POLICY_NAMES,
    BlindPolicy,
    Decision,
    FarmingPolicy,
    GreedyPolicy,
    Policy,
    RandomPolicy,
    SafePolicy,
    make_policy,
)
from .render import (
    render_plane,
    render_replay,
    render_route_table,
    render_run_table,
    render_screen,
)
from .simulator import FogMode, PlaneOutcome, RunOutcome, Simulator, simulate_plane

GAME_VERSION = "1.122.0"
GAME_BASELINE = "1231"

__all__ = [
    "DEFAULT_RULES",
    "POLICY_NAMES",
    "BlindPolicy",
    "Decision",
    "Engine",
    "FarmingPolicy",
    "FogMode",
    "GenerationError",
    "Graph",
    "GreedyPolicy",
    "IllegalMoveError",
    "MoveEvent",
    "Node",
    "NodeState",
    "NodeType",
    "NodeView",
    "Observation",
    "PayloadError",
    "Plane",
    "PlaneGenerator",
    "PlaneOutcome",
    "Policy",
    "RandomPolicy",
    "RollEvent",
    "Rules",
    "RunOutcome",
    "SafePolicy",
    "Simulator",
    "__version__",
    "load_planes",
    "make_policy",
    "parse_node_type",
    "planes_to_payload",
    "render_plane",
    "render_replay",
    "render_route_table",
    "render_run_table",
    "render_screen",
    "simulate_plane",
]


