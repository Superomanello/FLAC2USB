"""Работа с FFmpeg/FFprobe: поиск, запуск, прогресс, проверка целостности FLAC."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from .logutil import get_logger
from .utils import resource_path

log = get_logger()

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
ProgressCb = Callable[[float], None]


class FFmpegNotFound(RuntimeError):
    pass


class FFmpegError(RuntimeError):
    def __init__(self, message: str, stderr: str = ""):
        super().__init__(message)
        self.stderr = stderr


class CancelledError(RuntimeError):
    pass


class IntegrityError(RuntimeError):
    pass


def _find_tool(name: str) -> Path:
    exe = f"{name}.exe" if os.name == "nt" else name
    env = os.environ.get(f"FLAC2USB_{name.upper()}")
    candidates: List[Path] = []
    if env:
        candidates.append(Path(env))
    candidates.append(resource_path("tools", "ffmpeg", exe))
    candidates.append(Path(__file__).resolve().parent.parent / "tools" / "ffmpeg" / exe)
    for c in candidates:
        try:
            if c.is_file():
                return c
        except OSError:
            pass
    found = shutil.which(name)
    if found:
        return Path(found)
    raise FFmpegNotFound(
        f"Не найден {exe}. Убедитесь, что папка tools/ffmpeg лежит рядом с программой, "
        f"или установите FFmpeg и добавьте его в PATH."
    )


def ffmpeg_path() -> Path:
    return _find_tool("ffmpeg")


def ffprobe_path() -> Path:
    return _find_tool("ffprobe")


def _tail(text: str, lines: int = 8) -> str:
    parts = [ln for ln in (text or "").replace("\r", "").split("\n") if ln.strip()]
    return "\n".join(parts[-lines:])


def _run_capture(cmd: List[str], timeout: Optional[float] = None,
                 cancel_event=None) -> Tuple[int, str, str]:
    """Запустить процесс без окна, вернуть (код, stdout, stderr)."""
    log.debug("CMD: %s", " ".join(str(c) for c in cmd))
    proc = subprocess.Popen(
        [str(c) for c in cmd],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=CREATE_NO_WINDOW,
    )
    start = time.monotonic()
    while True:
        try:
            out, err = proc.communicate(timeout=0.2)
            break
        except subprocess.TimeoutExpired:
            if cancel_event is not None and cancel_event.is_set():
                proc.kill()
                proc.communicate()
                raise CancelledError("Операция отменена")
            if timeout is not None and (time.monotonic() - start) > timeout:
                proc.kill()
                proc.communicate()
                raise FFmpegError("Превышено время ожидания операции")
    return proc.returncode, out.decode("utf-8", errors="replace"), err.decode("utf-8", errors="replace")


def run_ffmpeg(args: List[str], *, duration: Optional[float] = None,
               progress_cb: Optional[ProgressCb] = None,
               cancel_event=None,
               log_cb: Optional[Callable[[str], None]] = None) -> str:
    """Запустить ffmpeg с отслеживанием прогресса и отменой. Возвращает stderr."""
    exe = ffmpeg_path()
    tmpdir = Path(tempfile.mkdtemp(prefix="flac2usb_", dir=tempfile.gettempdir()))
    prog_path = tmpdir / "progress.txt"
    err_path = tmpdir / "stderr.txt"
    cmd = [str(exe), "-hide_banner", "-nostdin", "-loglevel", "error",
           "-progress", str(prog_path), "-nostats"] + [str(a) for a in args]
    if log_cb:
        log_cb("FFmpeg: " + " ".join(cmd[1:]))
    log.debug("CMD: %s", " ".join(cmd))
    rc = -1
    try:
        with open(err_path, "wb") as err_f:
            proc = subprocess.Popen(
                cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=err_f, creationflags=CREATE_NO_WINDOW,
            )
            last_report = 0.0
            while proc.poll() is None:
                if cancel_event is not None and cancel_event.is_set():
                    proc.terminate()
                    try:
                        proc.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=3)
                    raise CancelledError("Операция отменена")
                now = time.monotonic()
                if progress_cb and duration and duration > 0 and now - last_report >= 0.15:
                    last_report = now
                    try:
                        txt = prog_path.read_text(encoding="utf-8", errors="ignore")
                        m = re.findall(r"out_time_us=(\d+)", txt)
                        if m:
                            frac = max(0.0, min(1.0, (int(m[-1]) / 1_000_000.0) / duration))
                            progress_cb(min(frac, 0.999))
                    except OSError:
                        pass
                time.sleep(0.08)
            rc = proc.returncode
        stderr = err_path.read_text(encoding="utf-8", errors="replace") if err_path.exists() else ""
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    if rc != 0:
        raise FFmpegError(f"FFmpeg завершился с ошибкой (код {rc}): {_tail(stderr)}", stderr)
    if progress_cb:
        progress_cb(1.0)
    return stderr


def probe(path: Path) -> dict:
    """Вернуть JSON ffprobe (format + streams)."""
    exe = ffprobe_path()
    cmd = [str(exe), "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)]
    rc, out, err = _run_capture(cmd, timeout=60)
    if rc != 0:
        raise FFmpegError(f"ffprobe не смог прочитать {path.name}: {_tail(err)}", err)
    try:
        return json.loads(out)
    except Exception as exc:
        raise FFmpegError(f"Некорректный ответ ffprobe: {exc}")


def probe_summary(path: Path) -> dict:
    """Краткая сводка по файлу: видео/аудио параметры и длительность."""
    data = probe(path)
    fmt = data.get("format") or {}
    streams = data.get("streams") or []
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    res = {
        "format": fmt.get("format_name", ""),
        "duration": float(fmt.get("duration") or 0.0),
        "size": int(fmt.get("size") or 0),
        "bit_rate": int(fmt.get("bit_rate") or 0),
        "has_video": v is not None,
        "has_audio": a is not None,
    }
    if v:
        res["video"] = {
            "codec": v.get("codec_name", ""),
            "tag": v.get("codec_tag_string", ""),
            "width": int(v.get("width") or 0),
            "height": int(v.get("height") or 0),
            "pix_fmt": v.get("pix_fmt", ""),
            "r_frame_rate": v.get("r_frame_rate", ""),
        }
    if a:
        res["audio"] = {
            "codec": a.get("codec_name", ""),
            "sample_rate": int(a.get("sample_rate") or 0),
            "channels": int(a.get("channels") or 0),
            "bits_per_sample": int(a.get("bits_per_sample") or 0),
            "sample_fmt": a.get("sample_fmt", ""),
        }
    return res


def verify_flac_integrity(track, cancel_event=None) -> Tuple[bool, str]:
    """
    Проверить целостность FLAC.
    Если в STREAMINFO есть MD5 (16/24 бит) — декодируем весь файл и сравниваем MD5 с эталоном.
    Иначе — полное декодирование с проверкой ошибок.
    Возвращает (ok, пояснение); при ошибке бросает IntegrityError.
    """
    path = Path(track.path)
    if not path.is_file():
        raise IntegrityError("Файл не найден")
    bits = int(track.source.bits or 0)
    expected = (track.source.md5 or "").lower()
    exe = ffmpeg_path()
    if expected and bits in (16, 24):
        pcm = "pcm_s16le" if bits == 16 else "pcm_s24le"
        cmd = [str(exe), "-v", "error", "-nostdin", "-i", str(path), "-map", "0:a:0",
               "-c:a", pcm, "-f", "md5", "-"]
        rc, out, err = _run_capture(cmd, cancel_event=cancel_event)
        if rc != 0:
            raise IntegrityError(f"FLAC не декодируется: {_tail(err, 3)}")
        m = re.search(r"MD5=([0-9a-fA-F]{32})", out)
        actual = (m.group(1).lower() if m else "")
        if not actual:
            raise IntegrityError("Не удалось вычислить MD5 декодированного звука")
        if actual != expected:
            raise IntegrityError(
                f"MD5 не совпадает (в файле {expected[:8]}…, получено {actual[:8]}…) — файл повреждён"
            )
        return True, "MD5 FLAC подтверждён"

    # Запасной путь: полное декодирование без вывода
    cmd = [str(exe), "-v", "error", "-xerror", "-nostdin", "-i", str(path), "-map", "0:a:0", "-f", "null", "-"]
    rc, _out, err = _run_capture(cmd, cancel_event=cancel_event)
    if rc != 0:
        raise IntegrityError(f"Ошибка декодирования FLAC: {_tail(err, 3)}")
    return True, "Декодирование без ошибок (MD5 в STREAMINFO отсутствует)"


def decode_audio_md5(path: Path, codec_args: List[str], filter_args: Optional[List[str]] = None,
                     cancel_event=None) -> str:
    """MD5 аудиопотока файла после указанных фильтров/кодека (для тестов и проверок)."""
    exe = ffmpeg_path()
    cmd = [str(exe), "-v", "error", "-nostdin", "-i", str(path), "-map", "0:a:0"]
    if filter_args:
        cmd += ["-af", ",".join(filter_args)]
    cmd += codec_args + ["-f", "md5", "-"]
    rc, out, err = _run_capture(cmd, cancel_event=cancel_event)
    if rc != 0:
        raise FFmpegError(f"Ошибка декодирования: {_tail(err, 3)}", err)
    m = re.search(r"MD5=([0-9a-fA-F]{32})", out)
    return m.group(1).lower() if m else ""
