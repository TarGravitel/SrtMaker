@echo off
chcp 65001 >nul
cd /d "%~dp0"
python "%~dp0srt_maker.py"
echo.
echo === Скрипт завершился с кодом: %errorlevel% ===
pause