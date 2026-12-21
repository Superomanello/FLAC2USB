"""Планирование сборки, проверка места, кодирование AVI и проверка результата."""
from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, List, Optional, Sequence, Tuple

from . import artwork
from .ffmpeg import (CancelledError, FFmpegError, IntegrityError, _run_capture, _tail,
                     probe_summary, run_ffmpeg, verify_flac_integrity)
from .logutil import get_logger
from .models import (AUDIO_MODES, Album, BuildPlan, SearchResult, SelectedItem, Track, TrackPlan,
                     estimate_track_bytes, track_sort_key)
from .utils import (aligned_duration, drive_for_path, format_size, free_space, sanitize_filename)

log = get_logger()

FPS = 25
WIDTH, HEIGHT = 720, 576
RESAMPLE_LOSSLESS = ("aresample=resampler=soxr:precision=28:cheby=1:osr=48000:osf=s16:"
                     "dither_method=triangular_hp,apad")
RESAMPLE_LOSSY = "aresample=resampler=soxr:precision=28:cheby=1:osr=48000,apad"
TEST_DIR_NAME = "_TEST_BBK"
MIN_FREE_MARGIN = 16 * 1024 * 1024


class CapacityError(RuntimeError):
    pass


class RenderError(RuntimeError):
    pass


@dataclass
class CapacityInfo:
    free: int
    needed: int
    ok: bool
    filesystem: str = ""
    drive_root: str = ""
    removable: bool = False
    warnings: List[str] = field(default_factory=list)
    label: str = ""


@dataclass
class BuildResult:
    ok: int = 0
    skipped: int = 0
    errors: int = 0
    cancelled: bool = False
    total_bytes: int = 0
    planned_bytes: int = 0
    output_dir: Optional[Path] = None
    log_path: Optional[Path] = None
    manifest_path: Optional[Path] = None
    error_messages: List[str] = field(default_factory=list)


class BuildCallbacks:
    """Базовые колбэки; GUI/worker переопределяет нужные методы."""
    def log(self, message: str) -> None: ...
    def progress(self, overall: float, track_index: int, message: str) -> None: ...
    def track_done(self, index: int, status: str, actual_bytes: int, error: str) -> None: ...


@dataclass
class _TrackMemo:
    data: bytes
    path: str


# ---------------------------------------------------------------------------
# Планирование
# ---------------------------------------------------------------------------

def album_folder_name(artist: str, album: str, year: str = "") -> str:
    artist = (artist or "Неизвестный исполнитель").strip()
    album = (album or "Без альбома").strip()
    name = f"{artist} - {album}"
    if year:
        name += f" ({year})"
    return sanitize_filename(name, max_len=64)


def track_output_name(index: int, track: Track, short_names: bool) -> str:
    if short_names:
        return f"{index:02d}.avi"
    title = sanitize_filename(track.title or Path(track.path).stem, max_len=52)
    return f"{index:02d} - {title}.avi"


def make_plan_from_item(item: SelectedItem, output_dir: Path, work_dir: Path, *,
                        audio_mode: str = "lpcm", verify_integrity: bool = True,
                        skip_existing: bool = True, short_names: bool = False,
                        tracks: Optional[Sequence[Track]] = None) -> BuildPlan:
    """Построить план сборки альбома или одной песни."""
    output_dir = Path(output_dir)
    work_dir = Path(work_dir)
    tracks_list = list(tracks if tracks is not None else item.tracks)
    if not tracks_list:
        raise ValueError("Не выбрано ни одного трека")
    if item.is_song and len(tracks_list) > 1:
        tracks_list = tracks_list[:1]
    tracks_list.sort(key=track_sort_key)
    album_title = item.album or (tracks_list[0].album if tracks_list else "Без альбома")
    artist = item.artist
    year = next((t.year for t in tracks_list if t.year), "")
    folder = output_dir / album_folder_name(artist, album_title, year)
    plans: List[TrackPlan] = []
    for i, tr in enumerate(tracks_list, 1):
        dur = aligned_duration(tr.duration, FPS)
        name = track_output_name(i, tr, short_names)
        plans.append(TrackPlan(
            index=i, track=tr, output_name=name, output_path=folder / name,
            duration=dur, est_bytes=estimate_track_bytes(dur, audio_mode) + 4096,
        ))
    return BuildPlan(
        kind="song" if item.is_song else "album",
        artist=artist, album=album_title, title=item.title, tracks=plans,
        audio_mode=audio_mode, output_dir=output_dir, work_dir=work_dir,
        verify_integrity=verify_integrity, skip_existing=skip_existing,
    )


