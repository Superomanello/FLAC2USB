"""Интеграционный тест GUI: сканирование → выбор альбома → сборка в отдельном потоке."""
from __future__ import annotations

import os
import shutil
import sys
import time
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    except Exception:
        pass

TMP = Path(r"C:\Users\Roman\AppData\Local\Temp\opencode\flac2usb_gui_build")
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
os.environ["LOCALAPPDATA"] = str(TMP / "localappdata")

from PySide6.QtCore import QEventLoop, QTimer, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from app.gui import MainWindow  # noqa: E402
from app.scanner import scan_library  # noqa: E402
from app.settings import Settings  # noqa: E402
from app.style import QSS  # noqa: E402
from tests.make_test_flac import make_library  # noqa: E402

messages = []


def _fake_info(parent, title, text, *a, **k):
    messages.append(("info", title, text))
    return QMessageBox.StandardButton.Ok


def _fake_warn(parent, title, text, *a, **k):
    messages.append(("warn", title, text))
    return QMessageBox.StandardButton.Ok


def _fake_question(parent, title, text, *a, **k):
    messages.append(("question", title, text))
    return QMessageBox.StandardButton.Yes


def pump(ms=100):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def wait_build(win, timeout=180.0):
    t0 = time.time()
    while win._build_running and time.time() - t0 < timeout:
        QApplication.processEvents()
        time.sleep(0.03)
    QApplication.processEvents()
    return not win._build_running


