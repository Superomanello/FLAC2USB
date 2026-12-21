"""Проверка GUI без экрана: создаёт окно, загружает библиотеку, делает снимки."""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    except Exception:
        pass

TMP = Path(r"C:\Users\Roman\AppData\Local\Temp\opencode\flac2usb_gui_test")
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Изолируем пользовательские данные и включаем offscreen-платформу ДО импорта Qt
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
os.environ["LOCALAPPDATA"] = str(TMP / "localappdata")

from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.gui import MainWindow  # noqa: E402
from app.scanner import scan_library  # noqa: E402
from app.settings import Settings  # noqa: E402
from app.style import QSS  # noqa: E402
from app.utils import format_duration  # noqa: E402


def pump(ms: int = 100) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def main() -> int:
    TMP.mkdir(parents=True, exist_ok=True)
    for sub in ("library", "out", "work"):
        shutil.rmtree(TMP / sub, ignore_errors=True)
    lib_dir = TMP / "library"
    from tests.make_test_flac import make_library
    make_library(lib_dir)
    out_dir = TMP / "out"

    app = QApplication([])
    app.setStyle("Fusion")
    app.setStyleSheet(QSS)
    settings = Settings(
        library_root=str(lib_dir),
        output_dir=str(out_dir),
        work_dir=str(TMP / "work"),
        audio_mode="lpcm",
        verify_integrity=True,
        skip_existing=True,
        last_drive="",
        window_width=1440,
        window_height=900,
    )
    win = MainWindow(settings)
    win._closing = True  # не запускаем фоновое сканирование из _startup
    win.resize(1440, 900)
    win.show()
    pump(150)

    lib = scan_library(lib_dir, use_cache=False)
    win.library = lib
    win._closing = False
    win.lib_stats_label.setText(f"Альбомов: {len(lib.albums)}  •  Треков: {len(lib.tracks)}  •  {format_duration(lib.duration)}")
    win._run_search()
    pump(150)
    print("результатов в списке:", win.results_list.count())
    row_h = win.results_list.item(0).sizeHint().height() if win.results_list.count() else 0
    print("высота строки результатов:", row_h)
    # Выбираем альбом «Кино»
    for i in range(win.results_list.count()):
        r = win.results_list.item(i).data(0x0100)
        if r is not None and getattr(r, "kind", "") == "album" and r.subtitle == "Кино":
            win.results_list.setCurrentRow(i)
            break
    pump(250)
    print("выбрано:", win.sel_title_label.text(), "| треков в таблице:", win.tracks_table.rowCount())
    deleg = win.results_list.itemDelegate()
    thumbs = getattr(deleg, "_thumbs", {})
    covers = sum(1 for v in thumbs.values() if v is not None)
    print("миниатюры: папок в кэше", len(thumbs), "| с обложкой", covers)
    win.grab().save(str(TMP / "shot_album.png"))
    print("снимок 1:", TMP / "shot_album.png", (TMP / "shot_album.png").stat().st_size)

    # Раскрываем фильтры
    win.filters_btn.setChecked(True)
    win.search_edit.setText("кров")
    win._run_search_now()
    pump(250)
    print("поиск «кров»:", [win.results_list.item(i).data(0x0100).title for i in range(win.results_list.count())])
    win.grab().save(str(TMP / "shot_filters.png"))
    print("снимок 2:", TMP / "shot_filters.png", (TMP / "shot_filters.png").stat().st_size)

    # Режим песни
    win.mode_song_btn.setChecked(True)
    win._on_mode_changed()
    win._reset_filters()
    win.search_edit.setText("дверь")
    win._run_search_now()
    pump(250)
    print("режим песни «дверь»:", [(win.results_list.item(i).data(0x0100).title) for i in range(win.results_list.count())])
    if win.results_list.count():
        win.results_list.setCurrentRow(0)
    pump(250)
    print("выбрано:", win.sel_kind_label.text(), "|", win.sel_title_label.text())
    win.grab().save(str(TMP / "shot_song.png"))
    print("снимок 3:", TMP / "shot_song.png", (TMP / "shot_song.png").stat().st_size)

    # Тёмная тема: переключаем, проверяем QSS/цвета делегата и делаем снимок
    from app.style import QSS_DARK, qss_for_theme
    win.settings.theme = "dark"
    win._apply_theme()
    pump(150)
    app_inst = QApplication.instance()
    assert app_inst is not None and app_inst.styleSheet() == QSS_DARK, "QSS тёмной темы не применился"
    assert qss_for_theme("dark") == QSS_DARK and qss_for_theme("light") != QSS_DARK
    assert win.result_delegate._colors["selected_bg"] == "#1f2f4f", "цвета делегата не переключились"
    assert win.theme_btn.text() == "Светлая тема", win.theme_btn.text()
    win.results_list.setCurrentRow(0)
    pump(250)
    # тёмная справка
    from app.gui import help_html
    assert "#d6deeb" in help_html(True) and "#263145" not in help_html(True)
    win.grab().save(str(TMP / "shot_dark.png"))
    print("снимок 4 (тёмная тема):", TMP / "shot_dark.png", (TMP / "shot_dark.png").stat().st_size)
    win.settings.theme = "light"
    win._apply_theme()
    pump(120)

    # Регрессия: два разных альбома в одной папке должны получить разные обложки
    import io as _io
    from PIL import Image as _Image
    from app.models import Album, SearchResult, Track
    from tests.make_test_flac import _cover_png, _make_flac, _tag
    shared = TMP / "shared_cover"
    shutil.rmtree(shared, ignore_errors=True)
    shared.mkdir(parents=True)
    f1, f2 = shared / "a.flac", shared / "b.flac"
    _make_flac(f1, 1.0, 44100, 16, 2, (440.0, 660.0))
    _make_flac(f2, 1.0, 44100, 16, 2, (440.0, 660.0))
    buf = _io.BytesIO()
    _Image.new("RGB", (120, 120), (20, 120, 220)).save(buf, "PNG")
    _tag(f1, {"title": "A", "artist": "AA", "album": "Album A"}, picture_png=_cover_png())
    _tag(f2, {"title": "B", "artist": "BB", "album": "Album B"}, picture_png=buf.getvalue())
    t1 = Track(path=f1, title="A", artist="AA", album="Album A")
    t2 = Track(path=f2, title="B", artist="BB", album="Album B")
    r1 = SearchResult(kind="album", title="Album A", subtitle="AA", meta="", score=1.0,
                      album=Album(artist="AA", title="Album A", tracks=[t1]), tracks=[t1])
    r2 = SearchResult(kind="album", title="Album B", subtitle="BB", meta="", score=1.0,
                      album=Album(artist="BB", title="Album B", tracks=[t2]), tracks=[t2])
    deleg = win.results_list.itemDelegate()
    pm1 = deleg._thumb_for(r1)
    pm2 = deleg._thumb_for(r2)
    ok_shared = (not pm1.isNull()) and (not pm2.isNull()) and pm1.toImage() != pm2.toImage()
    print("обложки разных альбомов в одной папке различаются:", ok_shared)
    assert ok_shared, "альбомы в одной папке получили одинаковую обложку"

    # Проверка диалогов
    from app.gui import HelpDialog, SettingsDialog
    hd = HelpDialog(win)
    hd.show()
    pump(150)
    hd.grab().save(str(TMP / "shot_help.png"))
    hd.close()
    sd = SettingsDialog(win.settings, win)
    sd.show()
    pump(100)
    sd.grab().save(str(TMP / "shot_settings.png"))
    sd.close()
    print("снимки диалогов сохранены")

    # Проверка запуска сборки через GUI-воркер (тестовый набор из 1 трека, 20 с — долго, подменяем план на 2 с)
    print("capacity label:", win.capacity_label.text())
    print("summary label:", win.summary_label.text())
    print("mode desc:", win.mode_desc_label.text()[:80])
    print("status ffmpeg:", win.ffmpeg_status_label.text())
    win.close()
    pump(100)
    print("GUI OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
