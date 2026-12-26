"""Interactive ROI picker for Schemacraft screenshots.

Run it on a live game window (the default) or on an existing screenshot.  Click
a few points to trace a polygon (or drag a rectangle), name it, and the tool
auto-saves ``<image>.roi.json`` plus a cropped template PNG, so the templates can
be used by the perception layer later.

Typical use: start the game on a map, then::

    schemacraft roi --window LimbusCompany

and trace the event-cell icon, the rest icon, the boss icon, the HUD counters.

Keys
----
Left click          add a polygon vertex (or drag a rectangle in rect mode)
Drag a box edge     move that box (and its children); 12px edge/centre snapping
Double left click   close the polygon
Right click         cancel the draft, or delete the region under the cursor
Middle drag / Shift+drag   pan
Wheel               zoom around the cursor
Enter / Space       close the polygon
Backspace           remove the last vertex
Delete              delete the selected region
Ctrl+Z              undo the last region
f                   fit the image to the window
r                   recapture from the game window (window mode only)
"""

from __future__ import annotations

import argparse
import contextlib
import math
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..capture.frame import (
    CANONICAL_HEIGHT,
    CANONICAL_WIDTH,
    Frame,
    image_from_file,
)
from ..capture.windows import DEFAULT_CLASS, DEFAULT_TITLE, Window, enable_dpi_awareness
from .roi import (
    NAME_PRESETS,
    Region,
    RoiSet,
    _slug,
    export_template,
    export_templates,
    fit_scale,
    template_dir,
    view_to_image,
    workspace_sidecar,
)
from .roi_registry import (
    ChildBox,
    ChildBoxRegistry,
    ParentBox,
    ParentBoxRegistry,
    RegistryError,
    child_registry_path,
    discover_registries,
    imported_regions,
    load_merged_registry,
    registry_path,
    sync_children,
    sync_registry,
)
from .roi_tree import box_inside, descendants, duplicate, snap, snap_points, snap_translation, tree

if TYPE_CHECKING:  # pragma: no cover - typing only
    import tkinter as tk
    import tkinter.ttk as ttk
    from collections.abc import Callable

PANEL_WIDTH = 330
MIN_SCALE = 0.05
MAX_SCALE = 6.0
ZOOM_STEP = 1.15

_FONT_CANDIDATES = ("Microsoft YaHei UI", "Microsoft YaHei", "SimHei", "TkDefaultFont")
_TEXT_WIDGETS = frozenset({"Entry", "Text", "TEntry", "TCombobox", "TSpinbox", "Spinbox"})


def _segment_distance(px: float, py: float, x0: float, y0: float, x1: float, y1: float) -> float:
    dx, dy = float(x1 - x0), float(y1 - y0)
    length = dx * dx + dy * dy
    if length == 0:
        return math.hypot(px - x0, py - y0)
    t = max(0.0, min(1.0, ((px - x0) * dx + (py - y0) * dy) / length))
    return math.hypot(px - (x0 + t * dx), py - (y0 + t * dy))


def _bbox(points: list[tuple[int, int]] | tuple[tuple[int, int], ...]) -> tuple[int, int, int, int]:
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)


def _font(family: str, size: int, weight: str = "normal") -> tuple[str, int, str]:
    return (family, size, weight)


