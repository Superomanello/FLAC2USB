@echo off
chcp 65001 >nul
rem Автотесты конвейера и GUI (используют только синтетические FLAC во временной папке)
cd /d "%~dp0.."
echo === Тесты конвейера ===
python tests\run_tests.py
if errorlevel 1 goto fail
echo.
echo === Тесты GUI (без экрана, offscreen) ===
python tests\gui_build_test.py
if errorlevel 1 goto fail
echo.
echo Все тесты пройдены.
pause
exit /b 0
:fail
echo.
echo ТЕСТЫ НЕ ПРОЙДЕНЫ.
pause
exit /b 1
