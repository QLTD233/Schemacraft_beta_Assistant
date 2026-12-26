@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
if exist "dist\用户端\SchemacraftAssistant.exe" (
  start "" "dist\用户端\SchemacraftAssistant.exe"
  exit /b
)
if exist "SchemacraftAssistant.exe" (
  start "" "SchemacraftAssistant.exe"
  exit /b
)
set "PYTHONPATH=%CD%\src"
set "PYTHON=python"
if exist ".venv\Scripts\python.exe" set "PYTHON=.venv\Scripts\python.exe"
"%PYTHON%" -m schemacraft_assistant.tools.app_gui
if errorlevel 1 pause
