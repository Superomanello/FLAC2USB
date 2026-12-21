"""Вспомогательные функции: форматирование, транслитерация имён, информация о накопителях."""
from __future__ import annotations

import ctypes
import os
import re
import shutil
import stat
import sys
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Optional, Tuple

_TRANSLIT = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e", "ж": "zh",
    "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o",
    "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f", "х": "kh", "ц": "ts",
    "ч": "ch", "ш": "sh", "щ": "shch", "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu",
    "я": "ya", "і": "i", "ї": "yi", "є": "ye", "ґ": "g", "ў": "u",
}


def app_dir() -> Path:
    """Папка с ресурсами: в собранном EXE — распакованная _MEIPASS, иначе корень проекта."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent.parent


def resource_path(*parts: str) -> Path:
    return app_dir().joinpath(*parts)


def user_data_dir() -> Path:
    # Переопределение папки данных (используется диагностикой/тестами, чтобы не затирать настройки пользователя)
    override = os.environ.get("FLAC2USB_DATA_DIR", "").strip()
    if override:
        p = Path(override)
    else:
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or str(Path.home())
        p = Path(base) / "FLAC2USB"
    p.mkdir(parents=True, exist_ok=True)
    return p


def default_work_dir() -> Path:
    p = user_data_dir() / "work"
    p.mkdir(parents=True, exist_ok=True)
    return p


def default_output_dir() -> Path:
    music = Path.home() / "Music"
    if not music.exists():
        music = Path.home()
    return music / "BBK_USB_Output"


def transcribe(text: str) -> str:
    """Транслитерация в латиницу — для совместимых имён файлов на старых USB-плеерах."""
    out = []
    for ch in text:
        low = ch.lower()
        if low in _TRANSLIT:
            tr = _TRANSLIT[low]
            if ch.isupper() and tr:
                tr = tr[0].upper() + tr[1:]
            out.append(tr)
        else:
            out.append(ch)
    return "".join(out)


def sanitize_filename(name: str, max_len: int = 70, ascii_only: bool = True) -> str:
    """Безопасное имя файла/папки для FAT32 и встроенного браузера BBK."""
    s = unicodedata.normalize("NFC", name or "").strip()
    if ascii_only:
        s = transcribe(s)
    s = s.replace("«", "").replace("»", "").replace("“", "").replace("”", "").replace("’", "'")
    # Запрещённые в Windows/FAT символы и управляющие коды
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", s)
    s = re.sub(r"\s+", " ", s).strip(" .")
    if not s:
        s = "Untitled"
    # Не даём именам устройств Windows
    reserved = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
    if s.upper() in reserved:
        s = "_" + s
    if len(s) > max_len:
        s = s[:max_len].rstrip(" .-")
    return s or "Untitled"


def format_duration(seconds: float, with_hours: bool = True) -> str:
    seconds = max(0, int(round(seconds)))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    if with_hours:
        return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"
    return f"{m + h * 60}:{s:02d}"


def format_size(num_bytes: float) -> str:
    n = float(num_bytes)
    for unit in ("Б", "КБ", "МБ", "ГБ", "ТБ"):
        if abs(n) < 1024.0 or unit == "ТБ":
            if unit == "Б":
                return f"{int(n)} {unit}"
            return f"{n:.1f} {unit}".replace(".", ",")
        n /= 1024.0
    return f"{n:.1f} ТБ"


def format_bits(num_bytes: float) -> str:
    """Размер в десятичных МБ/ГБ (как на упаковке флешек)."""
    n = float(num_bytes)
    if n >= 1_000_000_000:
        return f"{n / 1_000_000_000:.2f} ГБ".replace(".", ",")
    return f"{n / 1_000_000:.1f} МБ".replace(".", ",")


def aligned_duration(duration: float, fps: int = 25) -> float:
    """Длительность, кратная кадру (с округлением вверх), чтобы видео и звук совпали."""
    if duration <= 0:
        return 1.0 / fps
    frames = int(-(-duration * fps // 1))  # ceil
    return max(1, frames) / fps


def open_in_explorer(path: Path) -> None:
    """Открыть папку (или выделить файл) в Проводнике Windows."""
    try:
        p = Path(path)
        if p.is_file():
            os.startfile(str(p))  # type: ignore[attr-defined]
        else:
            p.mkdir(parents=True, exist_ok=True)
            os.startfile(str(p))  # type: ignore[attr-defined]
    except Exception:
        pass


@dataclass
class DriveInfo:
    root: str
    letter: str
    label: str
    filesystem: str
    drive_type: int
    total: int
    free: int

    @property
    def is_removable(self) -> bool:
        return self.drive_type == 2

    @property
    def is_fat(self) -> bool:
        return self.filesystem.upper() in ("FAT", "FAT16", "FAT32")

    @property
    def display(self) -> str:
        kind = "съёмный" if self.is_removable else ("жёсткий диск" if self.drive_type == 3 else "диск")
        name = f"«{self.label}»" if self.label else ""
        return f"{self.letter}: {name} — {kind}, {self.filesystem or '?'}, свободно {format_size(self.free)}"


def _get_drive_info(root: str) -> Optional[DriveInfo]:
    try:
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        buf = ctypes.create_unicode_buffer(261)
        fsbuf = ctypes.create_unicode_buffer(64)
        serial = ctypes.c_uint32()
        maxcomp = ctypes.c_uint32()
        flags = ctypes.c_uint32()
        ok = kernel32.GetVolumeInformationW(
            ctypes.c_wchar_p(root), buf, 261, ctypes.byref(serial), ctypes.byref(maxcomp),
            ctypes.byref(flags), fsbuf, 64,
        )
        dtype = kernel32.GetDriveTypeW(ctypes.c_wchar_p(root))
        free = ctypes.c_ulonglong()
        total = ctypes.c_ulonglong()
        free_avail = ctypes.c_ulonglong()
        ok2 = kernel32.GetDiskFreeSpaceExW(
            ctypes.c_wchar_p(root), ctypes.byref(free_avail), ctypes.byref(total), ctypes.byref(free)
        )
        if not ok or not ok2:
            return None
        return DriveInfo(
            root=root, letter=root[0].upper(), label=buf.value or "", filesystem=fsbuf.value or "",
            drive_type=int(dtype), total=int(total.value), free=int(free_avail.value),
        )
    except Exception:
        return None


def list_drives() -> List[DriveInfo]:
    """Список логических дисков Windows с файловой системой и свободным местом."""
    drives: List[DriveInfo] = []
    if os.name != "nt":
        return drives
    try:
        mask = ctypes.windll.kernel32.GetLogicalDrives()  # type: ignore[attr-defined]
    except Exception:
        return drives
    for i in range(26):
        if mask & (1 << i):
            root = f"{chr(65 + i)}:\\"
            info = _get_drive_info(root)
            if info:
                drives.append(info)
    return drives


# ---------------------------------------------------------------------------
# Очистка съёмной флешки (удаление всех данных перед записью нового альбома)
# ---------------------------------------------------------------------------

_SYSTEM_TOP_DIRS = ("system volume information", "$recycle.bin")


@dataclass
class ClearResult:
    removed_files: int = 0
    removed_dirs: int = 0
    freed_bytes: int = 0
    skipped: List[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.skipped


def drive_contents_summary(root: Path) -> Tuple[int, int, int]:
    """Сколько файлов, папок и байт на диске (без системных папок Windows).

    Возвращает (файлов, папок, байт). Используется для подтверждения очистки флешки.
    """
    root = Path(root).resolve()
    files = dirs = total = 0
    for dirpath, dirnames, filenames in os.walk(root, onerror=lambda _e: None):
        dp = Path(dirpath)
        if dp == root:
            dirnames[:] = [d for d in dirnames if d.lower() not in _SYSTEM_TOP_DIRS]
        dirs += len(dirnames)
        for fn in filenames:
            try:
                total += (dp / fn).stat().st_size
            except OSError:
                pass
            files += 1
    return files, dirs, total


def _force_writable(path: Path) -> None:
    try:
        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
    except OSError:
        pass
    if os.name == "nt":
        try:
            ctypes.windll.kernel32.SetFileAttributesW(str(path), 0x80)  # type: ignore[attr-defined]
        except Exception:
            pass


def _delete_file(fp: Path, res: ClearResult) -> None:
    try:
        size = fp.stat().st_size
    except OSError:
        size = 0
    try:
        try:
            fp.unlink()
        except PermissionError:
            _force_writable(fp)
            fp.unlink()
    except OSError as exc:
        res.skipped.append(f"{fp.name}: {exc}")
        return
    res.removed_files += 1
    res.freed_bytes += size


def clear_drive_contents(root: Path,
                         progress: Optional[Callable[[int, int, str], None]] = None) -> ClearResult:
    """Удалить все файлы и папки с корня диска (флешки), кроме системных папок Windows.

    Файловая система и метка диска не меняются. Ошибки по отдельным файлам попадают в skipped,
    остальные файлы всё равно удаляются. progress(done, total_files, name) вызывается после
    каждого обработанного файла.
    """
    root = Path(root).resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Диск недоступен: {root}")
    res = ClearResult()
    total_files, _dirs, _bytes = drive_contents_summary(root)
    top: List[Path] = []
    try:
        for entry in root.iterdir():
            if entry.name.lower() in _SYSTEM_TOP_DIRS:
                continue
            top.append(entry)
    except OSError as exc:
        raise OSError(f"Не удалось прочитать содержимое диска: {exc}") from exc

    done = 0
    for entry in top:
        if entry.is_file() or entry.is_symlink():
            _delete_file(entry, res)
            done += 1
            if progress:
                progress(done, total_files, entry.name)
            continue
        # Папка: сначала файлы (снизу вверх), затем пустые каталоги
        for dirpath, dirnames, filenames in os.walk(
            entry, topdown=False, onerror=lambda e: res.skipped.append(str(e))
        ):
            dp = Path(dirpath)
            for fn in filenames:
                _delete_file(dp / fn, res)
                done += 1
                if progress:
                    progress(done, total_files, fn)
            for dn in dirnames:
                try:
                    (dp / dn).rmdir()
                    res.removed_dirs += 1
                except OSError as exc:
                    res.skipped.append(f"{dn}: {exc}")
        try:
            entry.rmdir()
            res.removed_dirs += 1
        except OSError as exc:
            res.skipped.append(f"{entry.name}: {exc}")
    return res


def drive_for_path(path: Path) -> Optional[DriveInfo]:
    try:
        p = Path(path).expanduser()
        while not p.exists() and p != p.parent:
            p = p.parent
        root = os.path.splitdrive(str(p.resolve()))[0]
        if not root:
            return None
        root = root.upper()
        if not root.endswith("\\"):
            root += "\\"
        return _get_drive_info(root)
    except Exception:
        return None


def free_space(path: Path) -> int:
    try:
        p = Path(path).expanduser()
        while not p.exists() and p != p.parent:
            p = p.parent
        return shutil.disk_usage(str(p)).free
    except Exception:
        return 0


def filesystem_for_path(path: Path) -> str:
    d = drive_for_path(path)
    return d.filesystem if d else ""
