"""LCWA identity table loading and fuzzy name matching."""

from __future__ import annotations

import json
from pathlib import Path

from schemacraft_assistant.data.identities import IdentityTable, load_identities


def _write_identity(root: Path, identity_id: str, sinner: str, name: str, rarity: int) -> None:
    folder = root / "assets/templates/dark/share/identity" / sinner / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "info.json").write_text(
        json.dumps(
            {
                "id": identity_id,
                "name": {"zh": name, "en": "EN " + name},
                "folder": name,
                "sinner": sinner,
                "rarity": rarity,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


def test_load_identities_from_info_json(tmp_path: Path) -> None:
    _write_identity(tmp_path, "10107", "yisang", "裴廓德号 大副", 2)
    _write_identity(tmp_path, "10304", "donquixote", "N公司 中锤", 2)
    table = load_identities(tmp_path)
    assert len(table) == 2
    record = table.get("10107")
    assert record is not None
    assert record.name_zh == "裴廓德号 大副"
    assert record.rarity == 2
    assert record.sinner == "yisang"


def test_match_strips_spaces_and_falls_back_to_fuzzy(tmp_path: Path) -> None:
    _write_identity(tmp_path, "10707", "heathcliff", "裴廓德号 鱼叉手", 3)
    table = load_identities(tmp_path)
    exact, score = table.match("裴廓德号鱼叉手")
    assert exact is not None and exact.id == "10707"
    assert score == 1.0

    fuzzy, score = table.match("裴廓德号 鱼叉")
    assert fuzzy is not None and fuzzy.id == "10707"
    assert 0.0 < score < 1.0

    nothing, score = table.match("完全不存在的人格")
    assert nothing is None and score == 0.0


def test_empty_table_matches_nothing(tmp_path: Path) -> None:
    table = load_identities(tmp_path)
    assert len(table) == 0
    assert table.match("裴廓德号 大副") == (None, 0.0)
    assert isinstance(table, IdentityTable)
