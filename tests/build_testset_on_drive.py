# -*- coding: utf-8 -*-
"""Собрать тестовый набор _TEST_BBK (20 с, LPCM/AC3/MP3) на флешку F: из библиотеки пользователя."""
from __future__ import annotations

import os
import sys
import threading
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    except Exception:
        pass

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.renderer import BuildCallbacks, make_test_plan, run_build  # noqa: E402
from app.scanner import scan_library  # noqa: E402


class Cb(BuildCallbacks):
    def log(self, message: str) -> None:
        print(message, flush=True)

    def progress(self, overall: float, track_index: int, message: str) -> None:
        pass

    def track_done(self, index: int, status: str, actual_bytes: int, error: str) -> None:
        print(f"  [{status}] #{index}: {actual_bytes} bytes {error}", flush=True)


def main() -> int:
    lib_dir = Path(r"E:\02 backup")
    out_dir = Path(r"F:\BBK_USB")
    work_dir = Path(os.environ["LOCALAPPDATA"]) / "FLAC2USB" / "work"
    lib = scan_library(lib_dir, use_cache=True)
    print(f"библиотека: альбомов={len(lib.albums)} треков={len(lib.tracks)}", flush=True)
    track = next((t for t in lib.tracks if t.duration >= 25.0), None)
    if track is None:
        track = lib.tracks[0]
    print(f"тестовый трек: {track.display_artist} — {track.title} ({track.duration:.1f} с)", flush=True)
    plan = make_test_plan(track, out_dir, work_dir, verify_integrity=True, skip_existing=False, clip_seconds=20.0)
    res = run_build(plan, threading.Event(), Cb())
    print(f"итог: ok={res.ok} skipped={res.skipped} errors={res.errors} bytes={res.total_bytes} cancelled={res.cancelled}", flush=True)
    for tp in plan.tracks:
        print(f"  {tp.output_path} exists={tp.output_path.is_file()} size={tp.output_path.stat().st_size if tp.output_path.is_file() else 0}", flush=True)
    return 0 if res.ok == 3 and res.errors == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
