"""Template capture: pick a region, add a mask, save a named template.

Two display modes are supported:

* **window** — grab the game window (``--window``), pick a region on the live
  screenshot, press ``r`` to grab again when the map changes;
* **image** — start from any screenshot (``--image`` or the 导入截图 button), which
  also works while the game is not running.

Selection modes (panel radio): **正方形** (drag, the shorter side wins),
**长方形** (free drag) and **多边形** (click corner by corner, double click /
Enter / Space closes).  ``c`` cancels, Backspace removes the last polygon
corner.

The mask can be auto (border seeds + tolerance, the LCWA trick) and/or painted
by hand: enable 手绘蒙版 and drag with the left button (keep) or the right
button (erase).  清空/全部保留/反相 act on the hand-painted mask; when it exists
it wins over the auto mask.  Saving writes ``<name>.png`` (RGBA when masked),
``<name>.mask.png`` and ``<name>.json`` to the chosen folder.
"""

from __future__ import annotations

import argparse
import sys
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any

from ..capture.frame import CaptureError, Frame, image_from_file
from ..perception.icons import glyph_box
from .mask_compose import (
    KEEP,
    blank_mask,
    compose,
    filled_mask,
    invert,
    paint_circle,
    paint_polygon,
    stroke_mask,
)
from .mask_compose import (
    crop as crop_mask,
)
from .masks import DEFAULT_TOLERANCE, build_mask, default_border_seeds
from .template_io import save_template

ZOOM_STEP = 1.15
MIN_SCALE = 0.05
MAX_SCALE = 6.0
PREVIEW_W = 300
PREVIEW_H = 200
BRUSH_SIZES = (4, 8, 12, 20, 32, 48)

PRESETS: tuple[tuple[str, str], ...] = (
    ("blue_battle", "蓝色战斗"),
    ("blue_elite", "蓝色精英"),
    ("blue_boss", "蓝色首领"),
    ("blue_rest", "蓝色休整"),
    ("blue_event", "蓝色事件"),
    ("blue_special", "蓝色特殊"),
    ("gray_battle", "灰色战斗"),
    ("gray_elite", "灰色精英"),
    ("gray_boss", "灰色首领"),
    ("gray_rest", "灰色休整"),
    ("gray_event", "灰色事件"),
    ("gray_special", "灰色特殊"),
    ("current", "当前位置"),
    ("passed", "已通过"),
    ("hud_roll", "骰子点数"),
    ("hud_throws", "剩余投掷次数"),
)
PRESET_LABELS = dict(PRESETS)

MODES: tuple[tuple[str, str], ...] = (
    ("square", "正方形"),
    ("rect", "长方形"),
    ("poly", "多边形"),
)

HELP_TEXT = """\
f 适配窗口 · 滚轮缩放 · 中键拖动平移
1 正方形 · 2 长方形 · 3 多边形 · c 取消
多边形：左键加点，双击/回车/空格闭合
手绘蒙版：左键涂保留、右键涂透明
r 重新截图 · Ctrl+S 保存 · Ctrl+I 导入截图
"""


def square_rect(
    x0: float, y0: float, x1: float, y1: float, width: int, height: int
) -> tuple[int, int, int, int]:
    """Rect from a drag, with the shorter side as the side length (正方形 mode)."""
    side = min(abs(x1 - x0), abs(y1 - y0))
    if x1 >= x0:
        left, right = x0, x0 + side
    else:
        left, right = x0 - side, x0
    if y1 >= y0:
        top, bottom = y0, y0 + side
    else:
        top, bottom = y0 - side, y0
    return _clamp_rect(left, top, right, bottom, width, height)


def _clamp_rect(
    left: float, top: float, right: float, bottom: float, width: int, height: int
) -> tuple[int, int, int, int]:
    left_i = max(0, min(round(left), width - 1))
    top_i = max(0, min(round(top), height - 1))
    right_i = max(left_i + 1, min(round(right), width))
    bottom_i = max(top_i + 1, min(round(bottom), height))
    return left_i, top_i, right_i, bottom_i


def _normalize_rect(
    x0: float, y0: float, x1: float, y1: float, width: int, height: int
) -> tuple[int, int, int, int]:
    left, right = sorted((x0, x1))
    top, bottom = sorted((y0, y1))
    return _clamp_rect(left, top, right, bottom, width, height)


