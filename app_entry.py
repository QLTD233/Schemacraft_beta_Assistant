"""PyInstaller 入口：双击 exe 直接打开主界面。"""

from __future__ import annotations

import sys
from pathlib import Path

from schemacraft_assistant.app.paths import install_defaults, prepare_storage

if getattr(sys, "frozen", False) and len(sys.argv) == 3 and sys.argv[1] in ("--install-update", "--cleanup-update"):
    from schemacraft_assistant.app import updater

    if sys.argv[1] == "--install-update":
        try:
            updater.install(Path(sys.executable), sys.argv[2])
        except Exception as exc:
            from tkinter import messagebox
            messagebox.showerror("更新失败", f"{exc}\n请关闭其他助手窗口后重试，或从 Releases 下载。")
            raise SystemExit(1) from exc
        raise SystemExit(0)
    updater.cleanup(Path(sys.executable), sys.argv[2])
    del sys.argv[1:]

try:
    prepare_storage()
    install_defaults()
except OSError as exc:
    from tkinter import messagebox
    messagebox.showerror("无法初始化助手数据", f"{exc}\n请将程序移至单独的可写文件夹后再试。")
    raise SystemExit(1) from exc

if sys.argv[1:3] == ["-m", "schemacraft_assistant.cli"]:
    del sys.argv[1:3]
    if sys.stdout is not None:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    from schemacraft_assistant.cli import main
else:
    from schemacraft_assistant.tools.app_gui import main

if __name__ == "__main__":
    raise SystemExit(main())
