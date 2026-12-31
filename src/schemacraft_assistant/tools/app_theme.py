"""助手界面配色，与游戏截图识别独立。"""
from __future__ import annotations

import ctypes
import sys
import tkinter as tk
from dataclasses import dataclass
from tkinter import ttk
from typing import Any


@dataclass(frozen=True)
class Palette:
    bg: str
    field: str
    alt: str
    header: str
    text: str
    muted: str
    border: str
    accent: str
    hover: str
    link: str
    weight: str
    selected: str


LIGHT = Palette("#f3f5f8", "#ffffff", "#f5f8fc", "#e5ebf3", "#172234", "#516078",
                "#b8c4d3", "#205da8", "#184a89", "#21588c", "#864b06", "#d6e8ff")
DARK = Palette("#191e26", "#232a35", "#28313d", "#303b4b", "#edf2fa", "#b5c1d2",
               "#516075", "#2869b6", "#205799", "#9acbff", "#ffd27c", "#334f70")


def system_dark() -> bool:
    if sys.platform == "win32":
        import winreg

        try:
            key = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as handle:
                return bool(winreg.QueryValueEx(handle, "AppsUseLightTheme")[0] == 0)
        except OSError:
            pass
    return False


def resolve(mode: str) -> Palette:
    return DARK if mode == "深色" or (mode == "跟随系统" and system_dark()) else LIGHT


def palette(widget: tk.Misc) -> Palette:
    return DARK if widget.winfo_toplevel().cget("background") == DARK.bg else LIGHT


def title_bar(window: Any, dark: bool) -> None:
    if sys.platform != "win32":
        return
    try:
        hwnd = ctypes.c_void_p(int(window.wm_frame(), 0))
        value = ctypes.c_int(dark)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(value), ctypes.sizeof(value))
    except (AttributeError, OSError, ValueError, tk.TclError):
        pass


def apply(root: tk.Tk, p: Palette) -> None:
    style = ttk.Style(root)
    if style.theme_use() != "clam":
        style.theme_use("clam")
    root.configure(background=p.bg)
    style.configure(".", background=p.bg, foreground=p.text, fieldbackground=p.field,
                    bordercolor=p.border, lightcolor=p.bg, darkcolor=p.bg, troughcolor=p.bg,
                    selectbackground=p.accent, selectforeground="white", insertcolor=p.text)
    style.map(".", foreground=[("disabled", p.muted)], background=[("active", p.header)])
    style.configure("Muted.TLabel", foreground=p.muted)
    style.configure("Info.TLabel", foreground=p.link)
    style.configure("TLabelframe.Label", foreground=p.link)
    style.configure("TButton", background=p.field, padding=(6, 4))
    style.map("TButton", background=[("pressed", p.selected), ("active", p.header)],
              bordercolor=[("active", p.link)], lightcolor=[("active", p.header)],
              darkcolor=[("active", p.header)])
    for name in ("TEntry", "TCombobox", "TSpinbox"):
        style.configure(name, arrowcolor=p.text, background=p.header, padding=3)
        style.map(name, fieldbackground=[("disabled", p.bg), ("readonly", p.field)],
                  foreground=[("disabled", p.muted), ("readonly", p.text)],
                  background=[("active", p.selected)], bordercolor=[("focus", p.link)],
                  selectbackground=[("readonly", p.field)], selectforeground=[("readonly", p.text)])
    # 保留复选按钮的独立开关行为，指示器与单选项共用圆点。
    style.layout("TCheckbutton", style.layout("TRadiobutton"))
    for name in ("TCheckbutton", "TRadiobutton"):
        style.configure(name, indicatorbackground=p.field, indicatorforeground=p.text)
        style.map(name, indicatorbackground=[("selected", p.selected), ("active", p.header)],
                  background=[("active", p.header)])
    style.configure("TNotebook.Tab", padding=(12, 5))
    style.map("TNotebook.Tab", background=[("selected", p.selected), ("active", p.header)],
              foreground=[("selected", p.text)])
    style.configure("TScrollbar", background=p.border, arrowcolor=p.text, troughcolor=p.bg)
    style.map("TScrollbar", background=[("active", p.muted), ("pressed", p.link)])
    for key, color in (("background", p.field), ("foreground", p.text),
                       ("selectBackground", p.accent), ("selectForeground", "white")):
        root.option_add("*Listbox." + key, color)
    root.option_add("*Toplevel.background", p.bg)

    def refresh(widget: tk.Misc) -> None:
        if isinstance(widget, tk.Toplevel):
            widget.configure(background=p.bg)
            title_bar(widget, p is DARK)
        elif isinstance(widget, tk.Canvas):
            widget.configure(background=p.bg)
            widget.event_generate("<<PaletteChanged>>")
        elif isinstance(widget, (tk.Text, tk.Listbox)):
            widget.configure(background=p.field, foreground=p.text, selectbackground=p.accent,
                             selectforeground="white", highlightbackground=p.border, highlightcolor=p.link)
        elif isinstance(widget, tk.Button):
            widget.configure(background=p.accent, foreground="white", activebackground=p.hover,
                             activeforeground="white", relief="flat")
        elif isinstance(widget, ttk.Combobox):
            # 已创建的下拉列表不会重新读取 option database。
            box = str(widget) + ".popdown.f.l"
            if root.tk.call("winfo", "exists", box):
                root.tk.call(box, "configure", "-background", p.field, "-foreground", p.text,
                             "-selectbackground", p.accent, "-selectforeground", "white")
        for child in widget.winfo_children():
            refresh(child)

    refresh(root)
    root.after_idle(lambda: title_bar(root, p is DARK))
