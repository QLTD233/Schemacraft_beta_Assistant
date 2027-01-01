"""GitHub Releases 更新。只接受指定仓库的稳定版及带 SHA-256 的固定文件名。"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, BinaryIO
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from .. import __version__

REPO = "QLTD233/Schemacraft_beta_Assistant"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
EXE = "SchemacraftAssistant.exe"
MAX_SIZE = 1024**3
MAGIC = b"SCA1"
BLOCK = struct.Struct("<cQI")
CHUNK = 1024 * 1024


def public_version(version: str) -> tuple[int, ...]:
    if not re.fullmatch(r"v?\d+\.\d+\.\d+(?:\.\d+)?", version):
        raise ValueError("版本号格式不正确")
    return tuple(map(int, version.removeprefix("v").split(".")[:3]))


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


@dataclass(frozen=True)
class Asset:
    name: str
    size: int
    sha: str


@dataclass(frozen=True)
class Release:
    tag: str
    full: Asset
    delta: Asset | None
    base: str
    previous: tuple[Release, ...] = ()

    @property
    def download_size(self) -> int:
        return sum((step.delta or step.full).size for step in (*self.previous, self))

    @property
    def package(self) -> str:
        if self.previous:
            return f"增量更新（{len(self.previous) + 1} 个补丁）"
        return "增量补丁" if self.delta else "完整程序"


def with_history(latest: Release, history: list[dict[str, Any]], version: str = __version__) -> Release:
    """仅使用可由本机文件逐步验证到最新正式版的补丁。中间版本不执行。"""
    if latest.delta:
        return latest
    candidates = []
    for item in history:
        tag = item.get("tag_name", "")
        if (not item.get("draft") and not item.get("prerelease") and re.fullmatch(r"v\d+\.\d+\.\d+", tag)
                and public_version(version) < public_version(tag) <= public_version(latest.tag)):
            candidates.append(item)
    paths: dict[str, tuple[int, tuple[Release, ...]]] = {latest.base: (0, ())}
    for item in sorted(candidates, key=lambda item: public_version(item["tag_name"])):
        assets = {a["name"]: a for a in item["assets"]}
        if EXE not in assets:
            continue
        full = _asset(assets[EXE])
        for name, raw in assets.items():
            match = re.fullmatch(r"update-([a-f0-9]{64})\.scd", name)
            if not match or match[1] not in paths:
                continue
            cost, steps = paths[match[1]]
            delta = _asset(raw)
            total = cost + delta.size
            if total >= latest.full.size or total >= paths.get(full.sha, (MAX_SIZE, ()))[0]:
                continue
            step = Release(item["tag_name"], full, delta, match[1])
            paths[full.sha] = (total, (*steps, step))
    if latest.full.sha in paths:
        chain = paths[latest.full.sha][1]
        if chain and chain[-1].tag == latest.tag and chain[-1].full == latest.full:
            return replace(latest, delta=chain[-1].delta, previous=chain[:-1])
    return latest


def _asset(raw: dict[str, Any]) -> Asset:
    checksum = raw.get("digest") or ""
    if not re.fullmatch("sha256:[a-f0-9]{64}", checksum) or not 0 < raw["size"] <= MAX_SIZE:
        raise ValueError("发布附件大小或校验值无效")
    return Asset(raw["name"], raw["size"], checksum[7:])


def select_release(data: dict[str, Any], exe: Path, version: str = __version__) -> Release | None:
    tag = data["tag_name"]
    if data.get("draft") or data.get("prerelease") or not re.fullmatch(r"v\d+\.\d+\.\d+", tag):
        raise ValueError("发布标签无效")
    if public_version(tag) <= public_version(version):
        return None
    base = digest(exe)
    assets = {a["name"]: a for a in data["assets"]}

    if EXE not in assets:
        raise ValueError("该版本未提供 Windows 程序")
    full = _asset(assets[EXE])
    name = f"update-{base}.scd"
    delta = _asset(assets[name]) if name in assets else None
    return Release(tag, full, delta if delta and delta.size < full.size else None, base)


def _open(url: str) -> Any:
    request = Request(url, headers={"User-Agent": f"SchemacraftAssistant/{__version__}"})
    response = urlopen(request, timeout=30)
    if not response.url.startswith("https://"):
        response.close()
        raise ValueError("更新地址必须使用 HTTPS")
    return response


def check(exe: Path) -> Release | None:
    try:
        with _open(API) as response:
            latest = select_release(json.loads(response.read(2 * CHUNK)), exe)
        if latest is None or latest.delta:
            return latest
        try:
            with _open(API.removesuffix("/latest") + "?per_page=30") as response:
                return with_history(latest, json.loads(response.read(4 * CHUNK)))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return latest
    except HTTPError as err:
        if err.code == 404:
            raise ValueError("暂未找到公开的正式发布版本。") from err
        raise


def _copy(source: BinaryIO, dest: BinaryIO, count: int) -> None:
    while count:
        part = source.read(min(count, CHUNK))
        if not part:
            raise ValueError("下载或补丁数据不完整")
        dest.write(part)
        count -= len(part)


def reconstruct(old: Path, delta: Path, output: Path, size: int) -> None:
    """只支持从旧文件复制区间或写入补丁中的原始字节。"""
    with old.open("rb") as base, delta.open("rb") as patch, output.open("xb") as dest:
        if patch.read(4) != MAGIC:
            raise ValueError("补丁格式错误")
        remaining = size
        while remaining:
            header = patch.read(BLOCK.size)
            if len(header) != BLOCK.size:
                raise ValueError("补丁截断")
            op, offset, length = BLOCK.unpack(header)
            if not 0 < length <= remaining or op not in (b"C", b"D"):
                raise ValueError("补丁区间无效")
            if op == b"C":
                base.seek(offset)
                _copy(base, dest, length)
            else:
                _copy(patch, dest, length)
            remaining -= length
        if patch.read(1):
            raise ValueError("补丁包含多余数据")


Progress = Callable[[int, int, str], None]


def stage(exe: Path, release: Release, progress: Progress | None = None) -> Path:
    if exe.name != EXE or digest(exe) != release.base:
        raise ValueError("当前程序已改变或被重命名，请重新检查更新")
    target = exe.with_name(f".sca-update-{release.full.sha}.exe")
    if target.is_file() and digest(target) == release.full.sha:
        return target
    total = release.download_size
    received = 0
    ready = exe
    with tempfile.TemporaryDirectory(dir=exe.parent, prefix=".sca-") as folder:
        for index, step in enumerate((*release.previous, release)):
            asset = step.delta or step.full
            url = f"https://github.com/{REPO}/releases/download/{step.tag}/{asset.name}"
            download = Path(folder) / "download"
            with _open(url) as response, download.open("xb") as dest:
                remaining = asset.size
                while remaining:
                    part = response.read(min(128 * 1024, remaining))
                    if not part:
                        raise ValueError("下载或补丁数据不完整")
                    dest.write(part)
                    remaining -= len(part)
                    received += len(part)
                    if progress:
                        progress(received, total, f"下载 {step.tag}")
                if response.read(1):
                    raise ValueError("下载大小与发布信息不符")
            if progress:
                progress(received, total, f"校验 {step.tag}")
            if digest(download) != asset.sha:
                raise ValueError("下载校验失败")
            if step.delta:
                output = Path(folder) / f"part-{index}"
                reconstruct(ready, download, output, step.full.size)
                if digest(output) != step.full.sha:
                    raise ValueError("增量合成结果校验失败")
                if index:
                    ready.unlink()
                download.unlink()
                ready = output
            else:
                ready = download
        os.replace(ready, target)
    return target


def launch(path: Path, *args: str) -> None:
    env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")
    subprocess.Popen([str(path), *args], cwd=path.parent, env=env, close_fds=True)


def install(helper: Path, old_hash: str) -> None:
    """由已校验的新版进程调用，仅替换同目录的主程序。"""
    target = helper.with_name(EXE)
    checksum = digest(helper)
    if helper.name != f".sca-update-{checksum}.exe" or digest(target) != old_hash:
        raise ValueError("版本校验失败，请重新检查更新")
    backup = helper.with_name(EXE + ".bak")
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".sca-") as folder:
        saved = Path(folder) / "previous"
        new = Path(folder) / "new"
        shutil.copyfile(target, saved)
        shutil.copyfile(helper, new)
        if digest(new) != checksum or digest(saved) != old_hash:
            raise ValueError("本地复制失败")
        os.replace(saved, backup)
        for retry in range(60):
            try:
                os.replace(new, target)
                break
            except PermissionError:
                if retry == 59:
                    raise
                time.sleep(0.5)
    try:
        launch(target, "--cleanup-update", checksum)
    except OSError:
        os.replace(backup, target)
        raise


def cleanup(exe: Path, checksum: str) -> None:
    if exe.name != EXE or not re.fullmatch("[a-f0-9]{64}", checksum):
        return
    helper = exe.with_name(f".sca-update-{checksum}.exe")
    for _ in range(20):
        try:
            helper.unlink(missing_ok=True)
            return
        except PermissionError:
            time.sleep(0.25)
