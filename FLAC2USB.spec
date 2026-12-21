# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec: один самодостаточный FLAC2USB.exe (GUI, без консоли)."""
from pathlib import Path

ROOT = Path(SPECPATH).resolve()

datas = [
    (str(ROOT / "tools" / "ffmpeg" / "ffmpeg.exe"), "tools/ffmpeg"),
    (str(ROOT / "tools" / "ffmpeg" / "ffprobe.exe"), "tools/ffmpeg"),
    (str(ROOT / "tools" / "ffmpeg" / "LICENSE.txt"), "tools/ffmpeg"),
    (str(ROOT / "tools" / "ffmpeg" / "README.txt"), "tools/ffmpeg"),
    (str(ROOT / "resources" / "app.ico"), "resources"),
    (str(ROOT / "resources" / "app_icon.png"), "resources"),
]
for extra in ("README.md", "docs/COMPATIBILITY.md"):
    p = ROOT / extra
    if p.is_file():
        datas.append((str(p), "docs"))

hiddenimports = [
    "mutagen.flac",
    "mutagen._util",
    "mutagen.id3",
]

a = Analysis(
    ["main.py"],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter",
        "unittest",
        "pydoc_data",
        "numpy",
        "matplotlib",
        "PySide6.QtWebEngineCore",
        "PySide6.QtWebEngineWidgets",
        "PySide6.Qt3DCore",
        "PySide6.Qt3DRender",
        "PySide6.QtQuick",
        "PySide6.QtQml",
        "PySide6.QtMultimedia",
        "PySide6.QtSql",
        "PySide6.QtNetwork",
        "PySide6.QtOpenGL",
        "PySide6.QtOpenGLWidgets",
        "PySide6.QtPdf",
        "PySide6.QtPdfWidgets",
        "PySide6.QtCharts",
        "PySide6.QtDataVisualization",
        "PySide6.QtGraphs",
        "PySide6.QtBluetooth",
        "PySide6.QtNfc",
        "PySide6.QtPositioning",
        "PySide6.QtLocation",
        "PySide6.QtSensors",
        "PySide6.QtSerialPort",
        "PySide6.QtTest",
        "PySide6.QtXml",
        "PySide6.QtDesigner",
        "PySide6.QtHelp",
        "PySide6.QtUiTools",
    ],
    noarchive=False,
    optimize=1,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="FLAC2USB",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ROOT / "resources" / "app.ico"),
)
