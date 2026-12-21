"""Автотесты FLAC2USB: сканирование, поиск, целостность, рендеринг, пропуск готовых, манифест."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import sys
import threading
import time
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    except Exception:
        pass

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.ffmpeg import (FFmpegError, IntegrityError, _run_capture, decode_audio_md5, ffmpeg_path,
                        probe_summary, verify_flac_integrity)
from app.models import (AUDIO_MODES, Album, BuildPlan, Library, SearchCriteria, SelectedItem, Track,
                        estimate_track_bytes)
from app.utils import (aligned_duration, clear_drive_contents, drive_contents_summary)
from app.renderer import (BuildCallbacks, capacity_info, load_manifest, make_plan_from_item,
                          make_test_plan, run_build, save_manifest)
from app.scanner import scan_library, tracks_from_folder
from app.search import search_library
from tests.make_test_flac import make_library

TMP = Path(r"C:\Users\Roman\AppData\Local\Temp\opencode\flac2usb_tests")
LIB = TMP / "library"
WORK = TMP / "work"
OUT = TMP / "output"

PASS = 0
FAIL = 0
FAILED: list = []


def check(cond: bool, name: str, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  [OK]   {name}")
    else:
        FAIL += 1
        FAILED.append(name)
        print(f"  [FAIL] {name} {detail}")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class Collect(BuildCallbacks):
    def __init__(self):
        self.logs = []
        self.events = []
        self.tracks = []
        self.last_progress = 0.0

    def log(self, m):
        self.logs.append(m)

    def progress(self, overall, idx, msg):
        self.last_progress = max(self.last_progress, overall)

    def track_done(self, idx, status, b, err):
        self.tracks.append((idx, status, b, err))


def main() -> int:
    if TMP.exists():
        shutil.rmtree(TMP)
    TMP.mkdir(parents=True)
    print("== Генерация тестовой FLAC-библиотеки ==")
    files = make_library(LIB)
    src_hashes = {p: sha256(p) for p in files}
    check(len(list(LIB.rglob("*.flac"))) == 6, "создано 6 FLAC-файлов")

    print("== Сканирование ==")
    lib = scan_library(LIB, use_cache=False)
    check(len(lib.tracks) == 6, "найдено 6 треков", str(len(lib.tracks)))
    check(len(lib.albums) == 3, "найдено 3 альбома", str(len(lib.albums)))
    check(not lib.errors, "нет ошибок сканирования", str(lib.errors))
    album_kino = next(a for a in lib.albums if a.artist == "Кино")
    check([t.track_number for t in album_kino.tracks] == [1, 2, 3], "треки альбома упорядочены по номеру")
    check(album_kino.tracks[0].title == "Группа крови", "название трека 1 прочитано")
    check(album_kino.tracks[0].year == "1988", "год из тега date извлечён")
    check(album_kino.tracks[0].source.sample_rate == 44100 and album_kino.tracks[0].source.bits == 16
          and album_kino.tracks[0].source.channels == 2, "характеристики 44,1/16/2 прочитаны")
    album_hires = next(a for a in lib.albums if a.artist == "ДДТ")
    q1 = album_hires.tracks[0]
    q2 = album_hires.tracks[1]
    check(q1.source.sample_rate == 96000 and q1.source.bits == 24 and q1.source.is_high_res, "Hi-Res 96/24 распознан")
    check(q2.source.channels == 1 and q2.source.sample_rate == 48000, "моно 48/16 распознано")
    album_un = next(a for a in lib.albums if a.artist == "Неизвестный исполнитель")
    check(album_un.title == "Untagged Album" and album_un.tracks[0].title == "untagged_song",
          "папка без тегов: альбом из папки, название из имени файла")

    print("== Поиск ==")
    r = search_library(lib, SearchCriteria(mode="album", query="кино"))
    check(bool(r) and r[0].album.artist == "Кино", "поиск по исполнителю «кино»")
    r = search_library(lib, SearchCriteria(mode="album", query="kino"))
    check(bool(r) and r[0].album.artist == "Кино", "поиск латиницей «kino» находит «Кино»")
    r = search_library(lib, SearchCriteria(mode="album", query="группа крви"))
    check(bool(r) and r[0].album.title == "Группа крови", "нечёткий поиск с опечаткой", str([x.title for x in r[:3]]))
    r = search_library(lib, SearchCriteria(mode="album", genre="Рок"))
    check(len(r) == 2, "фильтр по жанру «Рок» даёт 2 альбома", str(len(r)))
    r = search_library(lib, SearchCriteria(mode="album", year="1988"))
    check(len(r) == 1 and r[0].album.title == "Группа крови", "фильтр по году 1988")
    r = search_library(lib, SearchCriteria(mode="album", artist="ддт", album="hi-res"))
    check(len(r) == 1 and r[0].album.artist == "ДДТ", "фильтр исполнитель + альбом")
    r = search_library(lib, SearchCriteria(mode="song", query="кровь"))
    check(len(r) == 3 and all(x.kind == "song" and x.album.title == "Группа крови" for x in r)
          and any(x.title == "Группа крови" for x in r),
          "режим песни: поиск «кровь» находит все песни альбома «Группа крови»", str([x.title for x in r]))
    r = search_library(lib, SearchCriteria(mode="song", query="дверь"))
    check(len(r) == 1 and r[0].track.title == "Закрой за мной дверь",
          "режим песни: поиск «дверь» не цепляет лишние треки", str([x.title for x in r]))
    r = search_library(lib, SearchCriteria(mode="song", title="дверь", artist="кино", track="2", disc="1"))
    check(len(r) == 1 and r[0].track.title == "Закрой за мной дверь", "режим песни: название + исполнитель + № трека + № диска")
    r = search_library(lib, SearchCriteria(mode="song", title="дверь", track="3"))
    check(len(r) == 0, "режим песни: несовпадающий номер трека отсекает результат")
    r = search_library(lib, SearchCriteria(mode="album", query="абракадабра-нет-такого"))
    check(len(r) == 0, "запрос без совпадений даёт пустой список")
    r = search_library(lib, SearchCriteria(mode="album"))
    check(len(r) == 3, "пустой запрос показывает все альбомы")
    man = tracks_from_folder(LIB / "Kino" / "Gruppa Krovi")
    check(len(man.tracks) == 3 and [t.track_number for t in man.tracks] == [1, 2, 3], "ручной выбор папки: 3 трека по порядку")
    check(man.artist == "Кино" and man.title == "Группа крови", "ручной выбор папки: теги")

    print("== Целостность FLAC ==")
    ok, note = verify_flac_integrity(album_kino.tracks[0])
    check(ok and "MD5" in note, "44,1/16 FLAC: MD5 подтверждён", note)
    ok, note = verify_flac_integrity(q1)
    check(ok, "96/24 FLAC: MD5 подтверждён", note)
    # Порча копии файла (меняем байт в середине аудиоданных)
    bad = TMP / "bad.flac"
    shutil.copyfile(album_kino.tracks[1].path, bad)
    data = bytearray(bad.read_bytes())
    mid = len(data) // 2
    data[mid] ^= 0xFF
    bad.write_bytes(data)
    from app.tags import read_track
    bad_track = read_track(bad)
    bad_track.path = bad
    bad_track.source.md5 = album_kino.tracks[1].source.md5
    bad_track.source.bits = 16
    try:
        verify_flac_integrity(bad_track)
        check(False, "повреждённый FLAC обнаруживается")
    except IntegrityError as exc:
        check(True, "повреждённый FLAC обнаруживается", str(exc))
    except FFmpegError as exc:
        # ffmpeg может сам отказаться декодировать — тоже обнаружение
        check(True, "повреждённый FLAC обнаруживается (ошибка декодера)", str(exc)[:80])

    print("== Сборка LPCM (альбом, 2 трека) ==")
    kino_sel = SelectedItem(kind="album", artist="Кино", album="Группа крови", title="Группа крови",
                            tracks=album_kino.tracks[:2])
    work = WORK
    plan = make_plan_from_item(kino_sel, OUT, work, audio_mode="lpcm", verify_integrity=True,
                               skip_existing=True, short_names=False)
    check(plan.tracks[0].output_name.startswith("01 - "), "имя файла с номером и названием", plan.tracks[0].output_name)
    check(plan.tracks[0].duration == aligned_duration(album_kino.tracks[0].duration), "длительность выровнена по кадрам 25 к/с")
    cap = capacity_info(plan)
    check(cap.free > 0 and cap.ok, "capacity_info: место есть", f"free={cap.free} needed={cap.needed}")
    cb = Collect()
    t0 = time.time()
    res = run_build(plan, threading.Event(), cb)
    print(f"    сборка LPCM заняла {time.time() - t0:.1f} с, лог {len(cb.logs)} строк")
    check(res.ok == 2 and res.errors == 0 and not res.cancelled, "LPCM: готово 2, ошибок 0", f"ok={res.ok} err={res.errors} {res.error_messages}")
    check(cb.last_progress >= 0.99, "прогресс доходит до 100%", str(cb.last_progress))
    for tp in plan.tracks:
        check(tp.output_path.is_file() and tp.status == "done", f"файл создан: {tp.output_name}")
        s = probe_summary(tp.output_path)
        v, a = s.get("video", {}), s.get("audio", {})
        check("avi" in s["format"], f"AVI-контейнер: {tp.output_name}", s["format"])
        check(v.get("codec") == "mpeg4" and v.get("tag", "").upper() == "XVID", "видео MPEG-4/XVID", str(v))
        check(v.get("width") == 720 and v.get("height") == 576 and v.get("r_frame_rate") == "25/1", "видео 720×576, 25 к/с", str(v))
        check(a.get("codec") == "pcm_s16le" and a.get("sample_rate") == 48000 and a.get("channels") == 2
              and a.get("bits_per_sample") == 16, "аудио LPCM 48000/16/2", str(a))
        check(abs(s["duration"] - tp.duration) <= 0.35, "длительность совпадает", f"{s['duration']} vs {tp.duration}")
        check(tp.actual_bytes <= tp.est_bytes, "реальный размер не превышает оценку", f"{tp.actual_bytes} <= {tp.est_bytes}")
        # Идентичность звука: декодируем выход и сравниваем с эталонным ресемплингом исходника
        out_md5 = decode_audio_md5(tp.output_path, ["-c:a", "pcm_s16le"], cancel_event=None)
        # Столько же сэмплов, сколько в AVI (по длительности), с тем же фильтром и apad/-t
        from app.renderer import RESAMPLE_LOSSLESS, RESAMPLE_LOSSLESS as _R
        from app.ffmpeg import _run_capture as rc_cap
        ff = ffmpeg_path()
        cmd = [str(ff), "-v", "error", "-nostdin", "-i", str(tp.track.path), "-af", RESAMPLE_LOSSLESS,
               "-ac", "2", "-ar", "48000", "-c:a", "pcm_s16le", "-t", f"{tp.duration:.3f}", "-f", "md5", "-"]
        rc, out, err = rc_cap(cmd)
        import re as _re
        m = _re.search(r"MD5=([0-9a-fA-F]{32})", out)
        ref_md5 = m.group(1).lower() if m else ""
        check(out_md5 == ref_md5 and out_md5 != "", "LPCM: звук побитово совпадает с эталонным FLAC→48/16/стерео", f"{out_md5} vs {ref_md5}")

    print("== Повторная сборка: пропуск готовых ==")
    res2 = run_build(plan, threading.Event(), Collect())
    check(res2.skipped == 2 and res2.ok == 0 and res2.errors == 0, "повторный запуск пропускает готовые", f"skip={res2.skipped} ok={res2.ok}")
    check(res2.total_bytes == sum(t.actual_bytes for t in plan.tracks), "объём пропущенных учтён")

    print("== Смена режима на AC3 с теми же именами ==")
    plan_ac3 = make_plan_from_item(kino_sel, OUT, work, audio_mode="ac3", verify_integrity=False,
                                   skip_existing=True, short_names=False)
    res3 = run_build(plan_ac3, threading.Event(), Collect())
    check(res3.ok == 2 and res3.skipped == 0 and res3.errors == 0, "AC3: файлы пересобраны, а не пропущены", f"ok={res3.ok} skip={res3.skipped} err={res3.errors}")
    for tp in plan_ac3.tracks:
        s = probe_summary(tp.output_path)
        a = s.get("audio", {})
        check(a.get("codec") == "ac3" and a.get("sample_rate") == 48000 and a.get("channels") == 2,
              f"AC3 48k/стерео: {tp.output_name}", str(a))
        check(tp.actual_bytes <= tp.est_bytes, "AC3: размер в пределах оценки", f"{tp.actual_bytes} <= {tp.est_bytes}")

    print("== Тестовый набор (LPCM + AC3 + MP3, 6 с) ==")
    tplan = make_test_plan(album_kino.tracks[0], OUT, work, verify_integrity=True, skip_existing=True, clip_seconds=6.0)
    tres = run_build(tplan, threading.Event(), Collect())
    check(tres.ok == 3 and tres.errors == 0, "тестовый набор: готово 3 файла", f"ok={tres.ok} err={tres.errors} {tres.error_messages}")
    check(tplan.tracks[0].output_path.parent.name == "_TEST_BBK", "тестовые файлы в _TEST_BBK")
    expected = {"lpcm": ("pcm_s16le", 16), "ac3": ("ac3", 0), "mp3": ("mp3", 0)}
    for tp in tplan.tracks:
        s = probe_summary(tp.output_path)
        a = s.get("audio", {})
        codec, bits = expected[tp.mode_override]
        check(a.get("codec") == codec and a.get("sample_rate") == 48000 and a.get("channels") == 2,
              f"тест {tp.mode_override}: кодек {codec}", str(a))
        check(abs(s["duration"] - 6.0) <= 0.35, f"тест {tp.mode_override}: длительность ~6 с", str(s["duration"]))

    print("== Hi-Res 96/24 и моно → 48/16/стерео ==")
    hires_sel = SelectedItem(kind="song", artist="ДДТ", album="Проверка Hi-Res", title=q1.title, tracks=[q1])
    hplan = make_plan_from_item(hires_sel, OUT, work, audio_mode="lpcm", verify_integrity=True,
                                skip_existing=False, short_names=True)
    check(hplan.tracks[0].output_name == "01.avi", "короткое имя 01.avi")
    hres = run_build(hplan, threading.Event(), Collect())
    check(hres.ok == 1 and hres.errors == 0, "Hi-Res 96/24 → LPCM готов", f"{hres.errors} {hres.error_messages}")
    if hplan.tracks[0].output_path.exists():
        s = probe_summary(hplan.tracks[0].output_path)
        a = s.get("audio", {})
        check(a.get("codec") == "pcm_s16le" and a.get("sample_rate") == 48000 and a.get("channels") == 2
              and a.get("bits_per_sample") == 16, "Hi-Res: выход 48 кГц / 16 бит / стерео", str(a))
        check(sha256(q1.path) == src_hashes[q1.path], "исходный Hi-Res FLAC не изменён")
    mono_sel = SelectedItem(kind="song", artist="ДДТ", album="Проверка Hi-Res", title=q2.title, tracks=[q2])
    mplan = make_plan_from_item(mono_sel, OUT, work, audio_mode="ac3", verify_integrity=True,
                                skip_existing=False, short_names=True)
    mres = run_build(mplan, threading.Event(), Collect())
    check(mres.ok == 1 and mres.errors == 0, "моно 48/16 → AC3 стерео готов", f"{mres.errors} {mres.error_messages}")
    if mplan.tracks[0].output_path.exists():
        s = probe_summary(mplan.tracks[0].output_path)
        a = s.get("audio", {})
        check(a.get("codec") == "ac3" and a.get("channels") == 2 and a.get("sample_rate") == 48000,
              "моно: выход AC3 48k/стерео", str(a))
    for p in files:
        check(sha256(p) == src_hashes[p], f"исходник не изменён: {p.name}")

    print("== Манифест / повтор ==")
    mpath = work / "manifest_test.json"
    save_manifest(plan_ac3, mpath)
    loaded = load_manifest(mpath)
    check(loaded.audio_mode == "ac3" and len(loaded.tracks) == 2 and loaded.tracks[0].output_name == plan_ac3.tracks[0].output_name,
          "манифест сохраняется и читается")
    check(Path(loaded.tracks[0].track.path) == plan_ac3.tracks[0].track.path, "пути треков в манифесте")

    print("== Отмена сборки ==")
    cancel_plan = make_plan_from_item(hires_sel, TMP / "cancel_out", work, audio_mode="lpcm",
                                      verify_integrity=False, skip_existing=False)
    ev = threading.Event()
    ev.set()
    cres = run_build(cancel_plan, ev, Collect())
    check(cres.cancelled and cres.ok == 0, "отмена до старта: cancelled=True")
    check(not any(cancel_plan.tracks[0].output_path.parent.glob("*.part")), "после отмены нет .part файлов")

    print("== Оценка размера ==")
    est = estimate_track_bytes(240.0, "lpcm")
    check(58_000_000 <= est <= 68_000_000, "оценка LPCM 4 мин ~ 58–68 МБ", str(est))
    est_ac3 = estimate_track_bytes(240.0, "ac3")
    check(est_ac3 < est, "AC3 оценка меньше LPCM")

    print("== Все результаты поиска без лимита 300 ==")
    many = Library(root=TMP, tracks=[])
    for i in range(305):
        tr = Track(path=TMP / f"a{i}.flac", title=f"Песня {i:03d}", artist="Артист", album=f"Альбом {i:03d}")
        many.tracks.append(tr)
        many.albums.append(Album(artist="Артист", title=f"Альбом {i:03d}", tracks=[tr]))
    all_res = search_library(many, SearchCriteria(mode="album"))
    check(len(all_res) == 305, "пустой запрос: показаны все 305 альбомов (не 300)", str(len(all_res)))
    q_res = search_library(many, SearchCriteria(mode="album", query="Альбом"))
    check(len(q_res) == 305, "поиск «Альбом»: найдены все 305, без обрезки", str(len(q_res)))
    lim_res = search_library(many, SearchCriteria(mode="album"), limit=10)
    check(len(lim_res) == 10, "явный limit=10 по-прежнему работает", str(len(lim_res)))

    print("== Очистка флешки (удаление всех данных) ==")
    croot = TMP / "clear_test"
    if croot.exists():
        shutil.rmtree(croot)
    (croot / "sub" / "deep").mkdir(parents=True)
    (croot / "sub2").mkdir(parents=True)
    (croot / "System Volume Information").mkdir(parents=True)
    (croot / "a.txt").write_bytes(b"x" * 100)
    (croot / "sub" / "deep" / "b.bin").write_bytes(b"y" * 200)
    ro = croot / "sub2" / "readonly.txt"
    ro.write_bytes(b"z" * 300)
    os.chmod(ro, stat.S_IREAD)
    (croot / "System Volume Information" / "junk.dat").write_bytes(b"keep")
    cf, cd, cb = drive_contents_summary(croot)
    check((cf, cd, cb) == (3, 3, 600), "сводка флешки: 3 файла, 3 папки, 600 байт (без системных)",
          f"{cf} {cd} {cb}")
    steps = []
    cres2 = clear_drive_contents(croot, progress=lambda d, t, n: steps.append((d, t, n)))
    check(cres2.ok and cres2.removed_files == 3 and cres2.removed_dirs == 3 and cres2.freed_bytes == 600,
          "очистка: удалено 3 файла, 3 папки, 600 байт, без ошибок",
          f"ok={cres2.ok} files={cres2.removed_files} dirs={cres2.removed_dirs} bytes={cres2.freed_bytes} skipped={cres2.skipped}")
    check(len(steps) == 3 and [s[0] for s in steps] == [1, 2, 3] and all(s[1] == 3 for s in steps),
          "прогресс очистки: 3 шага по 3 файла", str(steps))
    remaining = sorted(p.name for p in croot.iterdir())
    check(remaining == ["System Volume Information"], "на диске осталась только системная папка Windows", str(remaining))
    check((croot / "System Volume Information" / "junk.dat").is_file(), "системная папка не тронута")
    cf2, cd2, cb2 = drive_contents_summary(croot)
    check((cf2, cd2, cb2) == (0, 0, 0), "после очистки сводка пустая", f"{cf2} {cd2} {cb2}")

    print(f"\nИТОГО: пройдено {PASS}, провалено {FAIL}")
    if FAILED:
        print("Проваленные тесты:", FAILED)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
