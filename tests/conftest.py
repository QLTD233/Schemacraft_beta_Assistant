"""Make ``src/`` importable when the package is not installed (CI + fresh clone)."""

from __future__ import annotations

import contextlib
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


@pytest.fixture(scope="session")
def tk_master():
    """One Tk root for the whole test session.

    Re-creating a ``Tk()`` root after ``destroy()`` is flaky on some Windows
    Tcl/Tk builds (ttk reloads its theme files and can fail mid-teardown), so
    the GUI tests share a single root and build their windows as Toplevels.
    """
    tkinter = pytest.importorskip("tkinter")
    try:
        root = tkinter.Tk()
    except tkinter.TclError as exc:  # pragma: no cover - headless sessions
        pytest.skip(f"no display available for tkinter: {exc}")
    root.withdraw()
    yield root
    with contextlib.suppress(tkinter.TclError):
        root.destroy()


@pytest.fixture
def tk_window(tk_master):
    tkinter = pytest.importorskip("tkinter")
    window = tkinter.Toplevel(tk_master)
    window.withdraw()
    yield window
    with contextlib.suppress(tkinter.TclError):
        window.destroy()


@pytest.fixture
def map_frame():
    from pathlib import Path

    import cv2
    import numpy as np

    path = Path(".agent_work/tools/shots/流程/地图相关/寻路/布局/20261213162217_1.jpg")
    if not path.exists():
        pytest.skip("缺少本地地图截图")
    return cv2.imdecode(np.fromfile(path, np.uint8), 1)
