"""JSON import/export so a hand-annotated (or vision-extracted) map can be
replayed by the planner without regenerating it.

Accepted payload shapes:

* a single plane: ``{"index": 1, "start": 0, "boss": 5, "rest": 4, "graph": {...}}``
* a run: ``{"name": "...", "rules": {...}, "planes": [plane, ...]}``
* a bare list of planes

Every plane keeps its ``seed`` so that a demo can reproduce the dice sequence.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from .config import Rules
from .model.plane import Plane

SCHEMA_VERSION = 1


class PayloadError(ValueError):
    """Raised when a JSON payload does not look like a plane/run."""


def plane_to_dict(plane: Plane) -> dict[str, Any]:
    return plane.to_dict()


def planes_to_payload(
    planes: Sequence[Plane],
    *,
    name: str = "generated",
    seed: int = 0,
    rules: Rules | None = None,
    generator: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Bundle planes plus the context needed to replay them deterministically."""
    payload: dict[str, Any] = {
        "schema": SCHEMA_VERSION,
        "name": name,
        "seed": seed,
        "planes": [plane_to_dict(plane) for plane in planes],
    }
    if rules is not None:
        payload["rules"] = _rules_to_dict(rules)
    if generator is not None:
        payload["generator"] = dict(generator)
    return payload


def _rules_to_dict(rules: Rules) -> dict[str, Any]:
    return {
        "min_roll": rules.min_roll,
        "max_roll": rules.max_roll,
        "throws_per_plane": rules.throws_per_plane,
        "boss_gate_rest": rules.boss_gate_rest,
        "allow_revisit": rules.allow_revisit,
    }


def rules_from_dict(payload: Mapping[str, Any]) -> Rules:
    known = _rules_to_dict(Rules())
    fields = {key: payload[key] for key in known if key in payload}
    return Rules(**fields)


def dump_json(path: str | Path, payload: Mapping[str, Any] | Sequence[Any]) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return target


def load_payload(path: str | Path) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as exc:
        raise PayloadError(f"cannot read {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise PayloadError(f"{path} is not valid JSON: {exc}") from exc


def planes_from_payload(payload: Any) -> list[Plane]:
    """Accept a run payload, a single plane payload or a list of planes."""
    items: Iterable[Any]
    if isinstance(payload, list):
        items = payload
    elif isinstance(payload, Mapping):
        if "planes" in payload:
            items = payload["planes"]
        elif "graph" in payload:
            items = [payload]
        else:
            raise PayloadError("payload has neither 'planes' nor 'graph'")
    else:
        raise PayloadError("payload must be an object or a list of planes")
    planes = [Plane.from_dict(dict(item)) for item in items]
    if not planes:
        raise PayloadError("payload contains no planes")
    return planes


def load_planes(path: str | Path) -> list[Plane]:
    return planes_from_payload(load_payload(path))
