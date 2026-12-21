@echo off
chcp 65001 >nul
rem Запуск FLAC2USB из исходников
cd /d "%~dp0.."
python main.py %*
if errorlevel 1 pause