def make_test_plan(track: Track, output_dir: Path, work_dir: Path, *,
                   verify_integrity: bool = True, skip_existing: bool = True,
                   clip_seconds: float = 20.0) -> BuildPlan:
    """План тестового набора из 3 коротких файлов (LPCM, AC3, MP3) с одного трека."""
    output_dir = Path(output_dir)
    work_dir = Path(work_dir)
    folder = output_dir / TEST_DIR_NAME
    dur = aligned_duration(clip_seconds, FPS)
    specs = [("lpcm", "TEST_01_LPCM.avi", "LPCM — без потерь"),
             ("ac3", "TEST_02_AC3.avi", "Dolby Digital (AC3)"),
             ("mp3", "TEST_03_MP3.avi", "MP3")]
    plans: List[TrackPlan] = []
    for i, (mode_id, name, label) in enumerate(specs, 1):
        plans.append(TrackPlan(
            index=i, track=track, output_name=name, output_path=folder / name,
            duration=dur, est_bytes=estimate_track_bytes(dur, mode_id) + 4096,
            mode_override=mode_id, label=label,
        ))
    return BuildPlan(
        kind="test", artist=track.display_artist, album=TEST_DIR_NAME, title="Тестовый набор",
        tracks=plans, audio_mode="lpcm", output_dir=output_dir, work_dir=work_dir,
        verify_integrity=verify_integrity, skip_existing=skip_existing,
        clip_seconds=clip_seconds, test_modes=True,
    )


def fs_warnings(fs: str) -> List[str]:
    """Предупреждения о файловой системе носителя с учётом инструкции BBK DV611SI."""
    fs_upper = (fs or "").upper()
    if fs_upper in ("FAT", "FAT16"):
        return []
    if fs_upper == "FAT32":
        return [
            "Флешка отформатирована в FAT32. В инструкции BBK DV611SI указано, что поддерживается только FAT "
            "(FAT32 и NTFS не поддерживаются). Если плеер не видит флешку — отформатируйте её в FAT16 (до 2 ГБ)."
        ]
    if fs_upper == "NTFS":
        return [
            "Флешка отформатирована в NTFS — по инструкции BBK DV611SI этот формат не поддерживается. "
            "Скопируйте файлы на флешку с FAT16 (или проверьте FAT32, если ваш экземпляр её читает)."
        ]
    if fs_upper == "EXFAT":
        return ["Флешка отформатирована в exFAT — старые BBK обычно её не видят. Используйте FAT16."]
    if not fs_upper:
        return []
    return [f"Файловая система «{fs}» может не поддерживаться BBK DV611SI (в инструкции — только FAT)."]


def capacity_info(plan: BuildPlan) -> CapacityInfo:
    """Оценка необходимого места и предупреждения о файловой системе флешки."""
    needed = plan.est_bytes
    out = Path(plan.output_dir)
    drv = drive_for_path(out)
    free = free_space(out)
    fs = drv.filesystem if drv else ""
    warnings: List[str] = list(fs_warnings(fs))
    if drv is None:
        warnings.append("Не удалось определить файловую систему и свободное место для выбранной папки.")
    for tp in plan.tracks:
        if tp.est_bytes > 1_900_000_000:
            warnings.append(f"Файл «{tp.output_name}» может оказаться больше 2 ГБ — старые плееры/FAT16 могут его не открыть.")
            break
    if free <= 0:
        ok = False
        warnings.append("На выбранном диске нет свободного места или он недоступен.")
    else:
        ok = free >= needed + MIN_FREE_MARGIN
        if not ok:
            warnings.append(
                f"Недостаточно места: нужно примерно {format_size(needed + MIN_FREE_MARGIN)}, "
                f"свободно {format_size(free)}."
            )
    return CapacityInfo(
        free=free, needed=needed, ok=ok, filesystem=fs,
        drive_root=(drv.root if drv else ""), removable=bool(drv and drv.is_removable),
        warnings=warnings, label=(drv.label if drv else ""),
    )


