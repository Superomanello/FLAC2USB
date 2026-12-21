"""Диагностика размеров правой панели GUI."""
from __future__ import annotations

import os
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
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
os.environ["LOCALAPPDATA"] = str(TMP / "localappdata")

from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer
from PySide6.QtWidgets import QApplication, QScrollArea, QWidget, QLabel

from app.gui import MainWindow
from app.scanner import scan_library
from app.settings import Settings
from app.style import QSS


def pump(ms=150):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def main():
    lib_dir = TMP / "library"
    out_dir = TMP / "out"
    app = QApplication([])
    app.setStyle("Fusion")
    app.setStyleSheet(QSS)
    print("font:", app.font().family())
    s = Settings(library_root=str(lib_dir), output_dir=str(out_dir), work_dir=str(TMP / "work"),
                 window_width=1380, window_height=920)
    win = MainWindow(s)
    win._closing = True
    win.resize(1380, 920)
    win.show()
    pump(200)
    lib = scan_library(lib_dir, use_cache=False)
    win.library = lib
    win._closing = False
    win._run_search()
    for i in range(win.results_list.count()):
        r = win.results_list.item(i).data(0x0100)
        if r is not None and getattr(r, "kind", "") == "album" and r.subtitle == "Кино":
            win.results_list.setCurrentRow(i)
            break
    pump(300)
    scroll = win.findChild(QScrollArea)
    viewport = scroll.viewport()
    inner = scroll.widget()
    print("window", win.width(), win.height(), "scroll", scroll.width(), scroll.height(), "viewport", viewport.width(), viewport.height())
    print("inner width", inner.width(), "sizeHint", inner.sizeHint().width(), inner.sizeHint().height(),
          "minSizeHint", inner.minimumSizeHint().width(), inner.minimumSizeHint().height())
    print("layout minimumSize", inner.layout().minimumSize().width(), "sizeConstraint", inner.layout().sizeConstraint())
    print("scroll geom", scroll.geometry(), "inner geom", inner.geometry(), "window central", win.centralWidget().geometry())
    print("splitter sizes", [w.width() for w in win.findChildren(type(scroll.parentWidget()))][:3])
    for ch in inner.findChildren(QWidget):
        try:
            ms = ch.minimumSizeHint().width()
            sh = ch.sizeHint().width()
            mw = ch.minimumWidth()
            w = ch.width()
        except Exception:
            continue
        if ms > 500 or sh > 800 or mw > 500 or w > viewport.width() + 2:
            txt = ""
            if isinstance(ch, QLabel):
                txt = ch.text()[:50]
            print(" BAD", type(ch).__name__, ch.objectName() or "-", "minHint", ms, "sizeHint", sh, "minW", mw, "w", w, "vis", ch.isVisible(), "|", txt)
    win.grab().save(str(TMP / "shot_diag.png"))
    win.close()


if __name__ == "__main__":
    main()
