"""Window-only capture on Windows via ``PrintWindow`` / desktop ``BitBlt``.

Why this exists
---------------
NVIDIA's Instant Replay records a *display*, not a window: a windowed game on a
secondary monitor is not part of the primary display output and desktop capture
is off by default, so the clip comes back empty. Asking Windows to render the
window itself (``user32.PrintWindow`` with ``PW_RENDERFULLCONTENT``) sidesteps
that entirely - it works on any monitor, keeps working while the window is
covered, and never steals focus.

Backends, in order of preference:

``print``
    ``PrintWindow(hwnd, dc, PW_CLIENTONLY | PW_RENDERFULLCONTENT)``. The
    default. Validated per capture: some overlays/debug layers give a black
    frame instead, which is why ``auto`` checks before accepting it.

``desktop``
    ``GetDC(NULL)`` + ``BitBlt`` of the on-screen rectangle. Reliable when the
    window is visible, black when it is occluded.

``auto``
    Try ``print`` first, validate, fall back to ``desktop`` - and remember the
    winner for the rest of the session.

This module never injects, hooks, or reads game memory; it asks Windows for
pixels the same way the screenshot tool does.
"""

from __future__ import annotations

import ctypes
import sys
import time
from ctypes import wintypes
from dataclasses import dataclass

from .frame import CaptureError, Frame

IS_WINDOWS = sys.platform == "win32"

DEFAULT_TITLE = "LimbusCompany"
DEFAULT_CLASS = "UnityWndClass"
DEFAULT_PROCESS = "LimbusCompany.exe"

if IS_WINDOWS:  # pragma: no cover - platform specific
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

    PW_CLIENTONLY = 0x00000001
    PW_RENDERFULLCONTENT = 0x00000002
    SRCCOPY = 0x00CC0020
    CAPTUREBLT = 0x40000000
    DIB_RGB_COLORS = 0
    BI_RGB = 0
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    SW_RESTORE = 9
    SW_SHOW = 5
    GWL_EXSTYLE = -20
    WS_EX_LAYERED = 0x00080000
    WS_EX_TRANSPARENT = 0x00000020

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", wintypes.DWORD),
            ("biWidth", wintypes.LONG),
            ("biHeight", wintypes.LONG),
            ("biPlanes", wintypes.WORD),
            ("biBitCount", wintypes.WORD),
            ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD),
            ("biXPelsPerMeter", wintypes.LONG),
            ("biYPelsPerMeter", wintypes.LONG),
            ("biClrUsed", wintypes.DWORD),
            ("biClrImportant", wintypes.DWORD),
        ]

    class BITMAPINFO(ctypes.Structure):
        _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]

    # ctypes matches callback types by identity, so build it exactly once.
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    # -- prototypes ------------------------------------------------------ #
    # HANDLEs are 64-bit on x64 while ctypes' default parameter type is a
    # 32-bit int: any handle with the high bit set raises OverflowError, which
    # shows up as capture dying after a few frames. Declare every function.
    user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
    user32.PrintWindow.restype = wintypes.BOOL
    user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.GetClientRect.restype = wintypes.BOOL
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.GetWindowRect.restype = wintypes.BOOL
    user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
    user32.ClientToScreen.restype = wintypes.BOOL
    user32.IsWindow.argtypes = [wintypes.HWND]
    user32.IsWindow.restype = wintypes.BOOL
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.restype = wintypes.BOOL
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.IsIconic.restype = wintypes.BOOL
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowW.restype = wintypes.HWND
    user32.GetForegroundWindow.argtypes = []
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
    user32.EnumWindows.restype = wintypes.BOOL
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextLengthW.restype = ctypes.c_int
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowTextW.restype = ctypes.c_int
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.restype = ctypes.c_int
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.ShowWindow.restype = wintypes.BOOL
    user32.ShowWindowAsync.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.ShowWindowAsync.restype = wintypes.BOOL
    user32.IsZoomed.argtypes = [wintypes.HWND]
    user32.IsZoomed.restype = wintypes.BOOL
    user32.SetWindowPos.argtypes = [
        wintypes.HWND,
        wintypes.HWND,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
    ]
    user32.SetWindowPos.restype = wintypes.BOOL
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.restype = wintypes.BOOL
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetWindowLongW.restype = wintypes.LONG
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.GetWindowDC.argtypes = [wintypes.HWND]
    user32.GetWindowDC.restype = wintypes.HDC
    user32.GetDC.argtypes = [wintypes.HWND]
    user32.GetDC.restype = wintypes.HDC
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    user32.ReleaseDC.restype = ctypes.c_int
    user32.SetProcessDPIAware.argtypes = []
    user32.SetProcessDPIAware.restype = wintypes.BOOL
    user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
    user32.SetProcessDpiAwarenessContext.restype = wintypes.BOOL
    try:
        user32.GetDpiForWindow.argtypes = [wintypes.HWND]
        user32.GetDpiForWindow.restype = wintypes.UINT
    except AttributeError:  # pragma: no cover - pre-1607 Windows
        pass

    gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi32.CreateCompatibleDC.restype = wintypes.HDC
    gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
    gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi32.SelectObject.restype = wintypes.HGDIOBJ
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.DeleteObject.restype = wintypes.BOOL
    gdi32.DeleteDC.argtypes = [wintypes.HDC]
    gdi32.DeleteDC.restype = wintypes.BOOL
    gdi32.BitBlt.argtypes = [
        wintypes.HDC,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.HDC,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.DWORD,
    ]
    gdi32.BitBlt.restype = wintypes.BOOL
    gdi32.GetDIBits.argtypes = [
        wintypes.HDC,
        wintypes.HBITMAP,
        wintypes.UINT,
        wintypes.UINT,
        ctypes.c_void_p,
        ctypes.POINTER(BITMAPINFO),
        wintypes.UINT,
    ]
    gdi32.GetDIBits.restype = ctypes.c_int

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL


