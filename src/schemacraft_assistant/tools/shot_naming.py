"""按文件夹记录截图命名规则，并在保存前算出下一个编号。

规则文件是普通 JSON（默认 ``shots/naming_rules.json``）：

.. code-block:: json

    {
      "version": 1,
      "folders": {
        "D:/.../shots/地图": {"prefix": "map_", "suffix": "_2560", "digits": 3, "start": 1}
      }
    }

保存截图时扫描文件夹里 ``<prefix><数字><suffix>.png`` 形式的文件，取最大编号 + 1，
所以中途手动加过图也会接着往后编。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SCHEMA = "schemacraft.shot-naming/1"
SUFFIX = ".png"


class NamingError(ValueError):
    """命名规则不合法。"""


@dataclass
class NamingRule:
    prefix: str = "shot_"
    suffix: str = ""
    digits: int = 3
    start: int = 1

    def __post_init__(self) -> None:
        if not 1 <= self.digits <= 6:
            raise NamingError(f"位数必须在 1..6，收到 {self.digits}")
        if self.start < 0:
            raise NamingError(f"起始编号不能为负，收到 {self.start}")
        self.prefix = self.prefix or ""
        self.suffix = self.suffix or ""

    def filename(self, index: int) -> str:
        return f"{self.prefix}{index:0{self.digits}d}{self.suffix}{SUFFIX}"

    def regex(self) -> re.Pattern[str]:
        return re.compile(
            rf"{re.escape(self.prefix)}(\d{{{self.digits}}}){re.escape(self.suffix)}{re.escape(SUFFIX)}$"
        )

    def existing(self, folder: Path) -> list[int]:
        if not folder.is_dir():
            return []
        pattern = self.regex()
        numbers: list[int] = []
        for entry in folder.iterdir():
            match = pattern.fullmatch(entry.name)
            if match:
                numbers.append(int(match.group(1)))
        return numbers

    def next_index(self, folder: Path) -> int:
        numbers = self.existing(folder)
        return max([self.start - 1, *numbers]) + 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "prefix": self.prefix,
            "suffix": self.suffix,
            "digits": self.digits,
            "start": self.start,
        }

    @classmethod
    def from_dict(cls, data: Any) -> NamingRule:
        if not isinstance(data, dict):
            raise NamingError("命名规则必须是 JSON 对象")
        return cls(
            prefix=str(data.get("prefix", "shot_")),
            suffix=str(data.get("suffix", "")),
            digits=int(data.get("digits", 3)),
            start=int(data.get("start", 1)),
        )


class RuleStore:
    """``shots/naming_rules.json`` 的读写。"""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.rules: dict[str, NamingRule] = {}
        self.window: dict[str, str] | None = None
        self.load()

    def load(self) -> None:
        self.rules = {}
        self.window = None
        if not self.path.exists():
            return
        data = json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise NamingError(f"规则文件格式不对：{self.path}")
        raw_window = data.get("window")
        if isinstance(raw_window, dict):
            self.window = {str(key): str(value) for key, value in raw_window.items()}
        for folder, raw in (data.get("folders") or {}).items():
            try:
                self.rules[str(folder)] = NamingRule.from_dict(raw)
            except NamingError:
                continue

    def get_window(self) -> dict[str, str] | None:
        return self.window

    def set_window(self, title: str, class_name: str, exe: str) -> None:
        self.window = {"title": title, "class_name": class_name, "exe": exe}

    def clear_window(self) -> None:
        self.window = None

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload: dict[str, Any] = {
            "schema": SCHEMA,
            "folders": {folder: rule.to_dict() for folder, rule in self.rules.items()},
        }
        if self.window is not None:
            payload["window"] = self.window
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def get(self, folder: Path, *, default: NamingRule | None = None) -> NamingRule:
        key = _key(folder)
        if key not in self.rules:
            self.rules[key] = default or NamingRule()
        return self.rules[key]

    def set(self, folder: Path, rule: NamingRule) -> None:
        self.rules[_key(folder)] = rule

    def forget(self, folder: Path) -> None:
        self.rules.pop(_key(folder), None)


def _key(folder: Path) -> str:
    return str(Path(folder).resolve())


def prepare_path(folder: Path, store: RuleStore, *, rule: NamingRule | None = None) -> tuple[Path, int]:
    """返回这个文件夹下一张截图的完整路径和编号。"""

    folder = Path(folder)
    effective = rule or store.get(folder)
    index = effective.next_index(folder)
    return folder / effective.filename(index), index


def default_store(folder: Path) -> RuleStore:
    """规则文件默认放在截图根的 ``naming_rules.json``。"""

    return RuleStore(Path(folder) / "naming_rules.json")


__all__ = [
    "SCHEMA",
    "NamingError",
    "NamingRule",
    "RuleStore",
    "default_store",
    "prepare_path",
]
