"""画面尺寸自动锁定与分辨率适配参数。"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from schemacraft_assistant.app.config import AppConfig, ConfigError, load_config, save_config
from schemacraft_assistant.app.options import build_flow_command
from schemacraft_assistant.capture import resolution
from schemacraft_assistant.flow import session


def test_parse_resolution_variants() -> None:
    assert resolution.parse_resolution("2560x1440") == (2560, 1440)
    assert resolution.parse_resolution("1920×1080") == (1920, 1080)
    assert resolution.parse_resolution(" 1280 * 720 ") == (1280, 720)
    with pytest.raises(ValueError):
        resolution.parse_resolution("big")
    with pytest.raises(ValueError):
        resolution.parse_resolution("320x240")


def test_locker_repairs_client_size_and_logs() -> None:
    class FakeWindow:
        def __init__(self) -> None:
            self.info = SimpleNamespace(client_width=2582, client_height=1496)
            self.calls: list[tuple[int, int]] = []

        def set_client_size(self, width: int, height: int) -> tuple[int, int]:
            self.calls.append((width, height))
            self.info.client_width = width
            self.info.client_height = height
            return (width, height)

    window = FakeWindow()
    messages: list[str] = []
    locker = resolution.ResolutionLocker(window, 2560, 1440, log=messages.append)
    assert locker.check_once() is True
    assert window.calls == [(2560, 1440)]
    assert any("已自动锁定" in message for message in messages)
    # 已一致时不重复调用 SetWindowPos。
    assert locker.check_once() is True
    assert window.calls == [(2560, 1440)]


def test_locker_reports_error_and_recovers() -> None:
    class FlakyWindow:
        def __init__(self) -> None:
            self.info = SimpleNamespace(client_width=800, client_height=600)
            self.fail = True

        def set_client_size(self, width: int, height: int) -> tuple[int, int]:
            if self.fail:
                raise RuntimeError("window gone")
            self.info.client_width = width
            self.info.client_height = height
            return (width, height)

    window = FlakyWindow()
    messages: list[str] = []
    locker = resolution.ResolutionLocker(window, 2560, 1440, log=messages.append)
    assert locker.check_once() is False
    assert any("自动锁定画面尺寸暂未成功" in message for message in messages)
    window.fail = False
    assert locker.check_once() is True


def test_config_resolution_roundtrip_and_validation(tmp_path: Path) -> None:
    path = tmp_path / "app_config.json"
    config = AppConfig(resolution="1920×1080", lock_resolution=True)
    save_config(config, path)
    loaded = load_config(path)
    assert loaded.resolution == "1920×1080"
    assert loaded.lock_resolution is True
    with pytest.raises(ConfigError):
        AppConfig(resolution="999x999").validate()


def test_build_flow_command_passes_resolution_flags() -> None:
    from schemacraft_assistant.app.config import TeamSlot

    team = [
        TeamSlot("01", "", 0, ""),
        TeamSlot("02", "", 0, ""),
        TeamSlot("03", "", 0, ""),
        TeamSlot("04", "", 0, ""),
    ]
    base = AppConfig(initial_team=team, priority=TeamSlot("01", "LCB 罪人", 0, "10101"), run_mode="continuous")
    plain = build_flow_command(base)
    assert "--resolution" in plain and "2560x1440" in plain
    assert "--lock-resolution" in plain
    locked = AppConfig(
        initial_team=team,
        priority=TeamSlot("01", "LCB 罪人", 0, "10101"),
        run_mode="continuous",
        resolution="1920×1080",
        lock_resolution=True,
    )
    command = build_flow_command(locked)
    assert command[command.index("--resolution") + 1] == "1920x1080"
    assert "--lock-resolution" in command


def test_grab_game_normalizes_non_2560_and_click_scales(monkeypatch: pytest.MonkeyPatch) -> None:
    frame = SimpleNamespace(width=1280, height=720, pixels=bytes(1280 * 720 * 3))
    window = SimpleNamespace(grab=lambda: frame, info=SimpleNamespace(client_width=1280, client_height=720))
    img = session.grab_game(window)
    assert img.shape == (1440, 2560, 3)

    clicks: list[tuple[float, float]] = []
    monkeypatch.setattr(session, "click", lambda _w, x, y, **_kw: clicks.append((round(x, 2), round(y, 2))))
    session._click_scaled(window, 2560, 1440)
    session._click_scaled(window, 1280, 720)
    assert clicks == [(1280.0, 720.0), (640.0, 360.0)]


def test_grab_game_accepts_slightly_off_height() -> None:
    frame = SimpleNamespace(width=2560, height=1439, pixels=bytes(2560 * 1439 * 3))
    window = SimpleNamespace(grab=lambda: frame, info=SimpleNamespace(client_width=2560, client_height=1439))
    img = session.grab_game(window)
    assert img.shape == (1439, 2560, 3)
    assert img.dtype == np.uint8
