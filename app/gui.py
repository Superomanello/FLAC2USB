"""Графический интерфейс FLAC2USB (PySide6)."""
from __future__ import annotations

import html
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import List, Optional

from PySide6.QtCore import (QEvent, QObject, QPoint, QRect, QRectF, QSize, Qt, QThread, QTimer,
                            Signal, Slot)
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QIcon, QPainter, QPainterPath, QPen,
                           QPixmap)
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QComboBox,
                               QDialog, QDialogButtonBox, QFileDialog, QFrame, QGridLayout,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMainWindow, QMessageBox, QPlainTextEdit,
                               QProgressBar, QPushButton, QScrollArea, QSizePolicy, QSplitter,
                               QStatusBar, QStyle, QStyledItemDelegate, QStyleOptionViewItem,
                               QTableWidget, QTableWidgetItem, QTextBrowser, QVBoxLayout, QWidget)

from . import APP_NAME, APP_TITLE, __version__
from .artwork import cover_for_tracks
from .ffmpeg import _run_capture, ffmpeg_path
from .logutil import get_logger, logs_dir
from .models import (AUDIO_MODES, BuildPlan, Library, SearchCriteria, SearchResult, SelectedItem,
                     Track, estimate_track_bytes)
from .utils import aligned_duration
from .renderer import (MIN_FREE_MARGIN, BuildCallbacks, BuildResult, CapacityError, _validate_summary,
                       capacity_info, estimate_track_bytes as _est, existing_output_ok, fs_warnings,
                       load_manifest, make_plan_from_item, make_test_plan, run_build, save_manifest,
                       TEST_DIR_NAME)
from .scanner import scan_library, tracks_from_folder
from .search import search_library
from .settings import Settings, load_settings, save_settings
from .style import (QSS, THEME_DARK, THEME_LABELS, THEME_LIGHT, apply_theme, normalize_theme,
                    theme_colors)
from .utils import (DriveInfo, clear_drive_contents, default_output_dir, drive_contents_summary,
                    drive_for_path, format_duration, format_size, list_drives, open_in_explorer,
                    resource_path, user_data_dir)

log = get_logger()
MANIFEST_FILE_NAME = "last_build.json"


# ---------------------------------------------------------------------------
# Фоновые задачи
# ---------------------------------------------------------------------------

class ScanWorker(QObject):
    progress = Signal(int, str)
    finished = Signal(object, bool)
    failed = Signal(str)

    def __init__(self, root: Path, cancel_event: threading.Event):
        super().__init__()
        self.root = root
        self.cancel_event = cancel_event

    @Slot()
    def run(self) -> None:
        try:
            lib = scan_library(
                self.root,
                progress=lambda done, name: self.progress.emit(int(done), name),
                cancel_event=self.cancel_event,
            )
            self.finished.emit(lib, self.cancel_event.is_set())
        except Exception as exc:  # noqa: BLE001
            log.exception("Ошибка сканирования библиотеки")
            self.failed.emit(str(exc))


class FolderWorker(QObject):
    progress = Signal(int, str)
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, folder: Path):
        super().__init__()
        self.folder = folder

    @Slot()
    def run(self) -> None:
        try:
            album = tracks_from_folder(self.folder, progress=lambda d, n: self.progress.emit(int(d), n))
            self.finished.emit(album)
        except Exception as exc:  # noqa: BLE001
            log.exception("Ошибка чтения папки")
            self.failed.emit(str(exc))


class ClearDriveWorker(QObject):
    """Фоновое удаление всех данных с флешки (в отдельном потоке, чтобы не подвешивать окно)."""
    progress = Signal(int, int, str)
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, root: str):
        super().__init__()
        self.root = Path(root)

    @Slot()
    def run(self) -> None:
        try:
            res = clear_drive_contents(
                self.root, progress=lambda d, t, n: self.progress.emit(int(d), int(t), n)
            )
            self.finished.emit(res)
        except Exception as exc:  # noqa: BLE001
            log.exception("Ошибка очистки флешки")
            self.failed.emit(str(exc))


class _WorkerCallbacks(BuildCallbacks):
    def __init__(self, worker: "BuildWorker"):
        self.w = worker

    def log(self, message: str) -> None:
        self.w.log.emit(message)

    def progress(self, overall: float, track_index: int, message: str) -> None:
        self.w.progress.emit(float(overall), int(track_index), message)

    def track_done(self, index: int, status: str, actual_bytes: int, error: str) -> None:
        self.w.track_done.emit(int(index), status, int(actual_bytes), error or "")


class BuildWorker(QObject):
    log = Signal(str)
    progress = Signal(float, int, str)
    track_done = Signal(int, str, int, str)
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, plan: BuildPlan, cancel_event: threading.Event):
        super().__init__()
        self.plan = plan
        self.cancel_event = cancel_event

    @Slot()
    def run(self) -> None:
        try:
            res = run_build(self.plan, self.cancel_event, _WorkerCallbacks(self))
            self.finished.emit(res)
        except CapacityError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:  # noqa: BLE001
            log.exception("Непредвиденная ошибка сборки")
            self.failed.emit(f"Непредвиденная ошибка: {exc}")


# ---------------------------------------------------------------------------
# Отрисовка списка результатов
# ---------------------------------------------------------------------------

THUMB_SIZE = 76
RESULT_ROW_HEIGHT = 96


def _rounded_thumb(src: QPixmap, size: int, radius: int = 10,
                   border: Optional[QColor] = None) -> QPixmap:
    """Квадратная миниатюра обложки со скруглёнными углами (заполняет квадрат по центру)."""
    out = QPixmap(size, size)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0.5, 0.5, size - 1, size - 1), radius, radius)
    p.setClipPath(path)
    scaled = src.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                        Qt.TransformationMode.SmoothTransformation)
    sx = max(0, (scaled.width() - size) // 2)
    sy = max(0, (scaled.height() - size) // 2)
    p.drawPixmap(0, 0, scaled, sx, sy, size, size)
    p.setClipping(False)
    p.setBrush(Qt.BrushStyle.NoBrush)
    border_color = border if border is not None else QColor(20, 28, 45, 46)
    p.setPen(QPen(border_color, 1))
    p.drawRoundedRect(QRectF(0.5, 0.5, size - 1, size - 1), radius, radius)
    p.end()
    return out


def _placeholder_thumb(size: int) -> QPixmap:
    """Заглушка обложки: тёмная плитка с виниловой пластинкой (как в кадре видео)."""
    out = QPixmap(size, size)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, size, size), 10, 10)
    p.setClipPath(path)
    p.fillRect(0, 0, size, size, QColor("#1a2438"))
    c = size / 2.0
    p.setPen(QPen(QColor("#2d3c5c"), 1.2))
    p.setBrush(QColor("#0f1524"))
    p.drawEllipse(QRectF(c - 27, c - 27, 54, 54))
    p.setBrush(Qt.BrushStyle.NoBrush)
    for r in (22, 17, 12):
        p.drawEllipse(QRectF(c - r, c - r, 2 * r, 2 * r))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#3b6ff6"))
    p.drawEllipse(QRectF(c - 8, c - 8, 16, 16))
    p.setBrush(QColor("#131a2b"))
    p.drawEllipse(QRectF(c - 2.5, c - 2.5, 5, 5))
    p.setClipping(False)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(255, 255, 255, 26), 1))
    p.drawRoundedRect(QRectF(0.5, 0.5, size - 1, size - 1), 10, 10)
    p.end()
    return out


class SearchResultDelegate(QStyledItemDelegate):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._font_title = QFont("Segoe UI", 10)
        self._font_title.setBold(True)
        self._font_sub = QFont("Segoe UI", 9)
        self._font_meta = QFont("Segoe UI", 8)
        self._font_badge = QFont("Segoe UI", 7)
        self._font_badge.setBold(True)
        # Миниатюры обложек: ключ — папка + конкретный альбом/трек (а не только папка:
        # в одной папке может лежать много разных альбомов), значение — QPixmap или None
        self._thumbs: "OrderedDict[tuple, Optional[QPixmap]]" = OrderedDict()
        self._colors = theme_colors(THEME_LIGHT)
        self._placeholder = _placeholder_thumb(THUMB_SIZE)

    def set_theme(self, theme: str) -> None:
        """Обновить цвета кастомной отрисовки при смене темы."""
        self._colors = theme_colors(theme)
        self.invalidate_thumbs()

    def sizeHint(self, option: QStyleOptionViewItem, index) -> QSize:  # type: ignore[override]
        return QSize(120, RESULT_ROW_HEIGHT)

    def invalidate_thumbs(self) -> None:
        self._thumbs.clear()

    def _thumb_for(self, res: SearchResult) -> QPixmap:
        tracks = list(res.tracks)
        if not tracks and res.track is not None:
            tracks = [res.track]
        if not tracks and res.album is not None and res.album.tracks:
            tracks = list(res.album.tracks)
        if not tracks:
            return self._placeholder
        first = tracks[0]
        folder = str(Path(first.path).parent)
        # Ключ кэша обязательно различает альбомы/треки внутри одной папки
        if res.album is not None:
            al = res.album
            album_key = (folder, al.artist, al.title, al.year)
            key = album_key if res.kind == "album" else album_key + (first.path,)
        else:
            key = (folder, first.path)
        if key in self._thumbs:
            pm = self._thumbs[key]
            self._thumbs.move_to_end(key)
            return pm if pm is not None else self._placeholder
        # Кандидаты: сам трек, затем остальные треки его альбома (вдруг обложка встроена не в первый)
        cand_paths = [str(t.path) for t in tracks]
        if res.album is not None:
            for t in res.album.tracks:
                sp = str(t.path)
                if sp not in cand_paths:
                    cand_paths.append(sp)
        pm: Optional[QPixmap] = None
        try:
            data = cover_for_tracks(folder, cand_paths)
            if data:
                src = QPixmap()
                if src.loadFromData(data):
                    bc = QColor(self._colors.get("thumb_border", "#141c2d"))
                    bc.setAlpha(46)
                    pm = _rounded_thumb(src, THUMB_SIZE, border=bc)
        except Exception:
            pm = None
        self._thumbs[key] = pm
        if len(self._thumbs) > 512:
            self._thumbs.popitem(last=False)
        return pm if pm is not None else self._placeholder

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        res: Optional[SearchResult] = index.data(Qt.ItemDataRole.UserRole)
        if not isinstance(res, SearchResult):
            super().paint(painter, option, index)
            return
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        rect = QRectF(option.rect.adjusted(3, 3, -3, -3))
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        colors = self._colors
        if selected:
            painter.setPen(QPen(QColor(colors["selected_border"]), 1))
            painter.setBrush(QColor(colors["selected_bg"]))
            painter.drawRoundedRect(rect, 9, 9)
        elif hovered:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(colors["hover_bg"]))
            painter.drawRoundedRect(rect, 9, 9)

        # Миниатюра обложки слева — по ней тоже можно кликнуть и выбрать альбом/песню
        thumb = self._thumb_for(res)
        tx = option.rect.x() + 11
        ty = option.rect.y() + (option.rect.height() - THUMB_SIZE) // 2
        painter.drawPixmap(tx, ty, thumb)

        text_x0 = tx + THUMB_SIZE + 12
        x = text_x0
        w = max(40, option.rect.right() - 10 - x)
        y = option.rect.y() + 18

        # Бейдж типа
        badge_map = {
            "album": ("АЛЬБОМ", QColor(colors["badge_album_fg"]), QColor(colors["badge_album_bg"])),
            "song": ("ПЕСНЯ", QColor(colors["badge_song_fg"]), QColor(colors["badge_song_bg"])),
            "manual": ("ВРУЧНУЮ", QColor(colors["badge_manual_fg"]), QColor(colors["badge_manual_bg"])),
        }
        label, fg, bg = badge_map.get(
            res.kind,
            ("", QColor(colors["badge_default_fg"]), QColor(colors["badge_default_bg"])),
        )
        badge_w = 0
        if label:
            painter.setFont(self._font_badge)
            fm_b = QFontMetrics(self._font_badge)
            badge_w = fm_b.horizontalAdvance(label) + 14
            brect = QRectF(x, y + 2, badge_w, 17)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(bg)
            painter.drawRoundedRect(brect, 5, 5)
            painter.setPen(fg)
            painter.drawText(brect, Qt.AlignmentFlag.AlignCenter, label)

        # Заголовок
        title_x = x + badge_w + (8 if badge_w else 0)
        painter.setFont(self._font_title)
        painter.setPen(QColor(colors["title"]))
        fm_t = QFontMetrics(self._font_title)
        title = fm_t.elidedText(res.title, Qt.TextElideMode.ElideRight, max(40, w - (title_x - x)))
        painter.drawText(QRect(title_x, y - 1, w - (title_x - x), 20), Qt.AlignmentFlag.AlignVCenter, title)

        # Исполнитель / подзаголовок
        painter.setFont(self._font_sub)
        painter.setPen(QColor(colors["subtitle"]))
        fm_s = QFontMetrics(self._font_sub)
        sub = fm_s.elidedText(res.subtitle, Qt.TextElideMode.ElideRight, w)
        painter.drawText(QRect(x, y + 22, w, 17), Qt.AlignmentFlag.AlignVCenter, sub)

        # Метаданные
        painter.setFont(self._font_meta)
        painter.setPen(QColor(colors["meta"]))
        fm_m = QFontMetrics(self._font_meta)
        meta = fm_m.elidedText(res.meta, Qt.TextElideMode.ElideRight, w)
        painter.drawText(QRect(x, y + 40, w, 16), Qt.AlignmentFlag.AlignVCenter, meta)
        painter.restore()