class RoiApp:
    """Tk window: canvas on the left, region list on the right."""

    def __init__(
        self,
        root: tk.Tk,
        frame: Frame,
        *,
        sidecar: Path,
        source: dict[str, object],
        window: Window | None = None,
        prefix: str = "node_event",
        image_path: Path | None = None,
    ) -> None:
        import tkinter as tk
        import tkinter.ttk as ttk

        self.tk = tk
        self.ttk = ttk
        self.root = root
        self.frame = frame
        self.window = window
        self.sidecar = sidecar
        self.source = source
        self.prefix = prefix
        self.image_path = image_path or Path(str(sidecar).removesuffix(".roi.json"))

        self.roiset = self._load_or_create()
        self.selected: str | None = None
        self.draft: list[tuple[int, int]] = []
        self.mode = "polygon"  # "polygon" | "rect"
        self.rect_start: tuple[int, int] | None = None
        self.cursor_image: tuple[float, float] = (0.0, 0.0)
        self.scale = fit_scale(frame.width, frame.height, 1100, 700)
        self.offset: tuple[float, float] = (0.0, 0.0)
        self._photo: object | None = None
        self._pan: tuple[int, int] | None = None
        self._resize_job: str | None = None
        self._syncing = False
        self._move: dict[str, Any] | None = None
        self._pil = self._to_pil(frame)
        self._status = tk.StringVar(value="就绪")

        root.title("图式构筑 ROI 标注器")
        root.geometry(f"{CANONICAL_WIDTH // 2 + PANEL_WIDTH}x{CANONICAL_HEIGHT // 2 + 80}")
        root.minsize(900, 600)

        default_family = self._pick_font()
        self.ui_font = _font(default_family, 10)
        self.small_font = _font(default_family, 9)

        self.canvas = tk.Canvas(root, bg="#1e1e1e", highlightthickness=0, cursor="crosshair")
        self.canvas.pack(side="left", fill="both", expand=True)
        panel = ttk.Frame(root, padding=(8, 8, 8, 8), width=PANEL_WIDTH)
        panel.pack(side="right", fill="y")
        panel.pack_propagate(False)

        self._build_panel(panel, default_family)
        self._bind_events()
        root.after(50, self._fit)
        self._refresh()

    # -- construction helpers ------------------------------------------ #

    def _pick_font(self) -> str:
        from tkinter import font as tkfont

        families = set(tkfont.families(self.root))
        for candidate in _FONT_CANDIDATES:
            if candidate in families:
                return candidate
        return "TkDefaultFont"

    def _load_or_create(self) -> RoiSet:
        if self.sidecar.exists():
            try:
                loaded = RoiSet.load(self.sidecar, default_image=str(self.image_path))
            except (ValueError, OSError) as exc:
                print(f"忽略无法读取的标注文件 {self.sidecar}: {exc}", file=sys.stderr)
            else:
                if (loaded.width, loaded.height) == (self.frame.width, self.frame.height):
                    loaded.source = {**self.source, **self._as_source(loaded.source)}
                    return loaded
                print(
                    f"标注文件尺寸 {loaded.width}x{loaded.height} 与画面 "
                    f"{self.frame.width}x{self.frame.height} 不符，已忽略",
                    file=sys.stderr,
                )
        return RoiSet(
            image=str(self.image_path),
            width=self.frame.width,
            height=self.frame.height,
            source=dict(self.source),
        )

    @staticmethod
    def _as_source(value: object) -> dict[str, object]:
        if isinstance(value, dict):
            return {str(key): item for key, item in value.items()}
        if isinstance(value, str) and value:
            return {"image": value}
        return {}

    @property
    def image_name(self) -> str:
        return self.sidecar.name.removesuffix(".roi.json")

    @staticmethod
    def _to_pil(frame: Frame) -> object:
        from PIL import Image

        if frame.pixels is None:
            raise ValueError("frame has no pixels")
        return Image.frombytes("RGB", (frame.width, frame.height), frame.pixels)

    def _build_panel(self, panel: ttk.Frame, family: str) -> None:
        tk, ttk = self.tk, self.ttk
        title = ttk.Label(panel, text="ROI 标注", font=_font(family, 13, "bold"))
        title.pack(anchor="w")
        ttk.Label(
            panel,
            text=f"{self.frame.width}x{self.frame.height} · 选择或新建形状",
            font=self.small_font,
            foreground="#666666",
        ).pack(anchor="w", pady=(0, 6))

        file_row = ttk.Frame(panel)
        file_row.pack(fill="x", pady=(0, 6))
        ttk.Button(file_row, text="导入图片…", command=self.import_image).pack(side="left", expand=True, fill="x")
        ttk.Button(file_row, text="打开文件夹", command=self._reveal_folder).pack(side="left", padx=(4, 0))
        ttk.Button(panel, text="导入父框…", command=self.import_parent_box).pack(fill="x", pady=(0, 6))

        ttk.Label(panel, text="名称（可自定义，回车重命名选中框）", font=self.ui_font).pack(anchor="w")
        self.name_var = tk.StringVar(value=self.roiset.next_name(self.prefix))
        name_row = ttk.Frame(panel)
        name_row.pack(fill="x", pady=(0, 4))
        name_entry = ttk.Entry(name_row, textvariable=self.name_var, font=self.ui_font)
        name_entry.pack(side="left", fill="x", expand=True)
        name_entry.bind(
            "<Return>",
            lambda _event: self._finish_polygon() if self.draft else self.rename_selected(),
        )
        ttk.Button(name_row, text="重命名", command=self.rename_selected).pack(side="left", padx=(4, 0))

        ttk.Label(panel, text="类型（自动编号）", font=self.ui_font).pack(anchor="w")
        self.preset_var = tk.StringVar(value=self.prefix)
        presets = [name for name, _ in NAME_PRESETS]
        combo = ttk.Combobox(
            panel, textvariable=self.preset_var, values=presets, font=self.ui_font, state="readonly"
        )
        combo.pack(fill="x", pady=(0, 2))
        combo.bind("<<ComboboxSelected>>", lambda _event: self._prefix_changed())
        self.preset_hint = ttk.Label(panel, text="", font=self.small_font, foreground="#666666")
        self.preset_hint.pack(anchor="w", pady=(0, 4))

        ttk.Label(panel, text="备注（模板用途）", font=self.ui_font).pack(anchor="w")
        self.note_var = tk.StringVar()
        ttk.Entry(panel, textvariable=self.note_var, font=self.ui_font).pack(fill="x", pady=(0, 6))

        mode_box = ttk.Frame(panel)
        mode_box.pack(fill="x", pady=(0, 6))
        self.mode_var = tk.StringVar(value="polygon")
        ttk.Radiobutton(
            mode_box,
            text="多边形",
            value="polygon",
            variable=self.mode_var,
            command=self._mode_changed,
        ).pack(side="left")
        ttk.Radiobutton(
            mode_box,
            text="矩形",
            value="rect",
            variable=self.mode_var,
            command=self._mode_changed,
        ).pack(side="left")
        self.threshold_hint = ttk.Label(panel, text="", font=self.small_font, foreground="#666666")
        self.threshold_hint.pack(anchor="w")

        self.snap_var = tk.BooleanVar(value=True)
        self.nest_var = tk.BooleanVar(value=True)
        self.export_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(panel, text="吸附到选中框（12px）", variable=self.snap_var).pack(anchor="w")
        self.move_snap_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(panel, text="拖动时吸附对齐（12px）", variable=self.move_snap_var).pack(anchor="w")
        ttk.Checkbutton(panel, text="新框自动嵌套到选中框", variable=self.nest_var).pack(anchor="w")
        ttk.Checkbutton(
            panel, text="建框即导出模板（默认关，只记 ROI 位置）", variable=self.export_var
        ).pack(anchor="w")

        tools_box = ttk.Frame(panel)
        tools_box.pack(fill="x", pady=(4, 2))
        ttk.Button(tools_box, text="复制上一个 (Ctrl+D)", command=self.duplicate_selected).pack(
            side="top", fill="x", pady=1
        )
        ttk.Button(tools_box, text="设为选中项的子级", command=self.nest_selected).pack(
            side="top", fill="x", pady=1
        )
        ttk.Button(tools_box, text="解除父子关系", command=self.unnest_selected).pack(
            side="top", fill="x", pady=1
        )

        columns = ("points", "box")
        self.tree = ttk.Treeview(panel, columns=columns, height=10, show="tree headings")
        self.tree.heading("#0", text="形状")
        self.tree.heading("points", text="点")
        self.tree.heading("box", text="包围盒")
        self.tree.column("#0", width=120, anchor="w")
        self.tree.column("points", width=40, anchor="center")
        self.tree.column("box", width=110, anchor="center")
        self.tree.pack(fill="both", expand=True, pady=(4, 6))
        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select)

        buttons = ttk.Frame(panel)
        buttons.pack(fill="x")
        for text, command in (
            ("保存", self.save),
            ("导出模板", self.export_selected),
            ("导出全部", self.export_all),
            ("删除选中", self.delete_selected),
            ("重新截图", self.recapture),
            ("适配窗口", self._fit),
        ):
            ttk.Button(buttons, text=text, command=command).pack(
                side="top", fill="x", pady=1
            )

        status = ttk.Label(
            panel, textvariable=self._status, font=self.small_font, foreground="#333333", wraplength=300
        )
        status.pack(side="bottom", anchor="w", pady=(6, 0))
        self._prefix_changed()
        self._mode_changed()

    # -- coordinate helpers --------------------------------------------- #

    def _canvas_xy(self, ix: float, iy: float) -> tuple[float, float]:
        return (ix * self.scale + self.offset[0], iy * self.scale + self.offset[1])

    def _image_xy(self, cx: float, cy: float) -> tuple[float, float]:
        return view_to_image(cx, cy, self.scale, self.offset)

    def _fit(self) -> None:
        width = max(1, self.canvas.winfo_width() or 1100)
        height = max(1, self.canvas.winfo_height() or 700)
        self.scale = fit_scale(self.frame.width, self.frame.height, width, height)
        self.offset = (
            (width - self.frame.width * self.scale) / 2,
            (height - self.frame.height * self.scale) / 2,
        )
        self._refresh()

    def _zoom(self, factor: float, cx: float, cy: float) -> None:
        ix, iy = self._image_xy(cx, cy)
        self.scale = max(MIN_SCALE, min(MAX_SCALE, self.scale * factor))
        self.offset = (cx - ix * self.scale, cy - iy * self.scale)
        self._refresh()

    # -- drawing -------------------------------------------------------- #

    def _refresh(self) -> None:
        from PIL import ImageTk

        self.canvas.delete("all")
        target_w = max(1, int(self.frame.width * self.scale))
        target_h = max(1, int(self.frame.height * self.scale))
        resized = self._pil.resize(  # type: ignore[attr-defined]
            (target_w, target_h), self._resample()
        )
        self._photo = ImageTk.PhotoImage(resized)
        self.canvas.create_image(self.offset[0], self.offset[1], image=self._photo, anchor="nw")
        self.canvas.configure(scrollregion=(0, 0, target_w + 2, target_h + 2))
        for region in self.roiset.regions:
            self._draw_region(region)
        self._draw_draft()
        self._update_status()

    def _resample(self) -> object:
        from PIL import Image

        return Image.Resampling.LANCZOS if self.scale < 1 else Image.Resampling.NEAREST

    def _draw_region(self, region: Region) -> None:
        coords: list[float] = []
        for x, y in region.points:
            coords.extend(self._canvas_xy(x, y))
        selected = region.name == self.selected
        color = "#ffb400" if selected else "#4da3ff"
        width = 3 if selected else 2
        if len(coords) >= 4:
            self.canvas.create_polygon(
                *coords, outline=color, width=width, fill="", joinstyle="round"
            )
        for index in range(0, len(coords), 2):
            cx, cy = coords[index], coords[index + 1]
            self.canvas.create_oval(
                cx - 3, cy - 3, cx + 3, cy + 3, outline=color, width=1, fill="#ffffff"
            )
        x, y, _w, _h = region.bbox
        lx, ly = self._canvas_xy(x, y)
        label = region.name
        text_id = self.canvas.create_text(
            lx + 3, ly - 9, text=label, anchor="w", fill="#ffffff", font=_font("Consolas", 9)
        )
        bounds = self.canvas.bbox(text_id)
        if bounds is not None:
            self.canvas.create_rectangle(
                bounds[0] - 2, bounds[1] - 1, bounds[2] + 2, bounds[3] + 1,
                outline="", fill="#000000",
            )
            self.canvas.tag_raise(text_id)

    def _draw_draft(self) -> None:
        self.canvas.delete("draft")
        if not self.draft:
            return
        coords: list[float] = []
        for x, y in self.draft:
            coords.extend(self._canvas_xy(x, y))
        cx, cy = self._canvas_xy(*self.cursor_image)
        coords.extend((cx, cy))
        if len(coords) >= 4:
            self.canvas.create_line(*coords, fill="#38d66b", width=2, tags=("draft",))
        for index in range(0, len(coords) - 2, 2):
            x0, y0 = coords[index], coords[index + 1]
            self.canvas.create_oval(
                x0 - 4, y0 - 4, x0 + 4, y0 + 4,
                outline="#38d66b", width=2, fill="#ffffff", tags=("draft",),
            )

    def _update_status(self) -> None:
        mode = "矩形" if self.mode == "rect" else "多边形"
        self._status.set(
            f"图像坐标 ({self.cursor_image[0]:.0f}, {self.cursor_image[1]:.0f}) · "
            f"缩放 {self.scale * 100:.0f}% · {mode} · 形状 {len(self.roiset.regions)} 个 · "
            f"{self.sidecar.name}"
        )

    # -- events --------------------------------------------------------- #

    def _bind_events(self) -> None:
        canvas = self.canvas
        canvas.bind("<Button-1>", self._on_left_click)
        canvas.bind("<Double-Button-1>", lambda _event: self._finish_polygon())
        canvas.bind("<ButtonPress-2>", self._on_pan_start)
        canvas.bind("<B2-Motion>", self._on_pan_move)
        canvas.bind("<Shift-ButtonPress-1>", self._on_pan_start)
        canvas.bind("<Shift-B1-Motion>", self._on_pan_move)
        canvas.bind("<Button-3>", self._on_right_click)
        canvas.bind("<Motion>", self._on_motion)
        canvas.bind("<MouseWheel>", self._on_wheel)
        canvas.bind("<Configure>", lambda _event: self._on_configure())
        self.root.bind("<Escape>", lambda _event: self._cancel_move() if self._move else self._cancel_draft())
        self.root.bind("<Control-s>", lambda _event: self.save())
        self.root.bind("<Return>", self._guard(lambda _event: self._finish_polygon()))
        self.root.bind("<space>", self._guard(lambda _event: self._finish_polygon()))
        self.root.bind("<BackSpace>", self._guard(lambda _event: self._undo_vertex()))
        self.root.bind("<Delete>", self._guard(lambda _event: self.delete_selected()))
        self.root.bind("<Control-z>", self._guard(lambda _event: self._undo_region()))
        self.root.bind("<Control-d>", self._guard(lambda _event: self.duplicate_selected()))
        self.root.bind("f", self._guard(lambda _event: self._fit()))
        self.root.bind("r", self._guard(lambda _event: self.recapture()))
        self.root.bind("t", self._guard(lambda _event: self.export_selected()))

    def _guard(self, handler: Callable[[Any], object]) -> Callable[[Any], object]:
        """Ignore shortcuts while a text field has focus."""

        def wrapped(event: Any) -> object:
            focus = self.root.focus_get()
            if focus is not None and str(focus.winfo_class()) in _TEXT_WIDGETS:
                return None
            return handler(event)

        return wrapped

    def _on_configure(self) -> None:
        # Redraw at the new size; keep the current scale if the user zoomed.
        if self._resize_job is not None:
            with contextlib.suppress(ValueError):
                self.root.after_cancel(self._resize_job)
        self._resize_job = self.root.after(80, self._refresh)

    def _on_motion(self, event: tk.Event[tk.Widget]) -> None:
        ix, iy = self._image_xy(event.x, event.y)
        self.cursor_image = (ix, iy)
        self._draw_draft()
        self._update_status()
        if self.draft or self.rect_start is not None or self._move is not None:
            return
        self.canvas.configure(cursor="fleur" if self._border_hit(ix, iy) is not None else "tcross")

    def _on_wheel(self, event: tk.Event[tk.Widget]) -> None:
        steps = 1 if event.delta > 0 else -1
        self._zoom(ZOOM_STEP**steps, event.x, event.y)

    def _on_left_click(self, event: tk.Event[tk.Widget]) -> None:
        self.canvas.focus_set()
        ix, iy = self._image_xy(event.x, event.y)
        if not self.draft and self.rect_start is None:
            hit = self._border_hit(ix, iy)
            if hit is not None:
                self._begin_move(hit, ix, iy)
                return
        if self.mode == "rect":
            ix, iy = self._image_xy(event.x, event.y)
            self.rect_start = (int(ix), int(iy))
            self.draft = []
            self.canvas.bind("<B1-Motion>", self._on_rect_drag)
            self.canvas.bind("<ButtonRelease-1>", self._on_rect_release)
            return
        point = self._clamped(event.x, event.y)
        self.draft.append(point)
        self._draw_draft()
        self._update_status()

    def _on_rect_drag(self, event: tk.Event[tk.Widget]) -> None:
        if self.rect_start is None:
            return
        ix, iy = self._image_xy(event.x, event.y)
        x0, y0 = self.rect_start
        x1, y1 = int(ix), int(iy)
        self.draft = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        self._draw_draft()

    def _on_rect_release(self, event: tk.Event[tk.Widget]) -> None:
        self.canvas.unbind("<B1-Motion>")
        self.canvas.unbind("<ButtonRelease-1>")
        self.rect_start = None
        self._finish_polygon()

    def _border_hit(self, ix: float, iy: float) -> Region | None:
        tolerance = max(3.0, 6.0 / max(self.scale, 1e-6))
        for region in reversed(self.roiset.regions):
            points = region.points
            for (x0, y0), (x1, y1) in zip(points, (*points[1:], points[0]), strict=True):
                if _segment_distance(ix, iy, x0, y0, x1, y1) <= tolerance:
                    return region
        return None

    def _begin_move(self, region: Region, ix: float, iy: float) -> None:
        moved = [region, *descendants(self.roiset, region.name)]
        self.selected = region.name
        self.name_var.set(region.name)
        self.note_var.set(region.note)
        self._move = {
            "start": (ix, iy),
            "names": [item.name for item in moved],
            "points": {item.name: tuple(item.points) for item in moved},
            "dx": 0.0,
            "dy": 0.0,
        }
        self.canvas.bind("<B1-Motion>", self._on_move_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_move_release)
        self.canvas.configure(cursor="fleur")
        self._refresh()
        self._message(f"拖动 {region.name}（及其子框 {len(moved) - 1} 个）；Esc 取消")

    def _on_move_drag(self, event: tk.Event[tk.Widget]) -> None:
        if self._move is None:
            return
        ix, iy = self._image_xy(event.x, event.y)
        sx, sy = self._move["start"]
        self._move_by(ix - sx, iy - sy)

    def _move_by(self, dx: float, dy: float) -> None:
        if self._move is None:
            return
        if self.move_snap_var.get():
            dx, dy = snap_translation(self.roiset, str(self.selected), dx, dy, tolerance=12)
        dx, dy = round(dx), round(dy)
        self._move["dx"], self._move["dy"] = dx, dy
        for name in self._move["names"]:
            region = self.roiset.get(name)
            if region is None:
                continue
            origin = self._move["points"].get(name)
            if origin is None:
                continue
            region.points = tuple((x + dx, y + dy) for x, y in origin)
        self._refresh()

    def _on_move_release(self, event: tk.Event[tk.Widget]) -> None:
        self._end_move()

    def _end_move(self) -> None:
        if self._move is None:
            return
        dx, dy = self._move["dx"], self._move["dy"]
        names = list(self._move["names"])
        self._move = None
        self.canvas.unbind("<B1-Motion>")
        self.canvas.unbind("<ButtonRelease-1>")
        self.canvas.configure(cursor="")
        if dx or dy:
            try:
                export_templates(self.roiset, self.frame, sidecar=self.sidecar, names=names)
            except (ValueError, OSError) as exc:
                self._message(f"已移动，但模板导出失败：{exc}")
            self.save()
            self._message(f"已移动 {len(names)} 个框：dx={dx:+.0f}, dy={dy:+.0f}")
        self._refresh_list()
        self._refresh()

    def _cancel_move(self) -> None:
        if self._move is None:
            return
        for name, origin in self._move["points"].items():
            region = self.roiset.get(name)
            if region is not None:
                region.points = origin
        self._move = None
        self.canvas.unbind("<B1-Motion>")
        self.canvas.unbind("<ButtonRelease-1>")
        self.canvas.configure(cursor="")
        self._refresh()
        self._message("已取消拖动")

    def _on_pan_start(self, event: tk.Event[tk.Widget]) -> None:
        self._pan = (event.x, event.y)

    def _on_pan_move(self, event: tk.Event[tk.Widget]) -> None:
        if self._pan is None:
            return
        dx = event.x - self._pan[0]
        dy = event.y - self._pan[1]
        self._pan = (event.x, event.y)
        self.offset = (self.offset[0] + dx, self.offset[1] + dy)
        self._refresh()

    def _on_right_click(self, event: tk.Event[tk.Widget]) -> None:
        if self.draft:
            self._cancel_draft()
            return
        ix, iy = self._image_xy(event.x, event.y)
        region = self.roiset.region_at(ix, iy)
        if region is None:
            return
        self.selected = region.name
        self.name_var.set(region.name)
        self.note_var.set(region.note)
        self._refresh()
        self._message(f"已选中 {region.name}；再点“删除选中”或按 Delete 删除")

    def _clamped(self, cx: float, cy: float) -> tuple[int, int]:
        ix, iy = self._image_xy(cx, cy)
        return (
            max(0, min(self.frame.width - 1, round(ix))),
            max(0, min(self.frame.height - 1, round(iy))),
        )

    # -- commands ------------------------------------------------------- #

    def _message(self, text: str) -> None:
        self._status.set(text)
        print(text, flush=True)

    def _prefix_changed(self) -> None:
        self.prefix = self.preset_var.get()
        hint = dict(NAME_PRESETS).get(self.prefix, "")
        self.preset_hint.configure(text=hint)
        if not self.name_var.get() or self.name_var.get().startswith(
            tuple(f"{name}_" for name, _ in NAME_PRESETS)
        ):
            self.name_var.set(self.roiset.next_name(self.prefix))

    def _mode_changed(self) -> None:
        self.mode = self.mode_var.get()
        self._cancel_draft()
        self.threshold_hint.configure(
            text="左键拖拽画矩形，松开即完成" if self.mode == "rect" else "依次左键点顶点，双击/回车闭合"
        )
        self._update_status()

    def _finish_polygon(self) -> None:
        points = list(self.draft)
        self.rect_start = None
        self.canvas.unbind("<B1-Motion>")
        self.canvas.unbind("<ButtonRelease-1>")
        if len(points) < 3:
            self._cancel_draft()
            return
        # Drop an accidental final duplicate from the double click.
        if len(points) >= 4 and points[-1] == points[-2]:
            points.pop()
        name = self.name_var.get().strip() or self.roiset.next_name(self.prefix)
        if self.roiset.get(name) is not None:
            name = self.roiset.next_name(name)
        parent_name = ""
        anchor = self.roiset.get(self.selected) if self.selected else None
        if anchor is not None and len(points) >= 3:
            if self.snap_var.get():
                if len(points) == 4:
                    points = list(snap(tuple(points), anchor.bbox, tolerance=12))
                else:
                    points = list(snap_points(tuple(points), anchor.bbox, tolerance=12))
            if self.nest_var.get() and box_inside(_bbox(points), anchor.bbox, margin=2):
                parent_name = anchor.name
        try:
            region = Region(
                name=name,
                points=tuple(points),
                note=self.note_var.get().strip(),
                parent=parent_name,
            )
            self.roiset.add(region)
        except ValueError as exc:
            self._message(f"未创建形状：{exc}")
            self.draft = []
            return
        self.draft = []
        self.selected = region.name
        if self.export_var.get():
            self._auto_export(region)
        self.save()
        self.name_var.set(self.roiset.next_name(self.prefix))
        self.note_var.set("")
        self._refresh_list()
        self._refresh()
        self._message(f"已创建 {region.name} · bbox={region.bbox}")

    def _auto_export(self, region: Region) -> None:
        try:
            path = export_template(self.frame, region, template_dir(self.sidecar), sidecar=self.sidecar)
        except (ValueError, OSError) as exc:
            self._message(f"形状已保存，但模板导出失败：{exc}")
            return
        print(f"模板 -> {path}", flush=True)

    def _cancel_draft(self) -> None:
        self.draft = []
        self.rect_start = None
        self.canvas.unbind("<B1-Motion>")
        self.canvas.unbind("<ButtonRelease-1>")
        self._refresh()

    def _undo_vertex(self) -> None:
        if self.draft:
            self.draft.pop()
            self._draw_draft()
            self._update_status()

    def _undo_region(self) -> None:
        if not self.roiset.regions:
            return
        region = self.roiset.regions.pop()
        self.selected = None
        self.save()
        self._refresh_list()
        self._refresh()
        self._message(f"已撤销 {region.name}")

    def _on_tree_select(self, _event: object) -> None:
        if self._syncing:
            return
        selection = self.tree.selection()
        if not selection:
            return
        name = str(selection[0])
        region = self.roiset.get(name)
        if region is None:
            return
        self.selected = name
        self.name_var.set(region.name)
        self.note_var.set(region.note)
        self._refresh()

    def _refresh_list(self) -> None:
        self._syncing = True
        self.tree.delete(*self.tree.get_children())
        for level, region in tree(self.roiset):
            x, y, w, h = region.bbox
            parent_iid = region.parent if region.parent and self.roiset.get(region.parent) else ""
            prefix = "  " * level + ("└ " if level else "")
            self.tree.insert(
                parent_iid,
                "end",
                iid=region.name,
                text=prefix + region.name,
                values=(len(region.points), f"{x},{y} {w}x{h}"),
                open=True,
            )
        if self.selected and self.roiset.get(self.selected) is not None:
            self.tree.selection_set(self.selected)
        self._syncing = False

    def rename_selected(self) -> None:
        if self.selected is None:
            self._message("先选中一个形状，再改名字")
            return
        old = self.selected
        if self.roiset.get(old) is None:
            self._message(f"形状 {old} 已不存在")
            return
        new = _slug(self.name_var.get())
        if not new:
            self._message("名字不能为空")
            return
        if new == old:
            self._message(f"名字没变：{old}")
            return
        if self.roiset.get(new) is not None:
            new = self.roiset.next_name(new)
        children = [region for region in self.roiset.regions if region.parent == old]
        try:
            self.roiset.rename(old, new)
        except (KeyError, ValueError) as exc:
            self._message(f"重命名失败：{exc}")
            return
        for child in children:
            child.parent = new
        self._rename_templates(old, new)
        self.selected = new
        self.name_var.set(new)
        self.save()
        self._refresh_list()
        self._refresh()
        self._message(f"已重命名 {old} → {new}")

    def _rename_templates(self, old: str, new: str) -> None:
        directory = template_dir(self.sidecar)
        for suffix in (".mask.png", ".json", ".png"):
            source = directory / f"{old}{suffix}"
            if not source.exists():
                continue
            target = directory / f"{new}{suffix}"
            if target.exists():
                continue
            try:
                source.rename(target)
            except OSError as exc:
                self._message(f"模板改名失败 {source.name}：{exc}")
                return

    def delete_selected(self) -> None:
        if self.selected is None:
            self._message("先选中一个形状")
            return
        name = self.selected
        for child in [r for r in self.roiset.regions if r.parent == name]:
            child.parent = ""
        self.roiset.remove(name)
        self.selected = None
        self.save()
        self._refresh_list()
        self._refresh()
        self._message(f"已删除 {name}")

    def save(self) -> None:
        try:
            path = self.roiset.save(self.sidecar)
        except OSError as exc:
            self._message(f"保存失败：{exc}")
            return
        try:
            registry = ParentBoxRegistry.load(registry_path(self.sidecar))
            count = sync_registry(
                registry,
                self.roiset.regions,
                image=self.image_name,
                width=self.frame.width,
                height=self.frame.height,
            )
            registry.save()
            children = ChildBoxRegistry.load(child_registry_path(self.sidecar))
            child_count = sync_children(children, self.roiset.regions)
            children.save()
        except (RegistryError, OSError) as exc:
            self._message(f"已保存 {path}，但框索引失败：{exc}")
            return
        self._message(
            f"已保存 {path} · 父框 {count} 个 / 子框 {child_count} 个 → "
            f"{registry.path.name} + {children.path.name}"
        )

    def import_parent_box(self) -> None:
        try:
            paths = discover_registries(self.sidecar.parent)
            registry = load_merged_registry(paths, base=registry_path(self.sidecar))
        except RegistryError as exc:
            self._message(f"读取父框索引失败：{exc}")
            return
        if not registry.boxes:
            self._message("父框索引还是空的：先保存过一个父框再来导入")
            return
        chosen = self._pick_parent_dialog(registry)
        if chosen is None:
            return
        parent, with_children = chosen
        children: list[ChildBox] = []
        if with_children:
            source = Path(parent.source) if parent.source else self.sidecar
            try:
                children = ChildBoxRegistry.load(child_registry_path(source)).for_parent(parent.name)
            except RegistryError as exc:
                self._message(f"读取子框索引失败：{exc}")
                children = []
        regions = imported_regions(
            parent,
            children,
            target_width=self.frame.width,
            target_height=self.frame.height,
            with_children=with_children,
        )
        rename: dict[str, str] = {}
        for region in regions:
            if region.name in rename:
                region.name = rename[region.name]
            elif self.roiset.get(region.name) is not None:
                rename[region.name] = self.roiset.next_name(region.name)
                region.name = rename[region.name]
        for region in regions:
            if region.parent:
                region.parent = rename.get(region.parent, region.parent)
        for region in regions:
            self.roiset.add(region)
        self.selected = regions[0].name
        self._auto_export(regions[0])
        self.save()
        self._refresh_list()
        self._refresh()
        self._message(f"已导入父框 {regions[0].name}（子框 {len(regions) - 1 if with_children else 0} 个）")

    def _pick_parent_dialog(self, registry: ParentBoxRegistry) -> tuple[ParentBox, bool] | None:
        tk, ttk = self.tk, self.ttk
        dialog = tk.Toplevel(self.root)
        dialog.title("导入父框")
        dialog.transient(self.root)
        dialog.grab_set()
        ttk.Label(dialog, text="选择要导入的父框（来自任意图片）", font=self.ui_font).pack(
            anchor="w", padx=8, pady=(8, 4)
        )
        listbox = tk.Listbox(dialog, width=52, height=12, font=self.small_font)
        listbox.pack(fill="both", expand=True, padx=8)
        for box in registry.boxes:
            listbox.insert("end", f"{box.name}   {box.box[2]}x{box.box[3]}   {box.image or '-'}")
        if registry.boxes:
            listbox.selection_set(0)
        with_children = tk.BooleanVar(value=True)
        ttk.Checkbutton(dialog, text="连同子框一起导入", variable=with_children).pack(anchor="w", padx=8, pady=4)
        result: dict[str, object] = {}

        def confirm() -> None:
            selection = listbox.curselection()
            if not selection:
                return
            result["box"] = registry.boxes[selection[0]]
            result["children"] = bool(with_children.get())
            dialog.destroy()

        row = ttk.Frame(dialog)
        row.pack(fill="x", padx=8, pady=(0, 8))
        ttk.Button(row, text="取消", command=dialog.destroy).pack(side="right")
        ttk.Button(row, text="导入", command=confirm).pack(side="right", padx=(0, 4))
        listbox.bind("<Double-Button-1>", lambda _event: confirm())
        dialog.wait_window()
        chosen = result.get("box")
        if not isinstance(chosen, ParentBox):
            return None
        return chosen, bool(result.get("children", True))

    def _reveal_folder(self) -> None:
        import subprocess

        folder = self.sidecar.parent
        try:
            subprocess.Popen(["explorer", str(folder)])
        except OSError as exc:
            self._message(f"无法打开文件夹：{exc}")

    def import_image(self, path: str | Path | None = None) -> None:
        if path is None:
            from tkinter import filedialog

            selected = filedialog.askopenfilename(
                title="导入截图",
                filetypes=[("图片", "*.png *.jpg *.jpeg *.bmp *.webp"), ("所有文件", "*.*")],
            )
            if not selected:
                return
            path = Path(selected)
        target = Path(path)
        try:
            frame = image_from_file(target)
        except (OSError, ValueError) as exc:
            self._message(f"导入失败：{exc}")
            return
        if frame.pixels is None:
            self._message(f"导入失败：{target}")
            return
        self.frame = frame
        self.image_path = target
        self.sidecar = workspace_sidecar(target)
        self.source = {"kind": "image", "path": str(target.resolve())}
        self.roiset = self._load_or_create()
        self.selected = None
        self._pil = self._to_pil(frame)
        self._refresh_list()
        self._fit()
        self._message(f"已导入 {target.name} · {frame.width}x{frame.height} · 标注 {self.sidecar.name}")

    def export_selected(self) -> None:
        if self.selected is None:
            self._message("先选中一个形状再导出模板")
            return
        region = self.roiset.get(self.selected)
        if region is None:
            return
        try:
            path = export_template(self.frame, region, template_dir(self.sidecar), sidecar=self.sidecar)
        except (ValueError, OSError) as exc:
            self._message(f"导出失败：{exc}")
            return
        self.save()
        self._message(f"已导出 {path}")

    def export_all(self) -> None:
        try:
            paths = export_templates(self.roiset, self.frame, sidecar=self.sidecar)
        except (ValueError, OSError) as exc:
            self._message(f"导出失败：{exc}")
            return
        self.save()
        self._refresh_list()
        self._message(f"已导出 {len(paths)} 个模板到 {template_dir(self.sidecar)}")

    def recapture(self) -> None:
        if self.window is None:
            self._message("当前是图片模式，无法重新截图；请用 --window 启动")
            return
        try:
            frame = self.window.grab()
        except Exception as exc:
            self._message(f"截图失败：{exc}")
            return
        if not frame.ok:
            self._message(f"截图失败：{frame.error}")
            return
        if (frame.width, frame.height) != (self.frame.width, self.frame.height):
            from tkinter import messagebox

            if not messagebox.askyesno(
                "画面尺寸变化",
                f"新截图 {frame.width}x{frame.height} 与旧图 "
                f"{self.frame.width}x{self.frame.height} 不一致，旧形状将被清空。继续吗？",
            ):
                return
            self.roiset.regions.clear()
            self.roiset.width, self.roiset.height = frame.width, frame.height
        self.frame = frame
        self._pil = self._to_pil(frame)
        self._refresh_list()
        self._fit()
        self._message("已重新截图（记得重新保存）")

    def duplicate_selected(self) -> None:
        if self.selected is None:
            self._message("先选中一个形状再复制")
            return
        try:
            copy = duplicate(self.roiset, self.selected)
        except (KeyError, ValueError) as exc:
            self._message(f"复制失败：{exc}")
            return
        self.selected = copy.name
        self._auto_export(copy)
        self.save()
        self._refresh_list()
        self._refresh()
        self._message(f"已复制 {copy.name} · bbox={copy.bbox}")

    def nest_selected(self) -> None:
        if self.selected is None:
            self._message("先选中一个形状")
            return
        target = self.selected
        anchor = self.roiset.get(target)
        if anchor is None:
            return
        children = [
            r
            for r in self.roiset.regions
            if r.name != target and box_inside(r.bbox, anchor.bbox, margin=2)
        ]
        if not children:
            self._message("没有落在选中框内的其他形状")
            return
        for region in children:
            region.parent = target
        self.save()
        self._refresh_list()
        self._message(f"{len(children)} 个形状已嵌套到 {target}")

    def unnest_selected(self) -> None:
        if self.selected is None:
            self._message("先选中一个形状")
            return
        region = self.roiset.get(self.selected)
        if region is None:
            return
        region.parent = ""
        self.save()
        self._refresh_list()
        self._message(f"{region.name} 已脱离父级")

    # -- lifecycle ------------------------------------------------------ #

    def run(self) -> None:
        self.root.mainloop()


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="schemacraft-roi",
        description="图式构筑 ROI 标注器：在游戏窗口/截图上点选形状，自动生成模板与 JSON",
    )
    parser.add_argument("--window", default=DEFAULT_TITLE, help="窗口标题，默认 LimbusCompany")
    parser.add_argument("--class-name", default=DEFAULT_CLASS, help="窗口类名，默认 UnityWndClass")
    parser.add_argument("--exe", default=None, help="进程名，如 LimbusCompany.exe")
    parser.add_argument("--backend", default="auto", choices=("auto", "print", "desktop"))
    parser.add_argument("--image", default=None, help="用已有截图启动")
    parser.add_argument("--sidecar", default=None, help="JSON 位置，默认 <image>.roi.json")
    parser.add_argument("--shots-dir", default="shots", help="窗口模式下截图的保存目录")
    parser.add_argument("--prefix", default="node_event", help="新形状的默认名称前缀")
    parser.add_argument("--check", action="store_true", help="只检查 tkinter/PIL 环境")
    return parser.parse_args(argv)


