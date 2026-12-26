"""LCWA identity table: id ↔ 中文名 ↔ 罪人 ↔ 稀有度。

LCWA 把「人格清单」存在 ``assets/templates/dark/share/identity/<sinner>/<folder>/info.json``，
每一份都有 ``id`` / ``name.zh`` / ``name.en`` / ``sinner`` / ``rarity``。这里只读这些
``info.json``（不依赖图片），用于把奖励卡上的 OCR 名字对回稳定的人格 id。
"""

from __future__ import annotations

import difflib
import json
import os
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

DEFAULT_LCWA_DIR = Path(os.environ.get("SCHEMACRAFT_LCWA", r"D:\LCWA"))
IDENTITY_SUBDIR = Path("assets/templates/dark/share/identity")


@dataclass(frozen=True)
class IdentityRecord:
    """One identity from the LCWA table."""

    id: str
    name_zh: str
    name_en: str
    sinner: str
    folder: str
    rarity: int | None = None

    @property
    def key(self) -> str:
        return self.name_zh.replace(" ", "")

    def describe(self) -> str:
        rarity = f"R{self.rarity}" if self.rarity is not None else "R?"
        return f"{self.id} {rarity} {self.name_zh} ({self.sinner})"

    def to_dict(self) -> dict[str, object]:
        return {
            "id": self.id,
            "name_zh": self.name_zh,
            "name_en": self.name_en,
            "sinner": self.sinner,
            "rarity": self.rarity,
        }


class IdentityTable:
    """Collection of :class:`IdentityRecord` with simple fuzzy lookup."""

    def __init__(self, records: Iterable[IdentityRecord]) -> None:
        self._records = {record.id: record for record in records}
        self._by_key = {record.key: record for record in self._records.values()}

    def __len__(self) -> int:
        return len(self._records)

    def __iter__(self) -> Iterator[IdentityRecord]:
        return iter(self._records.values())

    def get(self, identity_id: str) -> IdentityRecord | None:
        return self._records.get(identity_id)

    def match(self, text: str, *, cutoff: float = 0.72) -> tuple[IdentityRecord | None, float]:
        """Resolve OCR text (e.g. ``裴廓德号大副``) to one identity."""
        query = text.replace(" ", "").strip()
        if not query:
            return None, 0.0
        exact = self._by_key.get(query)
        if exact is not None:
            return exact, 1.0
        best = difflib.get_close_matches(query, self._by_key.keys(), n=1, cutoff=cutoff)
        if not best:
            return None, 0.0
        record = self._by_key[best[0]]
        return record, difflib.SequenceMatcher(None, query, best[0]).ratio()

    def to_dict(self) -> dict[str, dict[str, object]]:
        return {record.id: record.to_dict() for record in self._records.values()}


def load_identities(root: str | Path = DEFAULT_LCWA_DIR) -> IdentityTable:
    """Load every ``info.json`` below the LCWA identity template folder."""
    root = Path(root)
    folder = root / IDENTITY_SUBDIR
    if not folder.is_dir():
        folder = Path(root)
    records: dict[str, IdentityRecord] = {}
    for info_path in folder.rglob("info.json"):
        try:
            data = json.loads(info_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        identity_id = str(data.get("id") or "").strip()
        names = data.get("name") or {}
        name_zh = str(names.get("zh") or data.get("folder") or "").strip()
        if not identity_id or not name_zh:
            continue
        records[identity_id] = IdentityRecord(
            id=identity_id,
            name_zh=name_zh,
            name_en=str(names.get("en") or "").strip(),
            sinner=str(data.get("sinner") or "").strip(),
            folder=str(data.get("folder") or info_path.parent.name).strip(),
            rarity=data.get("rarity") if isinstance(data.get("rarity"), int) else None,
        )
    return IdentityTable(records.values())


__all__ = ["DEFAULT_LCWA_DIR", "IdentityRecord", "IdentityTable", "load_identities"]
