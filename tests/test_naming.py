"""File naming used by the recorder GUI and the CLI (Windows-safe, unique)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from schemacraft_assistant.capture.naming import next_clip_path, slugify, timestamped_path


def test_slugify_keeps_letters_and_digits() -> None:
    assert slugify("LimbusCompany") == "LimbusCompany"
    assert slugify("图式构筑") == "图式构筑"


def test_slugify_replaces_windows_forbidden_characters() -> None:
    assert slugify('a<b>c:d"e/f\\g|h?i*j') == "a_b_c_d_e_f_g_h_i_j"
    assert slugify("  spaced  name  ") == "spaced_name"
    assert slugify("") == "capture"
    assert slugify("x" * 80, max_length=10) == "x" * 10


def test_timestamped_path_uses_stamp_and_collision_suffix(tmp_path: Path) -> None:
    now = datetime(2026, 12, 6, 16, 5, 9)
    first = timestamped_path(tmp_path, "LimbusCompany", now=now)
    assert first.name == "LimbusCompany_20261206_160509.mp4"
    first.write_bytes(b"x")
    second = timestamped_path(tmp_path, "LimbusCompany", now=now)
    assert second.name == "LimbusCompany_20261206_160509-2.mp4"
    second.write_bytes(b"x")
    assert timestamped_path(tmp_path, "LimbusCompany", now=now).name == (
        "LimbusCompany_20261206_160509-3.mp4"
    )


def test_next_clip_path_is_mp4_and_sanitised(tmp_path: Path) -> None:
    path = next_clip_path(tmp_path, "Limbus/Company: 副屏")
    assert path.suffix == ".mp4"
    assert "\\" not in path.name and "/" not in path.name and ":" not in path.name
    assert path.name.startswith("Limbus_Company__副屏_")
