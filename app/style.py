"""Темы оформления (QSS): светлая и тёмная."""
from __future__ import annotations

import re

from PySide6.QtGui import QColor, QPalette

THEME_LIGHT = "light"
THEME_DARK = "dark"
THEME_LABELS = {THEME_LIGHT: "Светлая", THEME_DARK: "Тёмная"}


def normalize_theme(theme: str) -> str:
    return THEME_DARK if str(theme or "").strip().lower() == THEME_DARK else THEME_LIGHT


QSS = r"""
* {
    font-family: "Segoe UI", "Arial", sans-serif;
    font-size: 10pt;
    color: #1c2433;
}
QMainWindow, QDialog {
    background: #f3f5f9;
}
QWidget#central {
    background: #f3f5f9;
}
QScrollArea, QScrollArea > QWidget > QWidget {
    background: transparent;
    border: none;
}
QLabel {
    background: transparent;
}
QLabel#appTitle {
    font-size: 19pt;
    font-weight: 700;
    color: #121927;
}
QLabel#appSubtitle {
    font-size: 9.5pt;
    color: #6b7688;
}
QLabel#h2 {
    font-size: 11pt;
    font-weight: 700;
    color: #172033;
}
QLabel#muted {
    color: #6b7688;
    font-size: 9.5pt;
}
QLabel#small {
    color: #7c8799;
    font-size: 8.8pt;
}
QLabel#accent {
    color: #2f5ee0;
    font-weight: 600;
}
QLabel#warning {
    color: #9a5b00;
    background: #fff6e0;
    border: 1px solid #f3dca6;
    border-radius: 8px;
    padding: 7px 10px;
    font-size: 9pt;
}
QLabel#selectionTitle {
    font-size: 13.5pt;
    font-weight: 700;
    color: #121927;
}
QLabel#summary {
    font-size: 10pt;
    font-weight: 600;
    color: #1f4fc9;
    background: #edf3ff;
    border-radius: 8px;
    padding: 7px 10px;
}
QLabel#emptyState {
    color: #7c8799;
    font-size: 10pt;
    padding: 26px 16px;
}
QFrame#card {
    background: #ffffff;
    border: 1px solid #e2e7ef;
    border-radius: 14px;
}
QFrame#divider {
    background: #e8ecf3;
    max-height: 1px;
    min-height: 1px;
    border: none;
}
QLineEdit, QComboBox {
    background: #ffffff;
    border: 1px solid #d4dae5;
    border-radius: 8px;
    padding: 6px 10px;
    min-height: 20px;
    selection-background-color: #cddcff;
    selection-color: #121927;
}
QLineEdit:focus, QComboBox:focus {
    border: 1px solid #3b6ff6;
}
QLineEdit:disabled {
    background: #f2f4f8;
    color: #a0a9b8;
}
QLineEdit[readOnly="true"] {
    background: #f7f9fc;
    color: #3c475a;
}
QComboBox::drop-down {
    border: none;
    width: 24px;
}
QComboBox QAbstractItemView {
    background: #ffffff;
    border: 1px solid #d4dae5;
    selection-background-color: #e9f0ff;
    selection-color: #121927;
    outline: 0;
}
QPushButton {
    background: #ffffff;
    border: 1px solid #d4dae5;
    border-radius: 8px;
    padding: 7px 14px;
    color: #263145;
}
QPushButton:hover {
    background: #f4f7fc;
    border-color: #b9c4d6;
}
QPushButton:pressed {
    background: #e9eef7;
}
QPushButton:disabled {
    color: #a7b0be;
    background: #f4f6f9;
    border-color: #e3e7ee;
}
QPushButton#primary {
    background: #3b6ff6;
    border: 1px solid #3b6ff6;
    color: #ffffff;
    font-weight: 700;
    font-size: 10.5pt;
    padding: 10px 18px;
    border-radius: 10px;
}
QPushButton#primary:hover {
    background: #2f5ee0;
    border-color: #2f5ee0;
}
QPushButton#primary:pressed {
    background: #2852c7;
}
QPushButton#primary:disabled {
    background: #b8c9f5;
    border-color: #b8c9f8;
    color: #ffffff;
}
QPushButton#secondary {
    background: #eef3ff;
    border: 1px solid #cfdcfa;
    color: #234bb8;
    font-weight: 600;
    padding: 10px 14px;
    border-radius: 10px;
}
QPushButton#secondary:hover {
    background: #e0eaff;
}
QPushButton#secondary:disabled {
    background: #f2f4f8;
    border-color: #e3e7ee;
    color: #a7b0be;
}
QPushButton#danger {
    background: #fff7f6;
    border: 1px solid #f3c9c4;
    color: #b3261e;
    font-weight: 600;
}
QPushButton#danger:hover {
    background: #fdeceb;
    border-color: #e7a9a2;
}
QPushButton#danger:pressed {
    background: #f9dcda;
}
QPushButton#danger:disabled {
    background: #f6f7fa;
    border-color: #e6e9ef;
    color: #a7b0be;
}
QPushButton#flat {
    background: transparent;
    border: 1px solid transparent;
    color: #3b557f;
    padding: 6px 10px;
}
QPushButton#flat:hover {
    background: #e9eef7;
    border-color: #dbe2ee;
}
QPushButton#flat:disabled {
    color: #a7b0be;
    background: transparent;
    border-color: transparent;
}
QPushButton#link {
    background: transparent;
    border: none;
    color: #2f5ee0;
    padding: 2px 4px;
    font-weight: 600;
    text-align: left;
}
QPushButton#link:hover {
    color: #1f46b0;
    text-decoration: underline;
}
QPushButton#seg {
    background: #f0f3f8;
    border: 1px solid #e0e5ee;
    border-radius: 8px;
    padding: 6px 14px;
    color: #5a6578;
    font-weight: 600;
}
QPushButton#seg:checked {
    background: #ffffff;
    border: 1px solid #b9cdfb;
    color: #234bb8;
}
QCheckBox {
    spacing: 7px;
    color: #364154;
}
QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid #b9c3d3;
    background: #ffffff;
}
QCheckBox::indicator:checked {
    background: #3b6ff6;
    border-color: #3b6ff6;
}
QListWidget#results {
    background: transparent;
    border: none;
    outline: 0;
}
QListWidget#results::item {
    border: none;
}
QTableWidget {
    background: #ffffff;
    border: 1px solid #e6eaf1;
    border-radius: 8px;
    gridline-color: #eef1f6;
    alternate-background-color: #f8fafd;
    selection-background-color: #e9f0ff;
    selection-color: #172033;
    outline: 0;
}
QTableWidget::item {
    padding: 4px 6px;
}
QHeaderView::section {
    background: #f7f9fc;
    color: #6b7688;
    font-size: 8.8pt;
    font-weight: 600;
    border: none;
    border-bottom: 1px solid #e6eaf1;
    padding: 6px 6px;
}
QTableCornerButton::section {
    background: #f7f9fc;
    border: none;
}
QProgressBar {
    background: #e8ecf3;
    border: none;
    border-radius: 5px;
    min-height: 10px;
    max-height: 10px;
    text-align: center;
    color: transparent;
}
QProgressBar::chunk {
    background: #3b6ff6;
    border-radius: 5px;
}
QPlainTextEdit {
    background: #f8f9fc;
    border: 1px solid #e3e7ef;
    border-radius: 8px;
    padding: 6px 8px;
    font-family: "Consolas", "Cascadia Mono", monospace;
    font-size: 8.8pt;
    color: #3e495c;
}
QStatusBar {
    background: #eef1f6;
    color: #6b7688;
    border-top: 1px solid #e0e5ee;
}
QStatusBar QLabel {
    color: #6b7688;
    font-size: 8.8pt;
    padding: 0 8px;
}
QScrollBar:vertical {
    background: transparent;
    width: 10px;
    margin: 2px;
}
QScrollBar::handle:vertical {
    background: #cdd5e1;
    border-radius: 4px;
    min-height: 28px;
}
QScrollBar::handle:vertical:hover {
    background: #b4bfd0;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0;
}
QScrollBar:horizontal {
    background: transparent;
    height: 10px;
    margin: 2px;
}
QScrollBar::handle:horizontal {
    background: #cdd5e1;
    border-radius: 4px;
    min-width: 28px;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0;
}
QToolTip {
    background: #1d2637;
    color: #ffffff;
    border: none;
    padding: 6px 8px;
    border-radius: 6px;
}
QTextBrowser {
    background: #ffffff;
    border: 1px solid #e2e7ef;
    border-radius: 10px;
    padding: 12px;
}
"""

