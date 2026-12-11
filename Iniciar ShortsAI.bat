@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\pythonw.exe" (
    ".venv\Scripts\pythonw.exe" "shortsai_app.py"
) else (
    echo No encuentro el entorno virtual .venv.
    echo Ejecuta primero la instalacion indicada en README.md.
    pause
)
