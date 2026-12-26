"""Click-to-record GUI: find the game window, record, stop with one button.

Built for the "NVIDIA Instant Replay cannot see my secondary-monitor windowed
game" problem: it records the game window itself (PrintWindow), so the window
can be covered, unfocused, or on another monitor.  Clips go to a dedicated
folder and are named ``<窗口标题>_<YYYYmmdd_HHMMSS>.mp4``.
"""

from __future__ import annotations

import argparse
import queue
import sys
import time
from pathlib import Path
from threading import Event, Thread
from typing import Any

from ..capture import (
    CANONICAL_HEIGHT,
    CANONICAL_WIDTH,
    DEFAULT_CLASS,
    DEFAULT_TITLE,
    Frame,
    Recorder,
    RecordResult,
    Window,
    WindowInfo,
    WindowNotFound,
    enable_dpi_awareness,
    find_window,
    list_windows,
    next_clip_path,
)


def _font(size: int, weight: str = "normal") -> tuple[str, int, str]:
    return ("Microsoft YaHei UI", size, weight)


class RecorderApp:
    """Find window -> record -> stop -> clip on disk."""

    def __init__(
        self,
        root: Any,
        *,
        output_dir: str | Path = "recordings",
        fps: float = 20.0,
        backend: str = "auto",
        window_title: str | None = None,
    ) -> None:
        self.root = root
        self.output_dir = Path(output_dir)
        self.window_title = window_title
        self.fps = fps
        self.backend = backend

        self.windows: list[WindowInfo] = []
        self._selected: WindowInfo | None = None
        self.thread: Thread | None = None
        self.stop_event: Event | None = None
        self.latest_frame: Frame | None = None
        self.events: queue.Queue[tuple[str, Any]] = queue.Queue()
        self.recording = False
        self.finished: RecordResult | None = None
        self._preview_photo: Any = None
        self._last_preview = 0.0
        self._started_at = 0.0

        self.root.title("图式构筑 · 游戏窗口录制")
        self.root.geometry("980x720")
        self.root.minsize(860, 640)
        self._build_ui()
        self._refresh_windows(select_title=window_title or DEFAULT_TITLE)
        self._poll()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    # -- UI ------------------------------------------------------------- #

    def _build_ui(self) -> None:
        import tkinter as tk
        from tkinter import ttk

        root = self.root
        top = ttk.Frame(root, padding=12)
        top.pack(fill="x")

        ttk.Label(top, text="游戏窗口", font=_font(10, "bold")).grid(row=0, column=0, sticky="w")
        self.window_var = tk.StringVar()
        self.combo = ttk.Combobox(top, textvariable=self.window_var, state="readonly", width=58)
        self.combo.grid(row=0, column=1, sticky="we", padx=(8, 6))
        ttk.Button(top, text="刷新", command=self._refresh_windows).grid(row=0, column=2)
        self.combo.bind("<<ComboboxSelected>>", self._on_window_selected)

        self.window_label = ttk.Label(top, text="", foreground="#555")
        self.window_label.grid(row=1, column=1, sticky="w", padx=(8, 0), pady=(4, 0))

        opts = ttk.LabelFrame(root, text="录制设置", padding=10)
        opts.pack(fill="x", padx=12, pady=(8, 0))
        ttk.Label(opts, text="帧率").grid(row=0, column=0, sticky="w")
        self.fps_var = tk.StringVar(value=f"{int(self.fps)}")
        ttk.Spinbox(opts, from_=5, to=60, textvariable=self.fps_var, width=5).grid(
            row=0, column=1, sticky="w", padx=(6, 18)
        )
        ttk.Label(opts, text="后端").grid(row=0, column=2, sticky="w")
        self.backend_var = tk.StringVar(value=self.backend)
        ttk.Combobox(
            opts, textvariable=self.backend_var, values=("auto", "print", "desktop"),
            state="readonly", width=10,
        ).grid(row=0, column=3, sticky="w", padx=(6, 18))

        self.mode_var = tk.StringVar(value="continuous")
        ttk.Radiobutton(
            opts, text="连续录制", value="continuous", variable=self.mode_var,
            command=self._mode_changed,
        ).grid(row=0, column=4, sticky="w")
        ttk.Radiobutton(
            opts, text="即时回放（最近", value="ring", variable=self.mode_var,
            command=self._mode_changed,
        ).grid(row=0, column=5, sticky="w", padx=(8, 0))
        self.ring_seconds = tk.StringVar(value="30")
        self.ring_spin = ttk.Spinbox(opts, from_=5, to=300, textvariable=self.ring_seconds, width=5)
        self.ring_spin.grid(row=0, column=6, sticky="w")
        ttk.Label(opts, text="秒）").grid(row=0, column=7, sticky="w")

        ttk.Label(opts, text="输出目录").grid(row=1, column=0, sticky="w", pady=(8, 0))
        self.out_label = ttk.Label(opts, text=str(self.output_dir.resolve()), foreground="#555")
        self.out_label.grid(row=1, column=1, columnspan=5, sticky="w", padx=(6, 0), pady=(8, 0))
        ttk.Button(opts, text="打开文件夹", command=self._open_folder).grid(
            row=1, column=6, columnspan=2, sticky="e", pady=(8, 0)
        )

        body = ttk.Frame(root, padding=(12, 8))
        body.pack(fill="both", expand=True)
        self.preview = tk.Canvas(body, bg="#141418", highlightthickness=1, height=380)
        self.preview.pack(fill="both", expand=True)

        controls = ttk.Frame(root, padding=12)
        controls.pack(fill="x")
        self.start_btn = ttk.Button(controls, text="开始录制", command=self._toggle)
        self.start_btn.pack(side="left", ipadx=30, ipady=8)
        self.status = ttk.Label(controls, text="就绪", foreground="#333")
        self.status.pack(side="left", padx=(16, 0))

        ttk.Label(
            root,
            text=(
                "录制的是游戏窗口本身（PrintWindow），副屏/被遮挡/无焦点都能录。"
                "点击“停止并保存”结束本次录制，文件自动按时间命名。"
            ),
            foreground="#666",
            padding=(12, 0, 12, 10),
        ).pack(fill="x")

    # -- window discovery ----------------------------------------------- #

    def _refresh_windows(self, select_title: str | None = None) -> None:
        try:
            infos = list_windows(min_client=200)
        except Exception as exc:  # pragma: no cover - Win32 quirks
            self.status.configure(text=f"枚举窗口失败：{exc}", foreground="#c92a2a")
            return
        self.windows = infos
        labels = [
            f"{info.title}  [{info.client_width}x{info.client_height}]  {info.process_name}"
            for info in infos
        ]
        self.combo.configure(values=labels)
        wanted = select_title or self.window_title or DEFAULT_TITLE
        pick = 0
        if wanted:
            for index, info in enumerate(infos):
                if wanted.lower() in info.title.lower():
                    pick = index
                    break
            else:
                try:
                    info = find_window(wanted, DEFAULT_CLASS, None)
                except WindowNotFound:
                    pick = 0
                else:
                    for index, candidate in enumerate(infos):
                        if candidate.hwnd == info.hwnd:
                            pick = index
                            break
        if infos:
            self.combo.current(pick)
            self._on_window_selected(None)
        else:
            self.window_label.configure(text="没有找到可见窗口；请先启动游戏", foreground="#c92a2a")

    def _on_window_selected(self, _event: Any) -> None:
        index = self.combo.current()
        self._selected = self.windows[index] if 0 <= index < len(self.windows) else None
        if self._selected is None:
            return
        info = self._selected
        note = ""
        if info.client_size != (CANONICAL_WIDTH, CANONICAL_HEIGHT):
            note = f"  ⚠ 不是 {CANONICAL_WIDTH}x{CANONICAL_HEIGHT}，建议窗口化 2560x1440"
        self.window_label.configure(
            text=(
                f"hwnd={info.hwnd} class={info.class_name} dpi={info.dpi} "
                f"client={info.client_width}x{info.client_height}"
                + note
            ),
            foreground="#c92a2a" if note else "#2b8a3e",
        )

    def _mode_changed(self) -> None:
        self.ring_spin.configure(state="normal" if self.mode_var.get() == "ring" else "disabled")

    # -- recording ------------------------------------------------------ #

    def _toggle(self) -> None:
        if self.recording:
            self._stop()
        else:
            self._start()

    def _start(self) -> None:
        from tkinter import messagebox

        if self._selected is None:
            messagebox.showwarning("没有窗口", "先点“刷新”，选中游戏窗口。")
            return
        try:
            fps = float(self.fps_var.get())
        except ValueError:
            messagebox.showwarning("帧率不对", "帧率要填数字（建议 20）。")
            return
        if fps <= 0:
            messagebox.showwarning("帧率不对", "帧率必须大于 0。")
            return
        mode = self.mode_var.get()
        last: float | None = None
        if mode == "ring":
            try:
                last = float(self.ring_seconds.get())
            except ValueError:
                messagebox.showwarning("秒数不对", "即时回放秒数要填数字。")
                return
            if last <= 0:
                messagebox.showwarning("秒数不对", "秒数必须大于 0。")
                return

        try:
            window = Window(self._selected, backend=self.backend_var.get())
        except Exception as exc:
            messagebox.showerror("打开窗口失败", str(exc))
            return
        target = next_clip_path(self.output_dir, self._selected.title or DEFAULT_TITLE)
        try:
            recorder = Recorder(window, fps=fps)
        except Exception as exc:
            messagebox.showerror("初始化失败", str(exc))
            return

        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.stop_event = Event()
        self.latest_frame = None
        self.finished = None
        self.recording = True
        self._started_at = time.perf_counter()
        self.start_btn.configure(text="停止并保存")
        self.status.configure(text=f"录制中… -> {target.name}", foreground="#1971c2")
        self.thread = Thread(
            target=self._run,
            args=(recorder, target, last),
            name="schemacraft-recorder",
            daemon=True,
        )
        self.thread.start()

    def _run(self, recorder: Recorder, target: Path, last: float | None) -> None:
        try:
            result = recorder.record(
                target,
                duration=None,
                last=last,
                stop_event=self.stop_event,
                progress=lambda text: self.events.put(("progress", text)),
                on_frame=self._on_frame,
            )
        except Exception as exc:
            self.events.put(("error", str(exc)))
        else:
            self.events.put(("done", result))

    def _on_frame(self, frame: Frame) -> None:
        # Plain attribute assignment; the GUI thread reads the newest frame.
        self.latest_frame = frame

    def _stop(self) -> None:
        if self.stop_event is not None:
            self.stop_event.set()
        self.start_btn.configure(text="正在保存…", state="disabled")
        self.status.configure(text="正在停止并保存，请稍候…", foreground="#e8590c")

    def _poll(self) -> None:
        while True:
            try:
                kind, payload = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == "progress":
                self.status.configure(text=str(payload), foreground="#1971c2")
            elif kind == "done":
                self._on_done(payload)
            elif kind == "error":
                self._on_error(str(payload))
        self._update_preview()
        self.root.after(120, self._poll)

    def _on_done(self, result: RecordResult) -> None:
        self.recording = False
        self.finished = result
        self.start_btn.configure(text="开始录制", state="normal")
        self.status.configure(
            text=f"已保存：{result.path.name}（{result.frames} 帧, {result.seconds:.1f}s）",
            foreground="#2b8a3e",
        )
        self.out_label.configure(text=str(result.path))

    def _on_error(self, message: str) -> None:
        from tkinter import messagebox

        self.recording = False
        self.start_btn.configure(text="开始录制", state="normal")
        self.status.configure(text=f"失败：{message}", foreground="#c92a2a")
        messagebox.showerror("录制失败", message)

    def _update_preview(self) -> None:
        from PIL import Image, ImageTk

        now = time.perf_counter()
        if self.latest_frame is None or now - self._last_preview < 0.25:
            return
        self._last_preview = now
        frame = self.latest_frame
        if not frame.ok or frame.pixels is None:
            return
        try:
            image = Image.frombytes("RGB", (frame.width, frame.height), frame.pixels)
        except ValueError:
            return
        self.preview.update_idletasks()
        max_w = max(320, self.preview.winfo_width() - 8)
        max_h = max(200, self.preview.winfo_height() - 8)
        ratio = min(max_w / frame.width, max_h / frame.height, 1.0)
        if ratio <= 0:
            return
        image = image.resize(
            (max(1, int(frame.width * ratio)), max(1, int(frame.height * ratio))),
            Image.Resampling.BILINEAR,
        )
        self._preview_photo = ImageTk.PhotoImage(image)
        self.preview.delete("all")
        self.preview.create_image(
            self.preview.winfo_width() // 2,
            self.preview.winfo_height() // 2,
            image=self._preview_photo,
            anchor="center",
        )

    # -- misc ----------------------------------------------------------- #

    def _open_folder(self) -> None:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        try:
            import os

            os.startfile(str(self.output_dir))
        except Exception:  # pragma: no cover - explorer quirks
            pass

    def _on_close(self) -> None:
        from tkinter import messagebox

        if self.recording:
            if not messagebox.askyesno("正在录制", "还在录制，停止并保存后退出？"):
                return
            self._stop()
            if self.thread is not None:
                self.thread.join(timeout=15)
        self.root.destroy()


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="schemacraft-recorder",
        description="点一下录游戏窗口：自动找窗口、按钮停止、按时间命名保存",
    )
    parser.add_argument("--window", default=None, help="窗口标题，默认 LimbusCompany")
    parser.add_argument("--output-dir", default="recordings", help="录像保存目录")
    parser.add_argument("--fps", type=float, default=20.0, help="录制帧率，默认 20")
    parser.add_argument("--backend", default="auto", choices=("auto", "print", "desktop"))
    parser.add_argument("--check", action="store_true", help="只检查环境与窗口")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    try:
        import tkinter  # noqa: F401

        from PIL import Image  # noqa: F401
    except ImportError as exc:
        print(f"录制工具需要 tkinter 与 Pillow：{exc}", file=sys.stderr)
        print('安装：pip install -e ".[capture]"', file=sys.stderr)
        return 2

    enable_dpi_awareness()
    if args.check:
        try:
            infos = list_windows(min_client=200)
        except Exception as exc:  # pragma: no cover
            print(f"窗口枚举失败：{exc}", file=sys.stderr)
            return 2
        print(f"ok: tkinter/PIL 可用，发现 {len(infos)} 个可见窗口")
        for info in infos[:10]:
            print(f"  - {info.describe()}")
        try:
            game = find_window(args.window or DEFAULT_TITLE, DEFAULT_CLASS, None)
        except WindowNotFound:
            print("未找到游戏窗口（现在启动游戏即可）")
        else:
            print(f"找到游戏窗口：{game.describe()}")
        return 0

    import tkinter as tk

    root = tk.Tk()
    app = RecorderApp(
        root,
        output_dir=args.output_dir,
        fps=args.fps,
        backend=args.backend,
        window_title=args.window,
    )
    root.mainloop()
    del app
    return 0


if __name__ == "__main__":  # pragma: no cover - manual entry point
    raise SystemExit(main())