class WindowNotFound(RuntimeError):
    """The game window could not be located."""


def enable_dpi_awareness() -> None:
    """Make this process per-monitor DPI aware.

    Without it Windows virtualises coordinates: on a 150% display the client
    area of a 2560x1440 game is reported as 1706x960 and a capture holds only
    the top-left corner of the real image. A *refused* call (already pinned by
    a manifest) is normal; the chain just moves on.
    """
    if not IS_WINDOWS:
        return
    try:
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return
    except AttributeError:  # pragma: no cover - older Windows
        pass
    try:
        if ctypes.windll.shcore.SetProcessDpiAwareness(2) == 0:
            return
    except (AttributeError, OSError):
        pass
    try:
        if user32.SetProcessDPIAware():
            return
    except OSError:  # pragma: no cover - defensive
        pass


def _window_text(hwnd: int) -> str:
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buffer = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buffer, length + 1)
    return buffer.value


def _window_class(hwnd: int) -> str:
    buffer = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buffer, 256)
    return buffer.value


def _process_name(pid: int) -> str:
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(1024)
        buffer = ctypes.create_unicode_buffer(size.value)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            return buffer.value.rsplit("\\", 1)[-1]
    finally:
        kernel32.CloseHandle(handle)
    return ""


def _client_size(hwnd: int) -> tuple[int, int]:
    rect = wintypes.RECT()
    if not user32.GetClientRect(hwnd, ctypes.byref(rect)):
        return (0, 0)
    return (rect.right - rect.left, rect.bottom - rect.top)


def _window_rect(hwnd: int) -> tuple[int, int, int, int]:
    rect = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return (0, 0, 0, 0)
    return (rect.left, rect.top, rect.right, rect.bottom)


def _dpi(hwnd: int) -> int:
    try:
        return int(user32.GetDpiForWindow(hwnd)) or 96
    except AttributeError:  # pragma: no cover - pre-1607 Windows
        return 96


@dataclass(frozen=True, slots=True)
class WindowInfo:
    """One top-level window, as Windows reports it."""

    hwnd: int
    title: str
    class_name: str
    process_name: str
    pid: int
    client_width: int
    client_height: int
    rect: tuple[int, int, int, int]
    dpi: int

    @property
    def client_size(self) -> tuple[int, int]:
        return (self.client_width, self.client_height)

    @property
    def dpi_scale(self) -> float:
        return self.dpi / 96.0

    def describe(self) -> str:
        return (
            f"{self.hwnd} {self.class_name or '?'} "
            f"client={self.client_width}x{self.client_height} "
            f"dpi={self.dpi}({self.dpi_scale:.0%}) "
            f"exe={self.process_name or '?'} title={self.title!r}"
        )


