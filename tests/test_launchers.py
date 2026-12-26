"""The double-click .cmd bundle written into the tools folder."""

from __future__ import annotations

from pathlib import Path

from schemacraft_assistant.tools.launchers import (
    LAUNCHERS,
    describe_launchers,
    write_launchers,
)


def test_write_launchers_creates_all_files(tmp_path: Path) -> None:
    written = write_launchers(tmp_path)
    names = {path.name for path in written}
    assert "_python.cmd" in names
    assert "README.txt" in names
    assert len(LAUNCHERS) == 9
    assert all(Path(tmp_path, name).exists() for name in names)
    assert (tmp_path / "shots").is_dir()
    assert (tmp_path / "templates").is_dir()
    assert (tmp_path / "recordings").is_dir()


def test_batch_files_are_ascii_only_with_crlf(tmp_path: Path) -> None:
    for path in write_launchers(tmp_path):
        if path.suffix != ".cmd" or path.name == "_python.cmd":
            continue
        data = path.read_bytes()
        assert b"\r\n" in data
        assert b"\n" not in data.replace(b"\r\n", b"")
        text = data.decode("ascii")
        assert "chcp 65001" in text
        assert 'set "PYTHONPATH=%~dp0..\\..\\src"' in text


def test_entry_points_target_the_tools(tmp_path: Path) -> None:
    written = write_launchers(tmp_path)
    contents = {
        path.name: path.read_text(encoding="ascii", errors="replace")
        for path in written
        if path.suffix == ".cmd"
    }
    assert "schemacraft_assistant.tools.roi_gui" in contents["1-整图ROI标注.cmd"]
    assert "schemacraft_assistant.tools.template_gui" in contents["2-框选模板与蒙版.cmd"]
    assert "schemacraft_assistant.tools.recorder_gui" in contents["3-开始录制.cmd"]
    assert "schemacraft_assistant.cli shot" in contents["4-截图游戏窗口.cmd"]
    assert "schemacraft_assistant.tools.selfcheck" in contents["0-检查环境.cmd"]
    assert "%*" in contents["1-整图ROI标注.cmd"]


def test_python_wrapper_and_description(tmp_path: Path) -> None:
    python = r"D:\Anaconda\python.exe"
    write_launchers(tmp_path, python=python)
    wrapper = (tmp_path / "_python.cmd").read_text(encoding="ascii")
    assert 'set "PYTHON=' + python + '"' in wrapper
    assert "exit /b 0" in wrapper
    described = describe_launchers(tmp_path)
    assert len(described) == 9
    assert described[0].startswith(str(tmp_path))
