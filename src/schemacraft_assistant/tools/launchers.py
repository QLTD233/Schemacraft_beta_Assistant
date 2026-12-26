"""Generate double-clickable ``.cmd`` launchers for the capture tools.

The launchers are intentionally written into a data folder (by default
``userdata/tools``) rather than the package, because that is where the
screenshots, templates and recordings live.  Each ``.cmd`` resolves the repo
root relative to itself, pins ``PYTHONPATH`` to ``src``, and finds a Python
that can run the GUI tools (``D:\\Anaconda\\python.exe`` by default, overridable
with ``SCHEMACRAFT_PYTHON``).
"""

from __future__ import annotations

from pathlib import Path

_PYTHON_CMD = """@echo off
rem Sets PYTHON for the launchers. Override with SCHEMACRAFT_PYTHON if needed.
set "PYTHON=%SCHEMACRAFT_PYTHON%"
if not defined PYTHON if exist "D:\\Anaconda\\python.exe" set "PYTHON=D:\\Anaconda\\python.exe"
if not defined PYTHON if exist "%LOCALAPPDATA%\\Programs\\Python313\\python.exe" """ \
"""set "PYTHON=%LOCALAPPDATA%\\Programs\\Python313\\python.exe"
if not defined PYTHON set "PYTHON=python"
exit /b 0
"""

_HEADER = """@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
call "%~dp0_python.cmd"
if not exist "%~dp0..\\..\\src\\schemacraft_assistant" (
  echo [ERROR] Cannot find the repository src folder. Keep these launchers in
  echo         userdata\\tools inside the schemacraft-assistant checkout.
  pause
  exit /b 1
)
set "PYTHONPATH=%~dp0..\\..\\src"
set "PYTHONIOENCODING=utf-8"
"""

_FOOTER = """if errorlevel 1 (
  echo.
  echo [ERROR] The tool exited with an error. Read the message above.
  pause
)
"""

#: file name -> (title shown by echo, command line, pause after success?)
LAUNCHERS: tuple[tuple[str, str, str, bool], ...] = (
    (
        "0-检查环境.cmd",
        "环境检查",
        '"%PYTHON%" -m schemacraft_assistant.tools.selfcheck',
        True,
    ),
    (
        "5-主界面.cmd",
        "主界面：初始/优先人格、寻路模式、额外选项 + 日志",
        '"%PYTHON%" -m schemacraft_assistant.tools.app_gui %*',
        False,
    ),
    (
        "1-整图ROI标注.cmd",
        "整图 ROI 标注（矩形/多边形、复制对齐、嵌套父框 -> JSON + 模板）",
        '"%PYTHON%" -m schemacraft_assistant.tools.roi_gui --shots-dir "%~dp0shots" %*',
        False,
    ),
    (
        "2-框选模板与蒙版.cmd",
        "框选模板：导入/正方/长方/多边形 + 自动或手绘蒙版",
        '"%PYTHON%" -m schemacraft_assistant.tools.template_gui '
        '--template-dir "%~dp0templates" --shots-dir "%~dp0shots" %*',
        False,
    ),
    (
        "3-开始录制.cmd",
        "游戏窗口录制（自动找窗口，按钮停止）",
        '"%PYTHON%" -m schemacraft_assistant.tools.recorder_gui '
        '--output-dir "%~dp0recordings" %*',
        False,
    ),
    (
        "4-截图游戏窗口.cmd",
        "截一张游戏窗口截图",
        '"%PYTHON%" -m schemacraft_assistant.cli shot --window LimbusCompany '
        '--out "%~dp0shots\\shot_latest.png"',
        False,
    ),
    (
        "5-窗口列表.cmd",
        "列出可见窗口与客户区尺寸",
        '"%PYTHON%" -m schemacraft_assistant.cli windows',
        True,
    ),
    (
        "6-识别地图点状图.cmd",
        "截取游戏窗口，累积路线记忆并输出当前地图点状图（含灰色与已通过节点）",
        '"%PYTHON%" -m schemacraft_assistant.cli perceive --window LimbusCompany '
        '--cjk --hud --dark --icons templates --dark-templates templates '
        '--current-template templates/current.png --state shots/route_state.json '
        '--connected-only --auto-pan --burst 5 %*',
        True,
    ),
    (
        "7-截图台.cmd",
        "截图台：游戏预览 + 选文件夹 + 按规则自动编号",
        '"%PYTHON%" -m schemacraft_assistant.tools.shot_gui --folder "%~dp0shots" %*',
        False,
    ),
)


