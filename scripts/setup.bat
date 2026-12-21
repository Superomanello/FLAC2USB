@echo off
chcp 65001 >nul
rem Установка зависимостей FLAC2USB (Python 3.11+ должен быть установлен и в PATH)
cd /d "%~dp0.."
echo === Установка зависимостей FLAC2USB ===
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
if errorlevel 1 (
    echo.
    echo ОШИБКА: не удалось установить зависимости. Проверьте, что Python добавлен в PATH.
    pause
    exit /b 1
)
echo.
echo Готово. Запуск: scripts\run.bat
pause
