"""主界面配置：4 个初始罪人、优先人格、寻路模式、额外选项。"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SCHEMA = "schemacraft.app/1"
ROUTE_MODES = ("recommended", "custom")
ROUTE_LABELS = {"recommended": "推荐（前三层全打）", "custom": "自定义（后续开放）"}
SINNER_CODES = tuple(f"{index:02d}" for index in range(1, 13))
RUN_MODES = {"single": "单次图式构筑", "weekly": "清每周上限", "continuous": "连续作战"}
RESOLUTIONS = ("2560×1440", "1920×1080", "1600×900", "1280×720")


class ConfigError(ValueError):
    """配置不合法。"""


@dataclass(frozen=True)
class TeamSlot:
    """一个队伍槽位（初始队伍只填罪人；优先人格带罪人编号与人格名）。"""

    sinner: str
    name: str
    cost: int
    identity_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "sinner": self.sinner,
            "name": self.name,
            "cost": self.cost,
            "identity_id": self.identity_id,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TeamSlot:
        return cls(
            sinner=str(data.get("sinner") or ""),
            name=str(data.get("name") or ""),
            cost=int(data.get("cost") or 0),
            identity_id=str(data.get("identity_id") or ""),
        )


@dataclass
class AppConfig:
    initial_team: list[TeamSlot] = field(default_factory=list)
    priority: TeamSlot | None = None
    route_mode: str = "recommended"
    manual_boss_4: bool = False
    manual_boss_5: bool = False
    strategy: str = "default"
    run_mode: str = "single"
    ego_strategy: str = "default"
    pack_strategy: str = "default"
    guard_ryoshu: bool = False
    resolution: str = "2560×1440"
    lock_resolution: bool = True
    game_language: str = "中文"
    theme: str = "跟随系统"

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": SCHEMA,
            "initial_team": [slot.to_dict() for slot in self.initial_team],
            "priority": self.priority.to_dict() if self.priority else None,
            "route_mode": self.route_mode,
            "guard_ryoshu": self.guard_ryoshu,
            "manual_boss_4": self.manual_boss_4,
            "manual_boss_5": self.manual_boss_5,
            "strategy": self.strategy,
            "pack_strategy": self.pack_strategy,
            "ego_strategy": self.ego_strategy,
            "run_mode": self.run_mode,
            "resolution": self.resolution,
            "lock_resolution": self.lock_resolution,
            "game_language": self.game_language,
            "theme": self.theme,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AppConfig:
        if data.get("schema") not in (None, SCHEMA):
            raise ConfigError(f"配置版本不认识：{data.get('schema')!r}")
        raw_priority = data.get("priority")
        return cls(
            initial_team=[TeamSlot.from_dict(item) for item in data.get("initial_team") or []],
            priority=TeamSlot.from_dict(raw_priority) if raw_priority else None,
            route_mode=str(data.get("route_mode") or "recommended"),
            guard_ryoshu=data.get("guard_ryoshu") is True,
            manual_boss_4=bool(data.get("manual_boss_4")),
            manual_boss_5=bool(data.get("manual_boss_5")),
            ego_strategy=str(data.get("ego_strategy") or "default"),
            pack_strategy=str(data.get("pack_strategy") or "default"),
            strategy=str(data.get("strategy") or "default"),
            run_mode=str(data.get("run_mode") or "single"),
            resolution=str(data.get("resolution") or "2560×1440"),
            lock_resolution=True,
            theme=str(data.get("theme") or "跟随系统"),
            game_language=str(data.get("game_language") or "中文").replace("日语（待测试）", "日语（未测试）"),
        )

    def validate(self, *, require_team: bool = False) -> None:
        if self.theme not in ("跟随系统", "浅色", "深色"):
            raise ConfigError("请选择跟随系统、浅色或深色")
        if self.game_language not in ("中文", "日语（未测试）"):
            raise ConfigError("请选择中文或日语（未测试）")
        if self.route_mode not in ROUTE_MODES:
            raise ConfigError(f"寻路模式不认识：{self.route_mode!r}")
        if self.run_mode not in RUN_MODES:
            raise ConfigError(f"作战模式不认识：{self.run_mode!r}")
        if self.resolution not in RESOLUTIONS:
            raise ConfigError(f"画面尺寸不认识：{self.resolution!r}")
        if len(self.initial_team) > 4:
            raise ConfigError("初始人格最多 4 个")
        sinners = [slot.sinner for slot in self.initial_team]
        if any(not sinner for sinner in sinners):
            raise ConfigError("初始罪人编号不能为空")
        if len(set(sinners)) != len(sinners):
            raise ConfigError("初始罪人不能重复")
        if self.priority is not None:
            if not self.priority.sinner:
                raise ConfigError("优先罪人编号不能为空")
            if self.priority.sinner not in sinners:
                raise ConfigError("优先人格的罪人必须选自初始的 4 个罪人")
        if require_team:
            if len(self.initial_team) != 4:
                raise ConfigError("启动前需要先选满 4 个初始罪人")
            if self.priority is None or not self.priority.name:
                raise ConfigError("启动前需要先选好优先罪人并为其选择人格")


def runtime_config(root: Path) -> AppConfig:
    return load_config(os.environ.get("SCHEMACRAFT_APP_CONFIG") or root / "userdata" / "app_config.json")


def load_config(path: str | Path) -> AppConfig:
    file = Path(path)
    if not file.exists():
        return AppConfig()
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ConfigError(f"配置文件损坏：{exc}") from exc
    config = AppConfig.from_dict(data)
    config.validate(require_team=False)
    return config


def save_config(config: AppConfig, path: str | Path) -> None:
    config.validate(require_team=False)
    file = Path(path)
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps(config.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