def main() -> int:
    TMP.mkdir(parents=True, exist_ok=True)
    for sub in ("library", "out", "work"):
        shutil.rmtree(TMP / sub, ignore_errors=True)
    lib_dir = TMP / "library"
    out_dir = TMP / "out"
    make_library(lib_dir)

    app = QApplication([])
    app.setStyle("Fusion")
    app.setStyleSheet(QSS)
    QMessageBox.information = staticmethod(_fake_info)  # type: ignore[assignment]
    QMessageBox.warning = staticmethod(_fake_warn)  # type: ignore[assignment]
    QMessageBox.question = staticmethod(_fake_question)  # type: ignore[assignment]

    s = Settings(library_root=str(lib_dir), output_dir=str(out_dir), work_dir=str(TMP / "work"),
                 audio_mode="lpcm", verify_integrity=True, skip_existing=True)
    win = MainWindow(s)
    win._closing = True
    win.resize(1380, 920)
    win.show()
    pump(150)

    lib = scan_library(lib_dir, use_cache=False)
    win.library = lib
    win._closing = False
    win.lib_stats_label.setText(f"Альбомов: {len(lib.albums)} • Треков: {len(lib.tracks)}")
    win._run_search()
    pump(100)
    # Выбираем «Кино»
    for i in range(win.results_list.count()):
        r = win.results_list.item(i).data(Qt.ItemDataRole.UserRole)
        if r is not None and getattr(r, "kind", "") == "album" and r.subtitle == "Кино":
            win.results_list.setCurrentRow(i)
            break
    pump(150)
    assert win.selected_item is not None and win.selected_item.artist == "Кино", "альбом не выбран"
    assert win.tracks_table.rowCount() == 3
    # Снимаем галочки со 2 и 3 трека — собираем только первый
    for row in (1, 2):
        win.tracks_table.item(row, 0).setCheckState(Qt.CheckState.Unchecked)
    pump(50)
    assert "1 трек" in win.summary_label.text() and "из 3" in win.summary_label.text(), win.summary_label.text()
    assert win.build_btn.isEnabled(), "кнопка сборки должна быть активна"
    print("сводка до сборки:", win.summary_label.text())
    print("место:", win.capacity_label.text())

    # Запуск обычной сборки через кнопку
    win._on_build_clicked()
    pump(100)
    assert win._build_running, "сборка не запустилась"
    assert not win.build_btn.isEnabled() and win.stop_btn.isEnabled()
    ok = wait_build(win)
    print("сборка завершена:", ok, "| результат:", win.last_result)
    assert ok and win.last_result is not None
    res = win.last_result
    assert res.ok == 1 and res.errors == 0, f"ok={res.ok} err={res.errors} {res.error_messages}"
    assert (out_dir / "Kino - Gruppa krovi (1988)" / "01 - Gruppa krovi.avi").is_file(), \
        f"нет файла в {out_dir}; файлы: {list(out_dir.rglob('*'))}"
    assert (Path(TMP / "work") / "last_build.json").is_file(), "нет last_build.json"
    assert win.repeat_btn.isEnabled(), "кнопка повтора должна быть активна"
    print("прогресс:", win.progress_label.text())
    print("журнал (последние 4 строки):")
    for line in win.log_edit.toPlainText().splitlines()[-4:]:
        print("   ", line)
    infos = [m for m in messages if m[0] == "info"]
    assert infos and "Сборка завершена" in infos[-1][1], f"нет сообщения об успехе: {messages}"

    # Повторная сборка (кнопка «Повторить последнюю»): должна пропустить готовый файл
    messages.clear()
    win._repeat_last()
    pump(100)
    assert win._build_running, "повторная сборка не запустилась"
    assert wait_build(win), "повторная сборка зависла"
    res2 = win.last_result
    print("повтор:", res2)
    assert res2 is not None and res2.skipped == 1 and res2.ok == 0 and res2.errors == 0, str(res2)

    # Тестовый набор из 1 трека (20 с) — проверяем кнопку целиком
    messages.clear()
    win._on_test_clicked()
    pump(100)
    assert win._build_running, "тестовая сборка не запустилась"
    assert wait_build(win, timeout=240), "тестовая сборка зависла"
    res3 = win.last_result
    print("тестовый набор:", res3.ok, res3.skipped, res3.errors, res3.total_bytes)
    assert res3 is not None and res3.ok == 3 and res3.errors == 0, str(res3)
    tdir = out_dir / "_TEST_BBK"
    names = sorted(p.name for p in tdir.glob("*.avi"))
    assert names == ["TEST_01_LPCM.avi", "TEST_02_AC3.avi", "TEST_03_MP3.avi"], names
    for p in sorted(tdir.glob("*.avi")):
        print("   ", p.name, round(p.stat().st_size / 1048576, 2), "МБ")
    assert win.open_btn.isEnabled()
    win.grab().save(str(TMP / "shot_after_build.png"))
    print("снимок после сборки:", TMP / "shot_after_build.png")

    # Переключение режима на AC3 и проверка предупреждения
    idx = win.mode_combo.findData("mp3")
    win.mode_combo.setCurrentIndex(idx)
    pump(80)
    assert win.lossy_warn_label.isVisible(), "нет предупреждения для режима с потерями"
    print("режим MP3:", win.summary_label.text())

    # Кнопка «Очистить флешку» — на имитации съёмной флешки (реальную не трогаем)
    import app.gui as gui_mod
    from app.utils import DriveInfo
    fake_root = TMP / "fake_flash"
    shutil.rmtree(fake_root, ignore_errors=True)
    (fake_root / "BBK_USB" / "Old Album").mkdir(parents=True)
    (fake_root / "BBK_USB" / "Old Album" / "01 - Old.avi").write_bytes(b"x" * 1000)
    (fake_root / "BBK_USB" / "_TEST_BBK").mkdir(parents=True)
    (fake_root / "BBK_USB" / "_TEST_BBK" / "TEST_01_LPCM.avi").write_bytes(b"y" * 500)
    fake = DriveInfo(root=str(fake_root), letter="Z:", label="FAKEUSB", filesystem="FAT16",
                     drive_type=2, total=2_000_000_000, free=1_000_000_000)
    orig_dfp = gui_mod.drive_for_path
    gui_mod.drive_for_path = lambda p: fake  # type: ignore[assignment]
    try:
        win.drive_combo.blockSignals(True)
        win.drive_combo.clear()
        win.drive_combo.addItem(fake.display, "Z:\\")
        win.drive_combo.setCurrentIndex(0)
        win.drive_combo.blockSignals(False)
        win.target_dir = fake_root
        assert win._clearable_drive() is fake
        win._update_buttons()
        assert win.clear_drive_btn.isEnabled(), "кнопка очистки не активна для съёмной флешки"
        messages.clear()
        win._on_clear_drive_clicked()
        assert win._clear_running, "очистка флешки не запустилась"
        t0 = time.time()
        while win._clear_running and time.time() - t0 < 30:
            QApplication.processEvents()
            time.sleep(0.03)
        QApplication.processEvents()
        assert not win._clear_running, "очистка флешки зависла"
        left = sorted(p.name for p in fake_root.iterdir())
        assert left == [], f"на флешке остались файлы: {left}"
        assert any(m[0] == "info" and "Флешка очищена" in m[1] for m in messages), messages
        assert any(m[0] == "question" for m in messages), messages
        print("очистка флешки (имитация): OK, осталось", left)
    finally:
        gui_mod.drive_for_path = orig_dfp  # type: ignore[assignment]
        win._closing = True

    win.close()
    pump(100)
    print("GUI BUILD TEST OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
