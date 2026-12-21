"""Генерация синтетической FLAC-библиотеки для тестов (не использует реальную музыку)."""
from __future__ import annotations

import io
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.ffmpeg import CREATE_NO_WINDOW, ffmpeg_path  # noqa: E402


def _run(args: List[str]) -> None:
    r = subprocess.run([str(a) for a in args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, creationflags=CREATE_NO_WINDOW)
    if r.returncode != 0:
        raise RuntimeError("ffmpeg error: " + r.stderr.decode("utf-8", errors="replace")[-800:])


def _make_flac(path: Path, duration: float, rate: int, bits: int, channels: int,
               freqs=(440.0, 660.0), fmt: str = "flac") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    ff = ffmpeg_path()
    sample_fmt = "s32" if bits == 24 else "s16"
    args: List[str] = [str(ff), "-hide_banner", "-loglevel", "error", "-y"]
    if channels == 2:
        args += ["-f", "lavfi", "-i", f"sine=frequency={freqs[0]}:sample_rate={rate}:duration={duration}",
                 "-f", "lavfi", "-i", f"sine=frequency={freqs[1]}:sample_rate={rate}:duration={duration}",
                 "-filter_complex", "[0:a][1:a]amerge=inputs=2[a]", "-map", "[a]"]
    else:
        args += ["-f", "lavfi", "-i", f"sine=frequency={freqs[0]}:sample_rate={rate}:duration={duration}"]
    args += ["-c:a", "flac", "-sample_fmt", sample_fmt, "-ac", str(channels),
             "-ar", str(rate), "-f", "flac", str(path)]
    _run(args)


def _tag(path: Path, tags: Dict[str, str], picture_png: Optional[bytes] = None) -> None:
    from mutagen.flac import FLAC, Picture
    audio = FLAC(str(path))
    for k, v in tags.items():
        audio[k] = [str(v)]
    if picture_png:
        pic = Picture()
        pic.type = 3
        pic.mime = "image/png"
        pic.data = picture_png
        audio.add_picture(pic)
    audio.save()


def _cover_jpeg(size: int = 500) -> bytes:
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (size, size), (17, 24, 39))
    d = ImageDraw.Draw(img)
    for y in range(size):
        t = y / (size - 1)
        c = (int(24 + 80 * t), int(40 + 50 * t), int(90 + 110 * t))
        d.line((0, y, size, y), fill=c)
    d.ellipse((size * 0.18, size * 0.18, size * 0.82, size * 0.82), outline=(255, 255, 255), width=10)
    d.ellipse((size * 0.44, size * 0.44, size * 0.56, size * 0.56), fill=(255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=90)
    return buf.getvalue()


def _cover_png(size: int = 300) -> bytes:
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (size, size), (120, 40, 20))
    d = ImageDraw.Draw(img)
    d.rectangle((20, 20, size - 20, size - 20), outline=(255, 220, 120), width=8)
    d.ellipse((size * 0.3, size * 0.3, size * 0.7, size * 0.7), fill=(255, 200, 90))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def make_library(root: Path, clean: bool = True) -> List[Path]:
    root = Path(root)
    if clean and root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    created: List[Path] = []

    # --- Альбом 1: Кино — Группа крови (44.1 кГц / 16 бит / стерео), файлы специально не по порядку ---
    al1 = root / "Kino" / "Gruppa Krovi"
    p3 = al1 / "zz_track3.flac"
    p1 = al1 / "aa_track1.flac"
    p2 = al1 / "mm_track2.flac"
    _make_flac(p3, 4.6, 44100, 16, 2, (330.0, 495.0))
    _make_flac(p1, 5.4, 44100, 16, 2, (440.0, 660.0))
    _make_flac(p2, 4.2, 44100, 16, 2, (550.0, 825.0))
    _tag(p3, {"title": "В наших глазах", "artist": "Кино", "album": "Группа крови", "albumartist": "Кино",
              "tracknumber": "3/9", "discnumber": "1/1", "date": "1988", "genre": "Рок"})
    _tag(p1, {"title": "Группа крови", "artist": "Кино", "album": "Группа крови", "albumartist": "Кино",
              "tracknumber": "1/9", "discnumber": "1/1", "date": "1988-01-01", "genre": "Рок"})
    _tag(p2, {"title": "Закрой за мной дверь", "artist": "Кино", "album": "Группа крови", "albumartist": "Кино",
              "tracknumber": "2/9", "discnumber": "1/1", "date": "1988", "genre": "Рок"})
    (al1 / "cover.jpg").write_bytes(_cover_jpeg())
    created += [p1, p2, p3]

    # --- Альбом 2: ДДТ — Проверка Hi-Res (96 кГц / 24 бит стерео + 48 кГц / 16 бит моно) ---
    al2 = root / "DDT" / "Hi-Res Test"
    q1 = al2 / "01_hires.flac"
    q2 = al2 / "02_mono.flac"
    _make_flac(q1, 3.8, 96000, 24, 2, (220.0, 330.0))
    _make_flac(q2, 3.0, 48000, 16, 1, (300.0,))
    _tag(q1, {"title": "Высокое разрешение", "artist": "ДДТ", "album": "Проверка Hi-Res", "albumartist": "ДДТ",
              "tracknumber": "1", "discnumber": "1", "date": "2024", "genre": "Рок"})
    _tag(q2, {"title": "Моно-дорожка", "artist": "ДДТ", "album": "Проверка Hi-Res", "albumartist": "ДДТ",
              "tracknumber": "2", "discnumber": "1", "date": "2024", "genre": "Рок"}, picture_png=_cover_png())
    created += [q1, q2]

    # --- Папка без тегов ---
    al3 = root / "Untagged Album"
    u = al3 / "untagged_song.flac"
    _make_flac(u, 2.4, 44100, 16, 2, (500.0, 750.0))
    created.append(u)

    return created


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "test_library"
    files = make_library(target)
    print(f"Создано файлов: {len(files)} в {target}")
