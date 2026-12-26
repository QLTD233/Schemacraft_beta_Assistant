"""从 ``data/roster`` 里取每个罪人的基础 E.G.O.（zayin）。"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from ..app import paths

ROOT = paths.root()
ROSTER = ROOT / "data" / "roster" / "egos"


def sinner_file(sinner: str) -> Path:
    """02 → ``data/roster/egos/02_浮士德.json``。"""

    matches = sorted(ROSTER.glob(f"{sinner}_*.json"))
    if not matches:
        raise FileNotFoundError(f"没有 {sinner} 的 E.G.O. 名单：{ROSTER}")
    return matches[0]


def base_ego(sinner: str) -> tuple[str, str] | None:
    """罪人的基础 E.G.O.（zayin），没有就返回 None。"""

    try:
        data: Any = json.loads(sinner_file(sinner).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    for item in data.get("items") or []:
        if str(item.get("id")) == f"2{sinner}01":
            name = str(item.get("name_zh") or "").strip()
            if name:
                return name, str(item.get("id") or "")
    return None


def names(item: dict[str, Any]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(str(item[k]) for k in ("name_zh", "name_en", "name_kr", "name_jp") if item.get(k)))


@lru_cache(maxsize=1)
def catalog() -> dict[str, dict[str, Any]]:
    return {item["id"]: item for directory in (paths.roster_dir(), paths.ego_roster_dir())
            for file in directory.glob("*.json")
            for item in json.loads(file.read_text(encoding="utf8"))["items"]}


def normalized(text: str) -> str:
    return "".join(text.split()).casefold()


@lru_cache(maxsize=1024)
def resolve(sinner: str, text: str, *, rarity: str = "") -> str:
    """同名条目按罪人和类别消歧。无法唯一匹配则留空。"""
    prefix = ("2" if rarity else "1") + sinner
    key = normalized(text)
    matches = [cid for cid, item in catalog().items() if cid.startswith(prefix)
               and (not rarity or item["rarity"] == rarity)
               and (cid == key or any(normalized(title) == key for title in names(item)))]
    return matches[0] if len(matches) == 1 else ""