def _load_image_frame(path: Path) -> Frame:
    frame = image_from_file(path)
    if frame.pixels is None:
        raise SystemExit(f"无法读取图片：{path}")
    return frame


def _ask_image_file() -> Path | None:
    """Ask for a screenshot when no game window is available."""

    try:
        import tkinter as tk
        from tkinter import filedialog
    except ImportError:
        return None
    root = tk.Tk()
    root.withdraw()
    try:
        selected = filedialog.askopenfilename(
            title="选择一张截图（游戏不在线也可以）",
            filetypes=[("图片", "*.png *.jpg *.jpeg *.bmp *.webp"), ("所有文件", "*.*")],
        )
    finally:
        root.destroy()
    return Path(selected) if selected else None


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    try:
        import tkinter  # noqa: F401 - availability check

        from PIL import Image  # noqa: F401 - availability check
    except ImportError as exc:
        print(f"ROI 工具需要 tkinter 与 Pillow：{exc}", file=sys.stderr)
        print('安装：pip install -e ".[capture]"', file=sys.stderr)
        return 2
    if args.check:
        print("ok: tkinter/PIL 可用")
        return 0

    enable_dpi_awareness()
    window: Window | None = None
    source: dict[str, object]
    fallback_image: str | None = None
    if not args.image:
        try:
            Window.find(args.window, args.class_name, args.exe, backend=args.backend)
        except Exception as exc:
            print(f"未找到游戏窗口（{exc}），改为打开截图…", file=sys.stderr)
            picked = _ask_image_file()
            if picked is None:
                print("未选择截图，退出", file=sys.stderr)
                return 2
            fallback_image = str(picked)
    if args.image or fallback_image:
        image_path = Path(str(args.image or fallback_image))
        frame = _load_image_frame(image_path)
        source = {"kind": "image", "path": str(image_path.resolve())}
        sidecar = Path(args.sidecar) if args.sidecar else workspace_sidecar(image_path)
    else:
        window = Window.find(args.window, args.class_name, args.exe, backend=args.backend)
        info = window.info
        print(
            f"窗口 {info.title!r} client={info.client_width}x{info.client_height} "
            f"dpi_scale={info.dpi_scale:.2f} backend={args.backend}",
            flush=True,
        )
        off = (
            abs(info.client_width - CANONICAL_WIDTH) + abs(info.client_height - CANONICAL_HEIGHT)
        )
        if off > 8:
            print(
                f"提示：画面不是 {CANONICAL_WIDTH}x{CANONICAL_HEIGHT}（当前 "
                f"{info.client_width}x{info.client_height}），模板坐标将与规范分辨率不一致；"
                "建议把游戏设为窗口化 2560x1440。",
                file=sys.stderr,
            )
        frame = window.grab()
        if not frame.ok:
            print(f"截图失败：{frame.error}", file=sys.stderr)
            return 2
        shots = Path(args.shots_dir)
        shots.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        workspace = shots / stamp
        workspace.mkdir(parents=True, exist_ok=True)
        image_path = workspace / f"{stamp}.png"
        frame.save(image_path)
        print(f"截图 -> {image_path}", flush=True)
        sidecar = Path(args.sidecar) if args.sidecar else workspace_sidecar(image_path)
        source = {
            "kind": "window",
            "title": info.title,
            "class": info.class_name,
            "client": [info.client_width, info.client_height],
            "dpi_scale": info.dpi_scale,
            "captured_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        }

    sidecar.parent.mkdir(parents=True, exist_ok=True)
    print(f"工作目录 -> {sidecar.parent}", flush=True)

    import tkinter as tk

    root = tk.Tk()
    app = RoiApp(
        root,
        frame,
        sidecar=sidecar,
        source=source,
        window=window,
        prefix=args.prefix,
        image_path=image_path,
    )
    app._refresh_list()
    app.run()
    return 0


if __name__ == "__main__":  # pragma: no cover - manual entry point
    raise SystemExit(main())
