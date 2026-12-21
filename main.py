"""Точка входа FLAC2USB."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def _selftest(outfile: str = "") -> int:
    """Проверка встроенных компонентов без запуска GUI (для диагностики собранного EXE)."""
    info = {"ok": False, "version": "", "ffmpeg": "", "ffprobe": "", "ffmpeg_ok": False, "qt": False}
    try:
        from app import __version__
        from app.ffmpeg import _run_capture, ffmpeg_path, ffprobe_path
        info["version"] = __version__
        ff = ffmpeg_path()
        fp = ffprobe_path()
        info["ffmpeg"] = str(ff)
        info["ffprobe"] = str(fp)
        rc, out, err = _run_capture([str(ff), "-hide_banner", "-version"], timeout=60)
        rc2, out2, err2 = _run_capture([str(fp), "-hide_banner", "-version"], timeout=60)
        info["ffmpeg_ok"] = (rc == 0 and "ffmpeg version" in out.lower() and rc2 == 0 and "ffprobe version" in out2.lower())
        # Проверяем наличие soxr и нужных кодеков
        rc3, enc, _ = _run_capture([str(ff), "-hide_banner", "-encoders"], timeout=60)
        rc4, flt, _ = _run_capture([str(ff), "-hide_banner", "-h", "filter=aresample"], timeout=60)
        info["encoders_ok"] = all(x in enc for x in ("libxvid", "libmp3lame", "ac3", "pcm_s16le"))
        info["soxr_available"] = "soxr" in flt and "Requested resampling engine is unavailable" not in err
        from PySide6 import QtCore  # noqa: F401
        import PIL  # noqa: F401
        import mutagen  # noqa: F401
        info["qt"] = True
        info["pil"] = getattr(PIL, "__version__", "")
        info["mutagen"] = getattr(mutagen, "version_string", "")
        info["ok"] = bool(info["ffmpeg_ok"] and info["encoders_ok"] and info["soxr_available"] and info["qt"])
    except Exception as exc:  # noqa: BLE001
        info["error"] = f"{type(exc).__name__}: {exc}"
    payload = json.dumps(info, ensure_ascii=False, indent=2)
    if outfile:
        try:
            Path(outfile).write_text(payload, encoding="utf-8")
        except Exception:
            pass
    elif sys.stdout is not None:
        try:
            print(payload)
        except Exception:
            pass
    return 0 if info.get("ok") else 1


def _write_json(path: str, payload: dict) -> None:
    if not path:
        return
    try:
        Path(path).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def _build_test(argv: list) -> int:
    """Диагностика собранного EXE: сборка первого альбома из папки без GUI.

    Использование: FLAC2USB.exe --build-test <папка_с_flac> <папка_вывода> <итог.json>
    """
    res_file = ""
    info = {"ok": False}
    try:
        idx = argv.index("--build-test")
        lib_dir = Path(argv[idx + 1])
        out_dir = Path(argv[idx + 2])
        res_file = argv[idx + 3] if idx + 4 <= len(argv) else ""
        work_dir = out_dir.parent / "work_build_test"
        import threading
        from app.models import SelectedItem
        from app.renderer import BuildCallbacks, make_plan_from_item, run_build
        from app.scanner import scan_library

        class Cb(BuildCallbacks):
            def __init__(self):
                self.logs = []

            def log(self, message: str) -> None:
                self.logs.append(message)

            def progress(self, overall: float, track_index: int, message: str) -> None:
                pass

            def track_done(self, index: int, status: str, actual_bytes: int, error: str) -> None:
                pass

        lib = scan_library(lib_dir, use_cache=False)
        info["albums"] = len(lib.albums)
        info["tracks"] = len(lib.tracks)
        if not lib.albums:
            info["error"] = "в папке не найдено FLAC-альбомов"
            _write_json(res_file, info)
            return 1
        album = lib.albums[0]
        item = SelectedItem(kind="album", artist=album.artist, album=album.title, title=album.title,
                            tracks=list(album.tracks))
        plan = make_plan_from_item(item, out_dir, work_dir, audio_mode="lpcm", verify_integrity=True,
                                   skip_existing=False, short_names=False)
        cb = Cb()
        res = run_build(plan, threading.Event(), cb)
        info.update({
            "ok": bool(res.ok > 0 and res.errors == 0 and not res.cancelled),
            "built": res.ok, "skipped": res.skipped, "errors": res.errors,
            "total_bytes": res.total_bytes,
            "files": [{"name": tp.output_name, "path": str(tp.output_path), "exists": tp.output_path.is_file(),
                       "bytes": tp.actual_bytes, "status": tp.status} for tp in plan.tracks],
            "error_messages": res.error_messages,
            "log_tail": cb.logs[-25:],
        })
        _write_json(res_file, info)
        return 0 if info["ok"] else 1
    except Exception as exc:  # noqa: BLE001
        info["error"] = f"{type(exc).__name__}: {exc}"
        _write_json(res_file, info)
        return 1


def _gui_smoke(argv: list) -> int:
    """Диагностика собранного EXE: создать окно без экрана и сохранить снимок.

    Использование: FLAC2USB.exe --gui-smoke <снимок.png> <итог.json>
    """
    res_file = ""
    info = {"ok": False}
    try:
        idx = argv.index("--gui-smoke")
        png = argv[idx + 1]
        res_file = argv[idx + 2] if idx + 3 <= len(argv) else ""
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        if os.name == "nt" and Path(r"C:\Windows\Fonts").is_dir():
            os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
        # Изолируем данные диагностического запуска, чтобы --gui-smoke никогда не затирал
        # настоящие settings.json и кэш библиотеки пользователя.
        base = Path(png).with_suffix("")
        os.environ["FLAC2USB_DATA_DIR"] = str(base / "data")
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication
        from app.gui import MainWindow
        from app.settings import Settings
        from app.style import QSS

        app = QApplication([])
        app.setStyle("Fusion")
        app.setStyleSheet(QSS)
        s = Settings(library_root="", output_dir=str(base / "out"), work_dir=str(base / "work"),
                     verify_integrity=True, skip_existing=True)
        win = MainWindow(s)
        win._closing = True
        win.resize(1380, 900)
        win.show()

        def finish() -> None:
            try:
                win.grab().save(png)
                info["ok"] = Path(png).is_file()
                info["screenshot"] = png
                info["title"] = win.windowTitle()
            except Exception as exc:  # noqa: BLE001
                info["error"] = f"{type(exc).__name__}: {exc}"
            win.close()
            app.quit()

        QTimer.singleShot(600, finish)
        app.exec()
        _write_json(res_file, info)
        return 0 if info.get("ok") else 1
    except Exception as exc:  # noqa: BLE001
        info["error"] = f"{type(exc).__name__}: {exc}"
        _write_json(res_file, info)
        return 1


def main() -> int:
    argv = sys.argv[1:]
    if "--selftest" in argv:
        idx = argv.index("--selftest")
        out = argv[idx + 1] if idx + 1 < len(argv) else ""
        return _selftest(out)
    if "--build-test" in argv:
        return _build_test(argv)
    if "--gui-smoke" in argv:
        return _gui_smoke(argv)

    # Красивая группировка окна в панели задач Windows
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("FLAC2USB.BBK")  # type: ignore[attr-defined]
        except Exception:
            pass

    from app.logutil import get_logger
    from app.gui import run_app

    logger = get_logger()
    logger.info("Запуск FLAC2USB")
    try:
        return run_app(sys.argv)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Критическая ошибка приложения")
        try:
            from PySide6.QtWidgets import QApplication, QMessageBox
            app = QApplication.instance() or QApplication(sys.argv)
            QMessageBox.critical(None, "FLAC2USB — критическая ошибка",
                                 f"Произошла ошибка:\n{exc}\n\nПодробности в журнале:\n"
                                 r"%LOCALAPPDATA%\FLAC2USB\logs\app.log")
        except Exception:
            pass
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
