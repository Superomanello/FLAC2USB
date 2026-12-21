"""Отрисовка статичного кадра 720×576 (Xvid) для каждого трека: обложка + информация."""
from __future__ import annotations

import io
import os
from functools import lru_cache
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from .models import AUDIO_MODES, Album, Track
from .tags import read_embedded_picture

DESIGN_W, DESIGN_H = 768, 576   # рисуем 4:3 с квадратными пикселями, затем сжимаем в 720×576 (PAL 4:3)
OUT_W, OUT_H = 720, 576

_FONT_DIRS = [
    Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts",
    Path.home() / "AppData/Local/Microsoft/Windows/Fonts",
]

_ACCENTS = {
    "lpcm": (72, 219, 140),
    "ac3": (245, 196, 66),
    "mp3": (86, 170, 255),
    "cover": (96, 165, 250),
}


def _font(size: int, bold: bool = False, semibold: bool = False) -> ImageFont.FreeTypeFont:
    names = []
    if bold:
        names += ["segoeuib.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf"]
    elif semibold:
        names += ["seguisb.ttf", "segoeuib.ttf", "arialbd.ttf", "DejaVuSans.ttf"]
    else:
        names += ["segoeui.ttf", "arial.ttf", "DejaVuSans.ttf"]
    for d in _FONT_DIRS:
        for n in names:
            p = d / n
            if p.is_file():
                try:
                    return ImageFont.truetype(str(p), size)
                except Exception:
                    pass
    try:
        return ImageFont.truetype(names[0], size)
    except Exception:
        return ImageFont.load_default(size=size)  # type: ignore[call-arg]


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_width: int, max_lines: int) -> List[str]:
    text = " ".join((text or "").split())
    if not text:
        return []
    words = text.split(" ")
    lines: List[str] = []
    cur = ""
    for w in words:
        candidate = (cur + " " + w).strip()
        if draw.textlength(candidate, font=font) <= max_width:
            cur = candidate
        else:
            if cur:
                lines.append(cur)
                cur = w
            else:
                # Слово длиннее строки — режем по символам
                part = ""
                for ch in w:
                    if draw.textlength(part + ch, font=font) <= max_width:
                        part += ch
                    else:
                        lines.append(part)
                        part = ch
                cur = part
            if len(lines) >= max_lines:
                break
    if cur and len(lines) < max_lines:
        lines.append(cur)
    # Обрезка с многоточием
    used = " ".join(lines)
    if used != " ".join(words) and lines:
        last = lines[-1]
        while last and draw.textlength(last + "…", font=font) > max_width:
            last = last[:-1]
        lines[-1] = last.rstrip(" .,-") + "…"
    return lines[:max_lines]


def _rounded_mask(size: Tuple[int, int], radius: int) -> Image.Image:
    mask = Image.new("L", size, 0)
    d = ImageDraw.Draw(mask)
    d.rounded_rectangle((0, 0, size[0] - 1, size[1] - 1), radius=radius, fill=255)
    return mask


def _load_image(data_or_path) -> Optional[Image.Image]:
    try:
        if isinstance(data_or_path, (bytes, bytearray)):
            img = Image.open(io.BytesIO(data_or_path))
        else:
            img = Image.open(data_or_path)
        img.load()
        img = ImageOps.exif_transpose(img)
        return img.convert("RGB")
    except Exception:
        return None


@lru_cache(maxsize=64)
def _cover_for_folder(folder: str, first_flac: str) -> Optional[bytes]:
    """Найти обложку: файл в папке (cover/folder/front) или встроенная картинка FLAC."""
    d = Path(folder)
    for stem in ("cover", "folder", "front", "album", "folder"):
        for ext in (".jpg", ".jpeg", ".png", ".webp"):
            p = d / (stem + ext)
            if p.is_file():
                try:
                    if p.stat().st_size <= 25 * 1024 * 1024:
                        return p.read_bytes()
                except OSError:
                    pass
    # Любая подходящая картинка в папке (не более 15 МБ)
    try:
        for p in sorted(d.iterdir()):
            if p.is_file() and p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"):
                if p.stat().st_size <= 15 * 1024 * 1024:
                    return p.read_bytes()
    except OSError:
        pass
    if first_flac:
        pic = read_embedded_picture(Path(first_flac))
        if pic:
            return pic
    return None


def cover_for_folder(folder: str, first_flac: str = "") -> Optional[bytes]:
    """Байты обложки альбома: файл в папке (cover/folder/front/…) или встроенная картинка FLAC."""
    return _cover_for_folder(folder, first_flac)


