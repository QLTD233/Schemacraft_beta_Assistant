from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STRATEGY = ROOT / "data" / "strategy" / "opening_blackdon.json"


def _load() -> dict[str, object]:
    return json.loads(STRATEGY.read_text("utf-8"))


def test_strategy_file_parses() -> None:
    data = _load()
    assert data["schema"] == "schemacraft.strategy/1"
    assert data["name"] == "黑唐挂机队"
    assert data["route"]["all_nodes_planes"] == [1, 2, 3]


def test_strategy_candidates_exist_in_roster() -> None:
    data = _load()
    candidates = data["transition"]["candidates"]
    assert candidates, "低费过渡候选不应为空"
    roster_ids = set()
    for path in (ROOT / "data" / "roster" / "identities").glob("*.json"):
        roster = json.loads(path.read_text("utf-8"))
        roster_ids.update(item["id"] for item in roster["items"])
    for candidate in candidates:
        assert candidate["id"] in roster_ids, candidate
        assert candidate["cost"] is not None and candidate["cost"] <= 2


def test_strategy_picks_cover_sinners() -> None:
    data = _load()
    picks = data["picks"]
    assert set(picks) >= {"浮士德", "默尔索", "奥提斯", "格里高尔"}
