"""高级设置页：卡包权重策略（人格权重 0-9 + 同权重排序、E.G.O 排序）。

由 ``app_gui.AppWindow`` 嵌入，点“高级设置”时整页替换基础设置+日志。
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from functools import partial
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any

from schemacraft_assistant.app.options import (
    default_ego_order,
    default_identity_order,
    load_choices,
    load_egos,
)
from schemacraft_assistant.app.strategy import (
    FACTION_PACKS,
    PARTS,
    STANDARD,
    STATUS_PACKS,
    WEIGHT_MAX,
    PackWeights,
    StrategyError,
    apply_part,
    is_builtin,
    list_strategies,
    load_base_weights,
    load_profiles,
    pack_order,
    read_part,
    save_part,
    strategy_dir,
)
from schemacraft_assistant.tools import app_theme

LABELS = {"identities": "人格", "egos": "E.G.O", "packs": "卡包与残片"}
ROW_H = 28
HEADER_H = 26


class WeightTable(ttk.Frame):
    """Canvas 自绘表格：人格表带权重 +/- 和拖动，E.G.O 表带勾选优先和拖动。"""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        kind: str,
        on_change: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.kind = kind
        self._header = tk.Canvas(self, highlightthickness=0, height=HEADER_H)
        self._header.pack(side="top", fill="x")
        self._on_change = on_change
        self._canvas = tk.Canvas(self, highlightthickness=0, height=260)
        scroll = ttk.Scrollbar(self, orient="vertical", command=self._canvas.yview)
        self._canvas.configure(yscrollcommand=scroll.set)
        self._canvas.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        self._canvas.bind("<<PaletteChanged>>", lambda _e: self._redraw())
        self._canvas.bind("<Configure>", lambda _e: self._redraw())
        self._canvas.bind("<MouseWheel>", self._on_wheel)
        self._canvas.bind("<ButtonPress-1>", self._on_press)
        self._canvas.bind("<B1-Motion>", self._on_motion)
        self._canvas.bind("<ButtonRelease-1>", self._on_release)
        self._rows: list[dict[str, Any]] = []
        self._drag: int | None = None
        self._hover: int | None = None
        self._scroll_job: str | None = None

    # ---------- 数据 ----------
    def set_rows(self, rows: list[dict[str, Any]]) -> None:
        if self._scroll_job:
            self.after_cancel(self._scroll_job)
            self._scroll_job = None
        self._drag = self._hover = None
        self._rows = rows
        self._redraw()

    # ---------- 绘制 ----------
    def _columns(self) -> dict[str, int]:
        width = max(self._canvas.winfo_width(), 780)
        if self.kind == "pack":
            return {"rank": 12, "name": int(width * .15), "rarity": int(width * .56), "drag": int(width * .89)}
        if self.kind == "identity":
            return {
                "name": 8,
                "rarity": int(width * 0.56),
                "cost": int(width * 0.64),
                "minus": int(width * 0.72),
                "weight": int(width * 0.775),
                "plus": int(width * 0.82),
                "drag": int(width * 0.89),
            }
        return {
            "name": 8,
            "rarity": int(width * 0.56),
            "priority": int(width * 0.64),
            "drag": int(width * 0.89),
        }

    def _redraw(self) -> None:
        canvas = self._canvas
        colors = app_theme.palette(self)
        canvas.configure(background=colors.field)
        canvas.delete("all")
        col = self._columns()
        width = max(canvas.winfo_width(), 780)
        header = self._header
        header.delete("all")
        header.configure(background=colors.header)
        font = ("Microsoft YaHei UI", 9)
        bold = ("Microsoft YaHei UI", 9, "bold")
        titles = {
            "identity": {"name": "罪人 + 人格", "rarity": "稀有度", "cost": "cost", "weight": "权重"},
            "ego": {"name": "罪人 + E.G.O", "rarity": "等级", "priority": "优先选取"},
            "pack": {"rank": "顺序", "name": "卡包", "rarity": "类型"},
        }[self.kind]
        if not self.readonly:
            titles["drag"] = "拖动排序"
        for key, title in titles.items():
            header.create_text(col[key], HEADER_H // 2, text=title, fill=colors.text, font=bold,
                               anchor="center" if key in {"weight", "priority"} else "w")
        canvas.configure(scrollregion=(0, 0, width, max(ROW_H * len(self._rows), 1)))
        for index, row in enumerate(self._rows):
            y0 = index * ROW_H
            y1 = y0 + ROW_H
            if self._drag == index:
                bg = colors.selected
            elif index % 2:
                bg = colors.alt
            else:
                bg = colors.field
            canvas.create_rectangle(0, y0, width, y1, fill=bg, outline="")
            mid = (y0 + y1) // 2
            canvas.create_text(col["name"], mid, text=str(row["label"]), anchor="w", fill=colors.text, font=font)
            canvas.create_text(
                col["rarity"],
                mid,
                text=str(row["rarity_text"]),
                anchor="w",
                fill=colors.text,
                font=font,
            )
            if self.kind == "identity":
                canvas.create_text(col["cost"], mid, text=str(row["cost"]), anchor="w", fill=colors.text, font=font)
                if row.get("pinned"):
                    canvas.create_text(col["weight"], mid, text=str(WEIGHT_MAX), fill=colors.weight, font=bold)
                    canvas.create_text(col["drag"], mid, text="置顶", anchor="w", fill=colors.link, font=bold)
                    continue
                if self.readonly:
                    canvas.create_text(col["weight"], mid, text=str(row["weight"]), fill=colors.weight, font=bold)
                    continue
                canvas.create_rectangle(
                    col["minus"] - 12, mid - 10, col["minus"] + 12, mid + 10, outline=colors.border, fill=colors.header
                )
                canvas.create_text(col["minus"], mid, text="-", fill=colors.text, font=bold)
                canvas.create_text(
                    col["weight"], mid, text=str(row["weight"]), anchor="center", fill=colors.weight, font=bold
                )
                canvas.create_rectangle(
                    col["plus"] - 12, mid - 10, col["plus"] + 12, mid + 10, outline=colors.border, fill=colors.header
                )
                canvas.create_text(col["plus"], mid, text="+", fill=colors.text, font=bold)
            elif self.kind == "pack":
                canvas.create_text(col["rank"], mid, text=str(index+1), anchor="w", fill=colors.weight, font=bold)
            else:
                checked = bool(row.get("priority"))
                bx = col["priority"]
                canvas.create_oval(
                    bx - 8,
                    mid - 8,
                    bx + 8,
                    mid + 8,
                    outline=colors.link,
                    fill=colors.field,
                )
                if checked:
                    canvas.create_oval(bx-4, mid-4, bx+4, mid+4, fill=colors.link, outline="")
            if not self.readonly:
                canvas.create_text(col["drag"], mid, text="☰", anchor="w", fill=colors.link, font=bold)
        if self._drag is not None and self._hover is not None:
            y = (self._hover + int(self._hover > self._drag)) * ROW_H
            canvas.create_line(0, y, width, y, fill="#ff5555", width=2)

    # ---------- 交互 ----------
    def _row_at(self, event: tk.Event[Any]) -> int | None:
        y = self._canvas.canvasy(event.y)
        if y < 0:
            return None
        index = int(y // ROW_H)
        return index if 0 <= index < len(self._rows) else None

    def _on_wheel(self, event: tk.Event[Any]) -> None:
        self._canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")

    readonly = False

    def _on_press(self, event: tk.Event[Any]) -> None:
        if self.readonly:
            return
        index = self._row_at(event)
        if index is None or self._rows[index].get("pinned"):
            return
        col = self._columns()
        x = event.x
        if self.kind == "identity":
            if abs(x - col["minus"]) <= 14:
                self._change_weight(index, -1)
                return
            if abs(x - col["plus"]) <= 14:
                self._change_weight(index, +1)
                return
        elif self.kind == "ego" and abs(x - col["priority"]) <= 14:
            self._toggle_priority(index)
            return
        if self.kind == "pack" or x >= col["drag"] - 6:
            self._drag = index
            self._hover = index
            self._redraw()

    def _on_motion(self, event: tk.Event[Any]) -> None:
        if self._drag is None:
            return
        if self._scroll_job:
            self.after_cancel(self._scroll_job)
            self._scroll_job = None
        if event.y < 12 or event.y > self._canvas.winfo_height() - 12:
            self._canvas.yview_scroll(-1 if event.y < 12 else 1, "units")
            self._scroll_job = self.after(100, self._on_motion, event)
        y = self._canvas.canvasy(event.y)
        hover = int(y // ROW_H)
        hover = max(0, min(len(self._rows) - 1, hover))
        if hover != self._hover:
            self._hover = hover
            self._redraw()

    def _on_release(self, event: tk.Event[Any]) -> None:
        if self._drag is None:
            return
        drag, hover = self._drag, self._hover
        self._drag = None
        self._hover = None
        if self._scroll_job:
            self.after_cancel(self._scroll_job)
            self._scroll_job = None
        self._redraw()
        if hover is not None and hover != drag and self._on_move is not None:
            self._on_move(self._rows[drag]["id"], hover)

    _on_move: Callable[[str, int], None] | None = None

    def _change_weight(self, index: int, delta: int) -> None:
        row = self._rows[index]
        new_weight = max(0, min(WEIGHT_MAX, int(row["weight"]) + delta))
        if new_weight == row["weight"]:
            return
        if self._on_weight is not None:
            self._on_weight(row["id"], new_weight)

    _on_weight: Callable[[str, int], None] | None = None

    def _toggle_priority(self, index: int) -> None:
        row = self._rows[index]
        if self._on_priority is not None:
            self._on_priority(row["id"], not bool(row.get("priority")))

    _on_priority: Callable[[str, bool], None] | None = None


class AdvancedPage(ttk.Frame):
    """整页高级设置：策略选择 + 人格权重表 + E.G.O 排序表 + 保存。"""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        root: Path,
        initial_strategy: str = "default",
        on_back: Callable[[], None],
        on_strategy_change: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self._root_dir = root
        self._on_back = on_back
        self._on_strategy_change = on_strategy_change
        self._identities = load_choices()
        self._egos = load_egos()
        self._identity_by_id = {c.identity_id: c for c in self._identities}
        self._ego_by_id = {c.ego_id: c for c in self._egos}
        self._pinned_id = ""
        self._weights: PackWeights = PackWeights(name=initial_strategy or "default")
        self._saved_names: dict[str, str] = {}
        self._filter_text = tk.StringVar()
        self._ego_rows: list[dict[str, Any]] = []
        self._ego_filter = tk.StringVar()
        self._ego_grade = tk.StringVar(value="全部")
        self._filter_weight = tk.StringVar(value="全部")
        self._visible_identity_rows: list[dict[str, Any]] = []

        bar = ttk.Frame(self, padding=(8, 6, 8, 0))
        bar.pack(fill="x")
        ttk.Button(bar, text="← 基础设置", command=on_back).pack(side="left")
        self._profile_vars: dict[str, tk.StringVar] = {}
        self._combos: dict[str, ttk.Combobox] = {}
        self._save_buttons: dict[str, ttk.Button] = {}
        self._active: dict[str, str] = {}
        self._baseline: dict[str, str | None] = {}
        self._status = ttk.Label(bar, text="", style="Muted.TLabel")
        self._status.pack(side="right")
        self._tabs = ttk.Notebook(self)
        self._tabs.pack(fill="both", expand=True, padx=8, pady=8)
        pages: dict[str, ttk.Frame] = {}
        self._pages = pages
        for kind, label in LABELS.items():
            page = pages[kind] = ttk.Frame(self._tabs, padding=10)
            self._tabs.add(page, text=f"  {label}  ")
            row = ttk.Frame(page)
            row.pack(fill="x", pady=(0, 8))
            ttk.Label(row, text=f"{label}策略").pack(side="left")
            var = self._profile_vars[kind] = tk.StringVar(value="default")
            combo = self._combos[kind] = ttk.Combobox(
                row, textvariable=var, width=27, state="readonly", values=self._strategy_names(kind)
            )
            combo.pack(side="left", padx=8)
            combo.bind("<<ComboboxSelected>>", partial(self._load_selected, kind))
            ttk.Button(row, text="导入", command=partial(self._import, kind)).pack(side="left")
            ttk.Button(row, text="新建", command=partial(self._new, kind)).pack(side="left", padx=6)
            button = self._save_buttons[kind] = ttk.Button(row, command=partial(self._save, kind))
            button.pack(side="right")
            policy = {
                "identities": "自建策略仅补入新增人格，按初始权重排到同权重末尾，保留原有权重与顺序。",
                "egos": "自建策略仅在列表末尾追加新增 E.G.O，默认不勾选，保留原有排序和优先选取设置。",
                "packs": "自建策略保留已保存的选项和顺序。启用卡包排序时，新增卡包追加到末尾。",
            }[kind]
            ttk.Label(page, text="【默认】策略只读，更新时会覆盖。如需修改，请点击“新建”。" + policy,
                      style="Muted.TLabel", wraplength=870).pack(anchor="w", pady=(0, 6))
            ttk.Label(page, text=str(strategy_dir(root, kind)), style="Muted.TLabel").pack(side="bottom", anchor="w")
        self._strategy_var = self._profile_vars["identities"]
        self._combo = self._combos["identities"]

        top = ttk.LabelFrame(
            pages["identities"],
            text="人格权重（0–9，默认策略按人格cost、稀有度、登场日期排序，同权重可拖动）",
            padding=4,
        )
        ttk.Label(top, text="层数为各层完成时首领图示通关奖励获取的罪人卡包。"
                  "请尽可能将需要优先选取的人格分散在高权重列表里。", wraplength=870).pack(anchor="w", pady=(0, 4))
        filter_bar = ttk.Frame(top)
        filter_bar.pack(fill="x", pady=(0, 3))
        ttk.Label(filter_bar, text="筛选：").pack(side="left")
        ttk.Entry(filter_bar, textvariable=self._filter_text, width=22).pack(side="left", padx=(0, 6))
        ttk.Label(filter_bar, text="权重：").pack(side="left")
        weight_combo = ttk.Combobox(
            filter_bar,
            textvariable=self._filter_weight,
            state="readonly",
            width=6,
            values=["全部", *(str(n) for n in range(WEIGHT_MAX + 1))],
        )
        weight_combo.pack(side="left", padx=(0, 6))
        weight_combo.bind("<<ComboboxSelected>>", lambda _e: self._rebuild())
        ttk.Button(filter_bar, text="清除筛选", command=self._clear_filter).pack(side="left")
        self._filter_info = ttk.Label(filter_bar, text="", style="Muted.TLabel")
        self._filter_info.pack(side="right")
        self._filter_text.trace_add("write", lambda *_: self._rebuild())

        self._identity_table = WeightTable(top, kind="identity", on_change=self._mark_dirty)
        self._identity_table._on_weight = self._change_weight
        self._identity_table._on_move = self._move_identity
        self._identity_table.pack(fill="both", expand=True)
        top.pack(fill="both", expand=True)

        bottom = ttk.LabelFrame(pages["egos"], text="E.G.O 权重（仅优先级排序，靠前优先）", padding=4)
        search = ttk.Frame(bottom)
        search.pack(fill="x", pady=(0, 3))
        ttk.Label(search, text="筛选：").pack(side="left")
        ttk.Entry(search, textvariable=self._ego_filter, width=22).pack(side="left", padx=(0, 6))
        ttk.Label(search, text="等级：").pack(side="left")
        grades = list(dict.fromkeys(e.rarity.upper() for e in self._egos))
        ttk.Combobox(search, textvariable=self._ego_grade, state="readonly", width=9,
                     values=["全部", *grades]).pack(side="left", padx=(0, 6))
        ttk.Button(search, text="清除筛选", command=self._clear_ego_filter).pack(side="left")
        self._ego_info = ttk.Label(search, style="Muted.TLabel")
        self._ego_info.pack(side="right")
        for var in (self._ego_filter, self._ego_grade):
            var.trace_add("write", self._filter_egos)
        self._ego_table = WeightTable(bottom, kind="ego", on_change=self._mark_dirty)
        self._ego_table._on_move = self._move_ego
        self._ego_table._on_priority = self._toggle_ego_priority
        self._ego_table.pack(fill="both", expand=True)
        ego_notes = ttk.Frame(bottom)
        ego_notes.pack(fill="x", padx=4, pady=(2, 0))
        ttk.Label(
            ego_notes,
            text="注：1. 脚本不会调整游戏内的 E.G.O 自动释放设置",
            style="Muted.TLabel",
        ).pack(anchor="w")
        ttk.Label(
            ego_notes,
            text="2. 本脚本不记录及强化 ego 等级，请根据自己的初始 ego 练度和阵容选择对 ego 进行排序",
            style="Muted.TLabel",
        ).pack(anchor="w")
        ttk.Label(
            ego_notes,
            text=(
                "3. 优先选取 ego 说明：每个罪人每个等级 ego 限一个，"
                "选取后会忽视原来是否存在该等级的 ego 进行优先获取/替换"
            ),
            style="Muted.TLabel",
        ).pack(anchor="w")
        bottom.pack(fill="both", expand=True)
        self._build_packs(pages["packs"])

    # ---------- 名册/默认（按 cost→稀有度→实装先后；EGO 按稀有度→实装先后）----------
    def _roster(self) -> list[tuple[str, int]]:
        return [(c.identity_id, c.cost) for c in default_identity_order(self._identities)]

    def _ego_ids(self) -> list[str]:
        return [c.ego_id for c in default_ego_order(self._egos)]

    def _strategy_names(self, kind: str = "identities") -> list[str]:
        directory = strategy_dir(self._root_dir, kind)
        names = [STANDARD] if (directory / f"{STANDARD}.json").exists() else ["default"]
        for path in list_strategies(self._root_dir, kind):
            try:
                read_part(path, kind, self._roster(), self._ego_ids())
            except StrategyError:
                continue
            if path.stem not in names:
                names.append(path.stem)
        return names

    def _snapshot(self, kind: str) -> str:
        data = self._weights.to_dict()
        return repr([data[key] for key in PARTS[kind]])

    def open_initial(self, name: str, priority_id: str = "", ego_name: str = "", pack_name: str = "") -> None:
        self._pinned_id = priority_id
        names = {"identities": name, "egos": ego_name or "default", "packs": pack_name or "default"}
        for kind, selected in names.items():
            available = self._strategy_names(kind)
            self._combos[kind].configure(values=available)
            if selected not in available:
                names[kind] = available[0]
        try:
            self._weights = load_profiles(self._root_dir, names, self._roster(), self._ego_ids())
        except StrategyError as exc:
            messagebox.showerror("策略", str(exc), parent=self)
            return
        self._active = names
        self._saved_names = names.copy()
        for kind, value in names.items():
            self._profile_vars[kind].set(value)
            self._baseline[kind] = self._snapshot(kind)
        self._refresh_packs()
        self._update_tabs()
        self._rebuild()
        self._status.configure(text="已加载")

    def _switch(self, kind: str, weights: PackWeights, imported: bool = False) -> bool:
        if self._baseline.get(kind) != self._snapshot(kind) and not messagebox.askyesno(
            "切换策略", "放弃这一类策略尚未保存的更改？", parent=self
        ):
            self._profile_vars[kind].set(self.current_strategy(kind))
            return False
        apply_part(self._weights, weights, kind)
        self._active[kind] = weights.name
        self._profile_vars[kind].set(weights.name)
        self._combos[kind].configure(values=self._strategy_names(kind))
        self._baseline[kind] = None if imported else self._snapshot(kind)
        if kind == "packs":
            self._refresh_packs()
        self._tabs.select(list(LABELS).index(kind))
        self._update_tabs()
        self._rebuild()
        self._status.configure(text="保存后生效")
        return True

    def _load_selected(self, kind: str = "identities", _event: Any = None) -> None:
        name = self._profile_vars[kind].get()
        try:
            path = strategy_dir(self._root_dir, kind) / f"{name}.json"
            weights = (
                read_part(path, kind, self._roster(), self._ego_ids())
                if path.is_file()
                else load_base_weights(self._root_dir, name, self._roster(), self._ego_ids())
            )
        except StrategyError as exc:
            self._profile_vars[kind].set(self.current_strategy(kind))
            messagebox.showerror("策略", str(exc), parent=self)
            return
        weights.name = name
        self._switch(kind, weights)

    # ---------- 表格数据 ----------
    def _rebuild(self) -> None:
        rows: list[dict[str, Any]] = []
        targets = self._weights.distinct_targets(
            self._pinned_id, {cid: c.sinner for cid, c in self._identity_by_id.items()}
        )
        labels = {item.identity_id: ("[第4层] " if i == 0 else "[第2/3层] ") for i, item in enumerate(targets)}
        labels[self._pinned_id] = "[开局置顶] "
        for item in self._weights.ranked(self._pinned_id).identities:
            identity = self._identity_by_id.get(item.identity_id)
            if identity is not None:
                label = labels.get(item.identity_id, "") + f"{identity.sinner_zh} · {identity.name}"
                rarity_text = "★" * max(1, min(3, identity.rarity))
                cost: Any = identity.cost
            else:
                label = f"? · {item.identity_id}（未知）"
                rarity_text = "-"
                cost = "-"
            rows.append(
                {
                    "id": item.identity_id,
                    "label": label,
                    "rarity_text": rarity_text,
                    "cost": cost,
                    "weight": item.weight,
                    "pinned": item.identity_id == self._pinned_id,
                }
            )
        visible = self._filter_identity_rows(rows)
        self._visible_identity_rows = visible
        self._identity_table.set_rows(visible)
        self._filter_info.configure(text=f"显示 {len(visible)} / {len(rows)}")
        ego_rows: list[dict[str, Any]] = []
        for ego_id in self._weights.egos:
            ego = self._ego_by_id.get(ego_id)
            if ego is not None:
                ego_label = f"{ego.sinner_zh} · {ego.name}"
                ego_rarity = ego.rarity.upper()
            else:
                ego_label = f"? · {ego_id}（未知）"
                ego_rarity = "-"
            ego_rows.append(
                {
                    "id": ego_id,
                    "label": ego_label,
                    "rarity_text": ego_rarity,
                    "priority": self._weights.is_ego_priority(ego_id),
                }
            )
        self._ego_rows = ego_rows
        self._filter_egos()
        self._pack_table.set_rows([
            {"id": name, "label": name,
             "rarity_text": "状态" if name in STATUS_PACKS else "组织" if name in FACTION_PACKS else "罪人"}
            for name in self._pack_rows
        ])

    def _filter_egos(self, *args: str) -> None:
        query = self._ego_filter.get().strip().casefold()
        grade = self._ego_grade.get()
        rows = [row for row in self._ego_rows
                if (grade == "全部" or row["rarity_text"] == grade)
                and (query in row["label"].casefold() or query in row["id"])]
        self._ego_table.set_rows(rows)
        if args:
            self._ego_table._canvas.yview_moveto(0)
        self._ego_info.configure(text=f"显示 {len(rows)} / {len(self._ego_rows)}")

    def _clear_ego_filter(self) -> None:
        self._ego_grade.set("全部")
        self._ego_filter.set("")

    def _filter_identity_rows(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        text = self._filter_text.get().strip().lower()
        weight = self._filter_weight.get().strip()
        out: list[dict[str, Any]] = []
        for row in rows:
            if weight and weight != "全部" and str(row["weight"]) != weight:
                continue
            if text and text not in str(row["label"]).lower() and text not in str(row["id"]):
                continue
            out.append(row)
        return out

    def _clear_filter(self) -> None:
        self._filter_weight.set("全部")
        self._filter_text.set("")
        self._rebuild()

    # ---------- 变更 ----------
    def _mark_dirty(self) -> None:
        self._update_tabs()
        self._status.configure(text="有未保存改动" if self.is_dirty() else "已加载")

    def _change_weight(self, identity_id: str, weight: int) -> None:
        if is_builtin(self.current_strategy("identities")):
            return
        if identity_id == self._pinned_id:
            return
        self._weights.set_weight(identity_id, weight)
        self._mark_dirty()
        self._rebuild()

    def _move_identity(self, identity_id: str, target: int) -> None:
        if is_builtin(self.current_strategy("identities")):
            return
        if identity_id == self._pinned_id:
            return
        full_target = target
        if 0 <= target < len(self._visible_identity_rows):
            target_id = self._visible_identity_rows[target]["id"]
            index = 0 if target_id == self._pinned_id else self._weights.index_of(target_id)
            if index is not None:
                full_target = index
        self._weights.move_identity(identity_id, full_target)
        self._mark_dirty()
        self._rebuild()

    def _build_packs(self, page: ttk.Frame) -> None:
        self._pack_rows = pack_order([])
        self._pack_enabled = tk.BooleanVar(self, value=True)
        self._reserve = tk.BooleanVar(self, value=True)
        panel = self._pack_panel = ttk.LabelFrame(page, text="卡包优先级与残片", padding=4)
        panel.pack(fill="both", expand=True)
        for label, var in (
            ("同等级、同人格数时优先选靠前的卡包（推荐）", self._pack_enabled),
            ("为未入队的首领卡包目标预存残片，满 8 枚停止预存（推荐）", self._reserve),
        ):
            ttk.Checkbutton(panel, text=label, variable=var, command=self._sync_packs).pack(anchor="w", pady=2)
        ttk.Label(panel, text="首领自选罪人仍按人格策略。预存期间，低于 4 费的非目标人格分解，目标本人照常领取。",
                  wraplength=870, style="Muted.TLabel").pack(anchor="w", pady=(2, 6))
        self._pack_table = WeightTable(panel, kind="pack")
        self._pack_table._on_move = self._move_pack
        self._pack_table.pack(fill="both", expand=True)

    def _move_pack(self, name: str, target: int) -> None:
        if is_builtin(self.current_strategy("packs")) or not 0 <= target < len(self._pack_rows):
            return
        self._pack_rows.insert(target, self._pack_rows.pop(self._pack_rows.index(name)))
        self._pack_enabled.set(True)
        self._sync_packs()
        self._rebuild()

    def _sync_packs(self) -> None:
        if is_builtin(self.current_strategy("packs")):
            self._refresh_packs()
            return
        self._weights.packs = self._pack_rows.copy() if self._pack_enabled.get() else []
        self._weights.reserve_shards = self._reserve.get()
        self._mark_dirty()

    def _refresh_packs(self) -> None:
        self._pack_rows[:] = pack_order(self._weights.packs)
        self._pack_enabled.set(bool(self._weights.packs))
        self._reserve.set(self._weights.reserve_shards)

    def _move_ego(self, ego_id: str, target: int) -> None:
        if is_builtin(self.current_strategy("egos")):
            return
        visible = [row["id"] for row in self._ego_table._rows]
        if ego_id not in visible or not 0 <= target < len(visible):
            return
        visible.insert(target, visible.pop(visible.index(ego_id)))
        filtered = set(visible)
        ordered = iter(visible)
        self._weights.egos = [next(ordered) if item in filtered else item for item in self._weights.egos]
        self._mark_dirty()
        self._rebuild()

    def _toggle_ego_priority(self, ego_id: str, enabled: bool) -> None:
        if is_builtin(self.current_strategy("egos")):
            return
        ego = self._ego_by_id.get(ego_id)
        exclusive: tuple[str, ...] = ()
        if ego is not None:
            exclusive = tuple(
                other.ego_id
                for other in self._egos
                if other.ego_id != ego_id and other.sinner == ego.sinner and other.rarity == ego.rarity
            )
        self._weights.set_ego_priority(ego_id, enabled, exclusive)
        self._mark_dirty()
        self._rebuild()

    # ---------- 策略操作 ----------
    def _import(self, kind: str = "identities") -> None:
        directory = strategy_dir(self._root_dir, kind)
        directory.mkdir(parents=True, exist_ok=True)
        path = filedialog.askopenfilename(
            initialdir=str(directory),
            title="导入权重策略",
            filetypes=[("JSON", "*.json"), ("所有文件", "*.*")],
            parent=self,
        )
        if not path:
            return
        source = Path(path)
        if is_builtin(source.stem):
            messagebox.showinfo("导入策略", "【默认】名称由程序保留，请先给导入文件改名。", parent=self)
            return
        try:
            weights = read_part(source, kind, self._roster(), self._ego_ids())
        except StrategyError as exc:
            messagebox.showerror("格式错误", f"格式错误：{exc}", parent=self)
            return
        if (strategy_dir(self._root_dir, kind) / source.name).exists() and not messagebox.askyesno(
            "导入策略", "保存时将覆盖本类别的同名策略，继续导入？", parent=self
        ):
            return
        self._switch(kind, weights, imported=True)

    def _new(self, kind: str = "identities") -> None:
        existing = {"default", *(p.stem for p in list_strategies(self._root_dir, kind))}
        suggested = "strategy_1"
        index = 1
        while suggested in existing:
            suggested = f"strategy_{index}"
            index += 1
        dialog = tk.Toplevel(self)
        dialog.title("新建策略")
        dialog.transient(self.winfo_toplevel())
        dialog.geometry("380x140")
        ttk.Label(dialog, text="策略名称：").pack(anchor="w", padx=12, pady=(12, 2))
        var = tk.StringVar(value=suggested)
        entry = ttk.Entry(dialog, textvariable=var, width=36)
        entry.pack(padx=12)
        entry.focus_set()
        entry.select_range(0, "end")

        def accept() -> None:
            chosen = var.get().strip()
            if not chosen:
                messagebox.showinfo("新建策略", "名称不能为空，请重新输入。", parent=dialog)
                entry.focus_set()
                return
            if any(sep in chosen for sep in ("/", "\\", ":", "*", "?", '"', "<", ">", "|")):
                messagebox.showinfo("新建策略", "名称包含非法字符，请重新输入。", parent=dialog)
                entry.focus_set()
                return
            target = strategy_dir(self._root_dir, kind) / f"{chosen}.json"
            if is_builtin(chosen):
                messagebox.showinfo("新建策略", "【默认】前缀由程序保留，请重新命名。", parent=dialog)
                return
            if chosen in existing or target.exists():
                messagebox.showinfo("新建策略", "同名策略已存在，请重新输入。", parent=dialog)
                var.set("")
                entry.focus_set()
                return
            try:
                from copy import deepcopy
                weights = deepcopy(self._weights)
                weights.name = chosen
                save_part(weights, kind, target)
            except (OSError, StrategyError) as exc:
                messagebox.showerror("新建策略", f"新建失败：{exc}", parent=dialog)
                return
            dialog.destroy()
            self._switch(kind, weights)

        row = ttk.Frame(dialog)
        row.pack(fill="x", padx=12, pady=10)
        ttk.Button(row, text="取消", command=dialog.destroy).pack(side="right")
        ttk.Button(row, text="确定", command=accept).pack(side="right", padx=6)
        dialog.bind("<Return>", lambda _e: accept())
        dialog.grab_set()

    def saved_strategy(self, kind: str = "identities") -> str:
        return self._saved_names.get(kind, "default")

    def is_dirty(self, kind: str | None = None) -> bool:
        if kind is None:
            return any(self.is_dirty(k) for k in self._active)
        return self.current_strategy(kind) != self.saved_strategy(kind) or self._baseline.get(kind) != self._snapshot(
            kind
        )

    def _update_tabs(self) -> None:
        self._identity_table.readonly = is_builtin(self.current_strategy())
        self._ego_table.readonly = is_builtin(self.current_strategy("egos"))
        locked = self._pack_table.readonly = is_builtin(self.current_strategy("packs"))
        for container in [self._pack_panel, *self._pack_panel.winfo_children()]:
            for child in container.winfo_children():
                if isinstance(child, (ttk.Button, ttk.Checkbutton)):
                    child.configure(state="disabled" if locked else "normal")
        for index, (kind, label) in enumerate(LABELS.items()):
            verb = "应用" if is_builtin(self.current_strategy(kind)) else "保存"
            self._save_buttons[kind].configure(text=f"{verb}{label}策略")
            mark = " *" if self.is_dirty(kind) else ""
            self._tabs.tab(index, text=f"  {label}{mark}  ")

    def confirm_changes(self) -> bool:
        for kind, label in LABELS.items():
            if not self.is_dirty(kind):
                continue
            self._tabs.select(list(LABELS).index(kind))
            answer = messagebox.askyesnocancel(
                "未保存的策略", f"是否保存{label}策略「{self.current_strategy(kind)}」？", parent=self
            )
            if answer is None or (answer and not self._save(kind)):
                return False
        if self.is_dirty():
            self.open_initial(
                self.saved_strategy(), self._pinned_id, self.saved_strategy("egos"), self.saved_strategy("packs")
            )
        return True

    def _save(self, kind: str | None = None) -> bool:
        if not self._active:
            return False
        if kind is None:
            kind = next((k for k, page in self._pages.items() if str(page) == self._tabs.select()), None)
            if kind is None:
                return False
        name = self.current_strategy(kind)
        path = strategy_dir(self._root_dir, kind) / f"{name}.json"
        try:
            if not is_builtin(name):
                save_part(self._weights, kind, path)
        except (OSError, StrategyError) as exc:
            messagebox.showerror("保存失败", str(exc), parent=self)
            return False
        self._baseline[kind] = self._snapshot(kind)
        self._saved_names[kind] = name
        self._combos[kind].configure(values=self._strategy_names(kind))
        self._update_tabs()
        self._status.configure(text=f"已保存{LABELS[kind]}策略「{name}」")
        if self._on_strategy_change is not None:
            self._on_strategy_change(self.saved_strategy())
        return True

    def current_strategy(self, kind: str = "identities") -> str:
        return self._active.get(kind, "default")

    def focus_identity(self, identity_id: str) -> None:
        """测试/调试：让表格滚动到某一行。"""

        rows = self._identity_table._rows
        for index, row in enumerate(rows):
            if row["id"] == identity_id:
                fraction = (index * ROW_H) / (ROW_H * len(rows))
                self._identity_table._canvas.yview_moveto(max(0.0, fraction))
                break
