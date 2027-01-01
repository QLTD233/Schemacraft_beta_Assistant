"""主界面：设置栏（初始人格/优先人格/寻路模式/额外选项）+ 日志栏。

启动方式：
    schemacraft app
    python -m schemacraft_assistant.tools.app_gui
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import threading
import time
import tkinter as tk
from functools import partial
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Any

from schemacraft_assistant import GAME_BASELINE, __version__
from schemacraft_assistant.app import diagnostics, paths, updater
from schemacraft_assistant.app.config import (
    RESOLUTIONS,
    RUN_MODES,
    AppConfig,
    ConfigError,
    TeamSlot,
    load_config,
    save_config,
)
from schemacraft_assistant.app.notifications import ICON, TaskNotifier
from schemacraft_assistant.app.options import (
    SCENARIO_ROOT,
    IdentityChoice,
    build_flow_command,
    load_choices,
    recommended_plan_text,
)
from schemacraft_assistant.flow.session import PAUSED, READY, checkpoint, pause_request
from schemacraft_assistant.run import journal
from schemacraft_assistant.tools import app_theme

ROOT = paths.root()
DEFAULT_CONFIG = ROOT / "userdata" / "app_config.json"
# 仅发布重要公告时更改此标识，普通版本更新不重置用户的选择。
NOTICE_ID = "v0.1.17"
RESOLUTION_LABELS = {r: r if r == "2560×1440" else f"{r}（未测试）" for r in RESOLUTIONS}
DEFAULT_WINDOW = "LimbusCompany"
DEFAULT_CLASS = "UnityWndClass"


class AppWindow(tk.Tk):
    def __init__(
        self,
        *,
        config_path: Path,
        scenario_root: Path,
        window_title: str,
        class_name: str,
    ) -> None:
        super().__init__()
        paths.install_defaults()
        version = ".".join(map(str, updater.public_version(__version__)))
        self.title(f"Schemacraft 助手 v{version}    |    适配游戏版本 {GAME_BASELINE}")
        if os.name == "nt":
            self.iconbitmap(default=str(ICON))
        self._notifier = TaskNotifier(self)
        self._updating = False
        self._release: updater.Release | None = None
        self._ready: Path | None = None
        self._deferred = False
        self._stopped = False
        self._result = ""
        self.geometry("1180x820")
        self.minsize(960, 580)
        self._config_path = config_path
        self._scenario_root = scenario_root
        self._window_title = window_title
        self._class_name = class_name
        self._choices = load_choices()
        self._sinner_names = {c.sinner: c.sinner_zh for c in self._choices}
        seen: dict[str, str] = {}
        for choice in self._choices:
            seen.setdefault(choice.sinner, choice.sinner_zh)
        self._sinners: list[tuple[str, str]] = sorted(seen.items())
        self._process: subprocess.Popen[str] | None = None
        self._config = load_config(config_path)
        self._sinner_entries: list[tk.StringVar] = [tk.StringVar() for _ in range(4)]
        self._sinner_combos: list[ttk.Combobox] = []
        self._all_sinners: list[str] = [code for code, _zh in self._sinners]
        self._sinner_label_map: dict[str, str] = {
            self._sinner_text(code): code for code in self._all_sinners
        }
        self._identity_label_map: dict[str, IdentityChoice] = {}
        self._slots: list[TeamSlot | None] = [None, None, None, None]
        self._run_text = tk.StringVar(value="启动")
        self._saved_config = self._config
        self._priority_slot: TeamSlot | None = None
        self._priority_sinner = tk.StringVar()
        self._priority_identity = tk.StringVar()
        self._route = tk.StringVar(value=self._config.route_mode)
        self._guard_ryoshu = tk.BooleanVar(value=self._config.guard_ryoshu)
        self._boss5 = tk.BooleanVar(value=self._config.manual_boss_5)
        self._mode = tk.StringVar()
        self._resolution = tk.StringVar()
        self._language = tk.StringVar(value="中文")
        self._theme = tk.StringVar()
        self._palette: app_theme.Palette | None = None
        self._build_ui()
        self._apply_config(self._config)
        self._theme.trace_add("write", lambda *_: self._apply_theme())
        self._watch_theme()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        if getattr(sys, "frozen", False):
            self.after_idle(self._check_update)

    def _show_notice(self, *, automatic: bool = False) -> None:
        saved = ROOT / "userdata" / "dismissed-notice.txt"
        try:
            hidden = saved.read_text("utf8").strip() == NOTICE_ID
        except (OSError, UnicodeError):
            hidden = False
        if automatic and hidden:
            return
        dialog = tk.Toplevel(self)
        dialog.withdraw()
        dialog.title("重要公告")
        dialog.transient(self)
        body = ttk.Frame(dialog, padding=20)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text=f"{NOTICE_ID}   更新公告", font=("Microsoft YaHei UI", 15, "bold")).pack(anchor="w")
        sections = (
            ("配置文件夹调整",
             "首次安装会创建 SchemacraftAssistantData。旧版目录中若有 data、userdata、failures 以外的文件夹，"
             "也会启用这个独立目录，保留原文件。原配置正常显示时无需操作。"
             "若自建策略未显示，请到「高级设置」对应页点击「导入」，从原 data/strategy/weights 下选择 JSON 文件。"
             "基础设置和续跑记录保存在原 userdata 中，不会自动迁入新目录。"),
            ("网盘下载与更新",
             "退出助手后，将网盘中的 SchemacraftAssistant.exe 覆盖到原位置，保留所有数据文件夹。"
             "网盘提供完整程序。自建策略只补充缺少的条目，已有权重和排序保留。"
             "使用助手内的「更新」时，匹配到差分包才会增量下载。"),
            ("首领战与结算",
             "移除第四层手动接管。第五层手动接管仅在单次构筑生效，勾选后任务会在首领战进入页结束。"
             "最终结算和经验结算点击未生效时会重试。"),
        )
        for heading, text in sections:
            ttk.Label(body, text=heading, font=("Microsoft YaHei UI", 11, "bold")).pack(anchor="w", pady=(12, 3))
            ttk.Label(body, text=text, wraplength=530, justify="left").pack(anchor="w")
        row = ttk.Frame(body)
        row.pack(fill="x", pady=(18, 0))
        skip = tk.BooleanVar(dialog, value=hidden)
        ttk.Checkbutton(row, text="下次重要公告前不再显示", variable=skip).pack(side="left")

        def close() -> None:
            try:
                if skip.get():
                    saved.parent.mkdir(parents=True, exist_ok=True)
                    saved.write_text(NOTICE_ID, encoding="utf8")
                elif hidden:
                    saved.unlink(missing_ok=True)
            except OSError as exc:
                self._log(f"无法保存公告偏好，{exc}")
            dialog.destroy()

        ttk.Button(row, text="知道了", command=close).pack(side="right")
        dialog.protocol("WM_DELETE_WINDOW", close)
        dialog.bind("<Escape>", lambda _: close())
        dialog.update_idletasks()
        x = max(0, self.winfo_rootx() + (self.winfo_width() - dialog.winfo_reqwidth()) // 2)
        y = max(0, self.winfo_rooty() + (self.winfo_height() - dialog.winfo_reqheight()) // 2)
        dialog.geometry(f"+{x}+{y}")
        dialog.deiconify()
        dialog.grab_set()

    def _apply_theme(self) -> None:
        colors = app_theme.resolve(self._theme.get())
        if colors is not self._palette:
            app_theme.apply(self, colors)
            self._palette = colors

    def _watch_theme(self) -> None:
        self._apply_theme()
        self.after(2000, self._watch_theme)

    # ---------- UI ----------
    def _build_ui(self) -> None:
        paned = ttk.PanedWindow(self, orient="horizontal")
        self._paned = paned
        paned.pack(fill="both", expand=True, padx=8, pady=8)
        self._advanced: Any = None

        column = ttk.Frame(paned)
        actions = ttk.Frame(column, padding=4)
        actions.pack(side="bottom", fill="x")
        canvas = tk.Canvas(column, width=490, highlightthickness=0)
        scroll = ttk.Scrollbar(column, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        left = ttk.Frame(canvas, padding=4)
        content = canvas.create_window(0, 0, window=left, anchor="nw")
        left.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(content, width=e.width))

        def wheel(event: Any) -> None:
            if str(event.widget).startswith(str(canvas)) and left.winfo_height() > canvas.winfo_height():
                canvas.yview_scroll(-int(event.delta / 120), "units")

        # 删除下拉框默认滚轮选值，保留外层页面和展开列表的滚动。
        for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.unbind_class("TCombobox", sequence)
        self.bind("<MouseWheel>", wheel, add="+")
        right = ttk.Frame(paned, padding=4)
        paned.add(column, weight=0)
        paned.add(right, weight=1)

        sinners = ttk.LabelFrame(left, text="初始罪人（按顺序，4 个）", padding=8)
        sinners.pack(fill="x", pady=(0, 8))
        for index in range(4):
            row = ttk.Frame(sinners)
            row.pack(fill="x", pady=2)
            ttk.Label(row, text=f"#{index + 1}", width=3).pack(side="left")
            combo = ttk.Combobox(
                row,
                textvariable=self._sinner_entries[index],
                state="readonly",
                width=34,
                values=[],
            )
            combo.pack(side="left", fill="x", expand=True, padx=4)
            combo.bind("<<ComboboxSelected>>", partial(self._on_sinner_selected, index))
            self._sinner_combos.append(combo)
            ttk.Button(row, text="清除", width=5, command=partial(self._clear_team, index)).pack(
                side="left", padx=(4, 0)
            )

        priority = ttk.LabelFrame(left, text="优先选择人格", padding=8)
        priority.pack(fill="x", pady=(0, 8))
        prow = ttk.Frame(priority)
        prow.pack(fill="x", pady=2)
        ttk.Label(prow, text="优先罪人", width=9).pack(side="left")
        self._priority_sinner_combo = ttk.Combobox(
            prow, textvariable=self._priority_sinner, state="readonly", width=34, values=[]
        )
        self._priority_sinner_combo.pack(side="left", fill="x", expand=True, padx=4)
        self._priority_sinner_combo.bind("<<ComboboxSelected>>", lambda _e: self._on_priority_sinner_selected())
        irow = ttk.Frame(priority)
        irow.pack(fill="x", pady=2)
        ttk.Label(irow, text="优先人格", width=9).pack(side="left")
        self._priority_identity_combo = ttk.Combobox(
            irow, textvariable=self._priority_identity, state="readonly", width=34, values=[]
        )
        self._priority_identity_combo.pack(side="left", fill="x", expand=True, padx=4)
        self._priority_identity_combo.bind("<<ComboboxSelected>>", lambda _e: self._on_priority_identity_selected())
        ttk.Button(irow, text="清除", width=5, command=self._clear_priority).pack(side="left", padx=(4, 0))

        ttk.Label(priority, wraplength=440, style="Info.TLabel", justify="left",
                  text="使用【默认】黑堂挂机时，请选择堂吉诃德的「高级定制:: 黑派 品牌经理」。").pack(
                      anchor="w", pady=(4, 0))
        settings = ttk.LabelFrame(left, text="脚本设置", padding=8)
        settings.pack(fill="x", pady=(0, 8))
        for label, values, var in (
            ("游戏画面", tuple(RESOLUTION_LABELS.values()), self._resolution),
            ("作战模式", tuple(RUN_MODES.values()), self._mode),
            ("界面主题", ("跟随系统", "浅色", "深色"), self._theme),
            ("游戏语言", ("中文", "日语（未测试）"), self._language),
        ):
            row = ttk.Frame(settings)
            row.pack(fill="x", pady=2)
            ttk.Label(row, text=label, width=10).pack(side="left")
            box = ttk.Combobox(row, values=values, textvariable=var, state="readonly")
            box.pack(side="left", expand=True, fill="x")
            box.current(0)
        ttk.Label(settings, text="自动锁定客户区尺寸 · 后台窗口输入").pack(anchor="w", pady=(4, 0))

        row1 = ttk.Frame(actions)
        row1.pack(fill="x", pady=(4, 4))
        ttk.Button(row1, text="保存配置", command=self._save).pack(side="left")
        ttk.Button(row1, text="高级设置", command=self._show_advanced).pack(side="left", padx=8)
        self._update_button = ttk.Button(row1, text="检查更新", command=self._check_update)
        self._update_button.pack(side="left")
        ttk.Button(row1, text="公告", width=6, command=self._show_notice).pack(side="left", padx=6)
        row3 = ttk.Frame(actions)
        row3.pack(fill="x", pady=(2, 0))
        self._run_button = tk.Button(
            row3,
            textvariable=self._run_text,
            command=self._toggle_run,
            font=("Microsoft YaHei UI", 12, "bold"),
            padx=24,
            pady=6,
        )
        self._run_button.pack(side="left")
        self._pause_button = ttk.Button(row3, text="暂停", command=self._pause, state="disabled")
        self._pause_button.pack(side="left", padx=8)
        ttk.Button(row3, text="保存现场", command=self._snapshot).pack(side="left", padx=4)
        self._discard = ttk.Button(row3, text="清除记录", command=self._discard_pause)
        self._status = ttk.Label(actions, text="就绪", style="Muted.TLabel")
        self._status.pack(anchor="w", pady=(6, 0))
        self._refresh_resume()

        log_box = ttk.LabelFrame(right, text="日志", padding=6)
        log_box.pack(fill="both", expand=True)
        self._download_panel = ttk.Frame(log_box, padding=(8, 5))
        self._download_label = ttk.Label(self._download_panel)
        self._download_label.pack(anchor="w")
        self._download_bar = ttk.Progressbar(self._download_panel, maximum=100)
        self._download_bar.pack(fill="x", pady=(4, 0))
        self._tips = ttk.Label(
            log_box, wraplength=440, justify="left", padding=10, style="Info.TLabel",
            text=(
                "请在图式构筑首页开始任务，如有未完成的图式构筑需先结束。\n\n"
                "请将游戏画面切至窗口化。\n\n"
                "选择中文时，请尽可能保证使用的是零协汉化包，且更新到最新版本，防止人格名称识别失败。\n\n"
                "请保证优先选择的罪人在「高级设置」中，权重和优先度尽可能高。\n\n"
                "后台点击，地图滚轮会短暂切至前台。请勿最小化游戏。请勿干预脚本方案，尽可能不要操作鼠标。\n\n"
                "目前画面识别基本依赖文字 OCR，可能出现意料之外的问题。"
            ),
        )
        self._tips.pack(fill="x")
        log_body = ttk.Frame(log_box)
        log_body.pack(fill="both", expand=True)
        self._log_text = tk.Text(log_body, wrap="word", state="disabled", font=("Consolas", 9),
                                 relief="flat", padx=8, pady=6)
        log_scroll = ttk.Scrollbar(log_body, command=self._log_text.yview)
        self._log_text.configure(yscrollcommand=log_scroll.set)
        log_scroll.pack(side="right", fill="y")
        self._log_text.pack(fill="both", expand=True)
        log_actions = ttk.Frame(log_box)
        log_actions.pack(fill="x", pady=(6, 0))
        ttk.Button(log_actions, text="清空日志", command=self._clear_log).pack(side="left")
        ttk.Label(log_actions, text=f"配置：{self._config_path}", style="Muted.TLabel").pack(side="right")

    # ---------- 高级设置 ----------
    def _build_more(self, advanced: Any) -> None:
        left = ttk.Frame(advanced._tabs, padding=16)
        advanced._tabs.add(left, text="  更多设置  ")
        route = ttk.LabelFrame(left, text="寻路模式", padding=8)
        route.pack(fill="x", pady=(0, 8))
        ttk.Radiobutton(route, text="推荐（前三层全打）", value="recommended", variable=self._route).pack(anchor="w")
        ttk.Radiobutton(
            route, text="自定义（后续开放）", value="custom", variable=self._route, state="disabled"
        ).pack(anchor="w")
        ttk.Label(route, text=recommended_plan_text(), wraplength=780, justify="left").pack(anchor="w", pady=(4, 0))

        ttk.Checkbutton(left, text="防小指良砍队友", variable=self._guard_ryoshu).pack(anchor="w", pady=(0, 6))

        extra = ttk.LabelFrame(left, text="额外选项（连续通关不建议勾选）", padding=8)
        extra.pack(fill="x", pady=(0, 8))
        boss = ttk.Checkbutton(extra, text="第 5 图式首领战手动接管（仅单次构筑）", variable=self._boss5)
        boss.pack(anchor="w")

        def sync_boss(*_: str) -> None:
            boss.configure(state="normal" if self._mode.get() == RUN_MODES["single"] else "disabled")

        self._mode.trace_add("write", sync_boss)
        sync_boss()
        ttk.Label(
            extra,
            text="单次构筑勾选后，助手在第五层首领战进入页结束任务，由你点击进入。",
            wraplength=780,
            justify="left",
            style="Muted.TLabel",
        ).pack(anchor="w", pady=(4, 0))

        ttk.Button(left, text="保存设置", command=self._save).pack(anchor="w", pady=6)
        logs = ttk.LabelFrame(left, text="报错记录", padding=10)
        logs.pack(fill="x", pady=(12, 0))
        ttk.Label(logs, text="仅清除 failures 下的报错日志和截图，保留配置与续跑记录。").pack(anchor="w")
        ttk.Button(logs, text="清除报错日志", command=self._clear_failures).pack(anchor="w", pady=(8, 0))

    def _clear_failures(self) -> None:
        from ..app.diagnostics import clear_failures

        if self._process:
            messagebox.showinfo("清除报错日志", "请在任务停止后清除报错日志。", parent=self)
            return
        if messagebox.askyesno("清除报错日志", "确定删除 failures 内的所有报错日志和截图？删除后无法恢复。",
                               default="no", parent=self):
            try:
                count = clear_failures(ROOT / "failures")
            except OSError as exc:
                messagebox.showerror("清除失败", str(exc), parent=self)
                return
            messagebox.showinfo("清除报错日志", f"已删除 {count} 个文件。", parent=self)

    def _show_advanced(self) -> None:
        from schemacraft_assistant.tools.app_advanced import AdvancedPage

        if not self._prompt_save_if_dirty():
            return
        if self._advanced is None:
            self._advanced = AdvancedPage(
                self,
                root=ROOT,
                initial_strategy=self._config.strategy,
                on_back=self._show_basic,
                on_strategy_change=self._on_strategy_change,
            )
            self._build_more(self._advanced)
        self._paned.pack_forget()
        self._advanced.pack(fill="both", expand=True, padx=8, pady=8)
        priority_id = self._priority_slot.identity_id if self._priority_slot else ""
        self._advanced.open_initial(
            self._config.strategy, priority_id, self._config.ego_strategy, self._config.pack_strategy
        )

    def _show_basic(self) -> None:
        if not self._prompt_save_if_dirty():
            return
        if self._advanced is not None:
            self._advanced.pack_forget()
        self._paned.pack(fill="both", expand=True, padx=8, pady=8)

    def _on_strategy_change(self, name: str) -> None:
        if self._save():
            self._log(f"已切换人格 {name}，E.G.O {self._config.ego_strategy}，卡包 {self._config.pack_strategy}")

    # ---------- 配置 <-> 界面 ----------
    def _apply_config(self, config: AppConfig) -> None:
        self._slots = [None, None, None, None]
        for index in range(4):
            self._sinner_entries[index].set("")
        for index, slot in enumerate(config.initial_team[:4]):
            sinner = slot.sinner
            self._slots[index] = TeamSlot(sinner, "", 0, "") if sinner else None
            if sinner:
                self._sinner_entries[index].set(self._sinner_text(sinner))
        team_sinners = {slot.sinner for slot in self._slots if slot is not None and slot.sinner}
        self._priority_slot = None
        self._priority_sinner.set("")
        self._priority_identity.set("")
        if config.priority is not None and config.priority.sinner in team_sinners:
            saved = config.priority
            self._priority_slot = next(
                (TeamSlot(c.sinner, c.name, c.cost, c.identity_id) for c in self._choices
                 if c.sinner == saved.sinner and (c.identity_id == saved.identity_id or c.name == saved.name)),
                saved,
            )
        self._route.set(config.route_mode if config.route_mode in ("recommended", "custom") else "recommended")
        self._guard_ryoshu.set(config.guard_ryoshu)
        self._boss5.set(config.manual_boss_5)
        self._mode.set(RUN_MODES[config.run_mode])
        self._language.set(config.game_language)
        self._theme.set(config.theme)
        self._resolution.set(RESOLUTION_LABELS.get(config.resolution, RESOLUTIONS[0]))
        self._refresh_combos(preserve_priority=True)

    def _sinner_text(self, sinner: str) -> str:
        return f"{sinner} {self._sinner_names.get(sinner, '')}".strip()

    def _slot_text(self, slot: TeamSlot) -> str:
        return f"{slot.name}（cost {slot.cost}）" if slot.name else ""

    def _current_slots(self) -> list[TeamSlot]:
        return [slot for slot in self._slots if slot is not None and slot.sinner]

    def _collect(self) -> AppConfig:
        team = self._current_slots()
        sinners = {slot.sinner for slot in team}
        priority = self._priority_slot
        if priority is not None and priority.sinner not in sinners:
            priority = None
        return AppConfig(
            initial_team=[TeamSlot(slot.sinner, "", 0, "") for slot in team],
            priority=priority,
            route_mode=self._route.get(),
            guard_ryoshu=self._guard_ryoshu.get(),
            manual_boss_5=bool(self._boss5.get()),
            ego_strategy=self._advanced.saved_strategy("egos") if self._advanced else self._config.ego_strategy,
            pack_strategy=self._advanced.saved_strategy("packs") if self._advanced else self._config.pack_strategy,
            strategy=(
                self._advanced.saved_strategy()
                if self._advanced is not None
                else self._config.strategy
            ),
            run_mode=next(key for key, label in RUN_MODES.items() if label == self._mode.get()),
            resolution=self._resolution.get().removesuffix("（未测试）") or RESOLUTIONS[0],
            lock_resolution=True,
            game_language=self._language.get(),
            theme=self._theme.get(),
        )

    # ---------- 交互（下拉框）----------
    def _sinner_code(self, label: str) -> str:
        if not label or label in ("不优先", "按权重自动选择"):
            return ""
        code = label.split(" ", 1)[0].strip()
        return code if code in self._sinner_names else ""

    def _identity_label(self, choice: IdentityChoice) -> str:
        return f"{choice.name}（cost {choice.cost}）"

    def _team_sinners(self) -> list[str]:
        return [slot.sinner for slot in self._current_slots() if slot.sinner]

    def _refresh_combos(self, preserve_priority: bool = False) -> None:
        team_sinners = self._team_sinners()
        used = set(team_sinners)
        for index, combo in enumerate(self._sinner_combos):
            slot = self._slots[index]
            own = slot.sinner if slot is not None else ""
            values = [
                self._sinner_text(code)
                for code in self._all_sinners
                if code not in used or code == own
            ]
            combo.configure(values=values)
            self._sinner_entries[index].set(self._sinner_text(own) if own else "")
        self._priority_sinner_combo.configure(
            values=[self._sinner_text(code) for code in team_sinners]
        )
        if self._priority_slot is not None and self._priority_slot.sinner not in team_sinners:
            self._priority_slot = None
        if self._priority_slot is None:
            self._identity_label_map.clear()
            self._priority_sinner.set("")
            self._priority_identity.set("")
            self._priority_identity_combo.configure(values=[])
            self._identity_label_map = {}
            return
        self._priority_sinner.set(self._sinner_text(self._priority_slot.sinner))
        choices = sorted(
            (c for c in self._choices if c.sinner == self._priority_slot.sinner),
            key=lambda c: (-c.cost, -c.rarity, c.identity_id),
        )
        self._identity_label_map = {self._identity_label(c): c for c in choices}
        self._priority_identity_combo.configure(values=list(self._identity_label_map))
        if self._priority_slot.name:
            self._priority_identity.set(
                f"{self._priority_slot.name}（cost {self._priority_slot.cost}）"
            )
        elif not preserve_priority:
            self._priority_identity.set("")

    def _on_sinner_selected(self, index: int, _event: Any = None) -> None:
        sinner = self._sinner_code(self._sinner_entries[index].get())
        self._slots[index] = TeamSlot(sinner, "", 0, "") if sinner else None
        self._refresh_combos()

    def _clear_team(self, index: int) -> None:
        self._slots[index] = None
        self._refresh_combos()

    def _on_priority_sinner_selected(self) -> None:
        sinner = self._sinner_code(self._priority_sinner.get())
        if sinner and sinner in self._team_sinners():
            same = self._priority_slot is not None and self._priority_slot.sinner == sinner
            if not same:
                self._priority_slot = TeamSlot(sinner, "", 0, "")
        else:
            self._priority_slot = None
        self._refresh_combos()

    def _on_priority_identity_selected(self) -> None:
        choice = self._identity_label_map.get(self._priority_identity.get())
        if choice is None:
            return
        self._priority_slot = TeamSlot(choice.sinner, choice.name, choice.cost, choice.identity_id)
        self._refresh_combos(preserve_priority=True)

    def _clear_priority(self) -> None:
        self._priority_slot = None
        self._refresh_combos()

    # ---------- 日志 ----------
    def _log(self, message: str) -> None:
        if "最终战斗结果 " in message:
            self._result = message.split("最终战斗结果 ", 1)[1]
        elif "已返回首页，准备下一局" in message:
            self._result = ""
        stamp = time.strftime("%H:%M:%S")
        self._log_text.configure(state="normal")
        self._log_text.insert("end", f"[{stamp}] {message}\n")
        self._log_text.see("end")
        self._log_text.configure(state="disabled")

    def _clear_log(self) -> None:
        self._log_text.configure(state="normal")
        self._log_text.delete("1.0", "end")
        self._log_text.configure(state="disabled")

    # ---------- 动作 ----------
    def _is_dirty(self) -> bool:
        return self._collect() != self._saved_config or (
            self._advanced is not None and self._advanced.is_dirty()
        )

    def _prompt_save_if_dirty(self) -> bool:
        """有未保存改动时询问“存在未保存配置，是否进行保存”；返回是否继续。"""

        if self._advanced is not None and self._advanced.is_dirty() and not self._advanced.confirm_changes():
            return False
        if not self._is_dirty():
            return True
        answer = messagebox.askyesnocancel(
            "未保存配置", "存在未保存配置，是否进行保存", parent=self
        )
        if answer is None:
            return False
        return self._save() if answer else True

    def _save(self) -> bool:
        try:
            config = self._collect()
            save_config(config, self._config_path)
        except ConfigError as exc:
            messagebox.showerror("配置有误", str(exc), parent=self)
            return False
        self._config = config
        self._saved_config = config
        self._log(f"配置已保存：{self._config_path}")
        self._status.configure(text="配置已保存")
        return True

    def _toggle_run(self) -> None:
        if self._process is not None:
            self._stop()
            return
        if not self._prompt_save_if_dirty():
            return
        self._start()

    def _check_update(self) -> None:
        if self._updating:
            return
        if self._ready:
            self._restart_updated()
            return
        self._updating = True
        self._update_button.configure(state="disabled", text="下载中…" if self._release else "检查中…")
        if self._release:
            self._download_progress(0, self._release.download_size, "准备下载")
            self._log(f"正在下载并校验 {self._release.tag}，不会中断当前任务。")
        threading.Thread(target=self._download, args=(self._release,), daemon=True).start()

    def _download_progress(self, received: int, total: int, status: str) -> None:
        if not self._release or not self._updating:
            return
        if not self._download_panel.winfo_manager():
            first = self._tips if self._tips.winfo_manager() else self._log_text.master
            self._download_panel.pack(fill="x", before=first)
        percent = 100 * received / total
        self._download_bar.configure(value=percent)
        self._download_label.configure(
            text=f"{self._release.package}  ·  {status}  ·  {int(percent)}%  "
                 f"{received/1048576:.2f} / {total/1048576:.2f} MiB"
        )

    def _download(self, release: updater.Release | None) -> None:
        try:
            exe = Path(sys.executable)
            if release is None:
                self.after(0, self._offer_update, updater.check(exe))
            else:
                last = 0.

                def progress(received: int, total: int, status: str) -> None:
                    nonlocal last
                    now = time.monotonic()
                    if now - last >= .1 or received == total or status.startswith("校验"):
                        self.after(0, self._download_progress, received, total, status)
                        last = now

                self.after(0, self._downloaded, updater.stage(exe, release, progress))
        except Exception as exc:
            self.after(0, self._end_update, f"更新未完成，{exc}。"
                       "可退出助手后用可信来源的同名新版 exe 覆盖原文件，保留 data 和 userdata。")

    def _end_update(self, text: str) -> None:
        self._download_panel.pack_forget()
        self._updating = False
        self._update_button.configure(state="normal", text="更新" if self._release else "检查更新")
        self._log(text)

    def _offer_update(self, release: updater.Release | None) -> None:
        if release is None:
            self._end_update("当前已是最新公开版本。")
            return
        if not getattr(sys, "frozen", False) or Path(sys.executable).name != updater.EXE:
            self._end_update(f"发现 {release.tag}。请从 GitHub Releases 下载，在线安装仅支持原名 EXE。")
            return
        self._release = release
        self._end_update(f"发现新版 {release.tag}，{release.package}约 {release.download_size/1048576:.2f} MiB。"
                         "点击「更新」下载，任务结束后可重启安装。")

    def _downloaded(self, path: Path) -> None:
        self._download_panel.pack_forget()
        self._ready = path
        self._updating = False
        self._deferred = self._process is not None
        self._update_button.configure(text="重启更新", state="disabled" if self._deferred else "normal")
        self._log("更新校验通过。等待当前任务结束后重启。" if self._deferred else "更新校验通过。")
        if not self._deferred:
            self._restart_updated()

    def _restart_updated(self) -> None:
        path, release = self._ready, self._release
        if self._process is not None or not path or not release:
            return
        self._deferred = False
        self._update_button.configure(text="重启更新", state="normal")
        note = "续跑记录会保留，重启后请手动恢复。" if checkpoint().exists() or journal.pending().exists() else ""
        if not messagebox.askyesno("更新已就绪", f"现在重启助手并安装 {release.tag} 吗？{note}"
                                   "\n选择否可稍后点击「重启更新」。", parent=self):
            return
        if not self._prompt_save_if_dirty() or self._process is not None:
            return
        try:
            if updater.digest(path) != release.full.sha:
                raise ValueError("待安装文件校验失败")
            updater.launch(path, "--install-update", release.base)
        except (OSError, ValueError) as exc:
            self._ready = None
            self._end_update(f"安装程序启动失败，{exc}")
            return
        self._notifier.close()
        self.destroy()

    def _start(self) -> None:
        if self._process is not None:
            return
        try:
            config = self._collect()
            config.validate(require_team=True)
            command = build_flow_command(
                config,
                root=self._scenario_root,
                window=self._window_title,
                class_name=self._class_name,
            )
        except ConfigError as exc:
            messagebox.showerror("无法启动", str(exc), parent=self)
            return
        self._log("启动： " + " ".join(command))
        env = dict(os.environ)
        env["SCHEMACRAFT_ROOT"] = str(ROOT)
        env["SCHEMACRAFT_LANGUAGE"] = "ja" if config.game_language == "日语（未测试）" else "zh"
        env["SCHEMACRAFT_APP_CONFIG"] = str(self._config_path.resolve())
        src = str(ROOT / "src")
        env["PYTHONPATH"] = src + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUNBUFFERED"] = "1"
        try:
            self._process = subprocess.Popen(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
                cwd=str(ROOT),
            )
        except OSError as exc:
            self._log(f"启动失败：{exc}")
            self._notifier.show(True, f"启动失败，{exc}")
            return
        self._discard.pack_forget()
        self._stopped = False
        self._result = ""
        self._tips.pack_forget()
        self._status.configure(text="运行中…")
        self._run_text.set("停止")
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self) -> None:
        process = self._process
        if process is None or process.stdout is None:
            return
        for line in process.stdout:
            self.after(0, self._log, line.rstrip())
            if "开始处理最终结算" in line:
                self.after(0, self._disable_pause)
            if READY in line:
                self.after(0, self._enable_pause)
        code = process.wait()
        self.after(0, self._script_finished, code)

    def _disable_pause(self) -> None:
        self._pause_button.configure(state="disabled")

    def _enable_pause(self) -> None:
        if self._process is not None:
            self._pause_button.configure(state="normal")

    def _snapshot(self) -> None:
        from ..capture.windows import Window

        frame = None
        try:
            frame = Window.find(title=self._window_title, class_name=self._class_name).grab()
        except Exception as exc:
            self._log(f"未取得游戏画面 {exc}")
        try:
            folder = diagnostics.save("手动保存现场", self._log_text.get("1.0", "end"), frame)
            self._log(f"已保存现场 {folder}")
        except OSError as exc:
            self._log(f"保存现场失败 {exc}")

    def _pause(self) -> None:
        if self._process is None:
            return
        try:
            pause_request(self._process.pid).touch()
        except OSError as exc:
            self._log(f"无法请求暂停，{exc}")
            return
        self._pause_button.configure(state="disabled")
        self._status.configure(text="正在暂停，请等待保存完成…")

    def _refresh_resume(self) -> None:
        self._discard.pack_forget()
        if self._process is not None:
            return
        if journal.pending().exists():
            self._run_text.set("恢复")
            self._status.configure(text="有待核对的操作，保持游戏画面后点击恢复")
        elif checkpoint().exists():
            self._run_text.set("继续")
            self._status.configure(text="已保留续跑记录")
        else:
            self._run_text.set("启动")
            self._status.configure(text="就绪")
            return
        self._discard.pack(side="left", padx=4)

    def _discard_pause(self) -> None:
        if self._process is not None:
            return
        files = [path for path in (checkpoint(), journal.pending()) if path.exists()]
        if not files:
            self._refresh_resume()
            return
        note = "清除后，助手将无法从上次中断的位置继续。"
        if journal.pending() in files:
            note += "尚未核对的操作也将不再恢复或回滚。"
        note += "\n\n保留本局编队、配置和日志，不会重置游戏进度。确认清除？"
        if not messagebox.askyesno("清除续跑记录", note, parent=self, default="no"):
            return
        try:
            for path in files:
                path.unlink(missing_ok=True)
        except OSError as exc:
            messagebox.showerror("未能清除全部记录", str(exc), parent=self)
        else:
            self._log("已清除上次续跑记录。请在游戏中返回图式构筑首页后再启动。")
        self._refresh_resume()

    def _script_finished(self, code: int) -> None:
        self._tips.pack(fill="x", before=self._log_text.master)
        self._pause_button.configure(state="disabled")
        if self._process is not None:
            pause_request(self._process.pid).unlink(missing_ok=True)
        self._process = None
        self._refresh_resume()
        if not journal.pending().exists():
            if checkpoint().exists():
                self._status.configure(text="已暂停" if code == PAUSED else "未恢复，请查看日志")
            else:
                self._log(f"脚本结束，返回码 {code}")
                self._status.configure(text=f"已结束（{code}）")

        if not self._stopped and code != PAUSED:
            if code:
                self._notifier.show(True, f"脚本中断（返回码 {code}），请查看日志和续跑提示。")
            else:
                self._notifier.show("本局失败" in self._result, self._result or "本次作战任务已完成。")
        self._stopped = False
        if self._deferred:
            self._restart_updated()

    def _stop(self) -> None:
        if self._process is None:
            return
        self._stopped = True
        self._log("请求停止…")
        self._process.terminate()
        self._status.configure(text="已停止")

    def _on_close(self) -> None:
        if self._advanced is not None and self._advanced.is_dirty() and not self._advanced.confirm_changes():
            return
        if self._process is not None:
            self._process.terminate()
        self._notifier.close()
        self.destroy()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Schemacraft 助手主界面")
    parser.add_argument("--config", type=Path, default=None)
    parser.add_argument("--root", type=Path, default=None, help="流程场景根目录")
    parser.add_argument("--window", default=DEFAULT_WINDOW)
    parser.add_argument("--class-name", default=DEFAULT_CLASS)
    parser.add_argument("--start", action="store_true")
    args = parser.parse_args(argv)
    app = AppWindow(
        config_path=args.config or DEFAULT_CONFIG,
        scenario_root=args.root or SCENARIO_ROOT,
        window_title=args.window,
        class_name=args.class_name,
    )
    if args.start:
        app.after(850, app._start)
    else:
        app.after(200, partial(app._show_notice, automatic=True))
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