class TemplateApp:
    """Template cropper / mask painter."""

    def __init__(
        self,
        root: tk.Tk | tk.Toplevel,
        frame: Frame,
        *,
        window: Any | None = None,
        source: str = "",
        directory: str | Path = "templates",
        prefix: str = "blue_battle",
        image_path: str | Path | None = None,
        shots_dir: str | Path = "shots",
    ) -> None:
        self.root = root
        self.window = window
        self.source = source
        self.shots_dir = Path(shots_dir)
        self.image_path = Path(image_path) if image_path is not None else None
        self.directory = Path(directory)
        self.prefix = prefix

        self.frame = frame
        self.scale = 1.0
        self.ox = 0.0
        self.oy = 0.0
        self.rect: tuple[int, int, int, int] | None = None
        self.seeds: list[tuple[int, int]] = []
        self.points: list[tuple[int, int]] = []
        self.dragging = False
        self.drag_start: tuple[float, float] | None = None
        self.panning = False
        self.pan_start: tuple[int, int] | None = None
        self.painting = False
        self.manual_mask: bytearray | None = None
        self._base_photo: Any | None = None
        self._mask_photo: Any | None = None
        self._preview_photo: Any | None = None
        self._resized: Frame | None = None

        self.root.title("框选模板 + 蒙版 | Schemacraft")
        self.root.geometry("1440x940")
        self.root.minsize(980, 700)

        self.mode_var = tk.StringVar(value="rect")
        self.mask_var = tk.BooleanVar(value=False)
        self.stroke_var = tk.BooleanVar(value=False)
        self.trim_var = tk.BooleanVar(value=True)
        self.manual_var = tk.BooleanVar(value=False)
        self.seed_var = tk.BooleanVar(value=False)
        self.tolerance_var = tk.DoubleVar(value=float(DEFAULT_TOLERANCE))
        self.brush_var = tk.IntVar(value=12)
        self.name_var = tk.StringVar(value=prefix)
        self.status_var = tk.StringVar(value="")

        self._build_ui()
        self._bind_keys()
        self.root.after(30, self._fit)

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        outer = ttk.Frame(self.root, padding=8)
        outer.pack(fill="both", expand=True)
        canvas_frame = ttk.Frame(outer)
        canvas_frame.pack(side="left", fill="both", expand=True)
        panel = ttk.Frame(outer, width=360, padding=(10, 0, 0, 0))
        panel.pack(side="right", fill="y")

        self.canvas = tk.Canvas(canvas_frame, background="#111111", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.hint = ttk.Label(
            canvas_frame, text="左键选区 · 中键平移 · 滚轮缩放 · 右键取消", foreground="#888"
        )
        self.hint.pack(fill="x")

        # ---- file / folder
        file_box = ttk.LabelFrame(panel, text="1 · 文件")
        file_box.pack(fill="x", pady=(0, 8))
        row = ttk.Frame(file_box)
        row.pack(fill="x", pady=2)
        ttk.Button(row, text="导入截图…", command=self._import_image).pack(
            side="left", fill="x", expand=True
        )
        ttk.Button(row, text="打开文件夹", command=self._open_folder).pack(side="left", padx=(6, 0))
        row2 = ttk.Frame(file_box)
        row2.pack(fill="x", pady=2)
        ttk.Button(row2, text="输出文件夹…", command=self._choose_folder).pack(
            side="left", fill="x", expand=True
        )
        self.dir_label = ttk.Label(file_box, text=f"保存到：{self.directory}", foreground="#555")
        self.dir_label.pack(fill="x", pady=(4, 0))

        # ---- selection
        sel_box = ttk.LabelFrame(panel, text="2 · 选区")
        sel_box.pack(fill="x", pady=(0, 8))
        mode_row = ttk.Frame(sel_box)
        mode_row.pack(fill="x", pady=2)
        for value, label in MODES:
            ttk.Radiobutton(mode_row, text=label, value=value, variable=self.mode_var).pack(
                side="left", padx=(0, 6)
            )
        ttk.Button(sel_box, text="取消选区", command=self.cancel_selection).pack(fill="x", pady=2)

        # ---- mask
        mask_box = ttk.LabelFrame(panel, text="3 · 蒙版")
        mask_box.pack(fill="x", pady=(0, 8))
        ttk.Checkbutton(
            mask_box,
            text="保存时收紧到图标（推荐）",
            variable=self.trim_var,
        ).pack(anchor="w")
        ttk.Checkbutton(
            mask_box,
            text="只保留白色线稿（节点推荐）",
            variable=self.stroke_var,
            command=self._refresh_preview,
        ).pack(anchor="w")
        ttk.Checkbutton(
            mask_box,
            text="自动抠背景（种子 + 容差）",
            variable=self.mask_var,
            command=self._refresh_preview,
        ).pack(anchor="w")
        seed_row = ttk.Frame(mask_box)
        seed_row.pack(fill="x", pady=2)
        ttk.Checkbutton(
            seed_row, text="拾取背景色", variable=self.seed_var, command=self._on_seed_toggle
        ).pack(side="left")
        ttk.Button(seed_row, text="自动四角", command=self._auto_seeds).pack(side="left", padx=4)
        ttk.Button(seed_row, text="清空种子", command=self._clear_seeds).pack(side="left")
        tol_row = ttk.Frame(mask_box)
        tol_row.pack(fill="x", pady=2)
        ttk.Label(tol_row, text="容差").pack(side="left")
        ttk.Scale(
            tol_row,
            from_=0,
            to=80,
            variable=self.tolerance_var,
            command=lambda _v: self._refresh_preview(),
        ).pack(side="left", fill="x", expand=True, padx=4)
        self.tol_label = ttk.Label(tol_row, text=str(self.tolerance_var.get()), width=3)
        self.tol_label.pack(side="left")

        ttk.Separator(mask_box).pack(fill="x", pady=4)
        ttk.Checkbutton(
            mask_box, text="手绘蒙版（左键保留 / 右键擦除）", variable=self.manual_var,
            command=self._on_manual_toggle,
        ).pack(anchor="w")
        brush_row = ttk.Frame(mask_box)
        brush_row.pack(fill="x", pady=2)
        ttk.Label(brush_row, text="笔刷").pack(side="left")
        ttk.Combobox(
            brush_row,
            values=[str(size) for size in BRUSH_SIZES],
            textvariable=self.brush_var,
            width=4,
            state="readonly",
        ).pack(side="left", padx=4)
        ttk.Button(brush_row, text="清空手绘", command=self._clear_manual).pack(side="left", padx=2)
        ttk.Button(brush_row, text="反相", command=self._invert_manual).pack(side="left")
        ttk.Button(brush_row, text="全部保留", command=self._fill_manual).pack(side="left", padx=2)

        # ---- preview
        prev_box = ttk.LabelFrame(panel, text="预览")
        prev_box.pack(fill="x", pady=(0, 8))
        self.preview = tk.Canvas(
            prev_box, width=PREVIEW_W, height=PREVIEW_H, background="#202020", highlightthickness=0
        )
        self.preview.pack(pady=4)

        # ---- save
        save_box = ttk.LabelFrame(panel, text="4 · 保存")
        save_box.pack(fill="x", pady=(0, 8))
        name_row = ttk.Frame(save_box)
        name_row.pack(fill="x", pady=2)
        ttk.Label(name_row, text="名称").pack(side="left")
        self.name_entry = ttk.Entry(name_row, textvariable=self.name_var)
        self.name_entry.pack(side="left", fill="x", expand=True, padx=4)
        preset_row = ttk.Frame(save_box)
        preset_row.pack(fill="x", pady=2)
        self.preset_box = ttk.Combobox(
            preset_row,
            values=[f"{label}" for _, label in PRESETS],
            state="readonly",
            width=14,
        )
        self.preset_box.pack(side="left")
        self.preset_box.bind("<<ComboboxSelected>>", self._apply_preset)
        ttk.Button(save_box, text="保存模板 (Ctrl+S)", command=self._save).pack(fill="x", pady=3)
        ttk.Button(save_box, text="重新截图 (r)", command=self.recapture).pack(fill="x")
        ttk.Label(panel, text=HELP_TEXT, justify="left", foreground="#555").pack(fill="x")

    def _bind_keys(self) -> None:
        canvas = self.canvas
        canvas.bind("<ButtonPress-1>", self._on_left_press)
        canvas.bind("<B1-Motion>", self._on_left_drag)
        canvas.bind("<ButtonRelease-1>", self._on_left_release)
        canvas.bind("<ButtonPress-2>", self._start_pan)
        canvas.bind("<B2-Motion>", self._on_pan)
        canvas.bind("<ButtonRelease-2>", lambda _e: setattr(self, "panning", False))
        canvas.bind("<ButtonPress-3>", self._on_right_press)
        canvas.bind("<B3-Motion>", self._on_right_drag)
        canvas.bind("<ButtonRelease-3>", self._on_right_release)
        canvas.bind("<Double-Button-1>", lambda _e: self.close_polygon())
        canvas.bind("<MouseWheel>", self._on_wheel)
        canvas.bind("<Button-4>", lambda e: self._zoom(e, 1))
        canvas.bind("<Button-5>", lambda e: self._zoom(e, -1))
        self.root.bind("<KeyPress>", self._on_key)

    # ------------------------------------------------------------- geometry
    def _to_image(self, event: Any) -> tuple[float, float]:
        return ((event.x - self.ox) / self.scale, (event.y - self.oy) / self.scale)

    def _frame_size(self) -> tuple[int, int]:
        if self._resized is not None:
            return self._resized.width, self._resized.height
        return self.frame.width, self.frame.height

    def _source_frame(self) -> Frame:
        return self._resized if self._resized is not None else self.frame

    def _fit(self) -> None:
        width, height = self.canvas.winfo_width(), self.canvas.winfo_height()
        if width < 10 or height < 10:
            width, height = 1000, 800
        scale = min((width - 20) / self.frame.width, (height - 20) / self.frame.height, 1.0)
        self.scale = max(MIN_SCALE, scale)
        self.ox = (width - self.frame.width * self.scale) / 2
        self.oy = (height - self.frame.height * self.scale) / 2
        self._render()

    def _render(self) -> None:
        from PIL import Image, ImageTk

        view_w = max(1, int(self.frame.width * self.scale))
        view_h = max(1, int(self.frame.height * self.scale))
        if (view_w, view_h) != (self.frame.width, self.frame.height):
            self._resized = self.frame.scaled_to(view_w, view_h)
        else:
            self._resized = None
        source = self._source_frame()
        image = Image.frombytes("RGB", (source.width, source.height), source.pixels or b"")
        self._base_photo = ImageTk.PhotoImage(image)
        self.canvas.delete("all")
        self.canvas.create_image(self.ox, self.oy, anchor="nw", image=self._base_photo)
        if self.manual_mask is not None:
            self._render_mask_overlay(Image, ImageTk, view_w, view_h)
        self._draw_overlays()
        self._refresh_preview()

    def _render_mask_overlay(self, Image: Any, ImageTk: Any, view_w: int, view_h: int) -> None:
        assert self.manual_mask is not None
        width, height = self.frame.width, self.frame.height
        alpha = Image.frombytes("L", (width, height), bytes(self.manual_mask))
        alpha = alpha.resize((view_w, view_h), Image.NEAREST)
        red = Image.new("L", (view_w, view_h), 255)
        blue = Image.new("L", (view_w, view_h), 70)
        alpha = alpha.point(lambda value: (value * 110) // 255)
        overlay = Image.merge("RGBA", (red, blue, blue, alpha))
        self._mask_photo = ImageTk.PhotoImage(overlay)
        self.canvas.create_image(self.ox, self.oy, anchor="nw", image=self._mask_photo)

    def _draw_overlays(self) -> None:
        if self.seeds:
            for x, y in self.seeds:
                cx = self.ox + x * self.scale
                cy = self.oy + y * self.scale
                self.canvas.create_oval(cx - 4, cy - 4, cx + 4, cy + 4, outline="#ffb400", width=2)
        if self.points:
            coords: list[float] = []
            for x, y in self.points:
                coords.extend((self.ox + x * self.scale, self.oy + y * self.scale))
            if len(coords) >= 4:
                self.canvas.create_line(*coords, fill="#ffb400", width=2)
            if len(coords) >= 2 and self.drag_start is not None:
                self.canvas.create_line(
                    coords[-2], coords[-1],
                    self.ox + self.drag_start[0] * self.scale,
                    self.oy + self.drag_start[1] * self.scale,
                    fill="#ffb400",
                )
        if self.rect is not None:
            left, top, right, bottom = self.rect
            x0 = self.ox + left * self.scale
            y0 = self.oy + top * self.scale
            x1 = self.ox + right * self.scale
            y1 = self.oy + bottom * self.scale
            self.canvas.create_rectangle(x0, y0, x1, y1, outline="#37c1ff", width=2)

    # ------------------------------------------------------------- preview
    def _refresh_preview(self) -> None:
        try:
            from PIL import Image, ImageTk
        except ImportError:  # pragma: no cover
            return
        self.tol_label.config(text=str(round(self.tolerance_var.get())))
        if self.mode_var.get() == "poly" and len(self.points) >= 3 and self.rect is not None:
            alpha = self._polygon_alpha(self.rect)
        else:
            alpha = self._final_alpha()
        if self.rect is None:
            self.preview.delete("all")
            self.preview.create_text(
                PREVIEW_W // 2, PREVIEW_H // 2, text="尚未选择区域", fill="#888"
            )
            return
        crop = self.frame.crop(*self.rect)
        image = Image.frombytes("RGB", (crop.width, crop.height), crop.pixels or b"")
        if alpha is not None:
            local = crop_mask(alpha, self.frame.width, self.frame.height, self.rect)
            mask = Image.frombytes("L", (crop.width, crop.height), local)
            checker = Image.new("RGB", (crop.width, crop.height), "#ffffff")
            for y in range(0, crop.height, 8):
                for x in range(0, crop.width, 8):
                    if (x // 8 + y // 8) % 2 == 0:
                        checker.paste((205, 205, 205), (x, y, x + 8, y + 8))
            checker.paste(image, (0, 0), mask)
            image = checker
        scale = min(PREVIEW_W / image.width, PREVIEW_H / image.height, 4.0)
        size = (max(1, int(image.width * scale)), max(1, int(image.height * scale)))
        image = image.resize(size, Image.Resampling.NEAREST)
        self._preview_photo = ImageTk.PhotoImage(image)
        self.preview.delete("all")
        self.preview.create_image(PREVIEW_W // 2, PREVIEW_H // 2, image=self._preview_photo)

    def _default_seeds(self) -> tuple[tuple[int, int], ...]:
        """Border seeds in frame coordinates (the box corners when selected)."""
        if self.rect is None:
            return tuple(default_border_seeds(self.frame.width, self.frame.height))
        left, top, right, bottom = self.rect
        width = max(1, right - left)
        height = max(1, bottom - top)
        return tuple((left + x, top + y) for x, y in default_border_seeds(width, height))

    def _final_alpha(self, box: tuple[int, int, int, int] | None = None) -> bytes | None:
        """Alpha for the whole frame: manual paint > line-art strokes > flood fill."""
        width, height = self.frame.width, self.frame.height
        if self.manual_mask is not None:
            return compose(auto=None, manual=self.manual_mask, width=width, height=height)
        target = box if box is not None else self.rect
        if target is None:
            return None
        pixels = self.frame.pixels
        if pixels is None:
            return None
        left, top, right, bottom = target
        crop = self.frame.crop(left, top, right, bottom)
        if crop.pixels is None:  # pragma: no cover - guarded by Frame invariants
            return None
        if self.stroke_var.get():
            local = stroke_mask(crop.pixels, crop.width, crop.height)
        elif self.mask_var.get():
            seeds = tuple(self.seeds) or self._default_seeds()
            local_seeds = tuple((x - left, y - top) for x, y in seeds)
            local = build_mask(
                crop.pixels, crop.width, crop.height, local_seeds, int(self.tolerance_var.get())
            )
        else:
            return None
        full = bytearray(width * height)
        for row in range(crop.height):
            start = (top + row) * width + left
            full[start : start + crop.width] = local[row * crop.width : (row + 1) * crop.width]
        return bytes(full)

    def _polygon_alpha(self, box: tuple[int, int, int, int]) -> bytes | None:
        """Polygon-only alpha: everything outside the clicked outline is cleared."""
        if len(self.points) < 3 or self.frame.pixels is None:
            return None
        left, top, right, bottom = box
        width, height = right - left, bottom - top
        crop = self.frame.crop(left, top, right, bottom)
        if crop.pixels is None:  # pragma: no cover - guarded by Frame invariants
            return None
        mask = blank_mask(width, height)
        paint_polygon(mask, width, height, [(x - left, y - top) for x, y in self.points], value=KEEP)
        inner: bytes | None = None
        if self.stroke_var.get():
            inner = stroke_mask(crop.pixels, width, height)
        elif self.mask_var.get():
            seeds = tuple(self.seeds) or self._default_seeds()
            local_seeds = tuple((x - left, y - top) for x, y in seeds)
            inner = build_mask(crop.pixels, width, height, local_seeds, int(self.tolerance_var.get()))
        if inner is not None:
            mask = bytearray(min(kept, ink) for kept, ink in zip(mask, inner, strict=False))
        full = bytearray(self.frame.width * self.frame.height)
        for row in range(height):
            start = (top + row) * self.frame.width + left
            full[start : start + width] = mask[row * width : (row + 1) * width]
        return bytes(full)

    def _trim_box(self, box: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
        """Tighten *box* to the icon glyph when possible.

        The stroke matcher normalises to the glyph's bounding box, so a box
        that still holds the blue splash rim makes the glyph tiny and the match
        collapses.  Searching the central half first keeps the rim out.
        """
        try:
            import cv2
            import numpy
        except ImportError:  # pragma: no cover - bare install
            return box
        left, top, right, bottom = box
        crop = self.frame.crop(left, top, right, bottom)
        if crop.pixels is None:  # pragma: no cover
            return box
        bgr = numpy.frombuffer(crop.pixels, numpy.uint8).reshape(crop.height, crop.width, 3)
        gray = cv2.cvtColor(bgr, cv2.COLOR_RGB2GRAY)
        share = 0.45
        window_w, window_h = int(crop.width * share), int(crop.height * share)
        x0, y0 = (crop.width - window_w) // 2, (crop.height - window_h) // 2
        local = glyph_box(cv2, numpy, gray[y0 : y0 + window_h, x0 : x0 + window_w])
        if local is None:
            return box
        lx0, ly0, lx1, ly1 = local
        pad = round(0.05 * max(lx1 - lx0, ly1 - ly0))
        return (
            max(left, left + x0 + lx0 - pad),
            max(top, top + y0 + ly0 - pad),
            min(right, left + x0 + lx1 + pad),
            min(bottom, top + y0 + ly1 + pad),
        )

    # -------------------------------------------------------------- events
    def _on_seed_toggle(self) -> None:
        if self.seed_var.get():
            self.manual_var.set(False)
            self.mode_var.set("rect")

    def _on_manual_toggle(self) -> None:
        if not self.manual_var.get():
            self.manual_mask = None
            self._render()
            return
        self.seed_var.set(False)
        if self.manual_mask is None:
            auto = self._final_alpha()
            if auto is None:
                self.manual_mask = blank_mask(self.frame.width, self.frame.height)
            else:
                self.manual_mask = bytearray(auto)
        self._render()

    def _paint(self, event: Any, value: int) -> None:
        if self.manual_mask is None:
            self.manual_mask = blank_mask(self.frame.width, self.frame.height)
        x, y = self._to_image(event)
        radius = max(1.0, float(self.brush_var.get()) / 2.0)
        paint_circle(self.manual_mask, self.frame.width, self.frame.height, (x, y), radius, value=value)
        self._render()

    def _on_left_press(self, event: Any) -> None:
        if self.manual_var.get():
            self.painting = True
            self._paint(event, KEEP)
            return
        x, y = self._to_image(event)
        if self.seed_var.get():
            if self.rect is None:
                self.status("先框选一个区域，再点背景色")
                return
            left, top, right, bottom = self.rect
            if left <= x < right and top <= y < bottom:
                self.seeds.append((round(x), round(y)))
                self._render()
            return
        mode = self.mode_var.get()
        if mode == "poly":
            if self.drag_start is None:
                self.points = []
            self.points.append((round(x), round(y)))
            self.drag_start = self.points[-1]
            if len(self.points) == 2:
                self.rect = _normalize_rect(*self.points[0], *self.points[1], self.frame.width, self.frame.height)
            self._render()
            return
        self.dragging = True
        self.drag_start = (x, y)
        self.rect = None
        self._render()

    def _on_left_drag(self, event: Any) -> None:
        if self.painting:
            self._paint(event, KEEP)
            return
        if not self.dragging or self.drag_start is None:
            return
        x, y = self._to_image(event)
        x0, y0 = self.drag_start
        if self.mode_var.get() == "square":
            self.rect = square_rect(x0, y0, x, y, self.frame.width, self.frame.height)
        else:
            self.rect = _normalize_rect(x0, y0, x, y, self.frame.width, self.frame.height)
        self._render()

    def _on_left_release(self, _event: Any) -> None:
        self.painting = False
        self.dragging = False
        self._refresh_preview()

    def _start_pan(self, event: Any) -> None:
        self.panning = True
        self.pan_start = (event.x, event.y)

    def _on_pan(self, event: Any) -> None:
        if not self.panning or self.pan_start is None:
            return
        dx, dy = event.x - self.pan_start[0], event.y - self.pan_start[1]
        self.ox += dx
        self.oy += dy
        self.pan_start = (event.x, event.y)
        self._render()

    def _on_right_press(self, event: Any) -> None:
        if self.manual_var.get() and self.manual_mask is not None:
            self.painting = True
            self._paint(event, 0)
        else:
            self.cancel_selection()

    def _on_right_drag(self, event: Any) -> None:
        if self.painting:
            self._paint(event, 0)

    def _on_right_release(self, _event: Any) -> None:
        self.painting = False

    def _on_wheel(self, event: Any) -> None:
        self._zoom(event, 1 if event.delta > 0 else -1)

    def _zoom(self, event: Any, direction: int) -> None:
        old = self.scale
        if direction > 0:
            self.scale = min(MAX_SCALE, self.scale * ZOOM_STEP)
        else:
            self.scale = max(MIN_SCALE, self.scale / ZOOM_STEP)
        if self.scale == old:
            return
        factor = self.scale / old
        self.ox = event.x - (event.x - self.ox) * factor
        self.oy = event.y - (event.y - self.oy) * factor
        self._render()

    def _on_key(self, event: Any) -> None:
        focus = self.root.focus_get()
        if isinstance(focus, (ttk.Entry, ttk.Combobox, tk.Entry)):
            return
        key = event.keysym
        if key == "Escape":
            self.cancel_selection()
        elif key == "BackSpace" and self.points:
            self.points.pop()
            self.drag_start = self.points[-1] if self.points else None
            self._render()
        elif key in {"Return", "KP_Enter", "space"}:
            self.close_polygon()
        elif key == "f":
            self._fit()
        elif key == "c":
            self.cancel_selection()
        elif key == "r":
            self.recapture()
        elif key == "1":
            self.mode_var.set("square")
        elif key == "2":
            self.mode_var.set("rect")
        elif key == "3":
            self.mode_var.set("poly")
        elif key == "s" and (event.state & 0x4):
            self._save()
        elif key == "i" and (event.state & 0x4):
            self._import_image()
        elif key == "s":
            self._save()

    def close_polygon(self) -> None:
        if len(self.points) < 3:
            return
        self.rect = _clamp_rect(
            min(x for x, _ in self.points),
            min(y for _, y in self.points),
            max(x for x, _ in self.points) + 1,
            max(y for _, y in self.points) + 1,
            self.frame.width,
            self.frame.height,
        )
        self._render()
        self.status(f"多边形：{len(self.points)} 个点")

    def cancel_selection(self) -> None:
        self.points = []
        self.drag_start = None
        self.rect = None
        self.dragging = False
        self._render()

    def _auto_seeds(self) -> None:
        if self.rect is None:
            self.status("先框选区域")
            return
        left, top, right, bottom = self.rect
        width, height = max(1, right - left), max(1, bottom - top)
        self.seeds = [(left + x, top + y) for x, y in default_border_seeds(width, height)]
        self.mask_var.set(True)
        self._render()

    def _clear_seeds(self) -> None:
        self.seeds = []
        self._render()

    def _clear_manual(self) -> None:
        self.manual_mask = None
        self._render()

    def _fill_manual(self) -> None:
        self.manual_mask = filled_mask(self.frame.width, self.frame.height)
        self._render()

    def _invert_manual(self) -> None:
        if self.manual_mask is not None:
            self.manual_mask = bytearray(invert(bytes(self.manual_mask)))
            self._render()

    def _apply_preset(self, _event: Any = None) -> None:
        label = self.preset_box.get()
        for name, preset_label in PRESETS:
            if preset_label == label:
                self.name_var.set(name)
                self.prefix = name
                if name.startswith(("blue_", "gray_")):
                    self.stroke_var.set(True)
                    self.mask_var.set(False)
                    self._refresh_preview()
                break

    # ---------------------------------------------------------------- save
    def _choose_folder(self) -> None:
        chosen = filedialog.askdirectory(initialdir=str(self.directory), mustexist=True)
        if chosen:
            self.directory = Path(chosen)
            self.dir_label.config(text=f"保存到：{self.directory}")

    def _open_folder(self) -> None:
        import os

        self.directory.mkdir(parents=True, exist_ok=True)
        try:
            os.startfile(str(self.directory))
        except OSError as exc:  # pragma: no cover
            self.status(f"无法打开文件夹：{exc}")

    def _import_image(self) -> None:
        path = filedialog.askopenfilename(
            title="导入截图",
            filetypes=[("图片", "*.png;*.jpg;*.jpeg;*.bmp"), ("所有文件", "*.*")],
        )
        if not path:
            return
        try:
            frame = image_from_file(path)
        except (OSError, ValueError, CaptureError) as exc:
            messagebox.showerror("导入失败", str(exc), parent=self.root)
            return
        self._use_frame(frame, source=path, image_path=Path(path))
        self.status(f"已导入 {Path(path).name}（{frame.width}x{frame.height}）")

    def _use_frame(self, frame: Frame, *, source: str, image_path: Path | None) -> None:
        self.frame = frame
        self.source = source
        self.image_path = image_path
        self._resized = None
        self.rect = None
        self.points = []
        self.seeds = []
        self.drag_start = None
        self.manual_mask = None
        self._fit()

    def _save(self) -> None:
        if self.rect is None:
            messagebox.showwarning("没有选区", "请先拖出一个区域（或多边形）再保存。", parent=self.root)
            return
        name = self.name_var.get().strip()
        if not name:
            messagebox.showwarning("没有名称", "请给模板起一个名字。", parent=self.root)
            return
        polygon = self.mode_var.get() == "poly" and len(self.points) >= 3
        shape: dict[str, object] | None = None
        if polygon:
            box = self.rect
            alpha = self._polygon_alpha(box)
            mask_source = "polygon"
            shape = {
                "kind": "polygon",
                "points": [[x, y] for x, y in self.points],
            }
        else:
            box = self._trim_box(self.rect) if self.trim_var.get() else self.rect
            alpha = self._final_alpha(box)
            if self.manual_mask is not None:
                mask_source = "manual"
            elif self.stroke_var.get():
                mask_source = "stroke"
            else:
                mask_source = None
        local_alpha = (
            crop_mask(alpha, self.frame.width, self.frame.height, box)
            if alpha is not None
            else None
        )
        try:
            saved = save_template(
                self.frame,
                box,
                name=name,
                directory=self.directory,
                seeds=tuple(self.seeds),
                tolerance=int(self.tolerance_var.get()),
                masked=self.mask_var.get() or local_alpha is not None,
                alpha=local_alpha,
                mask_source=mask_source,
                shape=shape,
                source=self.source,
            )
        except (OSError, ValueError) as exc:
            messagebox.showerror("保存失败", str(exc), parent=self.root)
            return
        message = f"已保存 {saved.template}"
        if saved.mask is not None:
            message += f"\n蒙版 {saved.mask.name}"
        message += f"\n元数据 {saved.meta.name}"
        messagebox.showinfo("保存成功", message, parent=self.root)
        self.status(f"已保存 {saved.template.name}")

    def recapture(self) -> None:
        if self.window is None:
            messagebox.showinfo(
                "图片模式",
                "当前是图片模式；请用「导入截图…」换一张图，或在启动时加 --window。",
                parent=self.root,
            )
            return
        if not messagebox.askyesno("重新截图", "重新截取游戏窗口？当前选区会被清空。", parent=self.root):
            return
        try:
            frame = self.window.grab()
        except CaptureError as exc:
            messagebox.showerror("截图失败", str(exc), parent=self.root)
            return
        self.shots_dir.mkdir(parents=True, exist_ok=True)
        shot = self.shots_dir / f"template_{time.strftime('%Y%m%d_%H%M%S')}.png"
        frame.save(shot)
        self._use_frame(frame, source=str(shot), image_path=shot)
        self.status(f"已重新截图 {shot.name}")

    def status(self, text: str) -> None:
        self.status_var.set(text)
        self.hint.config(text=text)


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="框选游戏截图，生成带蒙版的模板")
    parser.add_argument("--window", metavar="TITLE", default=None, help="直接截取指定窗口")
    parser.add_argument("--class-name", default=None)
    parser.add_argument("--exe", default=None)
    parser.add_argument("--backend", choices=["auto", "print", "desktop"], default="auto")
    parser.add_argument("--image", metavar="PNG", default=None, help="用已有截图启动")
    parser.add_argument("--template-dir", metavar="DIR", default="templates")
    parser.add_argument("--shots-dir", metavar="DIR", default="shots")
    parser.add_argument("--prefix", default="blue_battle", help="默认模板名前缀")
    parser.add_argument("--check", action="store_true", help="只检查 tkinter/PIL 是否可用")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    try:
        from ..capture import enable_dpi_awareness

        enable_dpi_awareness()
    except Exception:  # pragma: no cover - non-Windows
        pass
    try:
        import tkinter as tk

        from PIL import Image  # noqa: F401
    except ImportError as exc:
        print(f"缺少图形依赖：{exc}\n请安装：python -m pip install -e '.[capture]'", file=sys.stderr)
        return 2
    if args.check:
        print("ok: tkinter/PIL 可用")
        return 0

    window = None
    if args.image:
        try:
            frame = image_from_file(args.image)
        except (OSError, ValueError, CaptureError) as exc:
            print(f"读取失败：{exc}", file=sys.stderr)
            return 2
        source = args.image
        image_path = Path(args.image)
    else:
        from ..capture import Window

        try:
            window = Window.find(args.window, args.class_name, args.exe, backend=args.backend)
            frame = window.grab()
        except Exception as exc:
            print(f"无法截图：{exc}", file=sys.stderr)
            return 2
        if args.shots_dir:
            Path(args.shots_dir).mkdir(parents=True, exist_ok=True)
        shot = Path(args.shots_dir) / f"template_{time.strftime('%Y%m%d_%H%M%S')}.png"
        frame.save(shot)
        source = str(shot)
        image_path = shot

    root = tk.Tk()
    TemplateApp(
        root,
        frame,
        window=window,
        source=source,
        directory=args.template_dir,
        prefix=args.prefix,
        image_path=image_path,
        shots_dir=args.shots_dir,
    )
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