# Соответствие всех цветов светлой темы тёмным аналогам
_DARK_COLOR_MAP = {
    "#121927": "#f1f5fb",
    "#172033": "#eef3fb",
    "#1c2433": "#d9e1ee",
    "#1d2637": "#2a3448",
    "#1f46b0": "#abc4ff",
    "#1f4fc9": "#9cb9ff",
    "#234bb8": "#9cb9ff",
    "#263145": "#d2dbe8",
    "#2852c7": "#3f6fe0",
    "#2f5ee0": "#6b96ff",
    "#364154": "#c5d0e0",
    "#3b557f": "#a9bbd8",
    "#3b6ff6": "#4d82ff",
    "#3c475a": "#b8c4d8",
    "#3e495c": "#b6c2d6",
    "#5a6578": "#b0bdd3",
    "#6b7688": "#95a3ba",
    "#7c8799": "#8291a9",
    "#9a5b00": "#f0b34a",
    "#a0a9b8": "#5f6d84",
    "#a7b0be": "#5f6d84",
    "#b3261e": "#ff8a80",
    "#b4bfd0": "#4a5872",
    "#b8c9f5": "#2a3c62",
    "#b8c9f8": "#2a3c62",
    "#b9c3d3": "#4a5872",
    "#b9c4d6": "#46546f",
    "#b9cdfb": "#3b5aa0",
    "#cdd5e1": "#334059",
    "#cddcff": "#2c4a86",
    "#cfdcfa": "#2c4475",
    "#d4dae5": "#34405a",
    "#dbe2ee": "#2f3b52",
    "#e0e5ee": "#273144",
    "#e0eaff": "#22355c",
    "#e2e7ef": "#283246",
    "#e3e7ee": "#232c3d",
    "#e3e7ef": "#232c3d",
    "#e6e9ef": "#232c3d",
    "#e6eaf1": "#283246",
    "#e7a9a2": "#7a403a",
    "#e8ecf3": "#263146",
    "#e9eef7": "#263349",
    "#e9f0ff": "#1f2f4f",
    "#edf3ff": "#16243f",
    "#eef1f6": "#0c1119",
    "#eef3ff": "#1b2a4a",
    "#f0f3f8": "#1a2232",
    "#f2f4f8": "#121822",
    "#f3c9c4": "#5c302c",
    "#f3dca6": "#5a4720",
    "#f3f5f9": "#0f141e",
    "#f4f6f9": "#141a24",
    "#f4f7fc": "#202a3b",
    "#f6f7fa": "#141a24",
    "#f7f9fc": "#121822",
    "#f8f9fc": "#121822",
    "#f8fafd": "#131a25",
    "#f9dcda": "#482523",
    "#fdeceb": "#3a1f1d",
    "#fff6e0": "#2e2413",
    "#fff7f6": "#2a1817",
    "#ffffff": "#171e2b",
}