def _collect(hwnd: int, out: list[WindowInfo], min_client: int) -> None:
    if not user32.IsWindowVisible(hwnd):
        return
    title = _window_text(hwnd)
    if not title.strip():
        return
    client_width, client_height = _client_size(hwnd)
    if client_width < min_client or client_height < min_client:
        return
    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    out.append(
        WindowInfo(
            hwnd=hwnd,
            title=title,
            class_name=_window_class(hwnd),
            process_name=_process_name(pid.value),
            pid=pid.value,
            client_width=client_width,
            client_height=client_height,
            rect=_window_rect(hwnd),
            dpi=_dpi(hwnd),
        )
    )


def list_windows(min_client: int = 200) -> list[WindowInfo]:
    """Every visible top-level window with a title and a usable client area."""
    if not IS_WINDOWS:
        return []
    # Physical client sizes require DPI awareness; harmless when already set.
    enable_dpi_awareness()
    found: list[WindowInfo] = []

    def callback(hwnd: int, _lparam: int) -> bool:
        _collect(hwnd, found, min_client)
        return True

    proc = WNDENUMPROC(callback)
    user32.EnumWindows(proc, 0)
    found.sort(key=lambda item: (-(item.client_width * item.client_height), item.title, item.hwnd))
    return found


def find_window(
    title: str | None = DEFAULT_TITLE,
    class_name: str | None = DEFAULT_CLASS,
    exe: str | None = None,
    *,
    min_client: int = 200,
) -> WindowInfo:
    """Locate the game window.

    Filters narrow in order (title substring, window class, executable name);
    when more than one window matches, the largest client area wins, because
    that is the game rather than a splash/progress window.
    """
    if not IS_WINDOWS:
        raise WindowNotFound("window capture requires Windows")
    candidates = list_windows(min_client=min_client)

    def _pick(require_class: bool) -> WindowInfo | None:
        matches = [
            item
            for item in candidates
            if (not exe or item.process_name.lower() == exe.lower())
            and (not title or title.lower() in item.title.lower())
            and (not require_class or not class_name or item.class_name == class_name)
        ]
        if not matches:
            return None
        return max(matches, key=lambda item: item.client_width * item.client_height)

    # Filters narrow in order: full match, then class relaxed (older Unity
    # builds sometimes report a different class), then executable only.
    picked = _pick(True)
    if picked is None and class_name:
        picked = _pick(False)
    if picked is None and exe:
        exe_only = [item for item in candidates if item.process_name.lower() == exe.lower()]
        if exe_only:
            picked = max(exe_only, key=lambda item: item.client_width * item.client_height)
    if picked is not None:
        return picked
    raise WindowNotFound(
        f"找不到窗口 title={title!r} class={class_name!r} exe={exe!r}；"
        "可先运行 `schemacraft windows` 查看当前可见窗口"
    )


