"""运行期路径：源码运行与 PyInstaller 打包后都能找到仓库根。"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path


def root() -> Path:
    """仓库根目录。

    优先级：``SCHEMACRAFT_ROOT`` 环境变量 → 打包后 exe 所在目录 → 源码 ``src`` 的上三级。
    """

    env = os.environ.get("SCHEMACRAFT_ROOT")
    if env:
        return Path(env).expanduser().resolve()
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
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
    preset = source / "strategy/base/黑堂挂机.json"
    target = root() / "data/strategy/weights/identities" / preset.name
    if preset.is_file() and not target.exists():
        try:
            with target.open("xb") as stream:
                stream.write(preset.read_bytes())
        except FileExistsError:
            pass
    if not frozen:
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
        if dest.exists():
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
