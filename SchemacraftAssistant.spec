# -*- mode: python ; coding: utf-8 -*-
import os
from pathlib import Path
import tomllib
from PyInstaller.utils.win32.versioninfo import (
    VSVersionInfo, FixedFileInfo, StringFileInfo, StringTable, StringStruct, VarFileInfo, VarStruct,
)

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).resolve()

version = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]["version"]
parts = tuple(map(int, version.split(".")))
assert len(parts) == 4
info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=parts, prodvers=parts, fileType=1, flags=0),
    kids=[StringFileInfo([StringTable("080404B0", [
        StringStruct("FileDescription", "Schemacraft 助手"),
        StringStruct("ProductName", "Schemacraft 助手"),
        StringStruct("FileVersion", version),
        StringStruct("ProductVersion", version),
        StringStruct("OriginalFilename", "SchemacraftAssistant.exe"),
    ])]), VarFileInfo([VarStruct("Translation", [2052, 1200])])],
)
icon = str(ROOT / "src/schemacraft_assistant/app/assistant.ico")
hiddenimports = ["schemacraft_assistant.tools.app_gui"]
hiddenimports += collect_submodules("schemacraft_assistant")


a = Analysis(
    [str(ROOT / "app_entry.py")],
    pathex=[str(ROOT / "src")],
    binaries=[],
    datas=[(icon, "schemacraft_assistant/app")] + [
        (str(ROOT / "data/roster" / group / "*.json"), f"defaults/roster/{group}")
        for group in ("identities", "egos")
    ] + [
        (str(ROOT / "data/strategy" / rel), "defaults/strategy/" + str(Path(rel).parent))
        for rel in ("base/default.json", "base/【默认】黑堂挂机.json")
    ] + [
        (
            str(ROOT / "src" / "schemacraft_assistant" / "flow" / "assets"),
            "schemacraft_assistant/flow/assets",
        ),
        (
            str(ROOT / "src" / "schemacraft_assistant" / "perception" / "assets"),
            "schemacraft_assistant/perception/assets",
        ),
    ],
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["torch", "onnxruntime.training", "onnxruntime.tools", "onnxruntime.transformers"],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name=os.environ.get("SCHEMA_BUILD_NAME", "SchemacraftAssistant"),
    icon=icon,
    version=info,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=os.environ.get("SCHEMA_BUILD_CONSOLE") == "1",
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
