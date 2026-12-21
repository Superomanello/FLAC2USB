@echo off
chcp 65001 >nul
rem Сборка standalone FLAC2USB.exe (PyInstaller, один файл, без консоли)
cd /d "%~dp0.."
echo === Сборка FLAC2USB.exe ===
python -m PyInstaller --noconfirm --clean FLAC2USB.spec
if errorlevel 1 (
    echo.
    echo ОШИБКА сборки. Убедитесь, что установлены зависимости: scripts\setup.bat
    pause
    exit /b 1
)
echo.
echo Готово: dist\FLAC2USB.exe
echo Проверка встроенных компонентов:
"dist\FLAC2USB.exe" --selftest "%TEMP%\flac2usb_selftest.json"
type "%TEMP%\flac2usb_selftest.json"
echo.
pause
