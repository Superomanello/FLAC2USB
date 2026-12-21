"""Сканирование библиотеки FLAC и построение списка альбомов."""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from .logutil import get_logger
from .models import Album, Library, Track, track_sort_key
from .tags import TagError, read_track
from .utils import user_data_dir

log = get_logger()

CACHE_FILE = user_data_dir() / "library_cache.json"
SKIP_DIRS = {"$recycle.bin", "system volume information", ".git", "__pycache__", "node_modules"}


def _load_cache(root: Path) -> Dict[str, dict]:
    try:
        if CACHE_FILE.exists():
            data = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("version") == 2:
                return {k: v for k, v in (data.get("entries") or {}).items() if isinstance(v, dict)}
    except Exception as exc:
        log.warning("Кэш библиотеки не прочитан: %s", exc)
    return {}


def _save_cache(root: Path, entries: Dict[str, dict]) -> None:
    try:
        CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = CACHE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps({"version": 2, "root": str(root), "entries": entries}, ensure_ascii=False),
                       encoding="utf-8")
        tmp.replace(CACHE_FILE)
    except Exception as exc:
        log.warning("Не удалось сохранить кэш библиотеки: %s", exc)


def build_albums(tracks: List[Track]) -> List[Album]:
    groups: Dict[Tuple[str, str], List[Track]] = {}
    for t in tracks:
        artist = (t.albumartist or t.artist or "Неизвестный исполнитель").strip()
        album = (t.album or "Без альбома").strip()
        key = (artist.casefold(), album.casefold())
        groups.setdefault(key, []).append(t)

    albums: List[Album] = []
    for (a_key, al_key), items in groups.items():
        artist = (items[0].albumartist or items[0].artist or "Неизвестный исполнитель").strip()
        album = (items[0].album or "Без альбома").strip()
        # Если в одной папке лежат разные альбомы с одинаковым названием — они уже разделены по key.
        albums.append(Album(artist=artist, title=album, tracks=items))
    albums.sort(key=lambda al: (al.artist.casefold(), al.title.casefold(), al.year))
    return albums


def scan_library(root: Path, progress: Optional[Callable[[int, str], None]] = None,
                 cancel_event: Optional[threading.Event] = None,
                 use_cache: bool = True,
                 extra_files: Optional[List[Path]] = None) -> Library:
    """Просканировать папку (рекурсивно) и вернуть Library с альбомами."""
    root = Path(root).expanduser()
    if not root.is_dir():
        raise NotADirectoryError(f"Папка не найдена: {root}")
    lib = Library(root=root)
    old_cache = _load_cache(root) if use_cache else {}
    new_cache: Dict[str, dict] = {}
    files: List[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and d.casefold() not in SKIP_DIRS)
        for fn in sorted(filenames):
            if fn.lower().endswith(".flac"):
                files.append(Path(dirpath) / fn)
    if extra_files:
        seen = {str(p).casefold() for p in files}
        for p in extra_files:
            if p.is_file() and str(p).casefold() not in seen:
                files.append(p)
                seen.add(str(p).casefold())
    total = len(files)
    lib.scanned_files = total
    done = 0
    last_save = time.monotonic()
    for path in files:
        if cancel_event is not None and cancel_event.is_set():
            break
        key = str(path)
        track: Optional[Track] = None
        try:
            st = path.stat()
            cached = old_cache.get(key)
            if (cached and int(cached.get("mtime_ns") or 0) == st.st_mtime_ns
                    and int(cached.get("size_bytes") or 0) == st.st_size
                    and isinstance(cached.get("track"), dict)):
                try:
                    track = Track.from_dict(cached["track"])
                except Exception:
                    track = None
            if track is None:
                track = read_track(path)
                new_cache[key] = {"mtime_ns": st.st_mtime_ns, "size_bytes": st.st_size,
                                  "track": track.to_dict()}
            else:
                new_cache[key] = cached  # type: ignore[assignment]
            lib.tracks.append(track)
        except TagError as exc:
            msg = f"{path}: {exc}"
            lib.errors.append(msg)
            log.warning("Пропущен файл: %s", msg)
        except OSError as exc:
            msg = f"{path}: ошибка доступа ({exc})"
            lib.errors.append(msg)
            log.warning("Пропущен файл: %s", msg)
        done += 1
        if progress:
            progress(done, path.name)
        if time.monotonic() - last_save > 3.0:
            _save_cache(root, new_cache)
            last_save = time.monotonic()
    lib.albums = build_albums(lib.tracks)
    if use_cache:
        _save_cache(root, new_cache)
    log.info("Сканирование %s: файлов %d, треков %d, альбомов %d, ошибок %d",
             root, total, len(lib.tracks), len(lib.albums), len(lib.errors))
    return lib


def tracks_from_folder(folder: Path, progress: Optional[Callable[[int, str], None]] = None) -> Album:
    """Ручной выбор папки: собрать альбом из FLAC-файлов непосредственно в папке."""
    folder = Path(folder).expanduser()
    if not folder.is_dir():
        raise NotADirectoryError(f"Папка не найдена: {folder}")
    files = sorted((p for p in folder.iterdir() if p.is_file() and p.suffix.lower() == ".flac"),
                   key=lambda p: p.name.casefold())
    tracks: List[Track] = []
    errors: List[str] = []
    for i, p in enumerate(files, 1):
        try:
            tracks.append(read_track(p))
        except Exception as exc:
            errors.append(f"{p.name}: {exc}")
        if progress:
            progress(i, p.name)
    if not tracks:
        raise ValueError("В выбранной папке нет FLAC-файлов" + (f" ({'; '.join(errors[:2])})" if errors else ""))
    tracks.sort(key=track_sort_key)
    artist = next((t.albumartist for t in tracks if t.albumartist), "") or next((t.artist for t in tracks if t.artist), "") or "Неизвестный исполнитель"
    album = next((t.album for t in tracks if t.album and t.album != folder.name), "") or folder.name
    # Если все треки из одной папки — имя папки точнее отражает ручной выбор
    folder_album = Album(artist=artist, title=album, tracks=tracks)
    return folder_album
