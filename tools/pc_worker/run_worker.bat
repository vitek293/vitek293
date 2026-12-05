@echo off
chcp 65001 >nul
title PC Compute Worker - Luffy / OrthoSlicer
cd /d "%~dp0"

where py >nul 2>nul
if %errorlevel%==0 (
    set "PY=py -3"
) else (
    set "PY=python"
)

echo ============================================================
echo   PC Compute Worker — забирает задачи из GitHub и считает
echo   на этом компьютере (Blender GPU / Python).
echo   Остановить: Ctrl+C или просто закрыть это окно.
echo ============================================================
%PY% "%~dp0worker.py" %*
echo.
echo Воркер остановлен.
pause
