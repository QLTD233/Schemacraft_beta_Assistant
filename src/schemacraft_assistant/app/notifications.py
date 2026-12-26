"""任务退出时提交 Windows 通知，不阻塞下一次启动。"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

ICON = Path(__file__).with_name("assistant.ico")


class TaskNotifier:
    def __init__(self, owner: Any):
        self.owner = owner
        self.handle = 0
        self.timer: str | None = None

    def close(self) -> None:
        if self.timer:
            self.owner.after_cancel(self.timer)
            self.timer = None
        if self.handle:
            import win32gui
            try:
                win32gui.Shell_NotifyIcon(win32gui.NIM_DELETE, (self.owner.winfo_id(), 1))
            except win32gui.error:
                pass
            finally:
                win32gui.DestroyIcon(self.handle)
                self.handle = 0

    def show(self, failed: bool, message: str) -> None:
        title = "Schemacraft 助手 · " + ("任务失败" if failed else "任务完成")
        self.close()
        if sys.platform == "win32":
            try:
                import win32con
                import win32gui as shell

                self.handle = shell.LoadImage(0, str(ICON), win32con.IMAGE_ICON,
                                              32, 32, win32con.LR_LOADFROMFILE)
                flags = shell.NIF_TIP | shell.NIF_ICON | shell.NIF_INFO
                data = (self.owner.winfo_id(), 1, flags, 0, self.handle, "Schemacraft 助手",
                        message[:240], 10000, title, shell.NIIF_ERROR if failed else shell.NIIF_INFO)
                shell.Shell_NotifyIcon(shell.NIM_ADD, data)
                self.timer = self.owner.after(30000, self.close)
                return
            except Exception as error:
                self.close()
                self.owner._log(f"系统通知不可用，{error}")
        import tkinter as tk
        popup = tk.Toplevel(self.owner)
        popup.title(title)
        popup.attributes("-topmost", True)
        tk.Label(popup, text=message, wraplength=340, padx=20, pady=16).pack()
        popup.after(9000, popup.destroy)
