"""Flow: recognise the current game screen and drive the next step.

The flow directory (``shots/流程``) contains one folder per scenario; each
numbered sub-folder is one step with a screenshot and ``sign_*`` / ``sign_ocr_*``
ROI annotations.  ``ScreenBook`` turns that into a screen recogniser.
"""

from __future__ import annotations

from .screens import (
    DEFAULT_THRESHOLD,
    FlowError,
    ScreenBook,
    ScreenMatch,
    ScreenSpec,
    Sign,
    TextField,
    load_book,
    read_texts,
)

__all__ = [
    "DEFAULT_THRESHOLD",
    "FlowError",
    "ScreenBook",
    "ScreenMatch",
    "ScreenSpec",
    "Sign",
    "TextField",
    "load_book",
    "read_texts",
]
