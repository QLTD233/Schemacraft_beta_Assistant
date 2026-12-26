"""Capture layer: see the game window, record it, author ROI templates, and
control the mouse.

No game memory access and nothing is written inside the game directory. Mouse
input only happens when you call it explicitly (click / drag / wheel). The
imports are lazy so the core pathfinding code does not need the GUI extras.
"""

from __future__ import annotations

from .frame import (
    CANONICAL_HEIGHT,
    CANONICAL_WIDTH,
    CaptureError,
    Frame,
    image_from_file,
    region_from_text,
)
from .input import (
    MAX_PAN_STEP,
    PAN_RATIO,
    InputError,
    click,
    drag,
    focus,
    pan_delta,
    pan_view,
    to_screen,
    wheel,
)
from .naming import next_clip_path, slugify, timestamped_path
from .png import decode_png, encode_rgb_png, write_rgb_png
from .recorder import Recorder, RecordResult
from .windows import (
    DEFAULT_CLASS,
    DEFAULT_TITLE,
    Window,
    WindowInfo,
    WindowNotFound,
    describe_windows,
    enable_dpi_awareness,
    find_window,
    grab_window,
    list_windows,
)

__all__ = [
    "CANONICAL_HEIGHT",
    "CANONICAL_WIDTH",
    "DEFAULT_CLASS",
    "DEFAULT_TITLE",
    "MAX_PAN_STEP",
    "PAN_RATIO",
    "CaptureError",
    "Frame",
    "InputError",
    "RecordResult",
    "Recorder",
    "Window",
    "WindowInfo",
    "WindowNotFound",
    "click",
    "decode_png",
    "describe_windows",
    "drag",
    "enable_dpi_awareness",
    "encode_rgb_png",
    "find_window",
    "focus",
    "grab_window",
    "image_from_file",
    "list_windows",
    "next_clip_path",
    "pan_delta",
    "pan_view",
    "region_from_text",
    "slugify",
    "timestamped_path",
    "to_screen",
    "wheel",
    "write_rgb_png",
]
