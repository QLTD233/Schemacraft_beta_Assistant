# 发布约定

公开标签使用三段版本号，如 `v0.1.0`。源码和 EXE 使用四段版本号，如 `0.1.0.0`。同一公开版本下的本地小修不会触发更新。

| 位置 | 含义 | 调整时机 |
|---|---|---|
| 第一段 | 测试期前缀 | 保持 0 |
| 第二段 | 大版本 | 仅在项目负责人核实重大改动后调整 |
| 第三段 | 小版本 | 集中解决一批问题或完成阶段功能后递增，第四段归零 |
| 第四段 | 本地修正 | 零散修复时递增，通常留在本地 |

1. 同步 `pyproject.toml`、`src/schemacraft_assistant/__init__.py`、README 和更新日志。确认第四段为零。检查适配标记、名册和预设，保留已有用户数据。
2. 提交公开源码和运行必需的模板。请勿提交个人方案、游戏存档、日志、调试截图或 EXE。
3. 推送 main 和新标签，例如 `git push origin v0.1.0`。仅三段标签与程序版本相符时才会发布。不要覆盖已经发布的版本。
4. Windows release 工作流运行发布测试、打包并检查 EXE 版本。若存在上一正式版，工作流按 PyInstaller 归档条目生成补丁，回放并核对 SHA-256。仅在补丁比全量文件小时发布补丁。
5. 核对 Releases 中的 EXE、SHA256SUMS.txt 及适用时的补丁。可用 PowerShell 的 `Get-FileHash .\SchemacraftAssistant.exe -Algorithm SHA256` 核对本地下载件。

如需离线生成附件，在完成 README 的构建步骤后设置 `$env:PYTHONPATH="src"`，执行 `python tools/prepare_release.py v0.1.0`。后续版本可通过 `--previous` 指定上一正式版 EXE。每次请用空输出目录，默认输出至 `dist/release`。

内置预设源文件为 `data/strategy/base/黑堂挂机.json`。用户保存的同名配置位于 `data/strategy/weights/identities`。
