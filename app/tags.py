"""Чтение тегов и характеристик FLAC-файлов (mutagen)."""
from __future__ import annotations

import re
from pathlib import Path
from typing import List, Optional, Tuple

from .models import SourceInfo, Track

try:
    from mutagen.flac import FLAC
    from mutagen import MutagenError
except Exception:  # pragma: no cover - mutagen обязателен, но не роняем импорт
    FLAC = None  # type: ignore[assignment]
    MutagenError = Exception  # type: ignore[assignment,misc]


class TagError(Exception):
    """Файл не удалось прочитать как FLAC."""


def _first(tags, *keys: str) -> str:
    if tags is None:
        return ""
    for key in keys:
        try:
            vals = tags.get(key)
        except Exception:
            vals = None
        if vals:
            val = vals[0] if isinstance(vals, (list, tuple)) else vals
            s = str(val).strip()
            if s:
                return s
    return ""


def _parse_int(value: str) -> int:
    if not value:
        return 0
    m = re.search(r"\d+", value)
    return int(m.group(0)) if m else 0


def _parse_year(value: str) -> str:
    if not value:
        return ""
    m = re.search(r"(19|20)\d{2}", value)
    return m.group(0) if m else value[:16]


def _md5_hex(info) -> str:
    sig = getattr(info, "md5_signature", 0)
    if isinstance(sig, (bytes, bytearray)):
        if not any(sig):
            return ""
        return bytes(sig).hex()
    try:
        val = int(sig)
    except Exception:
        return ""
    if val <= 0:
        return ""
    return f"{val:032x}"


def read_track(path: Path) -> Track:
    """Прочитать FLAC-файл: теги, длительность, параметры звука, MD5 STREAMINFO."""
    path = Path(path)
    if FLAC is None:
        raise TagError("Библиотека mutagen не установлена")
    try:
        audio = FLAC(str(path))
    except Exception as exc:
        raise TagError(f"не удалось прочитать FLAC: {exc}") from exc

    try:
        info = audio.info
        st = path.stat()
    except Exception as exc:
        raise TagError(f"не удалось получить параметры файла: {exc}") from exc

    tags = audio.tags or {}
    try:
        sample_rate = int(getattr(info, "sample_rate", 0) or 0)
        channels = int(getattr(info, "channels", 0) or 0)
        bits = int(getattr(info, "bits_per_sample", 0) or 0)
        total_samples = int(getattr(info, "total_samples", 0) or 0)
        duration = (total_samples / sample_rate) if (sample_rate and total_samples) else float(getattr(info, "length", 0.0) or 0.0)
        bitrate = int(getattr(info, "bitrate", 0) or 0)
    except Exception as exc:
        raise TagError(f"не удалось разобрать STREAMINFO: {exc}") from exc
    if bitrate <= 0 and duration > 0:
        bitrate = int(st.st_size * 8 / duration)

    title = _first(tags, "title") or path.stem
    artist = _first(tags, "artist", "performer")
    album = _first(tags, "album")
    albumartist = _first(tags, "albumartist", "album artist", "album_artist")
    track_number = _parse_int(_first(tags, "tracknumber", "track"))
    disc_number = _parse_int(_first(tags, "discnumber", "disc")) or 1
    year = _parse_year(_first(tags, "date", "year", "originaldate"))
    genre = _first(tags, "genre")

    # Если тега альбома нет — используем имя папки, чтобы альбом всё равно собрался.
    if not album:
        album = path.parent.name

    source = SourceInfo(
        sample_rate=sample_rate,
        bits=bits,
        channels=channels,
        duration=duration,
        bitrate=bitrate,
        md5=_md5_hex(info),
    )
    return Track(
        path=path,
        title=title,
        artist=artist,
        album=album,
        albumartist=albumartist,
        track_number=track_number,
        disc_number=disc_number,
        year=year,
        genre=genre,
        duration=duration,
        source=source,
        size_bytes=st.st_size,
        tags_ok=bool(title and (artist or albumartist)),
        mtime_ns=st.st_mtime_ns,
    )


def read_embedded_picture(path: Path) -> Optional[bytes]:
    """Вернуть встроенную обложку FLAC (если есть)."""
    if FLAC is None:
        return None
    try:
        audio = FLAC(str(path))
        pics = list(getattr(audio, "pictures", []) or [])
        if not pics:
            return None
        # Приоритет — фронтальная обложка (тип 3)
        pics.sort(key=lambda p: 0 if getattr(p, "type", 0) == 3 else 1)
        data = pics[0].data
        return bytes(data) if data else None
    except Exception:
        return None
