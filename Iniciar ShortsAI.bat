@echo off
setlocal
cd /d "%~dp0"
title ShortsAI - Lanzador

:menu
cls
echo =====================================
echo             SHORTSAI
echo =====================================
echo.
echo  1. Iniciar ShortsAI
echo  2. Buscar actualizaciones
echo  3. Salir
echo.
choice /C 123 /N /M "Selecciona una opcion [1-3]: "

if errorlevel 3 goto end
if errorlevel 2 goto update
if errorlevel 1 goto start

:start
if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" "shortsai_app.py"
) else (
    echo No encuentro el entorno virtual .venv.
    echo Ejecuta primero la instalacion indicada en README.md.
    pause
)
goto end

:update
if not exist ".venv\Scripts\python.exe" (
    echo No encuentro .venv\Scripts\python.exe.
    pause
    goto menu
)
".venv\Scripts\python.exe" "shortsai_updater.py"
goto menu

:end
endlocal
