"""只在实机失败或用户手动保存时写入本地诊断文件。"""
from __future__ import annotations

import os
import traceback
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from .. import __version__
from ..capture.frame import Frame
from . import paths

_lines: deque[str] | None = None
_latest: Frame | None = None


def record(message: str) -> None:
    if _lines is not None:
        _lines.append(f"[{datetime.now():%H:%M:%S}] {message}")
        if folder := os.getenv("SCHEMACRAFT_TRACE_DIR"):
            try:
                with (Path(folder) / "run.log").open("a", encoding="utf-8") as out:
                    print(_lines[-1], file=out)
            except OSError:
                pass


def settlement_frame(frame: Any, name: str) -> None:
    if folder := os.getenv("SCHEMACRAFT_TRACE_DIR"):
        import cv2

        try:
            image = cv2.imencode(".png", frame)[1]
            image.tofile(str(Path(folder) / f"{name}.png"))
        except (OSError, cv2.error, TypeError):
            pass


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


def clear_failures(folder: Path) -> int:
    """只删除助手生成的记录文件，避开目录链接和其他文件。"""
    import re

    count = 0
    if (not folder.is_dir() or folder.is_symlink()
            or folder.resolve() != folder.parent.resolve() / folder.name):
        return 0
    for entry in folder.iterdir():
        if not re.fullmatch(r"\d{8}_\d{6}_\d{6}_\d+", entry.name):
            continue
        if not entry.is_dir() or entry.is_symlink() or entry.resolve() != folder.resolve() / entry.name:
            continue
        for name in ("run.log", "screen.png"):
            file = entry / name
            if file.is_file() and not file.is_symlink():
                file.unlink()
                count += 1
        if not any(entry.iterdir()):
            entry.rmdir()
    return count


def _execution_state(flags: int) -> int:
    import ctypes

    request = ctypes.WinDLL("kernel32").SetThreadExecutionState
    request.argtypes = [ctypes.c_uint32]
    request.restype = ctypes.c_uint32
    return int(request(flags))


@contextmanager
def keep_awake(emit: Callable[[str], None]) -> Iterator[None]:
    """仅实机任务主线程持有电源请求。进程被强制停止时由 Windows 回收。"""
    if os.name != "nt":
        yield
        return
    continuous = 0x80000000
    system_required, display_required = 1, 2
    try:
        previous = _execution_state(continuous | system_required | display_required)
    except (AttributeError, OSError):
        previous = 0
    try:
        emit("任务运行中，已启用防息屏和防自动睡眠" if previous else "未能启用防息屏，任务继续")
        yield
    finally:
        if previous:
            try:
                restored = _execution_state(continuous | previous)
            except (AttributeError, OSError):
                restored = 0
            if not restored:
                emit("未能恢复原电源请求，任务进程退出后由系统释放")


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
            with keep_awake(emit):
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