def _launcher_text(command: str, pause_success: bool) -> str:
    body = f'{_HEADER}\n{command}\n'
    if pause_success:
        body += "pause\n"
    body += _FOOTER
    return body.replace("\n", "\r\n")


def _readme_text(directory: Path) -> str:
    lines = [
        "图式构筑 · 工具快捷方式",
        "=" * 40,
        "",
        "双击下面的 .cmd 即可使用（基于仓库 src/ 里的 schemacraft_assistant）：",
        "",
        "  0-检查环境.cmd        先跑这个，确认 Python/Pillow/tkinter/窗口都正常",
        "  1-整图ROI标注.cmd     在整张截图上点选形状（节点、HUD、按钮），输出 JSON 与模板",
        "  2-框选模板与蒙版.cmd  导入或截屏 -> 三种选区 -> 自动/手绘蒙版 -> 保存模板三件套",
        "  3-开始录制.cmd        自动找游戏窗口开始录制，点“停止并保存”结束",
        "  4-截图游戏窗口.cmd    立刻截一张，输出 shots/shot_latest.png",
        "  5-窗口列表.cmd        排查问题时用：列出所有窗口和客户区大小",
        "  6-识别地图点状图.cmd  截当前画面并累积路线记忆，输出节点/连线/类型/骰子与剩余投掷",
        "  7-截图台.cmd          游戏画面预览 + 选文件夹 + 按规则自动编号保存",
        "",
        f"输出目录（都在 {directory}）：",
        "  shots/       截图（ROI 工具、模板工具、4 号快捷方式的截图）",
        "  templates/   模板 PNG / 蒙版 PNG / JSON",
        "  recordings/  录制视频，命名 <窗口标题>_<年月日_时分秒>.mp4",
        "",
        "说明：",
        "  - 游戏请设为「窗口化 2560x1440」（无边框窗口更稳），工具会优先用",
        "    PrintWindow 抓窗口本身，副屏、被遮挡、无焦点都能抓。",
        "  - 截图台（7 号）每条规则记在 shots/naming_rules.json；换文件夹会各自记一条",
        "    前缀/后缀/位数/起始编号，保存前会扫描同目录同格式文件接着编号。",
        "  - 需要换 Python 时，设置环境变量 SCHEMACRAFT_PYTHON 指向 python.exe。",
        "  - 6 号会把每次扫描合并进 shots/route_state.json（新节点、新连线、当前位置）；",
        "    换个位面时加 --reset-state，或加 --plane 2 标记。",
        "    想连屏幕外的一起拼：加 --frames 8 --pan-x 900 --pan-y 0。",
        "  - 这些文件位于 userdata/tools，属于本机工具目录（默认不进 git）。",
        "    重新生成：schemacraft launchers --dir userdata/tools",
        "",
    ]
    return "\r\n".join(lines)


def write_launchers(directory: str | Path, *, python: str | None = None) -> list[Path]:
    """Create the ``.cmd`` launchers, sub-folders and README; return written paths."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    for sub in ("shots", "templates", "recordings"):
        (directory / sub).mkdir(parents=True, exist_ok=True)

    python_cmd = _PYTHON_CMD
    if python:
        pinned = python.replace("%", "%%")
        python_cmd = (
            "@echo off\n"
            f'set "PYTHON={pinned}"\n'
            "exit /b 0\n"
        )

    written: list[Path] = []
    path = directory / "_python.cmd"
    path.write_text(python_cmd.replace("\n", "\r\n"), encoding="ascii", newline="")
    written.append(path)

    for filename, _title, command, pause_success in LAUNCHERS:
        path = directory / filename
        path.write_text(_launcher_text(command, pause_success), encoding="utf-8", newline="")
        written.append(path)

    path = directory / "README.txt"
    path.write_text(_readme_text(directory), encoding="utf-8-sig", newline="")
    written.append(path)
    return written


def describe_launchers(directory: str | Path) -> list[str]:
    """Human-readable list of the expected launchers."""
    directory = Path(directory)
    return [f"{directory / name}  ({title})" for name, title, _cmd, _p in LAUNCHERS]
