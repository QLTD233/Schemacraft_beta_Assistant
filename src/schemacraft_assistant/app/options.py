"""名册选项、启动命令与推荐路线文案。"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path

from schemacraft_assistant.app import paths
from schemacraft_assistant.app.config import AppConfig, ConfigError, TeamSlot

ROOT = paths.root()
ROSTER_DIR = paths.roster_dir()
EGO_DIR = paths.ego_roster_dir()
SCENARIO_ROOT = paths.scenario_root()


@dataclass(frozen=True)
class IdentityChoice:
    identity_id: str
    sinner: str
    sinner_zh: str
    name: str
    cost: int
    rarity: int

    aliases: tuple[str, ...] = ()

    @property
    def label(self) -> str:
        stars = "★" * max(1, min(3, self.rarity)) if self.rarity else ""
        return f"[{self.sinner}] {self.sinner_zh} · {self.name}（cost {self.cost}{(' ' + stars) if stars else ''}）"


def load_choices(roster_dir: str | Path | None = None) -> list[IdentityChoice]:
    """读 ``data/roster/identities``，按罪人编号、cost 降序。"""

    from ..run.roster import names

    directory = Path(roster_dir) if roster_dir else ROSTER_DIR
    files = sorted(directory.glob("*.json"))
    if not files:
        raise ConfigError(f"名册为空：{directory}")
    choices: list[IdentityChoice] = []
    for path in files:
        data = json.loads(path.read_text(encoding="utf-8"))
        sinner = str(data.get("sinner_index") or path.stem.split("_")[0])
        sinner_zh = str(data.get("sinner_zh") or sinner)
        for item in data.get("items") or []:
            name = str(item.get("name_zh") or "").strip()
            if not name:
                continue
            choices.append(
                IdentityChoice(
                    identity_id=str(item.get("id") or ""),
                    sinner=sinner,
                    sinner_zh=sinner_zh,
                    name=name,
                    aliases=names(item),
                    cost=int(item.get("cost") or 0),
                    rarity=int(item.get("rarity") or 0),
                )
            )
    return sorted(choices, key=lambda choice: (choice.sinner, -choice.cost, choice.identity_id))


@dataclass(frozen=True)
class EgoChoice:
    ego_id: str
    sinner: str
    sinner_zh: str
    name: str
    rarity: str

    aliases: tuple[str, ...] = ()

    @property
    def label(self) -> str:
        return f"[{self.sinner}] {self.sinner_zh} · {self.name}（{self.rarity.upper()}）"


def load_egos(ego_dir: str | Path | None = None) -> list[EgoChoice]:
    """读 ``data/roster/egos``，按罪人编号、稀有度、id 排序。"""

    from ..run.roster import names

    directory = Path(ego_dir) if ego_dir else EGO_DIR
    files = sorted(directory.glob("*.json"))
    if not files:
        raise ConfigError(f"E.G.O 名册为空：{directory}")
    rank = {"zayin": 0, "teth": 1, "he": 2, "waw": 3}
    choices: list[EgoChoice] = []
    for path in files:
        data = json.loads(path.read_text(encoding="utf-8"))
        sinner = str(data.get("sinner_index") or path.stem.split("_")[0])
        sinner_zh = str(data.get("sinner_zh") or sinner)
        for item in data.get("items") or []:
            name = str(item.get("name_zh") or "").strip()
            if not name:
                continue
            choices.append(
                EgoChoice(
                    ego_id=str(item.get("id") or ""),
                    sinner=sinner,
                    sinner_zh=sinner_zh,
                    name=name,
                    aliases=names(item),
                    rarity=str(item.get("rarity") or "").lower(),
                )
            )
    return sorted(
        choices,
        key=lambda c: (c.sinner, rank.get(c.rarity, 9), c.ego_id),
    )


def sinner_map(choices: list[IdentityChoice]) -> dict[str, list[IdentityChoice]]:
    grouped: dict[str, list[IdentityChoice]] = {}
    for choice in choices:
        grouped.setdefault(choice.sinner, []).append(choice)
    return grouped


def team_arg(team: list[TeamSlot]) -> str:
    """``flow-boot --team`` 的格式：``03,02,05,10``（有空名时再带 ``:名``）。"""

    return ",".join(f"{slot.sinner}:{slot.name}" if slot.name else slot.sinner for slot in team)


def format_slot(slot: TeamSlot, sinner_zh: str = "") -> str:
    who = f"{slot.sinner} {sinner_zh}".strip()
    return f"{who} · {slot.name}（cost {slot.cost}）"


def build_flow_command(
    config: AppConfig,
    *,
    root: str | Path | None = None,
    window: str = "LimbusCompany",
    class_name: str = "UnityWndClass",
    python: str | None = None,
) -> list[str]:
    config.validate(require_team=True)
    command = [
        python or sys.executable,
        "-m",
        "schemacraft_assistant.cli",
        "flow-boot",
        "--root",
        str(root or SCENARIO_ROOT),
        "--window",
        window,
        "--class-name",
        class_name,
        "--team",
        team_arg(config.initial_team),
    ]
    if config.priority is not None:
        command += ["--priority", f"{config.priority.sinner}:{config.priority.name}"]
    command += ["--run-mode", config.run_mode]
    if config.run_mode != "single":
        command += ["--route-mode", getattr(config, "route_mode", "recommended")]
    if config.manual_boss_4:
        command.append("--manual-boss-4")
    if config.manual_boss_5:
        command.append("--manual-boss-5")
    command += ["--resolution", config.resolution.replace("×", "x")]
    if getattr(config, "lock_resolution", False):
        command.append("--lock-resolution")
    return command


def recommended_plan_text() -> str:
    return (
        "推荐路线：第 1~3 图式允许超额投掷，优先清战斗、精锐和休整，尽量跳过事件，最后进首领。"
        "第 4、5 图式尽可能保证不超额，必要时仍可超额投掷。\n"
        "后续可在“自定义”里按不同层图式位面逐个填策略。"
    )


EGO_RARITY_RANK = {"zayin": 0, "teth": 1, "he": 2, "waw": 3}


def release_seq(item_id: str) -> int:
    """编号末两位是实装序号（01 最早）；用于“同稀有度按出的先后顺序”。"""

    tail = item_id[-2:]
    return int(tail) if tail.isdigit() else 999


def default_identity_order(choices: list[IdentityChoice]) -> list[IdentityChoice]:
    """默认权重表的初始排序：cost 降序 → 稀有度降序 → 实装先后升序 → 编号。"""

    return sorted(
        choices,
        key=lambda c: (-c.cost, -c.rarity, release_seq(c.identity_id), c.identity_id),
    )


def default_ego_order(egos: list[EgoChoice]) -> list[EgoChoice]:
    """E.G.O 默认排序：初始 E.G.O 置底，其余按稀有度降序（WAW>HE>TETH>ZAYIN）→ 实装先后升序 → 编号。"""

    return sorted(
        egos,
        key=lambda e: (e.ego_id.endswith("01"), -EGO_RARITY_RANK.get(e.rarity, -1), release_seq(e.ego_id), e.ego_id),
    )


__all__ = [
    "EGO_DIR",
    "EGO_RARITY_RANK",
    "SCENARIO_ROOT",
    "EgoChoice",
    "IdentityChoice",
    "build_flow_command",
    "default_ego_order",
    "default_identity_order",
    "format_slot",
    "load_choices",
    "load_egos",
    "recommended_plan_text",
    "release_seq",
    "sinner_map",
    "team_arg",
]
