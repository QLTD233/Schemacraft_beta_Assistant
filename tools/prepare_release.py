"""为 Windows 单文件 EXE 生成 GitHub 发布附件。"""
from __future__ import annotations

import argparse
import hashlib
import shutil
import sys
import tempfile
import tomllib
from pathlib import Path

from PyInstaller.archive.readers import CArchiveReader

from schemacraft_assistant import __version__
from schemacraft_assistant.app.updater import BLOCK, EXE, MAGIC, digest, public_version, reconstruct


def ranges(path: Path) -> list[tuple[int, int]]:
    # PyInstaller 每个归档条目独立压缩，偏移变化不影响相同数据的复用。
    arc = CArchiveReader(str(path))
    cursor = 0
    result = []
    for offset, length, *_ in sorted(arc.toc.values()):
        if not length:
            continue
        start = arc._start_offset + offset
        if start > cursor:
            result.append((cursor, start - cursor))
        if start < cursor:
            raise ValueError("归档范围重叠")
        result.append((start, length))
        cursor = start + length
    if cursor < path.stat().st_size:
        result.append((cursor, path.stat().st_size - cursor))
    return result


def make_delta(old: Path, new: Path, delta: Path) -> None:
    index = {}
    with old.open("rb") as base:
        for start, length in ranges(old):
            base.seek(start)
            index[hashlib.sha256(base.read(length)).digest()] = start
    with new.open("rb") as source, delta.open("wb") as dest:
        dest.write(MAGIC)
        for start, length in ranges(new):
            source.seek(start)
            content = source.read(length)
            offset = index.get(hashlib.sha256(content).digest())
            if offset is not None:
                dest.write(BLOCK.pack(b"C", offset, length))
            else:
                dest.write(BLOCK.pack(b"D", 0, length))
                dest.write(content)
    with tempfile.TemporaryDirectory() as tmp:
        rebuilt = Path(tmp) / EXE
        reconstruct(old, delta, rebuilt, new.stat().st_size)
        if digest(rebuilt) != digest(new):
            raise ValueError("补丁回放未通过校验")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("tag")
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--exe", type=Path, default=Path("dist/用户端") / EXE)
    parser.add_argument("--out", type=Path, default=Path("dist/release"))
    args = parser.parse_args()
    version = tomllib.loads(Path("pyproject.toml").read_text("utf8"))["project"]["version"]
    tag = "v" + ".".join(map(str, public_version(version)))
    if version != __version__ or args.tag != tag or version != tag[1:] + ".0":
        sys.exit("仅发布三段标签，第四段必须归零且版本必须一致")
    args.out.mkdir(parents=True, exist_ok=True)
    new = args.out / EXE
    shutil.copy2(args.exe, new)
    files = [new]
    if args.previous:
        delta = args.out / f"update-{digest(args.previous)}.scd"
        make_delta(args.previous, new, delta)
        if delta.stat().st_size < new.stat().st_size:
            files.append(delta)
        else:
            delta.unlink()
    sums = "".join(f"{digest(path)}  {path.name}\n" for path in files)
    (args.out / "SHA256SUMS.txt").write_text(sums, encoding="ascii")
    print(sums)


if __name__ == "__main__":
    main()