# ---------------------------------------------------------------------------
# Проверка существующих/готовых файлов
# ---------------------------------------------------------------------------

def _expected_audio_codec(mode_id: str) -> str:
    return {"lpcm": "pcm_s16le", "ac3": "ac3", "mp3": "mp3"}[mode_id]


def _validate_summary(output_path: Path, tp: TrackPlan, mode_id: str, *, check_duration: bool = True) -> Tuple[bool, str]:
    try:
        s = probe_summary(output_path)
    except Exception as exc:
        return False, f"не удалось прочитать файл: {exc}"
    if not s.get("has_video") or not s.get("has_audio"):
        return False, "нет видео- или аудиодорожки"
    v = s.get("video") or {}
    a = s.get("audio") or {}
    if s.get("format", "").find("avi") < 0:
        return False, "контейнер не AVI"
    if v.get("codec") != "mpeg4" or v.get("tag", "").upper() != "XVID":
        return False, f"видео {v.get('codec')}/{v.get('tag')} вместо MPEG-4/XVID"
    if v.get("width") != WIDTH or v.get("height") != HEIGHT:
        return False, f"разрешение {v.get('width')}×{v.get('height')} вместо {WIDTH}×{HEIGHT}"
    if a.get("codec") != _expected_audio_codec(mode_id):
        return False, f"аудиокодек {a.get('codec')} вместо {_expected_audio_codec(mode_id)}"
    if a.get("sample_rate") != 48000 or a.get("channels") != 2:
        return False, f"аудио {a.get('sample_rate')} Гц / {a.get('channels')} кан. вместо 48000/2"
    if mode_id == "lpcm" and a.get("bits_per_sample") not in (16, 0):
        return False, f"LPCM {a.get('bits_per_sample')} бит вместо 16"
    if check_duration and tp.duration > 0:
        got = s.get("duration", 0.0)
        if abs(got - tp.duration) > 0.6:
            return False, f"длительность {got:.2f} с вместо {tp.duration:.2f} с"
    return True, ""


def existing_output_ok(tp: TrackPlan, mode_id: str) -> bool:
    try:
        if not tp.output_path.is_file() or tp.output_path.stat().st_size < 50_000:
            return False
    except OSError:
        return False
    ok, _ = _validate_summary(tp.output_path, tp, mode_id, check_duration=True)
    return ok


def validate_output_full(tp: TrackPlan, mode_id: str, cancel_event=None) -> Tuple[bool, str]:
    ok, reason = _validate_summary(tp.output_path, tp, mode_id, check_duration=True)
    if not ok:
        return False, reason
    # Полное декодирование готового файла: ловит битые кадры/несовместимый AVI
    from .ffmpeg import ffmpeg_path
    cmd = [str(ffmpeg_path()), "-v", "error", "-xerror", "-nostdin", "-i", str(tp.output_path), "-f", "null", "-"]
    rc, _out, err = _run_capture(cmd, timeout=180, cancel_event=cancel_event)
    if rc != 0:
        return False, f"готовый файл не декодируется: {_tail(err, 3)}"
    return True, ""


# ---------------------------------------------------------------------------
# Сборка
# ---------------------------------------------------------------------------

