"""只在实机失败或用户手动保存时写入本地诊断文件。"""
from __future__ import annotations

import os
import traceback
from collections import deque
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from .. import __version__
from ..capture.frame import Frame
from . import paths

_lines: deque[str] | None = None
_latest: Frame | None = None


def record(message: str) -> None:
    if _lines is not None:
        _lines.append(f"[{datetime.now():%H:%M:%S}] {message}")


def remember(frame: Frame) -> None:
    global _latest
    if _lines is not None and frame.pixels:
        _latest = frame


def save(reason: str, log: str, frame: Frame | None) -> Path:
    now = datetime.now()
    folder = paths.root() / "failures" / f"{now:%Y%m%d_%H%M%S_%f}_{os.getpid()}"
    folder.mkdir(parents=True)
    note = "未取得游戏窗口画面"
    if frame is not None:
        try:
            frame.save(folder / "screen.png")
            note = f"游戏窗口 {frame.width}×{frame.height}，帧号 {frame.seq}"
        except Exception as exc:
            note = f"截图保存失败 {exc}"
    (folder / "run.log").write_text(
        f"Schemacraft {__version__}   {now:%Y-%m-%d %H:%M:%S}\n{reason}\n{note}\n\n{log}\n",
        encoding="utf-8",
    )
    return folder


def run(command: str, action: Callable[[], int], emit: Callable[[str], None]) -> int:
    """嵌套节点复用本局记录，暂停、正常结束和每周达标不报错。"""
    global _lines, _latest
    if _lines is not None:
        record(f"执行节点 {command}")
        return action()
    _lines = deque(maxlen=3000)
    _latest = None
    try:
        try:
            code = action()
        except Exception as exc:
            record(traceback.format_exc())
            emit(f"运行异常 {exc}")
            code = 1
        if code not in (0, 20, 21):
            try:
                folder = save(f"{command} 退出码 {code}", "\n".join(list(_lines)), _latest)
                emit(f"已保存失败记录 {folder}")
            except Exception as exc:
                emit(f"失败记录写入失败 {exc}")
        return code
    finally:
        _latest = None
        _lines = None
