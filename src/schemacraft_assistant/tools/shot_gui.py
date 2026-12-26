"""截图台：游戏窗口预览 + 选择文件夹 + 按规则自动编号保存。

启动::

    schemacraft shotgui                     # 实时预览游戏窗口
    schemacraft shotgui --image 截图.png     # 预览一张已有截图（调试用）

窗口右侧可以选保存文件夹、设前缀/后缀/位数/起始编号；规则存在
``<截图根>/naming_rules.json``，下次打开会自动读取，保存时扫描同目录同格式
文件接着编号。快捷键：``Ctrl+S`` 保存、``F5`` 刷新预览、``F12`` 保存。
"""

from __future__ import annotations

import argparse
import contextlib
import json
import sys
import tkinter as tk
import tkinter.ttk as ttk
from pathlib import Path
from typing import Any

from ..capture.frame import Frame, image_from_file
from ..capture.windows import (
    DEFAULT_CLASS,
    DEFAULT_TITLE,
    Window,
    WindowInfo,
    WindowNotFound,
    enable_dpi_awareness,
    find_window,
    list_windows,
)
from .shot_naming import NamingError, NamingRule, RuleStore, default_store, prepare_path

PREVIEW_WIDTH = 960
PREVIEW_HEIGHT = 540


class ShotApp(tk.Tk):
    def __init__(self, args: argparse.Namespace) -> None:
        super().__init__()
        self.title("Schemacraft 截图台")
        self.geometry("1320x700")
        self.args = args
        self.folder = Path(args.folder).resolve()
        self.folder.mkdir(parents=True, exist_ok=True)
        self.store: RuleStore = (
            RuleStore(Path(args.rules)) if args.rules else default_store(self.folder)
        )
        self.preview: Frame | None = None
        self.photo: Any = None
        self.image_path: Path | None = Path(args.image) if args.image else None
        self.window: Window | None = None
        self.window_info: WindowInfo | None = None
        self.window_options: dict[str, WindowInfo] = {}
        self.window_choice = ""
        self._build()
        self._sync_rule_vars()
        self._auto_lock_window()
        self._refresh()
        if not args.no_auto:
            self.after(700, self._tick)

    # ---- UI ---------------------------------------------------------
    def _build(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        self.status = tk.StringVar(value="等待画面…")
        self.next_name = tk.StringVar(value="")
        self.auto = tk.BooleanVar(value=not self.args.no_auto)

        self.canvas = tk.Canvas(self, width=PREVIEW_WIDTH, height=PREVIEW_HEIGHT, bg="#111")
        self.canvas.grid(row=1, column=0, sticky="nsew", padx=8, pady=(0, 4))
        self.canvas.create_text(
            PREVIEW_WIDTH // 2, PREVIEW_HEIGHT // 2, text="（还没有画面）", fill="#888", tags="hint"
        )

        panel = ttk.Frame(self, padding=8)
        panel.grid(row=0, column=1, rowspan=2, sticky="ns")
        row = 0
        self.window_status = tk.StringVar(value="")
        ttk.Label(panel, text="游戏窗口").grid(row=row, column=0, sticky="w", padx=4, pady=3)
        self.window_var = tk.StringVar(value="（未锁定）")
        self.window_box = ttk.Combobox(panel, textvariable=self.window_var, state="readonly", width=30)
        self.window_box.grid(row=row, column=1, sticky="we", padx=4, pady=3)
        self.window_box.bind("<<ComboboxSelected>>", lambda _event: self._lock_selected_window())
        row += 1
        winbar = ttk.Frame(panel)
        winbar.grid(row=row, column=0, columnspan=2, sticky="we", padx=4, pady=3)
        ttk.Button(winbar, text="刷新窗口", command=self._rebuild_window_list).pack(side="left", padx=2)
        ttk.Button(winbar, text="锁定选中", command=self._lock_selected_window).pack(side="left", padx=2)
        row += 1
        ttk.Label(
            panel, textvariable=self.window_status, foreground="#666", wraplength=270
        ).grid(row=row, column=0, columnspan=2, sticky="w", padx=4)
        row += 1
        ttk.Separator(panel, orient="horizontal").grid(row=row, column=0, columnspan=2, sticky="we", pady=6)
        row += 1
        ttk.Label(panel, text="保存文件夹").grid(row=row, column=0, sticky="w", padx=4, pady=3)
        self.folder_var = tk.StringVar(value=str(self.folder))
        ttk.Entry(panel, textvariable=self.folder_var, width=34).grid(row=row, column=1, sticky="we", padx=4, pady=3)
        row += 1
        buttons = ttk.Frame(panel)
        buttons.grid(row=row, column=0, columnspan=2, sticky="we", padx=4, pady=3)
        ttk.Button(buttons, text="选择…", command=self._choose_folder).pack(side="left", padx=2)
        ttk.Button(buttons, text="打开", command=self._open_folder).pack(side="left", padx=2)
        ttk.Button(buttons, text="新建子文件夹…", command=self._new_subfolder).pack(side="left", padx=2)

        row += 1
        ttk.Separator(panel, orient="horizontal").grid(row=row, column=0, columnspan=2, sticky="we", pady=6)
        row += 1
        ttk.Label(panel, text="文件名前缀").grid(row=row, column=0, sticky="w", padx=4, pady=3)
        self.prefix_var = tk.StringVar(value="shot_")
        ttk.Entry(panel, textvariable=self.prefix_var, width=20).grid(row=row, column=1, sticky="we", padx=4, pady=3)
        row += 1
        ttk.Label(panel, text="后缀（编号后）").grid(row=row, column=0, sticky="w", padx=4, pady=3)
        self.suffix_var = tk.StringVar(value="")
        ttk.Entry(panel, textvariable=self.suffix_var, width=20).grid(row=row, column=1, sticky="we", padx=4, pady=3)
        row += 1
        ttk.Label(panel, text="编号位数").grid(row=row, column=0, sticky="w", padx=4, pady=3)
        self.digits_var = tk.IntVar(value=3)
        ttk.Spinbox(panel, from_=1, to=6, textvariable=self.digits_var, width=6).grid(
            row=row, column=1, sticky="w", padx=4, pady=3
        )
        row += 1
        ttk.Label(panel, text="起始编号").grid(row=row, column=0, sticky="w", padx=4, pady=3)
        self.start_var = tk.IntVar(value=1)
        ttk.Spinbox(panel, from_=0, to=9999, textvariable=self.start_var, width=6).grid(
            row=row, column=1, sticky="w", padx=4, pady=3
        )

        row += 1
        ttk.Separator(panel, orient="horizontal").grid(row=row, column=0, columnspan=2, sticky="we", pady=6)
        row += 1
        ttk.Label(panel, text="下一张：").grid(row=row, column=0, sticky="nw", padx=4, pady=3)
        ttk.Label(panel, textvariable=self.next_name, wraplength=250, foreground="#1a6").grid(
            row=row, column=1, sticky="w", padx=4, pady=3
        )
        row += 1
        self.shot_button = ttk.Button(panel, text="截图保存（Ctrl+S）", command=self._shoot)
        self.shot_button.grid(row=row, column=0, columnspan=2, sticky="we", padx=4, pady=3)
        row += 1
        ttk.Button(panel, text="刷新预览（F5）", command=self._refresh).grid(
            row=row, column=0, columnspan=2, sticky="we", padx=4, pady=3
        )
        row += 1
        ttk.Checkbutton(panel, text="自动刷新", variable=self.auto).grid(
            row=row, column=0, columnspan=2, sticky="w", padx=4, pady=3
        )
        row += 1
        self.log = tk.Text(panel, width=38, height=10, state="disabled", wrap="word")
        self.log.grid(row=row, column=0, columnspan=2, sticky="nsew", padx=4, pady=3)
        panel.rowconfigure(row, weight=1)

        self.bind("<Control-s>", lambda _event: self._shoot())
        self.bind("<F5>", lambda _event: self._refresh())
        self.bind("<F12>", lambda _event: self._shoot())
        self.protocol("WM_DELETE_WINDOW", self._close)

    # ---- actions ----------------------------------------------------
    def _close(self) -> None:
        with contextlib.suppress(Exception):
            self.store.save()
        self.destroy()

    def _rule(self) -> NamingRule:
        return NamingRule(
            prefix=self.prefix_var.get(),
            suffix=self.suffix_var.get(),
            digits=int(self.digits_var.get()),
            start=int(self.start_var.get()),
        )

    def _sync_rule_vars(self) -> None:
        rule = self.store.get(self.folder)
        self.prefix_var.set(rule.prefix)
        self.suffix_var.set(rule.suffix)
        self.digits_var.set(rule.digits)
        self.start_var.set(rule.start)

    def _persist_rule(self) -> None:
        self.store.set(self.folder, self._rule())
        self.store.save()

    def _choose_folder(self) -> None:
        from tkinter import filedialog

        chosen = filedialog.askdirectory(initialdir=str(self.folder))
        if chosen:
            self._switch_folder(Path(chosen))

    def _new_subfolder(self) -> None:
        from tkinter import simpledialog

        name = simpledialog.askstring("新建子文件夹", "文件夹名：", parent=self)
        if name:
            target = self.folder / name.strip()
            target.mkdir(parents=True, exist_ok=True)
            self._switch_folder(target)

    def _switch_folder(self, folder: Path) -> None:
        self.folder = folder.resolve()
        self.folder_var.set(str(self.folder))
        if not self.args.rules:
            self.store = default_store(self.folder)
        self._sync_rule_vars()
        self._update_next()

    def _open_folder(self) -> None:
        import os

        with contextlib.suppress(Exception):
            os.startfile(str(self.folder))

    def _update_next(self) -> None:
        try:
            rule = self._rule()
        except (NamingError, tk.TclError) as exc:
            self.next_name.set(f"规则不对：{exc}")
            return
        try:
            path, index = prepare_path(self.folder, self.store, rule=rule)
        except (NamingError, OSError) as exc:
            self.next_name.set(f"规则不对：{exc}")
            return
        self.next_name.set(f"#{index:03d}  {path.name}")

    def _log(self, text: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _grab_window(self) -> Frame:
        if self.image_path is not None:
            return image_from_file(self.image_path)
        if self.window is None:
            raise RuntimeError("还没有锁定游戏窗口：点“刷新窗口”后选择并“锁定选中”")
        return self.window.grab()

    def _refresh(self) -> None:
        try:
            frame = self._grab_window()
        except Exception as exc:
            self.status.set(f"取画面失败：{exc}")
            return
        self.preview = frame
        self._show(frame)
        self._update_next()

    def _show(self, frame: Frame) -> None:
        if not frame.ok:
            self.status.set(f"取画面失败：{frame.error}")
            return
        target_w = PREVIEW_WIDTH
        target_h = max(1, round(frame.height * target_w / frame.width))
        if target_h > PREVIEW_HEIGHT:
            target_h = PREVIEW_HEIGHT
            target_w = max(1, round(frame.width * target_h / frame.height))
        small = frame.scaled_to(target_w, target_h)
        assert small.pixels is not None
        header = f"P6\n{target_w} {target_h}\n255\n".encode("ascii")
        try:
            self.photo = tk.PhotoImage(master=self, data=header + small.pixels, format="PPM")
        except tk.TclError as exc:
            self.status.set(f"预览失败：{exc}")
            return
        self.canvas.delete("all")
        self.canvas.create_image(0, 0, image=self.photo, anchor="nw")
        self.canvas.configure(scrollregion=(0, 0, target_w, target_h))
        backend = frame.backend or "未知"
        note = "（桌面兜底，非窗口）" if backend == "desktop" else ""
        self.status.set(f"{frame.width}×{frame.height}｜{backend}{note}｜{self.folder}")


    # ---- window lock -------------------------------------------------
    @staticmethod
    def _window_label(info: WindowInfo) -> str:
        return f"{info.title}｜{info.client_width}×{info.client_height}｜pid {info.pid}｜{info.hwnd}"

    def _rebuild_window_list(self) -> None:
        infos = list_windows()
        self.window_options = {self._window_label(item): item for item in infos}
        labels = list(self.window_options)
        self.window_box["values"] = labels
        if self.window_choice in labels:
            self.window_var.set(self.window_choice)
        elif labels:
            self.window_var.set(labels[0])
        else:
            self.window_var.set("（没有可用窗口）")
        self.window_status.set(f"可见窗口 {len(labels)} 个；选中后点“锁定选中”")

    def _auto_lock_window(self) -> None:
        pref = self.store.get_window() or {}
        title = pref.get("title") or self.args.window or ""
        class_name = pref.get("class_name") or self.args.class_name or ""
        exe = pref.get("exe") or self.args.exe or ""
        if getattr(self.args, "any_window", False):
            title = class_name = exe = ""
        try:
            info = find_window(title or None, class_name or None, exe or None)
        except WindowNotFound:
            self.window_status.set("未找到游戏窗口：点“刷新窗口”，从列表里选一个再锁定")
            self._rebuild_window_list()
            return
        self._lock_to(info)

    def _lock_to(self, info: WindowInfo) -> None:
        self.window = Window(info, backend=self.args.backend)
        self.window_info = info
        self.window_choice = self._window_label(info)
        self.window_var.set(self.window_choice)
        self.window_status.set(
            f"已锁定 {info.title}｜{info.client_width}×{info.client_height}｜{info.class_name}"
        )

    def _lock_selected_window(self) -> None:
        info = self.window_options.get(self.window_var.get())
        if info is None:
            self.window_status.set("先点“刷新窗口”，从下拉里选一个窗口")
            return
        self._lock_to(info)
        self.store.set_window(info.title, info.class_name, info.process_name)
        with contextlib.suppress(OSError):
            self.store.save()
        self._refresh()

    def _tick(self) -> None:
        if self.auto.get() and self.winfo_exists():
            self._refresh()
        if self.winfo_exists():
            self.after(700, self._tick)

    def _shoot(self) -> None:
        if self.preview is None or not self.preview.ok:
            self._refresh()
        if self.preview is None or not self.preview.ok:
            self._log("还没有可用画面，先刷新预览")
            return
        try:
            self._persist_rule()
            path, index = prepare_path(self.folder, self.store, rule=self._rule())
            self.folder.mkdir(parents=True, exist_ok=True)
            self.preview.save(path)
        except (NamingError, OSError) as exc:
            self._log(f"保存失败：{exc}")
            return
        self._log(f"#{index:03d} 已保存 {path.name}")
        self.status.set(f"已保存 {path}")


def _parse(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="schemacraft shotgui", description="截图台")
    parser.add_argument("--window", default=DEFAULT_TITLE, help="窗口标题子串（空=不限）")
    parser.add_argument("--class-name", default=DEFAULT_CLASS, help="窗口类名（空=不限）")
    parser.add_argument("--exe", default=None, help="进程名，如 LimbusCompany.exe")
    parser.add_argument("--any-window", action="store_true", help="不限标题/类名，直接选最大的窗口")
    parser.add_argument("--backend", default="auto", choices=("auto", "print", "desktop"))
    parser.add_argument("--folder", default="userdata/tools/shots")
    parser.add_argument("--rules", default=None, help="规则 JSON，默认 <folder>/naming_rules.json")
    parser.add_argument("--image", default=None, help="预览一张已有截图")
    parser.add_argument("--no-auto", action="store_true", help="不自动刷新预览")
    parser.add_argument("--check", action="store_true", help="只打印下一张路径，不弹窗")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse(list(sys.argv[1:] if argv is None else argv))
    enable_dpi_awareness()
    if args.check:
        folder = Path(args.folder).resolve()
        store = RuleStore(Path(args.rules)) if args.rules else default_store(folder)
        path, index = prepare_path(folder, store)
        print(json.dumps({"index": index, "path": str(path)}, ensure_ascii=False))
        return 0
    app = ShotApp(args)
    app.mainloop()
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