def _audio_codec_args(mode_id: str) -> Tuple[List[str], str]:
    mode = AUDIO_MODES[mode_id]
    if mode_id == "lpcm":
        return ["-c:a", "pcm_s16le"], RESAMPLE_LOSSLESS
    if mode_id == "ac3":
        return ["-c:a", "ac3", "-b:a", "448k"], RESAMPLE_LOSSY
    if mode_id == "mp3":
        return ["-c:a", "libmp3lame", "-b:a", "320k", "-joint_stereo", "1"], RESAMPLE_LOSSY
    raise ValueError(f"Неизвестный аудиорежим: {mode_id}")


def save_manifest(plan: BuildPlan, path: Optional[Path] = None) -> Path:
    if path is None:
        path = Path(plan.work_dir) / "last_build.json"
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = plan.to_manifest()
    data["saved_at"] = datetime.now().isoformat(timespec="seconds")
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
    plan.project_path = path
    return path


def load_manifest(path: Path) -> BuildPlan:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return BuildPlan.from_manifest(data)


def _safe_rm(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def _encode_one(plan: BuildPlan, tp: TrackPlan, mode_id: str, frame_png: Path,
                progress_cb: Callable[[float], None], cancel_event, log_cb) -> None:
    codec_args, af = _audio_codec_args(mode_id)
    tp.output_path.parent.mkdir(parents=True, exist_ok=True)
    part_path = tp.output_path.with_suffix(".part")
    args = [
        "-y",
        "-loop", "1", "-framerate", str(FPS), "-i", str(frame_png),
        "-i", str(tp.track.path),
        "-map", "0:v:0", "-map", "1:a:0",
        "-c:v", "libxvid", "-b:v", "700k", "-maxrate", "1500k", "-bufsize", "3000k",
        "-g", "50", "-bf", "1", "-vtag", "XVID", "-pix_fmt", "yuv420p", "-r", str(FPS),
        *codec_args,
        "-af", af,
        "-ac", "2", "-ar", "48000",
        "-t", f"{tp.duration:.3f}",
        "-f", "avi",
        str(part_path),
    ]
    try:
        run_ffmpeg(args, duration=tp.duration, progress_cb=progress_cb,
                   cancel_event=cancel_event, log_cb=log_cb)
        if not part_path.is_file() or part_path.stat().st_size < 50_000:
            raise RenderError("FFmpeg не создал выходной файл")
        _safe_rm(tp.output_path)
        part_path.replace(tp.output_path)
    except BaseException:
        _safe_rm(part_path)
        raise


def _render_test_frame(tp: TrackPlan, mode_id: str, frame_png: Path, cover_path: Optional[str]) -> None:
    notes = {
        "lpcm": "LPCM: без потерь, 48 кГц / 16 бит / стерео (1536 кбит/с)",
        "ac3": "Dolby Digital (AC3) 448 кбит/с — сжатие с потерями, резерв",
        "mp3": "MP3 320 кбит/с — сжатие с потерями, резерв",
    }
    artwork.render_track_frame(
        tp.track, mode_id, frame_png,
        artist="Проверка звука на BBK DV611SI",
        album="Если слышен звук — этот режим работает • 20 секунд",
        year="", album_cover_path=cover_path,
        test_mode=True, test_note=notes.get(mode_id, ""),
    )


def run_build(plan: BuildPlan, cancel_event: Optional[threading.Event] = None,
              callbacks: Optional[BuildCallbacks] = None) -> BuildResult:
    """Выполнить сборку по плану. Ошибки отдельных треков не прерывают остальные."""
    cb = callbacks or BuildCallbacks()
    cancel_event = cancel_event or threading.Event()
    start_ts = time.time()
    output_dir = Path(plan.output_dir)
    work_dir = Path(plan.work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    log_dir = work_dir / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / f"build_{datetime.now():%Y%m%d_%H%M%S}.log"
    plan.log_path = log_path
    frames_dir = work_dir / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    log_file = open(log_path, "a", encoding="utf-8")

    def say(msg: str) -> None:
        line = f"[{datetime.now():%H:%M:%S}] {msg}"
        try:
            log_file.write(line + "\n")
            log_file.flush()
        except Exception:
            pass
        log.info(msg)
        cb.log(msg)

    result = BuildResult(output_dir=output_dir, log_path=log_path, planned_bytes=plan.est_bytes)
    tracks = plan.tracks
    n = max(1, len(tracks))

    try:
        say(f"Сборка: {plan.title or plan.album} ({plan.artist})")
        say(f"Треков: {len(tracks)} • Режим: {AUDIO_MODES[plan.audio_mode].short if not plan.test_modes else 'тестовый набор (LPCM + AC3 + MP3)'}")
        say(f"Папка вывода: {output_dir}")
        say(f"Журнал сборки: {log_path}")

        try:
            output_dir.mkdir(parents=True, exist_ok=True)
            probe_file = output_dir / ".flac2usb_write_test"
            probe_file.write_text("ok", encoding="utf-8")
            probe_file.unlink(missing_ok=True)
        except Exception as exc:
            raise CapacityError(f"Нет доступа для записи в папку {output_dir}: {exc}")

        # Сколько реально нужно места с учётом пропуска готовых файлов
        pending_bytes = 0
        for tp in tracks:
            mode_id = tp.mode_override or plan.audio_mode
            if plan.skip_existing and existing_output_ok(tp, mode_id):
                continue
            pending_bytes += tp.est_bytes
        free = free_space(output_dir)
        if plan.skip_existing and pending_bytes == 0:
            say("Все файлы уже готовы — пересборка не требуется (пропуск готовых включён).")
        if free > 0 and pending_bytes > 0 and free < pending_bytes + MIN_FREE_MARGIN:
            raise CapacityError(
                f"Недостаточно места: нужно примерно {format_size(pending_bytes + MIN_FREE_MARGIN)}, "
                f"свободно {format_size(free)}. Освободите место или выберите другой носитель."
            )
        result.planned_bytes = pending_bytes or plan.est_bytes

        save_manifest(plan)
        result.manifest_path = plan.project_path

        # -------- Проверка целостности исходников --------
        integrity: dict = {}
        tracked_paths = {str(tp.track.path): tp for tp in tracks}
        if plan.verify_integrity:
            say("Проверка целостности FLAC (полное декодирование)…")
            for k, (src, first_tp) in enumerate(tracked_paths.items()):
                if cancel_event.is_set():
                    raise CancelledError()
                cb.progress(0.15 * k / max(1, len(tracked_paths)), 0,
                            f"Проверка целостности: {Path(src).name}")
                try:
                    check_track = Track.from_dict(first_tp.track.to_dict())
                    # актуализируем размер/наличие файла
                    p = Path(check_track.path)
                    if not p.is_file():
                        raise IntegrityError("файл не найден")
                    _ok, note = verify_flac_integrity(check_track, cancel_event=cancel_event)
                    integrity[src] = ""
                    say(f"  OK  {p.name}: {note}")
                except CancelledError:
                    raise
                except IntegrityError as exc:
                    integrity[src] = str(exc)
                    say(f"  ОШИБКА  {Path(src).name}: {exc}")
                except FFmpegError as exc:
                    integrity[src] = str(exc)
                    say(f"  ОШИБКА  {Path(src).name}: {exc}")
            cb.progress(0.15, 0, "Проверка целостности завершена")
        else:
            say("Проверка целостности отключена в настройках.")
        base = 0.15 if plan.verify_integrity else 0.0
        enc_share = 1.0 - base

        # -------- Кодирование --------
        for i, tp in enumerate(tracks):
            if cancel_event.is_set():
                raise CancelledError()
            mode_id = tp.mode_override or plan.audio_mode
            display = tp.label or tp.output_name
            src_key = str(tp.track.path)
            if plan.verify_integrity and integrity.get(src_key):
                msg = f"Пропуск из-за ошибки целостности: {integrity[src_key]}"
                tp.status, tp.error = "error", msg
                result.errors += 1
                result.error_messages.append(f"{display}: {msg}")
                say(f"ОШИБКА  {display}: {msg}")
                cb.track_done(i, "error", 0, msg)
                save_manifest(plan)
                continue
            if plan.skip_existing and existing_output_ok(tp, mode_id):
                tp.status = "skipped"
                tp.actual_bytes = tp.output_path.stat().st_size
                result.skipped += 1
                result.total_bytes += tp.actual_bytes
                say(f"ПРОПУСК  {display}: готовый файл уже есть ({format_size(tp.actual_bytes)})")
                cb.track_done(i, "skipped", tp.actual_bytes, "")
                continue
            try:
                if not Path(tp.track.path).is_file():
                    raise RenderError("исходный FLAC-файл не найден")
                say(f"[{i + 1}/{len(tracks)}] Кодирование: {display}")
                # Кадр (обложку artwork ищет сам: файл в папке или встроенная в FLAC)
                frame_png = frames_dir / f"frame_{i + 1:02d}_{mode_id}.png"
                if plan.test_modes:
                    _render_test_frame(tp, mode_id, frame_png, None)
                else:
                    album_tracks = [t.track for t in tracks if not plan.test_modes]
                    artwork.render_track_frame(
                        tp.track, mode_id, frame_png,
                        artist=(plan.artist or tp.track.display_artist),
                        album=plan.album,
                        year=next((t.year for t in album_tracks if t.year), ""),
                        index_label=f"{tp.index:02d}",
                        total_label=f"{len(tracks):02d}",
                    )

                def on_progress(frac: float, idx=i) -> None:
                    overall = base + enc_share * (idx + max(0.0, min(1.0, frac))) / n
                    cb.progress(overall, idx, f"Кодирование {idx + 1}/{n}: {tracks[idx].label or tracks[idx].output_name}")

                _encode_one(plan, tp, mode_id, frame_png, on_progress, cancel_event,
                            lambda m: say("    " + m) if len(m) < 400 else None)
                ok, reason = validate_output_full(tp, mode_id, cancel_event=cancel_event)
                if not ok:
                    _safe_rm(tp.output_path)
                    raise RenderError(f"проверка готового файла не пройдена: {reason}")
                size = tp.output_path.stat().st_size
                tp.status = "done"
                tp.actual_bytes = size
                result.ok += 1
                result.total_bytes += size
                say(f"  ГОТОВО  {tp.output_name}: {format_size(size)} (план {format_size(tp.est_bytes)})")
                cb.track_done(i, "done", size, "")
            except CancelledError:
                tp.status = "pending"
                say("Остановлено пользователем.")
                raise
            except Exception as exc:
                msg = str(exc) or exc.__class__.__name__
                tp.status, tp.error = "error", msg
                result.errors += 1
                result.error_messages.append(f"{display}: {msg}")
                say(f"  ОШИБКА  {display}: {msg}")
                cb.track_done(i, "error", 0, msg)
            save_manifest(plan)
            cb.progress(base + enc_share * (i + 1) / n, i, f"Готово {i + 1} из {n}")

        elapsed = time.time() - start_ts
        say(f"Итог: готово {result.ok}, пропущено {result.skipped}, ошибок {result.errors}, "
            f"объём {format_size(result.total_bytes)}, время {elapsed:.1f} с")
        if result.errors == 0:
            say("Сборка завершена успешно. Скопируйте папку на флешку (FAT16) и откройте её на BBK DV611SI.")
        else:
            say("Сборка завершена с ошибками — подробности выше и в журнале.")
        save_manifest(plan)
        result.manifest_path = plan.project_path
        return result
    except CancelledError:
        result.cancelled = True
        say("Сборка отменена пользователем. Готовые файлы сохранены, частичные файлы удалены.")
        save_manifest(plan)
        return result
    except CapacityError as exc:
        result.errors = 1
        result.error_messages.append(str(exc))
        say(f"ОШИБКА: {exc}")
        raise
    finally:
        try:
            log_file.close()
        except Exception:
            pass
        # Удаляем временные кадры
        try:
            for p in frames_dir.glob("frame_*.png"):
                _safe_rm(p)
        except Exception:
            pass