@lru_cache(maxsize=256)
def _cover_for_tracks_cached(folder: str, paths: Tuple[str, ...]) -> Optional[bytes]:
    # Сначала встроенные картинки самих треков (обложка конкретного альбома),
    # и только потом общая картинка из папки — иначе в общих папках с разными
    # альбомами все получали бы чужую обложку.
    for p in paths:
        pic = read_embedded_picture(Path(p))
        if pic:
            return pic
    return _cover_for_folder(folder, "") if folder else None


def cover_for_tracks(folder: str, paths: Sequence[str]) -> Optional[bytes]:
    """Обложка конкретного альбома/трека: встроенная в его FLAC (первые 6 треков), затем картинка в папке."""
    return _cover_for_tracks_cached(folder, tuple(str(p) for p in paths[:6]))


def _background(accent: Tuple[int, int, int]) -> Image.Image:
    """Тёмный градиентный фон с мягким цветным пятном."""
    w, h = DESIGN_W, DESIGN_H
    top = (13, 18, 30)
    bottom = (22, 29, 46)
    base = Image.new("RGB", (1, h))
    px = base.load()
    for y in range(h):
        t = y / max(1, h - 1)
        px[0, y] = (int(top[0] + (bottom[0] - top[0]) * t),
                    int(top[1] + (bottom[1] - top[1]) * t),
                    int(top[2] + (bottom[2] - top[2]) * t))
    bg = base.resize((w, h))
    # Цветное свечение в правом верхнем углу
    glow = Image.new("RGB", (w, h), (0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((w - 360, -260, w + 220, 300), fill=(int(accent[0] * 0.34), int(accent[1] * 0.34), int(accent[2] * 0.34)))
    gd.ellipse((-160, h - 190, 240, h + 240), fill=(int(accent[0] * 0.16), int(accent[1] * 0.16), int(accent[2] * 0.16)))
    glow = glow.filter(ImageFilter.GaussianBlur(95))
    bg = Image.blend(bg, Image.new("RGB", (w, h), (0, 0, 0)), 0.0)
    from PIL import ImageChops
    bg = ImageChops.add(bg, glow)
    return bg


def _paste_cover(canvas: Image.Image, cover_img: Optional[Image.Image], box: Tuple[int, int, int]) -> None:
    x, y, size = box
    # Тень
    shadow = Image.new("RGBA", (size + 60, size + 60), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    sd.rounded_rectangle((30, 34, 30 + size, 34 + size), radius=20, fill=(0, 0, 0, 150))
    shadow = shadow.filter(ImageFilter.GaussianBlur(16))
    canvas.paste(shadow, (x - 30, y - 30), shadow)

    mask = _rounded_mask((size, size), 20)
    if cover_img is not None:
        try:
            fitted = ImageOps.fit(cover_img, (size, size), method=Image.Resampling.LANCZOS, centering=(0.5, 0.45))
            canvas.paste(fitted, (x, y), mask)
            # Тонкая рамка
            d = ImageDraw.Draw(canvas, "RGBA")
            d.rounded_rectangle((x, y, x + size - 1, y + size - 1), radius=20, outline=(255, 255, 255, 28), width=2)
            return
        except Exception:
            pass
    # Заглушка: виниловая пластинка
    tile = Image.new("RGB", (size, size), (20, 26, 42))
    td = ImageDraw.Draw(tile)
    cx = cy = size // 2
    td.ellipse((cx - 142, cy - 142, cx + 142, cy + 142), fill=(17, 21, 33))
    for r in (132, 118, 104, 90, 76):
        td.ellipse((cx - r, cy - r, cx + r, cy + r), outline=(34, 43, 66), width=2)
    td.ellipse((cx - 52, cy - 52, cx + 52, cy + 52), fill=(38, 50, 78))
    td.ellipse((cx - 14, cy - 14, cx + 14, cy + 14), fill=(12, 16, 26))
    # Блик
    td.arc((cx - 142, cy - 142, cx + 142, cy + 142), 200, 250, fill=(60, 74, 108), width=6)
    canvas.paste(tile, (x, y), mask)
    d = ImageDraw.Draw(canvas, "RGBA")
    d.rounded_rectangle((x, y, x + size - 1, y + size - 1), radius=20, outline=(255, 255, 255, 28), width=2)


def render_track_frame(track: Track, mode_id: str, output_png: Path, *,
                       artist: str = "", album: str = "", year: str = "",
                       album_cover_path: Optional[str] = None,
                       index_label: str = "", total_label: str = "",
                       test_mode: bool = False, test_note: str = "") -> Path:
    """Нарисовать кадр для трека и сохранить как PNG 720×576."""
    mode = AUDIO_MODES.get(mode_id) or AUDIO_MODES["lpcm"]
    accent = _ACCENTS.get(mode_id, _ACCENTS["cover"])
    canvas = _background(accent)
    draw = ImageDraw.Draw(canvas, "RGBA")

    # Обложка
    cover_bytes = None
    key_folder = str(Path(track.path).parent)
    if album_cover_path:
        try:
            cover_bytes = Path(album_cover_path).read_bytes()
        except OSError:
            cover_bytes = None
    if not cover_bytes:
        cover_bytes = _cover_for_folder(key_folder, str(track.path))
    cover_img = _load_image(cover_bytes) if cover_bytes else None
    _paste_cover(canvas, cover_img, (46, 116, 336))

    # Правый столбец
    x0, width = 424, DESIGN_W - 424 - 42
    small = _font(15, semibold=True)
    title_font = _font(36, bold=True)
    artist_font = _font(23, semibold=True)
    album_font = _font(17)
    meta_font = _font(14)
    badge_font = _font(15, bold=True)

    a_name = artist or track.display_artist
    al_name = album or track.display_album
    yr = year or track.year
    top_text = "ТЕСТОВЫЙ ФАЙЛ" if test_mode else "ТРЕК"
    if not test_mode:
        if index_label:
            top_text = f"ТРЕК {index_label}" + (f" из {total_label}" if total_label else "")
        elif track.track_number:
            top_text = f"ТРЕК {track.track_number:02d}" + (f" • ДИСК {track.disc_number}" if (track.disc_number or 1) > 1 else "")
        if yr:
            top_text += f" • {yr}"
    draw.text((x0, 62), top_text.upper(), font=small, fill=accent)

    # Заголовок: подбираем размер, чтобы влезло до 4 строк
    y = 96
    title = track.title or Path(track.path).stem
    for size in (36, 33, 30, 27, 24):
        tf = _font(size, bold=True)
        lines = _wrap(draw, title, tf, width, 4)
        if sum(self_line_h(tf) for _ in lines) <= 186 and len(lines) <= 4:
            title_font = tf
            break
    else:
        tf = _font(24, bold=True)
        title_font = tf
        lines = _wrap(draw, title, tf, width, 4)
    for ln in lines:
        draw.text((x0, y), ln, font=title_font, fill=(244, 247, 252))
        y += self_line_h(title_font)

    y += 10
    for ln in _wrap(draw, a_name, artist_font, width, 2):
        draw.text((x0, y), ln, font=artist_font, fill=(206, 217, 235))
        y += self_line_h(artist_font)

    y += 8
    album_line = al_name + (f" ({yr})" if (yr and yr not in al_name) else "")
    for ln in _wrap(draw, album_line, album_font, width, 2):
        draw.text((x0, y), ln, font=album_font, fill=(148, 163, 188))
        y += self_line_h(album_font)

    # Бейдж режима внизу справа
    badge_text = mode.short
    bw = int(draw.textlength(badge_text, font=badge_font)) + 34
    bx, by, bh = x0, 468, 34
    draw.rounded_rectangle((bx, by, bx + bw, by + bh), radius=17, fill=(accent[0], accent[1], accent[2], 36),
                           outline=(accent[0], accent[1], accent[2], 190), width=2)
    # Точка-индикатор
    draw.ellipse((bx + 12, by + 12, bx + 22, by + 22), fill=accent)
    draw.text((bx + 29, by + 7), badge_text, font=badge_font, fill=accent)

    note = test_note or ("Без потерь • FLAC → 48 кГц / 16 бит / стерео" if mode.lossless and not test_mode else
                         ("Сжатие с потерями • резервный режим" if not mode.lossless and not test_mode else ""))
    if note:
        for i, ln in enumerate(_wrap(draw, note, meta_font, width, 2)):
            draw.text((x0, by + bh + 12 + i * 20), ln, font=meta_font, fill=(165, 178, 200))

    # Нижняя строка
    draw.line((46, 536, DESIGN_W - 42, 536), fill=(255, 255, 255, 22), width=1)
    foot = "FLAC → BBK DV611SI (USB)  •  Xvid 720×576, 25 к/с  •  48 кГц / 16 бит / стерео"
    if test_mode:
        foot = "20 секунд  •  Проверьте на BBK DV611SI: есть ли звук и изображение"
    draw.text((46, 545), foot, font=meta_font, fill=(120, 134, 158))

    out = canvas.resize((OUT_W, OUT_H), Image.Resampling.LANCZOS)
    output_png = Path(output_png)
    output_png.parent.mkdir(parents=True, exist_ok=True)
    out.save(output_png, format="PNG", optimize=False)
    return output_png


def self_line_h(font) -> int:
    try:
        ascent, descent = font.getmetrics()
        return int(ascent + descent + 4)
    except Exception:
        return 40
