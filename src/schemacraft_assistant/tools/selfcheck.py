"""Environment self-check used by the double-click launchers.

Prints what is available (tkinter, Pillow, OpenCV, numpy), lists visible
windows, and reports whether the game window was found and at what size.
Exit code 2 means the GUI tools cannot start (tkinter or Pillow missing).
"""

from __future__ import annotations

import sys


def main() -> int:
    print(f"Python {sys.version.split()[0]} ({sys.executable})")
    problems: list[str] = []
    try:
        import tkinter

        print(f"tkinter   ok ({tkinter.TkVersion})")
    except ImportError as exc:
        problems.append(f"tkinter 缺失：{exc}")
    try:
        import PIL

        print(f"Pillow    ok ({PIL.__version__})")
    except ImportError as exc:
        problems.append(f"Pillow 缺失：{exc}（pip install -e \".[capture]\"）")
    try:
        import cv2

        print(f"OpenCV    ok ({cv2.__version__})")
    except ImportError:
        print("OpenCV    未安装（录制会自动回落为 PNG 序列）")
    try:
        import numpy

        print(f"numpy     ok ({numpy.__version__})")
    except ImportError:
        print("numpy     未安装（可用，但蒙版会慢一些）")

    try:
        from ..capture import (
            CANONICAL_HEIGHT,
            CANONICAL_WIDTH,
            DEFAULT_CLASS,
            DEFAULT_TITLE,
            WindowNotFound,
            enable_dpi_awareness,
            find_window,
            list_windows,
        )

        enable_dpi_awareness()
        infos = list_windows(min_client=200)
        print(f"\n可见窗口 {len(infos)} 个：")
        for info in infos[:12]:
            print(f"  - {info.describe()}")
        try:
            game = find_window(DEFAULT_TITLE, DEFAULT_CLASS, None)
        except WindowNotFound:
            print("\n未找到游戏窗口（LimbusCompany）；启动游戏后重试。")
        else:
            size = f"{game.client_width}x{game.client_height}"
            print(f"\n游戏窗口：{game.title!r} client={size} dpi={game.dpi}")
            if game.client_size != (CANONICAL_WIDTH, CANONICAL_HEIGHT):
                print(
                    f"提示：不是 {CANONICAL_WIDTH}x{CANONICAL_HEIGHT}，"
                    "建议把游戏设为窗口化 2560x1440。"
                )
    except Exception as exc:
        print(f"\n窗口检查失败：{exc}")

    if problems:
        print("\n需要先处理：")
        for problem in problems:
            print(f"  ! {problem}")
        return 2
    print("\n环境 OK：双击 1/2/3 号 .cmd 即可使用。")
    return 0


if __name__ == "__main__":  # pragma: no cover - manual entry point
    raise SystemExit(main())