# ---------------------------------------------------------------------------
# Диалоги
# ---------------------------------------------------------------------------

class SettingsDialog(QDialog):
    def __init__(self, settings: Settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Настройки")
        self.setMinimumWidth(640)
        self._settings = settings
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)

        title = QLabel("Настройки программы")
        title.setObjectName("h2")
        lay.addWidget(title)

        theme_row = QHBoxLayout()
        theme_row.setSpacing(8)
        theme_lbl = QLabel("Тема оформления:")
        self.theme_combo = QComboBox()
        for tid, label in THEME_LABELS.items():
            self.theme_combo.addItem(label, tid)
        theme_idx = self.theme_combo.findData(normalize_theme(settings.theme))
        if theme_idx >= 0:
            self.theme_combo.setCurrentIndex(theme_idx)
        self.theme_combo.setToolTip("Светлая или тёмная тема интерфейса (можно переключить и кнопкой в шапке)")
        theme_row.addWidget(theme_lbl)
        theme_row.addWidget(self.theme_combo, 1)
        theme_row.addStretch(1)
        lay.addLayout(theme_row)

        lay.addWidget(QLabel("Рабочая папка (временные кадры, журналы, last_build.json):"))
        row = QHBoxLayout()
        self.work_edit = QLineEdit(settings.resolved_work_dir() and str(settings.resolved_work_dir()))
        self.work_edit.setReadOnly(True)
        self.work_edit.setCursorPosition(0)
        btn = QPushButton("Выбрать…")
        btn.clicked.connect(self._browse)
        row.addWidget(self.work_edit, 1)
        row.addWidget(btn)
        lay.addLayout(row)

        self.short_check = QCheckBox("Короткие имена файлов (01.avi, 02.avi) для старых плееров")
        self.short_check.setChecked(settings.short_names)
        lay.addWidget(self.short_check)

        self.verify_check = QCheckBox("Проверять целостность FLAC (полное декодирование, медленнее)")
        self.verify_check.setChecked(settings.verify_integrity)
        lay.addWidget(self.verify_check)

        self.skip_check = QCheckBox("Пропускать уже готовые файлы (с проверкой кодека AVI)")
        self.skip_check.setChecked(settings.skip_existing)
        lay.addWidget(self.skip_check)

        note = QLabel(f"Журналы приложения: {logs_dir()}")
        note.setObjectName("small")
        note.setWordWrap(True)
        lay.addWidget(note)

        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText("Сохранить")
        bb.button(QDialogButtonBox.StandardButton.Cancel).setText("Отмена")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _browse(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Выберите рабочую папку", self.work_edit.text())
        if d:
            self.work_edit.setText(str(Path(d)))

    def apply_to(self, s: Settings) -> None:
        s.theme = normalize_theme(self.theme_combo.currentData() or THEME_LIGHT)
        s.work_dir = self.work_edit.text().strip()
        s.short_names = self.short_check.isChecked()
        s.verify_integrity = self.verify_check.isChecked()
        s.skip_existing = self.skip_check.isChecked()


class HelpDialog(QDialog):
    def __init__(self, parent=None, text_html: str = ""):
        super().__init__(parent)
        self.setWindowTitle("Справка и совместимость с BBK DV611SI")
        self.resize(760, 640)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        browser = QTextBrowser()
        browser.setOpenExternalLinks(False)
        browser.setHtml(text_html or HELP_HTML)
        lay.addWidget(browser, 1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.button(QDialogButtonBox.StandardButton.Close).setText("Понятно")
        bb.rejected.connect(self.reject)
        bb.accepted.connect(self.accept)
        lay.addWidget(bb)


HELP_HTML = f"""
<html><body style="font-family:'Segoe UI',Arial; font-size:10pt; color:#263145; line-height:1.45;">
<h2 style="color:#121927;">Как пользоваться</h2>
<ol>
<li><b>Выберите папку с музыкой</b> (FLAC) слева вверху — программа просканирует библиотеку.</li>
<li><b>Найдите альбом или песню</b>: введите исполнителя/название в поиск или откройте «Фильтры».
Можно выбрать папку с альбомом вручную, если теги отсутствуют. В списке результатов слева от каждого
альбома показана <b>миниатюра обложки</b> — выбрать альбом или песню можно кликом по обложке.
Показываются все найденные результаты, без ограничения.</li>
<li><b>Проверьте список треков</b> справа (галочками можно исключить лишние) и выберите аудиорежим.</li>
<li><b>Укажите флешку</b> и нажмите «Собрать для флешки». Файлы появятся в папке <code>BBK_USB\\&lt;Исполнитель - Альбом&gt;\\</code>.
Если на флешке уже есть старые альбомы и места не хватает — нажмите <b>«Очистить флешку»</b>
(под строкой «Нужно • свободно»): она удалит всё содержимое флешки, сохранив FAT16, и после этого
можно записать новый альбом. Перед удалением программа спросит подтверждение.</li>
<li>Вставьте флешку в BBK DV611SI, нажмите <b>USB/DVD</b>, выберите папку (в плеере есть функция «Играть папку»).</li>
</ol>

<h2 style="color:#121927;">Что известно про BBK DV611SI (по инструкции и проверке)</h2>
<ul>
<li>USB-порт поддерживает устройства класса USB Mass Storage; файловая система — <b>FAT</b>.
В инструкции прямо указано: «системы FAT32 и NTFS не поддерживаются». Поэтому надёжнее всего
флешка, отформатированная в <b>FAT16</b> (обычно до 2 ГБ); некоторые экземпляры могут читать и FAT32 — проверьте.</li>
<li>С USB плеер воспроизводит <b>MPEG-4 (DivX 3.11/4/5/Pro, XviD), WMA, JPEG</b>; есть окно «Играть папку».</li>
<li>Производитель предупреждает: «Не все файлы, соответствующие стандарту MPEG-4, могут воспроизводиться данным устройством».</li>
<li>Аудиокодеки внутри MPEG-4 в инструкции не перечислены — поэтому 100% гарантии для LPCM/AC3 нет.</li>
<li><b>Проверено на реальном BBK DV611SI (21.12.2026):</b> с FAT16-флешки (2 ГБ, кластер 32 КБ) успешно
воспроизвелись все три тестовых файла — LPCM, AC3 и MP3 — и альбом Mac DeMarco «This Old Dog» (AVI Xvid 720×576).</li>
</ul>

<h2 style="color:#121927;">Режимы звука</h2>
<ul>
<li><b>LPCM 48 кГц / 16 бит / стерео</b> (1536 кбит/с) — основной режим <b>без потерь</b>.
FLAC декодируется, при необходимости качественно ресемплируется (SoXr, точность 28 бит, дизеринг)
и упаковывается в AVI без сжатия с потерями. Проверен на BBK DV611SI — используйте его.</li>
<li><b>AC3 448 кбит/с</b> и <b>MP3 320 кбит/с</b> — резервные режимы <b>с потерями</b>
(на проверенном BBK DV611SI тоже воспроизводятся). Нужны, если на вашем экземпляре вдруг не зазвучит LPCM.</li>
</ul>

<h2 style="color:#121927;">Проверка на плеере</h2>
<p>Нажмите <b>«Тестовый набор 20 с»</b> — программа создаст в папке <code>_TEST_BBK</code> три коротких файла
одного трека: <code>TEST_01_LPCM.avi</code>, <code>TEST_02_AC3.avi</code>, <code>TEST_03_MP3.avi</code>.
Скопируйте папку на флешку и проверьте на телевизоре, в каком из них есть звук (на проверенном BBK DV611SI
работают все три). Затем выбирайте нужный режим для альбомов.</p>

<h2 style="color:#121927;">Честно о совместимости</h2>
<p>Программа проверяет корректность созданных AVI (кодек, разрешение 720×576, 25 к/с, 48 кГц/16 бит/стерео,
полное декодирование). <b>На реальном BBK DV611SI (21.12.2026) с FAT16-флешки воспроизвелись LPCM, AC3, MP3
и целый альбом.</b> Гарантировать поведение каждого экземпляра плеера и каждой флешки нельзя: если файл
не открывается или нет звука — проверьте файловую систему (нужна FAT16) и тестовый набор.</p>

<h2 style="color:#121927;">Полезно знать</h2>
<ul>
<li><b>Миниатюры обложек</b> в результатах поиска: файл cover/folder/front в папке альбома или встроенная в FLAC картинка; если обложки нет — плитка с виниловой пластинкой. Клик по обложке выбирает альбом.</li>
<li><b>«Очистить флешку»</b> удаляет все файлы с выбранной съёмной флешки (FAT16 и метка сохраняются), чтобы записать новый альбом; удаление только после подтверждения.</li>
<li>Оригинальные FLAC-файлы не изменяются; промежуточных MP3/AAC нет — только финальный AVI.</li>
<li>Готовые файлы можно пересобрать: «Пропускать готовые» проверяет кодек и параметры AVI.</li>
<li>Журналы: <code>{html.escape(str(logs_dir()))}</code>; настройки: <code>{html.escape(str(user_data_dir()))}</code>.</li>
<li>В комплекте используется FFmpeg (GPL, https://ffmpeg.org) и PySide6 (LGPL).</li>
</ul>
</body></html>
"""


def help_html(dark: bool = False) -> str:
    """Текст справки в цветах текущей темы."""
    if not dark:
        return HELP_HTML
    return HELP_HTML.replace("color:#263145", "color:#d6deeb").replace(
        "color:#121927", "color:#f1f5fb")


# ---------------------------------------------------------------------------
# Главное окно
# ---------------------------------------------------------------------------

class MainWindow(QMainWindow):
    def __init__(self, settings: Optional[Settings] = None):
        super().__init__()
        self.settings = settings or load_settings()
        self.library: Optional[Library] = None
        self.results: List[SearchResult] = []
        self.selected_item: Optional[SelectedItem] = None
        self._manual_selected = False
        self.target_dir: Path = self.settings.resolved_output_dir()
        self.custom_folder: Optional[Path] = None
        self.last_output_folder: Optional[Path] = None
        self.last_result: Optional[BuildResult] = None
        self._last_capacity_ok = True
        self._populating = False
        self._build_running = False
        self._scan_running = False
        self._clear_running = False
        self._clear_worker: Optional[ClearDriveWorker] = None
        self._clear_thread: Optional[QThread] = None
        self._folder_running = False
        self._scan_cancel = threading.Event()
        self._build_cancel = threading.Event()
        self._scan_thread: Optional[QThread] = None
        self._scan_worker: Optional[ScanWorker] = None
        self._folder_thread: Optional[QThread] = None
        self._folder_worker: Optional[FolderWorker] = None
        self._build_thread: Optional[QThread] = None
        self._build_worker: Optional[BuildWorker] = None
        self._current_plan: Optional[BuildPlan] = None
        self._closing = False

        self.setWindowTitle(f"{APP_TITLE} — FLAC в AVI для BBK DV611SI")
        icon_path = resource_path("resources", "app.ico")
        if icon_path.is_file():
            self.setWindowIcon(QIcon(str(icon_path)))
        self.setMinimumSize(1120, 720)
        self.resize(max(1120, self.settings.window_width), max(720, self.settings.window_height))

        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(220)
        self._search_timer.timeout.connect(self._run_search)

        self._build_ui()
        self._apply_settings_to_ui()
        self._apply_theme()
        self._refresh_drives(initial=True)
        self._update_mode_description()
        self._update_selection_summary()
        self._update_capacity()
        self._update_buttons()
        self._update_repeat_state()

        QTimer.singleShot(120, self._startup)

    # ------------------------------------------------------------------ UI --
    def _card(self) -> tuple[QFrame, QVBoxLayout]:
        frame = QFrame()
        frame.setObjectName("card")
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(9)
        return frame, lay

    def _build_ui(self) -> None:
        central = QWidget()
        central.setObjectName("central")
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(18, 14, 18, 8)
        root.setSpacing(12)

        # ----- Шапка -----
        header = QHBoxLayout()
        header.setSpacing(10)
        title_col = QVBoxLayout()
        title_col.setSpacing(1)
        title = QLabel("FLAC → BBK USB")
        title.setObjectName("appTitle")
        subtitle = QLabel("FLAC-библиотека → видеофайлы для флешки BBK DV611SI  •  без дисков и ISO")
        subtitle.setObjectName("appSubtitle")
        title_col.addWidget(title)
        title_col.addWidget(subtitle)
        header.addLayout(title_col)
        header.addStretch(1)
        self.theme_btn = QPushButton("Тёмная тема")
        self.theme_btn.setObjectName("flat")
        self.theme_btn.setToolTip("Переключить светлую и тёмную тему оформления")
        self.theme_btn.clicked.connect(self._toggle_theme)
        header.addWidget(self.theme_btn)
        self.repeat_btn = QPushButton("Повторить последнюю")
        self.repeat_btn.setObjectName("flat")
        self.repeat_btn.setToolTip("Повторить последнюю сборку из last_build.json (с учётом «Пропускать готовые»)")
        self.repeat_btn.clicked.connect(self._repeat_last)
        self.settings_btn = QPushButton("Настройки")
        self.settings_btn.setObjectName("flat")
        self.settings_btn.clicked.connect(self._open_settings)
        self.help_btn = QPushButton("Справка")
        self.help_btn.setObjectName("flat")
        self.help_btn.clicked.connect(self._open_help)
        header.addWidget(self.repeat_btn)
        header.addWidget(self.settings_btn)
        header.addWidget(self.help_btn)
        root.addLayout(header)

        # ----- Центральная часть -----
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(10)
        root.addWidget(splitter, 1)

        # ===== Левая колонка =====
        left = QWidget()
        left_lay = QVBoxLayout(left)
        left_lay.setContentsMargins(0, 0, 0, 0)
        left_lay.setSpacing(12)
        splitter.addWidget(left)

        # Библиотека
        lib_card, lib_lay = self._card()
        lib_head = QHBoxLayout()
        lib_title = QLabel("Библиотека FLAC")
        lib_title.setObjectName("h2")
        lib_head.addWidget(lib_title)
        lib_head.addStretch(1)
        lib_lay.addLayout(lib_head)
        path_row = QHBoxLayout()
        path_row.setSpacing(7)
        self.lib_path_edit = QLineEdit()
        self.lib_path_edit.setReadOnly(True)
        self.lib_path_edit.setPlaceholderText("Папка с FLAC-файлами не выбрана")
        self.lib_choose_btn = QPushButton("Выбрать…")
        self.lib_choose_btn.clicked.connect(self._choose_library)
        self.lib_rescan_btn = QPushButton("Обновить")
        self.lib_rescan_btn.setToolTip("Пересканировать папку (новые и изменённые FLAC-файлы)")
        self.lib_rescan_btn.clicked.connect(lambda: self._start_scan(force=True))
        path_row.addWidget(self.lib_path_edit, 1)
        path_row.addWidget(self.lib_choose_btn)
        path_row.addWidget(self.lib_rescan_btn)
        lib_lay.addLayout(path_row)
        self.lib_stats_label = QLabel("Библиотека не загружена")
        self.lib_stats_label.setObjectName("muted")
        lib_lay.addWidget(self.lib_stats_label)
        self.scan_progress = QProgressBar()
        self.scan_progress.setRange(0, 0)
        self.scan_progress.setTextVisible(False)
        self.scan_progress.setVisible(False)
        lib_lay.addWidget(self.scan_progress)
        left_lay.addWidget(lib_card)

        # Поиск
        search_card, search_lay = self._card()
        search_head = QHBoxLayout()
        search_title = QLabel("Поиск по библиотеке")
        search_title.setObjectName("h2")
        search_head.addWidget(search_title)
        search_head.addStretch(1)
        self.mode_album_btn = QPushButton("Альбом")
        self.mode_album_btn.setObjectName("seg")
        self.mode_album_btn.setCheckable(True)
        self.mode_album_btn.setChecked(True)
        self.mode_song_btn = QPushButton("Отдельная песня")
        self.mode_song_btn.setObjectName("seg")
        self.mode_song_btn.setCheckable(True)
        self.mode_group = QButtonGroup(self)
        self.mode_group.setExclusive(True)
        self.mode_group.addButton(self.mode_album_btn, 0)
        self.mode_group.addButton(self.mode_song_btn, 1)
        self.mode_album_btn.clicked.connect(self._on_mode_changed)
        self.mode_song_btn.clicked.connect(self._on_mode_changed)
        search_head.addWidget(self.mode_album_btn)
        search_head.addWidget(self.mode_song_btn)
        search_lay.addLayout(search_head)

        qrow = QHBoxLayout()
        qrow.setSpacing(7)
        self.search_edit = QLineEdit()
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setPlaceholderText("Исполнитель, альбом, жанр, год…")
        self.search_edit.textChanged.connect(self._schedule_search)
        self.filters_btn = QPushButton("Фильтры ▾")
        self.filters_btn.setCheckable(True)
        self.filters_btn.setToolTip("Точные фильтры: исполнитель, альбом, название, жанр, год, № диска и трека")
        self.filters_btn.toggled.connect(self._toggle_filters)
        qrow.addWidget(self.search_edit, 1)
        qrow.addWidget(self.filters_btn)
        search_lay.addLayout(qrow)

        # Панель фильтров
        self.filters_panel = QWidget()
        fl = QGridLayout(self.filters_panel)
        fl.setContentsMargins(0, 2, 0, 2)
        fl.setHorizontalSpacing(8)
        fl.setVerticalSpacing(6)
        self.f_artist = QLineEdit()
        self.f_album = QLineEdit()
        self.f_title = QLineEdit()
        self.f_genre = QLineEdit()
        self.f_year = QLineEdit()
        self.f_disc = QLineEdit()
        self.f_track = QLineEdit()
        fields = [("Исполнитель", self.f_artist), ("Альбом", self.f_album),
                  ("Название песни", self.f_title), ("Жанр", self.f_genre),
                  ("Год / дата", self.f_year), ("№ диска", self.f_disc), ("№ трека", self.f_track)]
        for i, (name, edit) in enumerate(fields):
            col = (i % 2) * 2
            row = i // 2
            lbl = QLabel(name)
            lbl.setObjectName("small")
            edit.textChanged.connect(self._schedule_search)
            edit.returnPressed.connect(self._run_search_now)
            fl.addWidget(lbl, row, col)
            fl.addWidget(edit, row, col + 1)
        fl.setColumnStretch(1, 1)
        fl.setColumnStretch(3, 1)
        reset_row = QHBoxLayout()
        self.filters_reset_btn = QPushButton("Сбросить фильтры")
        self.filters_reset_btn.setObjectName("link")
        self.filters_reset_btn.clicked.connect(self._reset_filters)
        reset_row.addStretch(1)
        reset_row.addWidget(self.filters_reset_btn)
        fl.addLayout(reset_row, 4, 0, 1, 4)
        self.filters_panel.setVisible(False)
        search_lay.addWidget(self.filters_panel)

        # Результаты
        self.results_stack = QWidget()
        stack_lay = QVBoxLayout(self.results_stack)
        stack_lay.setContentsMargins(0, 0, 0, 0)
        stack_lay.setSpacing(4)
        self.results_list = QListWidget()
        self.results_list.setObjectName("results")
        self.result_delegate = SearchResultDelegate(self.results_list)
        self.results_list.setItemDelegate(self.result_delegate)
        self.results_list.setMouseTracking(True)
        self.results_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.results_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.results_list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.results_list.setMinimumHeight(180)
        self.results_list.currentItemChanged.connect(self._on_result_selected)
        stack_lay.addWidget(self.results_list, 1)
        self.empty_label = QLabel("Выберите папку с музыкой FLAC — программа просканирует библиотеку.")
        self.empty_label.setObjectName("emptyState")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.setWordWrap(True)
        stack_lay.addWidget(self.empty_label, 1)
        search_lay.addWidget(self.results_stack, 1)

        res_footer = QHBoxLayout()
        self.results_count_label = QLabel("")
        self.results_count_label.setObjectName("small")
        self.manual_btn = QPushButton("Выбрать папку с альбомом вручную…")
        self.manual_btn.setObjectName("link")
        self.manual_btn.setToolTip("Если альбома нет в библиотеке или теги отсутствуют — выберите папку с FLAC-файлами")
        self.manual_btn.clicked.connect(self._choose_manual_folder)
        res_footer.addWidget(self.results_count_label)
        res_footer.addStretch(1)
        res_footer.addWidget(self.manual_btn)
        search_lay.addLayout(res_footer)
        left_lay.addWidget(search_card, 1)

        # ===== Правая колонка =====
        right_scroll = QScrollArea()
        right_scroll.setWidgetResizable(True)
        right_scroll.setFrameShape(QFrame.Shape.NoFrame)
        right_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        right_inner = QWidget()
        right_inner.setObjectName("rightInner")
        right_lay = QVBoxLayout(right_inner)
        right_lay.setContentsMargins(0, 0, 6, 0)
        right_lay.setSpacing(12)
        right_scroll.setWidget(right_inner)
        splitter.addWidget(right_scroll)
        splitter.setStretchFactor(0, 10)
        splitter.setStretchFactor(1, 12)
        splitter.setSizes([520, 760])

        # Что собираем
        sel_card, sel_lay = self._card()
        sel_head = QHBoxLayout()
        self.sel_kind_label = QLabel("Что собираем")
        self.sel_kind_label.setObjectName("h2")
        sel_head.addWidget(self.sel_kind_label)
        sel_head.addStretch(1)
        sel_lay.addLayout(sel_head)
        self.sel_empty_label = QLabel("Выберите альбом или песню в результатах поиска слева.\n"
                                      "Для одного трека переключите режим на «Отдельная песня».")
        self.sel_empty_label.setObjectName("emptyState")
        self.sel_empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.sel_empty_label.setWordWrap(True)
        sel_lay.addWidget(self.sel_empty_label)
        self.sel_body = QWidget()
        sel_body_lay = QVBoxLayout(self.sel_body)
        sel_body_lay.setContentsMargins(0, 0, 0, 0)
        sel_body_lay.setSpacing(6)
        self.sel_title_label = QLabel("")
        self.sel_title_label.setObjectName("selectionTitle")
        self.sel_title_label.setWordWrap(True)
        sel_body_lay.addWidget(self.sel_title_label)
        self.sel_subtitle_label = QLabel("")
        self.sel_subtitle_label.setObjectName("muted")
        self.sel_subtitle_label.setWordWrap(True)
        sel_body_lay.addWidget(self.sel_subtitle_label)
        self.sel_source_label = QLabel("")
        self.sel_source_label.setObjectName("small")
        self.sel_source_label.setWordWrap(True)
        sel_body_lay.addWidget(self.sel_source_label)
        self.tracks_table = QTableWidget(0, 4)
        self.tracks_table.setHorizontalHeaderLabels(["№", "Название", "Длительность", "FLAC-источник"])
        self.tracks_table.verticalHeader().setVisible(False)
        self.tracks_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tracks_table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.tracks_table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.tracks_table.setAlternatingRowColors(True)
        self.tracks_table.setShowGrid(False)
        self.tracks_table.setWordWrap(False)
        hh = self.tracks_table.horizontalHeader()
        hh.setHighlightSections(False)
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.tracks_table.setColumnWidth(0, 56)
        self.tracks_table.setColumnWidth(2, 86)
        self.tracks_table.setColumnWidth(3, 188)
        self.tracks_table.setMinimumHeight(86)
        self.tracks_table.setMaximumHeight(194)
        self.tracks_table.itemChanged.connect(self._on_track_item_changed)
        sel_body_lay.addWidget(self.tracks_table)
        self.summary_label = QLabel("")
        self.summary_label.setObjectName("summary")
        self.summary_label.setWordWrap(True)
        sel_body_lay.addWidget(self.summary_label)
        self.sel_body.setVisible(False)
        sel_lay.addWidget(self.sel_body)
        right_lay.addWidget(sel_card)

        # Параметры сборки
        build_card, build_lay = self._card()
        build_title = QLabel("Параметры сборки")
        build_title.setObjectName("h2")
        build_lay.addWidget(build_title)

        # Режим звука
        mode_row = QHBoxLayout()
        mode_lbl = QLabel("Звук:")
        mode_lbl.setMinimumWidth(64)
        self.mode_combo = QComboBox()
        for mid in ("lpcm", "ac3", "mp3"):
            self.mode_combo.addItem(AUDIO_MODES[mid].title, mid)
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed_combo)
        mode_row.addWidget(mode_lbl)
        mode_row.addWidget(self.mode_combo, 1)
        build_lay.addLayout(mode_row)
        self.mode_desc_label = QLabel("")
        self.mode_desc_label.setObjectName("small")
        self.mode_desc_label.setWordWrap(True)
        build_lay.addWidget(self.mode_desc_label)
        self.lossy_warn_label = QLabel("Внимание: режим с потерями. Используйте только как резерв, если LPCM в AVI не звучит на вашем BBK.")
        self.lossy_warn_label.setObjectName("warning")
        self.lossy_warn_label.setWordWrap(True)
        self.lossy_warn_label.setVisible(False)
        build_lay.addWidget(self.lossy_warn_label)

        build_lay.addWidget(self._divider())

        # Куда сохранять
        target_row = QHBoxLayout()
        target_lbl = QLabel("Куда:")
        target_lbl.setMinimumWidth(64)
        self.drive_combo = QComboBox()
        # Не даём длинным подписям дисков распирать правую панель: текст в закрытом списке
        # обрезается, полный путь всегда показан в подписи ниже, а в выпадающем списке видны все диски.
        self.drive_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.drive_combo.setMinimumContentsLength(14)
        self.drive_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.drive_combo.setMinimumWidth(140)
        self.drive_combo.currentIndexChanged.connect(self._on_drive_changed)
        self.drive_refresh_btn = QPushButton("Обновить")
        self.drive_refresh_btn.setToolTip("Обновить список дисков и флешек")
        self.drive_refresh_btn.clicked.connect(lambda: self._refresh_drives(initial=False))
        self.target_browse_btn = QPushButton("Обзор…")
        self.target_browse_btn.setToolTip("Выбрать обычную папку (файлы можно потом скопировать на флешку)")
        self.target_browse_btn.clicked.connect(self._browse_target_folder)
        target_row.addWidget(target_lbl)
        target_row.addWidget(self.drive_combo, 1)
        target_row.addWidget(self.drive_refresh_btn)
        target_row.addWidget(self.target_browse_btn)
        build_lay.addLayout(target_row)
        self.target_path_label = QLabel("")
        self.target_path_label.setObjectName("small")
        self.target_path_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.target_path_label.setWordWrap(True)
        build_lay.addWidget(self.target_path_label)

        self.capacity_bar = QProgressBar()
        self.capacity_bar.setRange(0, 1000)
        self.capacity_bar.setTextVisible(False)
        self.capacity_bar.setValue(0)
        build_lay.addWidget(self.capacity_bar)
        self.capacity_label = QLabel("")
        self.capacity_label.setObjectName("muted")
        self.capacity_label.setWordWrap(True)
        build_lay.addWidget(self.capacity_label)
        self.capacity_warn_label = QLabel("")
        self.capacity_warn_label.setObjectName("warning")
        self.capacity_warn_label.setWordWrap(True)
        self.capacity_warn_label.setVisible(False)
        build_lay.addWidget(self.capacity_warn_label)

        clear_row = QHBoxLayout()
        clear_row.setSpacing(8)
        self.clear_drive_btn = QPushButton("Очистить флешку")
        self.clear_drive_btn.setObjectName("danger")
        self.clear_drive_btn.setToolTip(
            "Удалить ВСЕ файлы и папки с выбранной съёмной флешки (старые альбомы, тестовый набор),\n"
            "чтобы записать новый альбом. Файловая система (FAT16) и метка диска сохраняются."
        )
        self.clear_drive_btn.clicked.connect(self._on_clear_drive_clicked)
        clear_row.addWidget(self.clear_drive_btn)
        clear_row.addStretch(1)
        build_lay.addLayout(clear_row)

        build_lay.addWidget(self._divider())

        # Опции
        opts_row = QHBoxLayout()
        opts_row.setSpacing(14)
        self.verify_check = QCheckBox("Проверять целостность FLAC")
        self.verify_check.setToolTip("Полное декодирование каждого FLAC перед сборкой и сверка MD5 из STREAMINFO.\n"
                                     "Замедляет сборку, но сразу показывает повреждённые файлы.")
        self.skip_check = QCheckBox("Пропускать готовые файлы")
        self.skip_check.setToolTip("Готовый AVI проверяется через ffprobe: если кодек и параметры совпадают,\n"
                                   "файл не перекодируется. Удобно при повторной сборке и докачке.")
        opts_row.addWidget(self.verify_check)
        opts_row.addWidget(self.skip_check)
        opts_row.addStretch(1)
        build_lay.addLayout(opts_row)

        # Кнопки
        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        self.build_btn = QPushButton("Собрать для флешки")
        self.build_btn.setObjectName("primary")
        self.build_btn.setMinimumHeight(44)
        self.build_btn.setToolTip("Создать AVI-файлы в выбранной папке (на флешке или локальном диске)")
        self.build_btn.clicked.connect(self._on_build_clicked)
        self.test_btn = QPushButton("Тестовый набор 20 с")
        self.test_btn.setObjectName("secondary")
        self.test_btn.setMinimumHeight(44)
        self.test_btn.setToolTip("Три коротких файла (LPCM, AC3, MP3) из одного трека, чтобы проверить,\n"
                                 "какой звук реально воспроизводит ваш BBK DV611SI")
        self.test_btn.clicked.connect(self._on_test_clicked)
        btn_row.addWidget(self.build_btn, 3)
        btn_row.addWidget(self.test_btn, 2)
        build_lay.addLayout(btn_row)
        right_lay.addWidget(build_card)

        # Ход сборки
        prog_card, prog_lay = self._card()
        prog_head = QHBoxLayout()
        prog_title = QLabel("Ход сборки")
        prog_title.setObjectName("h2")
        prog_head.addWidget(prog_title)
        prog_head.addSpacing(8)
        self.progress_label = QLabel("Готово к работе")
        self.progress_label.setObjectName("muted")
        self.progress_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        prog_head.addWidget(self.progress_label, 1)
        prog_lay.addLayout(prog_head)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 1000)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setValue(0)
        prog_lay.addWidget(self.progress_bar)
        prog_btns = QHBoxLayout()
        prog_btns.setSpacing(8)
        self.stop_btn = QPushButton("Остановить")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self._stop_clicked)
        self.open_btn = QPushButton("Открыть папку")
        self.open_btn.clicked.connect(self._open_output_folder)
        self.log_file_btn = QPushButton("Журнал…")
        self.log_file_btn.setObjectName("flat")
        self.log_file_btn.setToolTip("Открыть папку с журналами")
        self.log_file_btn.clicked.connect(lambda: open_in_explorer(logs_dir()))
        prog_btns.addWidget(self.stop_btn)
        prog_btns.addWidget(self.open_btn)
        prog_btns.addStretch(1)
        prog_btns.addWidget(self.log_file_btn)
        prog_lay.addLayout(prog_btns)
        self.log_edit = QPlainTextEdit()
        self.log_edit.setReadOnly(True)
        self.log_edit.setMaximumBlockCount(3000)
        self.log_edit.setMinimumHeight(104)
        self.log_edit.setMaximumHeight(170)
        self.log_edit.setPlaceholderText("Здесь появится журнал сборки…")
        prog_lay.addWidget(self.log_edit)
        right_lay.addWidget(prog_card)
        right_lay.addStretch(1)

        # ----- Строка состояния -----
        sb = QStatusBar()
        self.setStatusBar(sb)
        self.status_left = QLabel("Готово")
        sb.addWidget(self.status_left, 1)
        self.ffmpeg_status_label = QLabel("")
        sb.addPermanentWidget(self.ffmpeg_status_label)
        sb.addPermanentWidget(QLabel(f"v{__version__}"))

    def _divider(self) -> QFrame:
        f = QFrame()
        f.setObjectName("divider")
        f.setFrameShape(QFrame.Shape.NoFrame)
        return f

    # ------------------------------------------------------------ settings --
    def _apply_settings_to_ui(self) -> None:
        s = self.settings
        if s.library_root.strip():
            # Показываем сохранённую папку библиотеки, даже если диск сейчас недоступен
            self.lib_path_edit.setText(s.library_root)
            self.lib_path_edit.setCursorPosition(0)
        mode_idx = self.mode_combo.findData(s.audio_mode)
        if mode_idx >= 0:
            self.mode_combo.blockSignals(True)
            self.mode_combo.setCurrentIndex(mode_idx)
            self.mode_combo.blockSignals(False)
        self.verify_check.setChecked(s.verify_integrity)
        self.skip_check.setChecked(s.skip_existing)
        self.verify_check.toggled.connect(self._on_option_changed)
        self.skip_check.toggled.connect(self._on_option_changed)
        self._update_ffmpeg_status()

    def _update_ffmpeg_status(self) -> None:
        try:
            p = ffmpeg_path()
            self.ffmpeg_status_label.setText(f"FFmpeg: {p.parent.name} ✓")
            self.ffmpeg_status_label.setToolTip(str(p))
        except Exception as exc:
            self.ffmpeg_status_label.setText("FFmpeg не найден!")
            self.ffmpeg_status_label.setToolTip(str(exc))

    def _on_option_changed(self, _checked: bool = False) -> None:
        self.settings.verify_integrity = self.verify_check.isChecked()
        self.settings.skip_existing = self.skip_check.isChecked()
        save_settings(self.settings)

    def _apply_theme(self) -> None:
        theme = normalize_theme(self.settings.theme)
        self.settings.theme = theme
        apply_theme(QApplication.instance(), theme)
        if hasattr(self, "result_delegate"):
            self.result_delegate.set_theme(theme)
            self.results_list.viewport().update()
        btn = getattr(self, "theme_btn", None)
        if btn is not None:
            if theme == THEME_DARK:
                btn.setText("Светлая тема")
                btn.setToolTip("Переключить на светлую тему оформления")
            else:
                btn.setText("Тёмная тема")
                btn.setToolTip("Переключить на тёмную тему оформления")

    def _toggle_theme(self) -> None:
        self.settings.theme = THEME_LIGHT if normalize_theme(self.settings.theme) == THEME_DARK else THEME_DARK
        save_settings(self.settings)
        self._apply_theme()

    def _open_settings(self) -> None:
        dlg = SettingsDialog(self.settings, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            dlg.apply_to(self.settings)
            save_settings(self.settings)
            self.verify_check.blockSignals(True)
            self.skip_check.blockSignals(True)
            self.verify_check.setChecked(self.settings.verify_integrity)
            self.skip_check.setChecked(self.settings.skip_existing)
            self.verify_check.blockSignals(False)
            self.skip_check.blockSignals(False)
            self._apply_theme()
            self._update_capacity()
            self.append_log("Настройки сохранены.")
            self._update_buttons()

    def _open_help(self) -> None:
        dark = normalize_theme(self.settings.theme) == THEME_DARK
        HelpDialog(self, text_html=help_html(dark)).exec()

    # ------------------------------------------------------------- library --
    def _startup(self) -> None:
        if self._closing:
            return
        root = self.settings.library_root
        if root and Path(root).is_dir():
            self._start_scan(force=False)
        else:
            self._show_empty_state("Выберите папку с музыкой FLAC — программа просканирует библиотеку.")
            self._run_search()

    def _choose_library(self) -> None:
        start = self.settings.library_root or str(Path.home())
        d = QFileDialog.getExistingDirectory(self, "Выберите папку с FLAC-файлами (можно с подпапками)", start)
        if not d:
            return
        self.settings.library_root = d
        save_settings(self.settings)
        self.lib_path_edit.setText(d)
        self.lib_path_edit.setCursorPosition(0)
        self._start_scan(force=True)

    def _start_scan(self, force: bool = False) -> None:
        root = self.settings.library_root
        if not root or not Path(root).is_dir():
            QMessageBox.information(self, "Библиотека", "Сначала выберите папку с FLAC-файлами.")
            return
        if self._scan_running and self._scan_worker is not None:
            self._scan_cancel.set()
        self._scan_cancel = threading.Event()
        self._scan_running = True
        self.lib_choose_btn.setEnabled(False)
        self.lib_rescan_btn.setEnabled(False)
        self.scan_progress.setVisible(True)
        self.scan_progress.setRange(0, 0)
        self.lib_stats_label.setText("Сканирование библиотеки…")
        self.status_left.setText(f"Сканирование: {Path(root).name}")
        worker = ScanWorker(Path(root), self._scan_cancel)
        thread = QThread(self)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(self._on_scan_progress)
        worker.finished.connect(self._on_scan_finished)
        worker.failed.connect(self._on_scan_failed)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(worker.deleteLater)
        self._scan_worker = worker
        self._scan_thread = thread
        thread.start()

    @Slot(int, str)
    def _on_scan_progress(self, done: int, name: str) -> None:
        if self.sender() is not self._scan_worker:
            return
        self.lib_stats_label.setText(f"Сканирование: {done} FLAC-файлов…  {name[:48]}")
        self.status_left.setText(f"Сканирование: {done} файлов")

    @Slot(object, bool)
    def _on_scan_finished(self, lib: Library, cancelled: bool) -> None:
        if self.sender() is not self._scan_worker:
            return
        self._scan_running = False
        self.scan_progress.setVisible(False)
        self.lib_choose_btn.setEnabled(True)
        self.lib_rescan_btn.setEnabled(True)
        if cancelled and not lib.tracks:
            self.lib_stats_label.setText("Сканирование отменено")
            self.status_left.setText("Готово")
            self._scan_worker = None
            return
        self.library = lib
        self._clear_selection()
        hours = format_duration(lib.duration)
        stats = f"Альбомов: {len(lib.albums)}  •  Треков: {len(lib.tracks)}  •  {hours}"
        if lib.errors:
            stats += f"  •  ошибок: {len(lib.errors)}"
        if cancelled:
            stats += "  •  (сканирование прервано)"
        self.lib_stats_label.setText(stats)
        self.status_left.setText("Библиотека загружена" if not cancelled else "Сканирование прервано")
        self.append_log(f"Библиотека: {lib.root} — альбомов {len(lib.albums)}, треков {len(lib.tracks)}, ошибок {len(lib.errors)}")
        for err in lib.errors[:20]:
            self.append_log(f"  Проблемный файл: {err}")
        self._update_ffmpeg_status()
        self._run_search()
        self._update_buttons()
        self._scan_worker = None

    @Slot(str)
    def _on_scan_failed(self, message: str) -> None:
        if self.sender() is not self._scan_worker:
            return
        self._scan_running = False
        self.scan_progress.setVisible(False)
        self.lib_choose_btn.setEnabled(True)
        self.lib_rescan_btn.setEnabled(True)
        self.lib_stats_label.setText("Ошибка сканирования")
        self.status_left.setText("Ошибка сканирования")
        self._scan_worker = None
        QMessageBox.warning(self, "Ошибка сканирования", message)

    def _show_empty_state(self, text: str) -> None:
        self.empty_label.setText(text)
        self.results_list.setVisible(False)
        self.empty_label.setVisible(True)

    # -------------------------------------------------------------- search --
    def _criteria(self) -> SearchCriteria:
        mode = "album" if self.mode_album_btn.isChecked() else "song"
        return SearchCriteria(
            mode=mode,
            query=self.search_edit.text().strip(),
            artist=self.f_artist.text().strip(),
            album=self.f_album.text().strip(),
            title=self.f_title.text().strip() if mode == "song" else "",
            genre=self.f_genre.text().strip(),
            year=self.f_year.text().strip(),
            disc=self.f_disc.text().strip() if mode == "song" else "",
            track=self.f_track.text().strip() if mode == "song" else "",
        )

    def _schedule_search(self, *_args) -> None:
        self._search_timer.start()

    def _run_search_now(self) -> None:
        if self._search_timer.isActive():
            self._search_timer.stop()
        self._run_search()

    def _run_search(self) -> None:
        if self.library is None:
            # Библиотека ещё не загружена — оставляем приглашение выбрать папку
            if not self._scan_running:
                self._show_empty_state("Выберите папку с музыкой FLAC — программа просканирует библиотеку.")
            self.results_count_label.setText("")
            return
        crit = self._criteria()
        self.results = search_library(self.library, crit)
        self.results_list.blockSignals(True)
        self.results_list.clear()
        for res in self.results:
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, res)
            item.setSizeHint(QSize(200, RESULT_ROW_HEIGHT))
            self.results_list.addItem(item)
        self.results_list.blockSignals(False)
        has_results = bool(self.results)
        self.results_list.setVisible(has_results)
        self.empty_label.setVisible(not has_results)
        if has_results:
            total = len(self.results)
            self.results_count_label.setText(f"Найдено: {total}")
        else:
            if self.library.tracks:
                self.empty_label.setText("Ничего не найдено.\nИзмените запрос или выберите папку с альбомом вручную.")
            else:
                self.empty_label.setText("В выбранной папке не найдено FLAC-файлов.\nПроверьте папку или выберите другую.")
            self.results_count_label.setText("Найдено: 0")
        active = not crit.is_empty()
        if active:
            if has_results:
                self.results_list.setCurrentRow(0)
                self._apply_result(self.results[0])
            else:
                self._clear_selection()
        elif not has_results:
            self._clear_selection()

    def _on_mode_changed(self, *_args) -> None:
        is_song = self.mode_song_btn.isChecked()
        for w in (self.f_title, self.f_disc, self.f_track):
            w.setEnabled(is_song)
            if not is_song:
                w.clear()
        if is_song:
            self.search_edit.setPlaceholderText("Название песни, исполнитель, альбом…")
        else:
            self.search_edit.setPlaceholderText("Исполнитель, альбом, жанр, год…")
        self._run_search_now()

    def _toggle_filters(self, checked: bool) -> None:
        self.filters_panel.setVisible(checked)
        self.filters_btn.setText("Фильтры ▴" if checked else "Фильтры ▾")

    def _reset_filters(self) -> None:
        self._search_timer.stop()
        for w in (self.f_artist, self.f_album, self.f_title, self.f_genre, self.f_year, self.f_disc, self.f_track):
            w.blockSignals(True)
            w.clear()
            w.blockSignals(False)
        is_song = self.mode_song_btn.isChecked()
        for w in (self.f_title, self.f_disc, self.f_track):
            w.setEnabled(is_song)
        self._run_search()

    def _on_result_selected(self, current: Optional[QListWidgetItem], _previous=None) -> None:
        if current is None:
            return
        res = current.data(Qt.ItemDataRole.UserRole)
        if isinstance(res, SearchResult):
            self._apply_result(res)

    def _apply_result(self, res: SearchResult) -> None:
        self._manual_selected = False
        if res.kind == "song" and res.track is not None:
            tr = res.track
            item = SelectedItem(kind="song", artist=tr.display_artist, album=tr.album or (res.album.title if res.album else ""),
                                title=tr.title, tracks=[tr])
        else:
            al = res.album
            if al is None:
                return
            item = SelectedItem(kind="album", artist=al.artist, album=al.title, title=al.title, tracks=list(al.tracks))
        self._set_selected_item(item, manual=False)

    def _choose_manual_folder(self) -> None:
        start = self.settings.library_root or str(Path.home())
        d = QFileDialog.getExistingDirectory(self, "Выберите папку с альбомом (FLAC-файлы внутри)", start)
        if not d:
            return
        folder = Path(d)
        if self._folder_running:
            return
        self._folder_running = True
        self.manual_btn.setEnabled(False)
        self.status_left.setText("Чтение папки…")
        worker = FolderWorker(folder)
        thread = QThread(self)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(lambda done, name: self.status_left.setText(f"Чтение папки: {done} • {name[:40]}"))
        worker.finished.connect(self._on_manual_loaded)
        worker.failed.connect(self._on_manual_failed)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(worker.deleteLater)
        self._folder_worker = worker
        self._folder_thread = thread
        thread.start()

    @Slot(object)
    def _on_manual_loaded(self, album) -> None:
        if self.sender() is not self._folder_worker:
            return
        self._folder_running = False
        self.manual_btn.setEnabled(True)
        item = SelectedItem(kind="album", artist=album.artist, album=album.title, title=album.title, tracks=list(album.tracks))
        self.results_list.blockSignals(True)
        self.results_list.clearSelection()
        self.results_list.setCurrentItem(None)
        self.results_list.blockSignals(False)
        self._set_selected_item(item, manual=True)
        self.status_left.setText(f"Выбран альбом вручную: {album.title}")
        self.append_log(f"Ручной выбор папки: {album.display_title} — треков {len(album.tracks)}")
        self._folder_worker = None

    @Slot(str)
    def _on_manual_failed(self, message: str) -> None:
        if self.sender() is not self._folder_worker:
            return
        self._folder_running = False
        self.manual_btn.setEnabled(True)
        self.status_left.setText("Ошибка чтения папки")
        self._folder_worker = None
        QMessageBox.warning(self, "Ручной выбор папки", message)

    # ----------------------------------------------------------- selection --
    def _clear_selection(self) -> None:
        self.selected_item = None
        self._manual_selected = False
        self._populating = True
        self.tracks_table.setRowCount(0)
        self._populating = False
        self.sel_body.setVisible(False)
        self.sel_empty_label.setVisible(True)
        self.sel_kind_label.setText("Что собираем")
        self._update_selection_summary()
        self._update_capacity()
        self._update_buttons()

    def _set_selected_item(self, item: SelectedItem, manual: bool = False) -> None:
        self.selected_item = item
        self._manual_selected = manual
        tracks = list(item.tracks)
        self._populating = True
        self.tracks_table.setRowCount(len(tracks))
        for row, tr in enumerate(tracks):
            num = tr.track_number if tr.track_number else row + 1
            it0 = QTableWidgetItem(f"{num:02d}")
            it0.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            it0.setCheckState(Qt.CheckState.Checked)
            it0.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            it0.setToolTip(f"{tr.title}\n{tr.path}\n{tr.source.label} • {tr.source.quality_note if hasattr(tr.source, 'quality_note') else ''}")
            it0.setData(Qt.ItemDataRole.UserRole, tr)
            it1 = QTableWidgetItem(tr.title)
            it1.setToolTip(f"{tr.title}\n{tr.display_artist} — {tr.display_album}")
            it2 = QTableWidgetItem(format_duration(tr.duration))
            it2.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            it3 = QTableWidgetItem(tr.source.label if tr.source.sample_rate else "характеристики неизвестны")
            it3.setToolTip(f"Исходный FLAC: {tr.source.label}\n{tr.source.quality_note}")
            for col, it in enumerate((it0, it1, it2, it3)):
                self.tracks_table.setItem(row, col, it)
        self._populating = False
        self.tracks_table.setRowCount(len(tracks))
        row_h = 30
        visible_rows = min(len(tracks), 5)
        self.tracks_table.setMinimumHeight(38 + visible_rows * row_h + 2)
        self.tracks_table.setMaximumHeight(38 + 6 * row_h + 2)
        for r in range(len(tracks)):
            self.tracks_table.setRowHeight(r, row_h)

        self.sel_empty_label.setVisible(False)
        self.sel_body.setVisible(True)
        if item.is_song and len(tracks) == 1:
            tr = tracks[0]
            self.sel_kind_label.setText("Выбранная песня" + (" (вручную)" if manual else ""))
            self.sel_title_label.setText(tr.title)
            sub = tr.display_artist
            if tr.album:
                sub += f"  •  {tr.album}"
            if tr.year:
                sub += f"  •  {tr.year}"
            self.sel_subtitle_label.setText(sub)
        else:
            self.sel_kind_label.setText("Выбранный альбом" + (" (вручную)" if manual else ""))
            self.sel_title_label.setText(item.album or "Без альбома")
            sub = item.artist
            year = next((t.year for t in tracks if t.year), "")
            if year:
                sub += f"  •  {year}"
            sub += f"  •  {len(tracks)} трек(ов)"
            self.sel_subtitle_label.setText(sub)
        self.sel_source_label.setText(self._source_summary(tracks))
        self._update_selection_summary()
        self._update_capacity()
        self._update_buttons()

    @staticmethod
    def _source_summary(tracks: List[Track]) -> str:
        if not tracks:
            return ""
        labels: List[str] = []
        for t in tracks:
            s = t.source
            if not s.sample_rate:
                continue
            lbl = f"{s.sample_rate / 1000:g} кГц / {s.bits} бит / {s.channels} кан."
            if lbl not in labels:
                labels.append(lbl)
        if not labels:
            return "Характеристики исходников неизвестны"
        src = "; ".join(labels[:3]) + (" и др." if len(labels) > 3 else "")
        need = any((t.source.sample_rate != 48000 or t.source.bits != 16 or t.source.channels != 2) for t in tracks)
        if need:
            arrow = " → 48 кГц / 16 бит / стерео (SoXr 28 бит + дизеринг)"
        else:
            arrow = " → 48 кГц / 16 бит / стерео (без ресемплинга, дизеринг не требуется)"
        return f"Источник FLAC: {src}{arrow}"

    def _checked_tracks(self) -> List[Track]:
        out: List[Track] = []
        for row in range(self.tracks_table.rowCount()):
            it = self.tracks_table.item(row, 0)
            if it is not None and it.checkState() == Qt.CheckState.Checked:
                tr = it.data(Qt.ItemDataRole.UserRole)
                if isinstance(tr, Track):
                    out.append(tr)
        return out

    def _on_track_item_changed(self, item: QTableWidgetItem) -> None:
        if self._populating or item.column() != 0:
            return
        self._update_selection_summary()
        self._update_capacity()
        self._update_buttons()

    def _update_selection_summary(self) -> None:
        item = self.selected_item
        if item is None:
            self.summary_label.setText("")
            return
        checked = self._checked_tracks()
        total = len(item.tracks)
        if not checked:
            self.summary_label.setText("Отметьте галочками хотя бы один трек для сборки.")
            return
        dur = sum(aligned_duration(t.duration) for t in checked)
        mode = self.mode_combo.currentData() or "lpcm"
        est = sum(estimate_track_bytes(aligned_duration(t.duration), mode) + 4096 for t in checked)
        extra = ""
        if len(checked) < total:
            extra = f" (выбрано {len(checked)} из {total})"
        self.summary_label.setText(
            f"К сборке: {len(checked)} трек(ов){extra}  •  {format_duration(dur)}  •  ~{format_size(est)}  "
            f"•  {AUDIO_MODES[mode].short}"
        )

    # ------------------------------------------------------------ rendering --
    def _preview_plan(self) -> Optional[BuildPlan]:
        item = self.selected_item
        if item is None:
            return None
        checked = self._checked_tracks()
        if not checked:
            return None
        mode = self.mode_combo.currentData() or "lpcm"
        sub = SelectedItem(kind=item.kind, artist=item.artist, album=item.album, title=item.title, tracks=checked)
        try:
            return make_plan_from_item(
                sub, self.target_dir, self.settings.resolved_work_dir(),
                audio_mode=mode, verify_integrity=self.verify_check.isChecked(),
                skip_existing=self.skip_check.isChecked(), short_names=self.settings.short_names,
                tracks=checked,
            )
        except Exception:
            return None

    def _update_capacity(self) -> None:
        plan = self._preview_plan()
        if plan is None:
            self.capacity_bar.setValue(0)
            self.capacity_bar.setStyleSheet("")
            self.capacity_label.setText("Выберите альбом или песню — здесь появится расчёт размера и свободного места.")
            fs_warn: List[str] = []
            try:
                drv = drive_for_path(self.target_dir)
                if drv is None:
                    fs_warn = ["Не удалось определить файловую систему и свободное место для выбранной папки."]
                else:
                    fs_warn = fs_warnings(drv.filesystem)
            except Exception:
                fs_warn = []
            self.capacity_warn_label.setText("\n".join(fs_warn))
            self.capacity_warn_label.setVisible(bool(fs_warn))
            self._last_capacity_ok = True
            return
        cap = capacity_info(plan)
        self._last_capacity_ok = cap.ok
        if cap.free > 0:
            val = int(min(1000, max(0, (cap.needed / cap.free) * 1000)))
        else:
            val = 1000
        self.capacity_bar.setValue(val)
        self.capacity_bar.setStyleSheet("" if cap.ok else "QProgressBar::chunk { background: #e05252; }")
        fs_name = cap.filesystem or "?"
        if cap.free > 0:
            self.capacity_label.setText(
                f"Нужно ~{format_size(cap.needed)}  •  свободно {format_size(cap.free)}  •  {fs_name}"
                + ("" if cap.ok else "  •  НЕДОСТАТОЧНО МЕСТА")
            )
        else:
            self.capacity_label.setText(f"Нужно ~{format_size(cap.needed)}  •  свободное место недоступно")
        warns = list(cap.warnings)
        self.capacity_warn_label.setText("\n".join(warns))
        self.capacity_warn_label.setVisible(bool(warns))

    def _target_text(self) -> str:
        return str(self.target_dir)

    # ------------------------------------------------------------ drive UI --
    def _refresh_drives(self, initial: bool = False, keep_data: Optional[str] = None) -> None:
        drives = list_drives()
        drives.sort(key=lambda d: (0 if d.is_removable else 1, d.letter))
        wanted = keep_data if keep_data is not None else (self.drive_combo.currentData() if not initial else None)
        if initial:
            # Определяем цель по настройкам
            last = (self.settings.last_drive or "").upper().rstrip("\\:")
            out = self.settings.output_dir
            if out and not (last and len(last) == 1 and Path(out).drive.upper() == f"{last}:" and Path(out).name.upper() == "BBK_USB"):
                self.custom_folder = Path(out)
            if self.settings.last_drive:
                wanted = self.settings.last_drive
            elif self.custom_folder is not None:
                wanted = "custom"
            else:
                rem = [d for d in drives if d.is_removable]
                if rem:
                    wanted = rem[0].root
                else:
                    if self.custom_folder is None:
                        self.custom_folder = default_output_dir() / "BBK_USB"
                    wanted = "custom"
        self.drive_combo.blockSignals(True)
        self.drive_combo.clear()
        selected_index = 0
        for d in drives:
            self.drive_combo.addItem(d.display, d.root)
            if wanted and str(wanted).upper() == d.root.upper():
                selected_index = self.drive_combo.count() - 1
        if self.custom_folder is not None:
            label = f"Папка: {self.custom_folder}"
            self.drive_combo.addItem(label, "custom")
            if wanted == "custom":
                selected_index = self.drive_combo.count() - 1
        if self.drive_combo.count() == 0:
            self.drive_combo.addItem("Нет доступных дисков", "")
        self.drive_combo.setCurrentIndex(selected_index)
        self.drive_combo.blockSignals(False)
        self._on_drive_changed(self.drive_combo.currentIndex())

    def _on_drive_changed(self, _index: int) -> None:
        data = self.drive_combo.currentData()
        if data == "custom":
            folder = self.custom_folder or (default_output_dir() / "BBK_USB")
            self.custom_folder = folder
            self.target_dir = folder
        elif isinstance(data, str) and len(data) >= 2 and data[1] == ":":
            self.target_dir = Path(data) / "BBK_USB"
        else:
            return
        self.target_path_label.setText(f"Папка вывода:  {self.target_dir}")
        self.settings.output_dir = str(self.target_dir)
        if isinstance(data, str) and len(data) >= 2 and data[1] == ":":
            self.settings.last_drive = data[0]
        elif data == "custom":
            self.settings.last_drive = ""
        save_settings(self.settings)
        self._update_capacity()
        self._update_buttons()

    def _browse_target_folder(self) -> None:
        start = str(self.target_dir if self.target_dir.exists() else (self.target_dir.parent if self.target_dir.parent.exists() else Path.home()))
        d = QFileDialog.getExistingDirectory(self, "Куда сохранять готовые файлы", start)
        if not d:
            return
        self.custom_folder = Path(d)
        self._refresh_drives(initial=False, keep_data="custom")

    # ------------------------------------------------------ clear flash drive --
    def _clearable_drive(self) -> Optional[DriveInfo]:
        """Съёмная флешка, выбранная в списке «Куда» (обычная папка/жёсткий диск не очищаются)."""
        data = self.drive_combo.currentData()
        if not (isinstance(data, str) and len(data) >= 2 and data[1] == ":"):
            return None
        drv = drive_for_path(self.target_dir)
        if drv is None or not drv.is_removable:
            return None
        return drv

    def _on_clear_drive_clicked(self) -> None:
        if self._build_running or self._clear_running:
            return
        drv = self._clearable_drive()
        if drv is None:
            QMessageBox.information(
                self, "Очистка флешки",
                "Очистить можно только съёмную флешку — выберите её в списке «Куда»."
            )
            return
        root = Path(drv.root)
        try:
            files, dirs, total = drive_contents_summary(root)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Очистка флешки", f"Не удалось прочитать флешку {drv.letter}: {exc}")
            return
        if files == 0 and dirs == 0:
            QMessageBox.information(
                self, "Очистка флешки",
                f"Флешка {drv.letter}: «{drv.label}» ({drv.filesystem}) уже пуста — удалять нечего."
            )
            return
        msg = (
            f"Удалить ВСЁ содержимое флешки {drv.letter}: «{drv.label}» ({drv.filesystem})?\n\n"
            f"Будет удалено: файлов — {files} ({format_size(total)}), папок — {dirs}.\n"
            "В том числе папка BBK_USB со всеми записанными альбомами и тестовым набором.\n"
            "Файловая система (FAT16) и метка диска сохранятся.\n\n"
            "Отменить удаление будет нельзя. Продолжить?"
        )
        ans = QMessageBox.question(
            self, "Очистка флешки", msg,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        self._clear_running = True
        self._clear_root = root
        self.progress_bar.setRange(0, max(1, files))
        self.progress_bar.setValue(0)
        self.progress_label.setText(f"Очистка флешки {drv.letter}:…")
        self.status_left.setText("Идёт очистка флешки…")
        self.append_log(
            f"=== Очистка флешки {drv.letter}: «{drv.label}» ({drv.filesystem}) — "
            f"файлов {files}, {format_size(total)} ==="
        )
        worker = ClearDriveWorker(str(root))
        thread = QThread(self)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(self._on_clear_progress)
        worker.finished.connect(self._on_clear_finished)
        worker.failed.connect(self._on_clear_failed)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(worker.deleteLater)
        self._clear_worker = worker
        self._clear_thread = thread
        self._update_buttons()
        thread.start()

    @Slot(int, int, str)
    def _on_clear_progress(self, done: int, total: int, name: str) -> None:
        if self.sender() is not self._clear_worker:
            return
        self.progress_bar.setRange(0, max(1, total))
        self.progress_bar.setValue(min(done, max(1, total)))
        self.progress_label.setText(f"Очистка флешки: {done} из {total} — {name[:36]}")

    @Slot(object)
    def _on_clear_finished(self, result) -> None:
        if self.sender() is not self._clear_worker:
            return
        self._clear_running = False
        self._clear_worker = None
        self.progress_bar.setRange(0, 1000)
        self.progress_bar.setValue(1000)
        self.last_output_folder = None
        self.last_result = None
        skipped = list(getattr(result, "skipped", []) or [])
        removed_files = int(getattr(result, "removed_files", 0) or 0)
        removed_dirs = int(getattr(result, "removed_dirs", 0) or 0)
        freed = int(getattr(result, "freed_bytes", 0) or 0)
        if skipped:
            self.progress_label.setText(
                f"Флешка очищена не полностью: удалено {removed_files} файл(ов), не удалось {len(skipped)}"
            )
            self.status_left.setText("Очистка флешки завершилась с ошибками")
            self.append_log(f"Не удалось удалить ({len(skipped)}): " + "; ".join(skipped[:5]))
            if not self._closing:
                QMessageBox.warning(
                    self, "Очистка флешки",
                    f"Удалено файлов: {removed_files} ({format_size(freed)}), папок: {removed_dirs}.\n"
                    f"Не удалось удалить: {len(skipped)}.\n\n" + "\n".join(skipped[:8])
                )
        else:
            self.progress_label.setText(
                f"Флешка очищена: удалено {removed_files} файл(ов) ({format_size(freed)}), папок {removed_dirs}"
            )
            self.status_left.setText("Флешка очищена — можно собирать новый альбом")
            self.append_log(f"Флешка очищена: файлов {removed_files} ({format_size(freed)}), папок {removed_dirs}")
            if not self._closing:
                QMessageBox.information(
                    self, "Флешка очищена",
                    f"Удалено файлов: {removed_files} ({format_size(freed)}), папок: {removed_dirs}.\n\n"
                    "Флешка пуста (FAT16 сохранён). Выберите альбом и нажмите «Собрать для флешки» — "
                    "на флешку запишется только новый альбом."
                )
        self._update_repeat_state()
        self._update_capacity()
        self._update_buttons()

    @Slot(str)
    def _on_clear_failed(self, message: str) -> None:
        if self.sender() is not self._clear_worker:
            return
        self._clear_running = False
        self._clear_worker = None
        self.progress_bar.setRange(0, 1000)
        self.progress_bar.setValue(0)
        self.progress_label.setText("Очистка флешки не выполнена")
        self.status_left.setText("Ошибка очистки флешки")
        self.append_log(f"ОШИБКА очистки флешки: {message}")
        self._update_capacity()
        self._update_buttons()
        if not self._closing:
            QMessageBox.warning(self, "Очистка флешки", message)

    # ----------------------------------------------------------- build flow --
    def _update_mode_description(self) -> None:
        mid = self.mode_combo.currentData() or "lpcm"
        mode = AUDIO_MODES[mid]
        self.mode_desc_label.setText(mode.description)
        self.lossy_warn_label.setVisible(not mode.lossless)
        if self.selected_item is not None:
            self._update_selection_summary()
            self._update_capacity()

    def _on_mode_changed_combo(self, _index: int) -> None:
        self._update_mode_description()
        save_settings(self.settings)

    def _update_buttons(self) -> None:
        busy = self._build_running or self._clear_running
        selected = self.selected_item is not None
        checked = self._checked_tracks() if selected else []
        self.build_btn.setEnabled((not busy) and selected and bool(checked))
        has_any_track = bool((self.library and self.library.tracks) or (self.selected_item and self.selected_item.tracks))
        self.test_btn.setEnabled((not busy) and has_any_track)
        self.stop_btn.setEnabled(self._build_running)
        self.clear_drive_btn.setEnabled((not busy) and self._clearable_drive() is not None)
        self.settings_btn.setEnabled(not busy)
        self.repeat_btn.setEnabled((not busy) and self._manifest_exists())
        self.lib_choose_btn.setEnabled(not busy and not self._scan_running)
        self.lib_rescan_btn.setEnabled(not busy and not self._scan_running)
        self.manual_btn.setEnabled(not busy and not self._folder_running)
        self.target_browse_btn.setEnabled(not busy)
        self.drive_refresh_btn.setEnabled(not busy)
        self.drive_combo.setEnabled(not busy)
        self.mode_combo.setEnabled(not busy)
        self.open_btn.setEnabled(self._open_folder_target() is not None)

    def _open_folder_target(self) -> Optional[Path]:
        if self.last_output_folder is not None and self.last_output_folder.exists():
            return self.last_output_folder
        if self.target_dir.exists():
            return self.target_dir
        return None

    def _manifest_path(self) -> Path:
        return self.settings.resolved_work_dir() / MANIFEST_FILE_NAME

    def _manifest_exists(self) -> bool:
        try:
            return self._manifest_path().is_file()
        except Exception:
            return False

    def _update_repeat_state(self) -> None:
        self.repeat_btn.setEnabled((not self._build_running) and self._manifest_exists())

    def _handle_capacity_before_build(self, plan: BuildPlan) -> bool:
        cap = capacity_info(plan)
        if cap.ok:
            return True
        pending = 0
        for tp in plan.tracks:
            mode_id = tp.mode_override or plan.audio_mode
            if plan.skip_existing and existing_output_ok(tp, mode_id):
                continue
            pending += tp.est_bytes
        if pending == 0:
            return True
        if cap.free > 0 and cap.free >= pending + MIN_FREE_MARGIN:
            return True
        details = "\n".join(cap.warnings) or "Недостаточно свободного места."
        QMessageBox.warning(
            self, "Недостаточно места",
            details + f"\n\nНужно (с учётом уже готовых файлов): ~{format_size(pending)}.\n"
                      f"Свободно: {format_size(cap.free)}.\n"
                      "Освободите место, выберите другой носитель или уменьшите число треков."
        )
        return False

    def _start_build(self, plan: BuildPlan) -> None:
        if self._build_running:
            return
        if not self._handle_capacity_before_build(plan):
            return
        self._current_plan = plan
        self.last_result = None
        self._build_cancel = threading.Event()
        self._build_running = True
        self.progress_bar.setValue(0)
        self.progress_label.setText("Подготовка к сборке…")
        self.log_edit.clear()
        self.append_log(f"=== Сборка: {plan.title or plan.album} — {plan.artist} ===")
        self.append_log(f"Режим: {'тестовый набор (LPCM + AC3 + MP3)' if plan.test_modes else AUDIO_MODES[plan.audio_mode].title}")
        self.append_log(f"Вывод: {plan.output_dir}")
        self.status_left.setText("Идёт сборка…")
        worker = BuildWorker(plan, self._build_cancel)
        thread = QThread(self)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.log.connect(self._on_build_log)
        worker.progress.connect(self._on_build_progress)
        worker.track_done.connect(self._on_track_done)
        worker.finished.connect(self._on_build_finished)
        worker.failed.connect(self._on_build_failed)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(worker.deleteLater)
        self._build_worker = worker
        self._build_thread = thread
        self._update_buttons()
        thread.start()

    def _on_build_clicked(self) -> None:
        item = self.selected_item
        if item is None:
            return
        checked = self._checked_tracks()
        if not checked:
            QMessageBox.information(self, "Сборка", "Отметьте галочками хотя бы один трек.")
            return
        mode = self.mode_combo.currentData() or "lpcm"
        sub = SelectedItem(kind=item.kind, artist=item.artist, album=item.album, title=item.title, tracks=checked)
        try:
            plan = make_plan_from_item(
                sub, self.target_dir, self.settings.resolved_work_dir(),
                audio_mode=mode, verify_integrity=self.verify_check.isChecked(),
                skip_existing=self.skip_check.isChecked(), short_names=self.settings.short_names,
                tracks=checked,
            )
        except Exception as exc:
            QMessageBox.warning(self, "Сборка", f"Не удалось построить план сборки: {exc}")
            return
        self.settings.audio_mode = mode
        save_settings(self.settings)
        self._start_build(plan)

    def _on_test_clicked(self) -> None:
        # Берём отмеченный трек, иначе первый трек выбранного альбома, иначе первый трек библиотеки
        track: Optional[Track] = None
        checked = self._checked_tracks()
        if checked:
            track = checked[0]
        elif self.selected_item is not None and self.selected_item.tracks:
            track = self.selected_item.tracks[0]
        elif self.library is not None and self.library.tracks:
            track = self.library.tracks[0]
        if track is None:
            QMessageBox.information(self, "Тестовый набор",
                                    "Сначала выберите папку с музыкой FLAC — нужен хотя бы один трек для теста.")
            return
        plan = make_test_plan(
            track, self.target_dir, self.settings.resolved_work_dir(),
            verify_integrity=self.verify_check.isChecked(), skip_existing=self.skip_check.isChecked(),
            clip_seconds=20.0,
        )
        self._start_build(plan)

    def _repeat_last(self) -> None:
        if self._build_running:
            return
        mpath = self._manifest_path()
        if not mpath.is_file():
            QMessageBox.information(self, "Повтор сборки", "Сохранённой сборки пока нет.")
            return
        try:
            plan = load_manifest(mpath)
        except Exception as exc:
            QMessageBox.warning(self, "Повтор сборки", f"Не удалось прочитать last_build.json: {exc}")
            return
        if not plan.tracks:
            QMessageBox.warning(self, "Повтор сборки", "В сохранённой сборке нет треков.")
            return
        # Переносим вывод в текущую выбранную папку (флешку), сохраняя структуру папок
        old_root = Path(plan.output_dir)
        new_root = Path(self.target_dir)
        for tp in plan.tracks:
            try:
                rel = Path(tp.output_path).relative_to(old_root)
                tp.output_path = new_root / rel
            except Exception:
                tp.output_path = new_root / (Path(plan.album).name if plan.test_modes else "") / tp.output_name
            tp.status = "pending"
            tp.error = ""
            tp.actual_bytes = 0
        plan.output_dir = new_root
        plan.work_dir = self.settings.resolved_work_dir()
        # Приводим переключатели к параметрам последней сборки
        self.verify_check.blockSignals(True)
        self.skip_check.blockSignals(True)
        self.verify_check.setChecked(plan.verify_integrity)
        self.skip_check.setChecked(plan.skip_existing)
        self.verify_check.blockSignals(False)
        self.skip_check.blockSignals(False)
        self.settings.verify_integrity = plan.verify_integrity
        self.settings.skip_existing = plan.skip_existing
        if not plan.test_modes:
            idx = self.mode_combo.findData(plan.audio_mode)
            if idx >= 0:
                self.mode_combo.blockSignals(True)
                self.mode_combo.setCurrentIndex(idx)
                self.mode_combo.blockSignals(False)
                self._update_mode_description()
        self._update_selection_summary()
        self._update_capacity()
        self._start_build(plan)

    def _stop_clicked(self) -> None:
        if self._build_running:
            self._build_cancel.set()
            self.progress_label.setText("Остановка…")
            self.stop_btn.setEnabled(False)
            self.append_log("Запрошена остановка сборки…")
        if self._scan_running:
            self._scan_cancel.set()

    @Slot(str)
    def _on_build_log(self, message: str) -> None:
        if self.sender() is not self._build_worker:
            return
        self.append_log(message)

    @Slot(float, int, str)
    def _on_build_progress(self, overall: float, track_index: int, message: str) -> None:
        if self.sender() is not self._build_worker:
            return
        self.progress_bar.setValue(int(max(0.0, min(1.0, overall)) * 1000))
        self.progress_label.setText(message)

    @Slot(int, str, int, str)
    def _on_track_done(self, index: int, status: str, actual_bytes: int, error: str) -> None:
        if self.sender() is not self._build_worker:
            return
        # Обновляем строку таблицы (иконка-подсказка), если план соответствует выбранному элементу
        if self._current_plan is not None and 0 <= index < len(self._current_plan.tracks) and not self._current_plan.test_modes:
            tp = self._current_plan.tracks[index]
            if tp.status == "error":
                self.append_log(f"Трек «{tp.output_name}»: ошибка — {error}")

    @Slot(object)
    def _on_build_finished(self, result: BuildResult) -> None:
        if self.sender() is not self._build_worker:
            return
        self._build_running = False
        self.last_result = result
        self.last_output_folder = Path(result.output_dir) if result.output_dir else None
        self._build_worker = None
        if result.cancelled:
            self.progress_label.setText("Остановлено пользователем")
            self.status_left.setText("Сборка остановлена")
            self.append_log("Сборка остановлена. Готовые файлы сохранены.")
        elif result.errors:
            self.progress_bar.setValue(1000)
            self.progress_label.setText(f"Завершено с ошибками: {result.errors}  •  готово {result.ok}, пропущено {result.skipped}")
            self.status_left.setText("Сборка завершена с ошибками")
            QMessageBox.warning(
                self, "Сборка завершена с ошибками",
                f"Готово файлов: {result.ok}, пропущено: {result.skipped}, ошибок: {result.errors}.\n\n"
                + "\n".join(result.error_messages[:6]) +
                f"\n\nПодробности в журнале:\n{result.log_path}"
            )
        else:
            self.progress_bar.setValue(1000)
            self.progress_label.setText(f"Готово: {result.ok} файл(ов), пропущено {result.skipped}  •  {format_size(result.total_bytes)}")
            self.status_left.setText("Сборка завершена успешно")
            if not self._closing:
                QMessageBox.information(
                    self, "Сборка завершена",
                    f"Готово файлов: {result.ok}, пропущено: {result.skipped}.\n"
                    f"Объём: {format_size(result.total_bytes)}.\n\n"
                    f"Папка:\n{result.output_dir}\n\n"
                    "Скопируйте файлы на флешку (FAT16) и откройте папку на BBK DV611SI.\n"
                    "Если это первый запуск — проверьте «Тестовый набор 20 с»."
                )
        self._update_repeat_state()
        self._update_capacity()
        self._update_buttons()

    @Slot(str)
    def _on_build_failed(self, message: str) -> None:
        if self.sender() is not self._build_worker:
            return
        self._build_running = False
        self._build_worker = None
        self.progress_label.setText("Сборка не запущена")
        self.status_left.setText("Ошибка сборки")
        self.append_log(f"ОШИБКА: {message}")
        self._update_buttons()
        self._update_repeat_state()
        if not self._closing:
            QMessageBox.warning(self, "Сборка не выполнена", message)

    def _open_output_folder(self) -> None:
        target = self._open_folder_target()
        if target is None:
            QMessageBox.information(self, "Папка вывода", "Папка ещё не создана — сначала выполните сборку.")
            return
        open_in_explorer(target)

    def append_log(self, message: str) -> None:
        try:
            self.log_edit.appendPlainText(message)
            sb = self.log_edit.verticalScrollBar()
            sb.setValue(sb.maximum())
        except Exception:
            pass

    # -------------------------------------------------------------- close --
    def closeEvent(self, event) -> None:  # noqa: N802
        if self._clear_running:
            QMessageBox.information(
                self, "Очистка флешки",
                "Сейчас идёт очистка флешки — дождитесь её окончания и закройте программу."
            )
            event.ignore()
            return
        if self._build_running:
            ans = QMessageBox.question(
                self, "Идёт сборка",
                "Сборка ещё выполняется. Остановить её и выйти?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self._closing = True
            self._build_cancel.set()
            if self._build_thread is not None:
                self._build_thread.quit()
                self._build_thread.wait(6000)
        if self._scan_running:
            self._scan_cancel.set()
        if self._folder_running:
            pass
        # Сохраняем настройки
        self.settings.library_root = (self.lib_path_edit.text().strip()
                                      or self.settings.library_root.strip())
        self.settings.window_width = max(1120, self.width())
        self.settings.window_height = max(720, self.height())
        self.settings.audio_mode = self.mode_combo.currentData() or "lpcm"
        self.settings.verify_integrity = self.verify_check.isChecked()
        self.settings.skip_existing = self.skip_check.isChecked()
        self.settings.output_dir = str(self.target_dir)
        save_settings(self.settings)
        super().closeEvent(event)


def run_app(argv: Optional[List[str]] = None) -> int:
    app = QApplication(argv if argv is not None else [])
    app.setApplicationName(APP_NAME)
    app.setOrganizationName("FLAC2USB")
    app.setStyle("Fusion")
    settings = load_settings()
    apply_theme(app, settings.theme)
    icon_path = resource_path("resources", "app.ico")
    if icon_path.is_file():
        app.setWindowIcon(QIcon(str(icon_path)))
    win = MainWindow(settings)
    win.show()
    return app.exec()