class Window:
    """A capture handle on one window's client area."""

    def __init__(self, info: WindowInfo, *, backend: str = "auto") -> None:
        enable_dpi_awareness()
        if backend not in {"auto", "print", "desktop"}:
            raise ValueError(f"unknown capture backend {backend!r}")
        self.info = info
        self.backend = backend
        self._resolved: str | None = None if backend == "auto" else backend
        self.seq = 0

    # -- discovery ------------------------------------------------------ #

    @classmethod
    def find(
        cls,
        title: str | None = DEFAULT_TITLE,
        class_name: str | None = DEFAULT_CLASS,
        exe: str | None = None,
        *,
        backend: str = "auto",
    ) -> Window:
        from .recovery import current_guard

        guard = current_guard()
        if guard is None:
            return cls(find_window(title, class_name, exe), backend=backend)
        start = time.monotonic()
        warned = False
        while True:
            try:
                info = find_window(title, class_name, exe, min_client=0)
                if guard.hwnd is not None and guard.hwnd != info.hwnd:
                    raise CaptureError("原游戏窗口已切换，停止操作")
                window = cls(info, backend=backend)
                if user32.IsIconic(info.hwnd):
                    window.restore_capture()
                return window
            except WindowNotFound:
                if not warned:
                    guard.log("暂未找到游戏窗口，重新查找，最多等待 60 秒")
                    warned = True
                if time.monotonic() - start >= 60 or guard.stop.wait(1):
                    raise

    def restore_capture(self) -> None:
        self.refresh()  # 验证句柄及进程，避免误恢复其他窗口
        if user32.IsIconic(self.info.hwnd):
            user32.ShowWindowAsync(self.info.hwnd, 4)  # SW_SHOWNOACTIVATE
        if self.backend == "auto":
            self._resolved = None

    # -- geometry ------------------------------------------------------- #

    def refresh(self) -> WindowInfo:
        """Refresh the measured client size/rect (the window can be resized)."""
        if not user32.IsWindow(self.info.hwnd):
            raise CaptureError("window no longer exists")
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(self.info.hwnd, ctypes.byref(owner))
        if owner.value != self.info.pid:
            raise CaptureError("原游戏窗口已关闭")
        client_width, client_height = _client_size(self.info.hwnd)
        self.info = WindowInfo(
            hwnd=self.info.hwnd,
            title=_window_text(self.info.hwnd),
            class_name=_window_class(self.info.hwnd),
            process_name=self.info.process_name,
            pid=self.info.pid,
            client_width=client_width,
            client_height=client_height,
            rect=_window_rect(self.info.hwnd),
            dpi=_dpi(self.info.hwnd),
        )
        return self.info

    def client_to_screen(self, x: int, y: int) -> tuple[int, int]:
        point = wintypes.POINT(int(x), int(y))
        if not user32.ClientToScreen(self.info.hwnd, ctypes.byref(point)):
            raise CaptureError(f"ClientToScreen failed for {self.info.hwnd}")
        return (point.x, point.y)

    def set_client_size(self, width: int, height: int) -> tuple[int, int]:
        """Resize the window so its client area is ``width`` × ``height``."""
        if not IS_WINDOWS:  # pragma: no cover - platform specific
            raise CaptureError("窗口尺寸锁定仅支持 Windows")
        hwnd = self.info.hwnd
        if not user32.IsWindow(hwnd):
            raise CaptureError("window no longer exists")
        if user32.IsIconic(hwnd):
            raise CaptureError("请恢复游戏窗口")
        if user32.IsZoomed(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)
        window_rect = wintypes.RECT()
        client_rect = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(window_rect))
        user32.GetClientRect(hwnd, ctypes.byref(client_rect))
        client_w = client_rect.right - client_rect.left
        client_h = client_rect.bottom - client_rect.top
        if (client_w, client_h) == (width, height):
            return (client_w, client_h)
        frame_w = (window_rect.right - window_rect.left) - client_w
        frame_h = (window_rect.bottom - window_rect.top) - client_h
        # SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE
        user32.SetWindowPos(
            hwnd,
            None,
            0,
            0,
            max(1, width + frame_w),
            max(1, height + frame_h),
            0x0002 | 0x0004 | 0x0010,
        )
        self.refresh()
        return self.info.client_size

    def activate(self) -> bool:
        """Bring the window to the foreground (only needed before sending input)."""
        if user32.IsIconic(self.info.hwnd):
            user32.ShowWindow(self.info.hwnd, SW_RESTORE)
        else:
            user32.ShowWindow(self.info.hwnd, SW_SHOW)
        return bool(user32.SetForegroundWindow(self.info.hwnd))

    # -- capture -------------------------------------------------------- #

    def grab(self) -> Frame:
        from ..app.diagnostics import remember
        from .recovery import capture, current_guard

        frame = capture(self)
        guard = current_guard()
        remember(guard.native_frame if guard and guard.native_frame else frame)
        return frame

    def _grab_raw(self) -> Frame:
        """One frame of the client area; raises :class:`CaptureError` on failure."""
        self.refresh()
        width, height = self.info.client_size
        if width <= 0 or height <= 0:
            raise CaptureError(f"window {self.info.hwnd} has an empty client area")

        if self.backend == "auto" and self._resolved is None:
            errors: list[str] = []
            for backend in ("print",):
                try:
                    frame = self._grab_with(backend, width, height)
                except CaptureError as exc:
                    errors.append(f"{backend}: {exc}")
                    continue
                if frame.is_probably_blank():
                    errors.append(f"{backend}: frame is blank")
                    continue
                self._resolved = backend
                return frame
            raise CaptureError("auto capture failed -> " + "; ".join(errors))

        backend = self._resolved or self.backend
        frame = self._grab_with(backend, width, height)
        if self.backend == "auto" and frame.is_probably_blank():
            raise CaptureError("游戏窗口返回空白画面")
        return frame

    def _grab_with(self, backend: str, width: int, height: int) -> Frame:
        source = user32.GetWindowDC(self.info.hwnd) if backend == "print" else user32.GetDC(0)
        if not source:
            raise CaptureError(f"GetDC failed for {backend}")
        memory_dc = gdi32.CreateCompatibleDC(source)
        bitmap = gdi32.CreateCompatibleBitmap(source, width, height)
        previous = gdi32.SelectObject(memory_dc, bitmap)
        try:
            if backend == "print":
                flags = PW_CLIENTONLY | PW_RENDERFULLCONTENT
                if not user32.PrintWindow(self.info.hwnd, memory_dc, flags):
                    raise CaptureError("PrintWindow returned 0")
            else:
                origin_x, origin_y = self.client_to_screen(0, 0)
                if not gdi32.BitBlt(
                    memory_dc,
                    0,
                    0,
                    width,
                    height,
                    source,
                    origin_x,
                    origin_y,
                    SRCCOPY | CAPTUREBLT,
                ):
                    raise CaptureError("BitBlt failed")
            pixels = self._read_pixels(memory_dc, bitmap, width, height)
        finally:
            gdi32.SelectObject(memory_dc, previous)
            gdi32.DeleteObject(bitmap)
            gdi32.DeleteDC(memory_dc)
            user32.ReleaseDC(
                self.info.hwnd if backend == "print" else 0,
                source,
            )
        self.seq += 1
        return Frame(
            width=width,
            height=height,
            pixels=pixels,
            seq=self.seq,
            at=time.time(),
            backend=backend,
        )

    @staticmethod
    def _read_pixels(memory_dc: int, bitmap: int, width: int, height: int) -> bytes:
        info = BITMAPINFO()
        info.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        info.bmiHeader.biWidth = width
        info.bmiHeader.biHeight = -height  # top-down
        info.bmiHeader.biPlanes = 1
        info.bmiHeader.biBitCount = 32
        info.bmiHeader.biCompression = BI_RGB
        buffer = ctypes.create_string_buffer(width * height * 4)
        rows = gdi32.GetDIBits(
            memory_dc,
            bitmap,
            0,
            height,
            buffer,
            ctypes.byref(info),
            DIB_RGB_COLORS,
        )
        if rows != height:
            raise CaptureError(f"GetDIBits returned {rows} rows, expected {height}")
        return bgra_to_rgb(buffer.raw, width, height)


