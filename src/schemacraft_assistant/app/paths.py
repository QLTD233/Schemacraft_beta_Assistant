"""运行期路径：源码运行与 PyInstaller 打包后都能找到仓库根。"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from functools import lru_cache
from pathlib import Path

_PORTABLE = "SchemacraftAssistantData"
_MARKER = ".schemacraft-data-v1"


@lru_cache(maxsize=1)
def _frozen_root(folder: Path) -> Path:
    # 旧版的名册清单和策略格式同时匹配时才沿用平铺目录。
    isolated = folder / _PORTABLE
    if not isolated.exists() and not any(
        item.is_dir() and item.name.lower() not in {"data", "userdata", "failures"}
        for item in folder.iterdir()
    ):
        try:
            hashes = json.loads((folder / "userdata/default-hashes.json").read_bytes())
            strategy = json.loads((folder / "data/strategy/base/default.json").read_bytes())
            if (isinstance(hashes, dict) and "strategy/base/default.json" in hashes
                    and isinstance(strategy, dict) and strategy.get("schema") == "schemacraft.pack-weights/1"):
                return folder
        except (OSError, ValueError):
            pass
    return isolated


def prepare_storage() -> None:
    if not getattr(sys, "frozen", False) or os.environ.get("SCHEMACRAFT_ROOT"):
        return
    folder = root()
    if folder != Path(sys.executable).resolve().parent:
        marker = folder / _MARKER
        try:
            folder.mkdir()
        except FileExistsError:
            if (folder.is_symlink() or (getattr(folder.lstat(), "st_file_attributes", 0) & 0x400)
                    or not marker.is_file() or marker.read_bytes() != b"schemacraft/1"):
                raise FileExistsError(f"{folder} 已被占用，请把助手移至独立的可写目录。") from None
        else:
            with marker.open("xb") as stream:
                stream.write(b"schemacraft/1")


def root() -> Path:
    """仓库根目录。

    优先级：``SCHEMACRAFT_ROOT`` 环境变量 → 打包后助手数据目录 → 源码 ``src`` 的上三级。
    """

    env = os.environ.get("SCHEMACRAFT_ROOT")
    if env:
        return Path(env).expanduser().resolve()
    if getattr(sys, "frozen", False):
        return _frozen_root(Path(sys.executable).resolve().parent)
    return Path(__file__).resolve().parents[3]


def roster_dir() -> Path:
    return root() / "data" / "roster" / "identities"


def ego_roster_dir() -> Path:
    return root() / "data" / "roster" / "egos"


def scenario_root() -> Path:
    return Path(__file__).resolve().parents[1] / "flow" / "assets" / "scenarios"


# 仅迁移 0.50.2 原版名册和基础模板，用户自行修改过的文件保留。
_PREVIOUS_DEFAULTS = {
    "roster/identities/02_浮士德.json": "4d49b66cd832688753f1d079c94cb4b78e6d0ee3ab504eeaab0262acdaa56a61",
    "roster/identities/03_堂吉诃德.json": "fdadffe7d97f84f5364a941ede3c51e60231f53ac4b8474bf94f788fabed2d50",
    "roster/identities/05_默尔索.json": "b8f60f3fafcfc53de8462af27304c46c7504bb7616e5430f82815359ccee3a15",
    "strategy/base/default.json": "c6ef3c3e9fbe4a195df9b23d23f034dcc125b92282b2b9e2e518ae931caca811",
}


def _upgrade_default(source: Path, dest: Path, relative: str, previous: str | None = None) -> None:
    previous = previous or _PREVIOUS_DEFAULTS.get(relative)
    if previous is None:
        return
    data = dest.read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(data).hexdigest() == previous:
        temp = dest.with_suffix(".json.updating")
        temp.write_bytes(source.read_bytes())
        temp.replace(dest)


def install_defaults() -> None:
    """首次解包公开名册和默认权重。已有的用户设置保持不变。"""
    frozen = getattr(sys, "frozen", False)
    for kind in ("identities", "egos", "packs"):
        (root() / "data" / "strategy" / "weights" / kind).mkdir(parents=True, exist_ok=True)
    source = Path(__file__).resolve().parents[2] / "defaults" if frozen else root() / "data"
    if not frozen:
        _sync_profiles(source)
        return
    # 只迁移与上次内置版本完全相同的默认文件。已有的个人方案始终保留。
    record = root() / "userdata/default-hashes.json"
    try:
        previous = json.loads(record.read_text("utf8"))
        if not isinstance(previous, dict):
            previous = {}
    except (OSError, ValueError):
        previous = {}
    hashes = {}
    for item in source.rglob("*.json"):
        key = item.relative_to(source).as_posix()
        hashes[key] = hashlib.sha256(item.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        dest = root() / "data" / item.relative_to(source)
        if key.startswith("strategy/base/"):
            _write_if_changed(dest, item.read_bytes())
        elif dest.exists():
            if previous.get(key) != hashes[key]:
                _upgrade_default(item, dest, key, previous.get(key))
        else:
            dest.parent.mkdir(parents=True, exist_ok=True)
            payload = item.read_bytes()
            try:
                with dest.open("xb") as stream:
                    stream.write(payload)
            except FileExistsError:
                continue

    if hashes != previous:
        record.parent.mkdir(parents=True, exist_ok=True)
        temp = record.with_suffix(f".{os.getpid()}.tmp")
        temp.write_text(json.dumps(hashes, ensure_ascii=False), encoding="utf8")
        temp.replace(record)

    _sync_profiles(source)


def _write_if_changed(path: Path, payload: bytes) -> None:
    if path.exists() and path.read_bytes() == payload:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_bytes(payload)
    tmp.replace(path)


def _sync_profiles(source: Path) -> None:
    """随版本刷新内置方案。自建文件只追加缺少的条目，保留顺序、权重与额外字段。"""
    from .strategy import BLACK_DON, PACK_NAMES, PARTS, STANDARD, is_builtin, strategy_dir

    base = source / "strategy/base"
    standard = base / "default.json"
    preset = base / f"{BLACK_DON}.json"
    directory = strategy_dir(root(), "identities")
    if preset.is_file():
        _write_if_changed(directory / preset.name, preset.read_bytes())
        _migrate_black_don(directory, preset)
    if not standard.is_file():
        return
    data = json.loads(standard.read_bytes())
    data.update(packs=list(PACK_NAMES), reserve_shards=True)
    for kind, keys in PARTS.items():
        folder = strategy_dir(root(), kind)
        part = {"schema": data["schema"], "kind": kind, "name": STANDARD,
                **{k: data.get(k, False if k == "reserve_shards" else []) for k in keys}}
        _write_if_changed(folder / f"{STANDARD}.json", json.dumps(part, ensure_ascii=False, indent=2).encode())
        for path in folder.glob("*.json"):
            if is_builtin(path.stem) or path.is_symlink():
                continue
            try:
                raw = json.loads(path.read_bytes())
                if not isinstance(raw, dict) or raw.get("kind", kind) != kind:
                    continue
                rows = raw.get(kind)
                if not isinstance(rows, list):
                    continue
                if kind == "packs":
                    # 空列表代表关闭卡包排序。
                    additions = [name for name in PACK_NAMES if rows and name not in rows]
                else:
                    known = {row["id"] if isinstance(row, dict) else row for row in rows}
                    additions = [row for row in data[kind] if row["id"] not in known]
                if additions:
                    rows.extend(additions)
                    _write_if_changed(path, json.dumps(raw, ensure_ascii=False, indent=2).encode())
            except (OSError, ValueError, KeyError, TypeError):
                continue


def _migrate_black_don(directory: Path, preset: Path) -> None:
    # 仅合并与内置权重完全相同的历史副本。
    expected = json.loads(preset.read_bytes())
    config = root() / "userdata/app_config.json"
    for name in ("黑堂挂机", "1221_黑堂挂机"):
        old = directory / f"{name}.json"
        if not old.is_file() or old.is_symlink():
            continue
        try:
            raw = json.loads(old.read_bytes())
            if not isinstance(raw, dict) or dict(raw, name=preset.stem) != expected:
                continue
            if config.exists():
                cfg = json.loads(config.read_bytes())
                if not isinstance(cfg, dict):
                    continue
                if cfg.get("strategy") == name:
                    cfg["strategy"] = preset.stem
                    _write_if_changed(config, json.dumps(cfg, ensure_ascii=False, indent=2).encode())
            old.unlink()
        except (OSError, ValueError):
            continue
