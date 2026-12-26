"""按项目 spec 生成可独立运行的用户端，默认输出至 dist/用户端。"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="打包主界面 exe")
    parser.add_argument("--name", default="SchemacraftAssistant")
    parser.add_argument("--console", action="store_true", help="保留控制台窗口")
    parser.add_argument("--python", default=sys.executable)
    args = parser.parse_args(argv)

    env = dict(os.environ, SCHEMA_BUILD_NAME=args.name, SCHEMA_BUILD_CONSOLE=str(int(args.console)))
    env["PYTHONPATH"] = str(ROOT / "src")
    command = [
        args.python, "-m", "PyInstaller", "--noconfirm", "--distpath", str(ROOT / "dist" / "用户端"),
        str(ROOT / "SchemacraftAssistant.spec"),
    ]
    return subprocess.call(command, cwd=ROOT, env=env)


if __name__ == "__main__":
    raise SystemExit(main())