def _to_dark_qss(light_qss: str) -> str:
    return re.sub(r"#[0-9a-fA-F]{6}",
                  lambda m: _DARK_COLOR_MAP.get(m.group(0).lower(), m.group(0)),
                  light_qss)


QSS_DARK = _to_dark_qss(QSS) + r"""
QPushButton#primary {
    color: #ffffff;
}
QPushButton#primary:disabled {
    color: #9fb0cf;
}
QToolTip {
    background: #2a3448;
    color: #f1f5fb;
}
QCheckBox::indicator:checked {
    background: #4d82ff;
    border-color: #4d82ff;
}
"""

_THEME_COLORS = {
    THEME_LIGHT: {
        "selected_bg": "#e9f0ff", "selected_border": "#b9cdfb", "hover_bg": "#f3f6fb",
        "title": "#152036", "subtitle": "#4d596d", "meta": "#7c8799",
        "badge_album_fg": "#2f5ee0", "badge_album_bg": "#e3ecff",
        "badge_song_fg": "#6d3fd1", "badge_song_bg": "#efe8ff",
        "badge_manual_fg": "#0d8a5f", "badge_manual_bg": "#dff5ec",
        "badge_default_fg": "#555555", "badge_default_bg": "#eeeeee",
        "thumb_border": "#141c2d",
    },
    THEME_DARK: {
        "selected_bg": "#1f2f4f", "selected_border": "#3b5aa0", "hover_bg": "#1c2536",
        "title": "#eef3fb", "subtitle": "#aab7cb", "meta": "#8392aa",
        "badge_album_fg": "#9db9ff", "badge_album_bg": "#1d2f59",
        "badge_song_fg": "#c9b2ff", "badge_song_bg": "#2c214a",
        "badge_manual_fg": "#6fe0b4", "badge_manual_bg": "#143c2f",
        "badge_default_fg": "#c5d0e0", "badge_default_bg": "#2a3448",
        "thumb_border": "#eef3fb",
    },
}


def theme_colors(theme: str) -> dict:
    """Цвета для кастомной отрисовки (список результатов, миниатюры)."""
    return dict(_THEME_COLORS[normalize_theme(theme)])


def qss_for_theme(theme: str) -> str:
    return QSS_DARK if normalize_theme(theme) == THEME_DARK else QSS


def apply_theme(app, theme: str) -> None:
    """Применить тему ко всему приложению (QSS + палитра для диалогов/меню)."""
    theme = normalize_theme(theme)
    if app is None:
        return
    app.setStyleSheet(qss_for_theme(theme))
    if theme == THEME_DARK:
        pal = QPalette()
        pal.setColor(QPalette.ColorRole.Window, QColor("#0f141e"))
        pal.setColor(QPalette.ColorRole.WindowText, QColor("#d9e1ee"))
        pal.setColor(QPalette.ColorRole.Base, QColor("#121822"))
        pal.setColor(QPalette.ColorRole.AlternateBase, QColor("#171e2b"))
        pal.setColor(QPalette.ColorRole.Text, QColor("#d9e1ee"))
        pal.setColor(QPalette.ColorRole.Button, QColor("#1b2333"))
        pal.setColor(QPalette.ColorRole.ButtonText, QColor("#d9e1ee"))
        pal.setColor(QPalette.ColorRole.Highlight, QColor("#3b6ff6"))
        pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
        pal.setColor(QPalette.ColorRole.ToolTipBase, QColor("#2a3448"))
        pal.setColor(QPalette.ColorRole.ToolTipText, QColor("#f1f5fb"))
        pal.setColor(QPalette.ColorRole.PlaceholderText, QColor("#6f7e95"))
        pal.setColor(QPalette.ColorRole.Link, QColor("#8fb2ff"))
        app.setPalette(pal)
    else:
        style = app.style()
        if style is not None:
            app.setPalette(style.standardPalette())