def bgra_to_rgb(raw: bytes, width: int, height: int) -> bytes:
    """Convert a top-down BGRA buffer into tightly packed RGB."""
    expected = width * height * 4
    if len(raw) != expected:
        raise ValueError(f"expected {expected} BGRA bytes, got {len(raw)}")
    try:
        import numpy
    except ImportError:
        pass
    else:
        return bytes(
            numpy.frombuffer(raw, dtype=numpy.uint8)
            .reshape(height, width, 4)[:, :, 2::-1]
            .tobytes()
        )
    try:
        from PIL import Image
    except ImportError:
        pass
    else:
        image = Image.frombuffer("RGBA", (width, height), raw, "raw", "BGRA", 0, 1)
        return image.convert("RGB").tobytes()
    out = bytearray(width * height * 3)
    for index in range(width * height):
        source = index * 4
        target = index * 3
        out[target] = raw[source + 2]
        out[target + 1] = raw[source + 1]
        out[target + 2] = raw[source]
    return bytes(out)


def grab_window(
    title: str | None = DEFAULT_TITLE,
    class_name: str | None = DEFAULT_CLASS,
    exe: str | None = None,
    *,
    backend: str = "auto",
) -> Frame:
    """Convenience: find the window and grab one frame."""
    if not IS_WINDOWS:
        raise CaptureError("window capture requires Windows")
    return Window.find(title, class_name, exe, backend=backend).grab()


def describe_windows(min_client: int = 200) -> list[str]:
    """One human-readable line per visible window, for the ``windows`` command."""
    return [info.describe() for info in list_windows(min_client=min_client)]
