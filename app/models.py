"""Модели данных приложения."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

# Целевые параметры для BBK DV611SI (USB, MPEG-4 AVI)
VIDEO_FPS = 25
VIDEO_WIDTH = 720
VIDEO_HEIGHT = 576
AUDIO_RATE = 48000
AUDIO_CHANNELS = 2
AUDIO_BITS = 16


@dataclass(frozen=True)
class AudioMode:
    id: str
    title: str
    short: str
    codec: str            # имя кодека ffmpeg
    bitrate_kbps: int     # полный битрейт аудио
    lossless: bool
    description: str
    ffmpeg_args: tuple = ()


AUDIO_MODES = {
    "lpcm": AudioMode(
        id="lpcm",
        title="LPCM — без потерь (48 кГц / 16 бит / стерео)",
        short="LPCM 1536 кбит/с",
        codec="pcm_s16le",
        bitrate_kbps=1536,
        lossless=True,
        description=(
            "Основной режим. FLAC декодируется, качественно приводится к 48 кГц / 16 бит / стерео "
            "(SoXr, дизеринг) и упаковывается в AVI без сжатия с потерями. "
            "Требует проверки на BBK: USB-плеер должен поддерживать PCM в AVI."
        ),
        ffmpeg_args=("-c:a", "pcm_s16le"),
    ),
    "ac3": AudioMode(
        id="ac3",
        title="Dolby Digital (AC3) — резерв (48 кГц / стерео / 448 кбит/с)",
        short="AC3 448 кбит/с",
        codec="ac3",
        bitrate_kbps=448,
        lossless=False,
        description=(
            "Резервный режим с потерями. Используйте, только если LPCM в AVI не воспроизводится "
            "на BBK DV611SI. AC3 обычно поддерживается DVD-плеерами в MPEG-4/DivX-файлах."
        ),
        ffmpeg_args=("-c:a", "ac3", "-b:a", "448k"),
    ),
    "mp3": AudioMode(
        id="mp3",
        title="MP3 — резерв (48 кГц / стерео / 320 кбит/с)",
        short="MP3 320 кбит/с",
        codec="libmp3lame",
        bitrate_kbps=320,
        lossless=False,
        description=(
            "Самый совместимый резервный режим с потерями. Используйте, если не заработали LPCM и AC3."
        ),
        ffmpeg_args=("-c:a", "libmp3lame", "-b:a", "320k", "-joint_stereo", "1"),
    ),
}
DEFAULT_AUDIO_MODE = "lpcm"


@dataclass
class SourceInfo:
    sample_rate: int = 0
    bits: int = 0
    channels: int = 0
    duration: float = 0.0
    bitrate: int = 0
    md5: str = ""

    @property
    def label(self) -> str:
        sr = f"{self.sample_rate / 1000:g} кГц" if self.sample_rate else "? кГц"
        return f"{sr} • {self.bits or '?'} бит • {self.channels or '?'} кан."

    @property
    def needs_resample(self) -> bool:
        return self.sample_rate != AUDIO_RATE

    @property
    def is_high_res(self) -> bool:
        return self.sample_rate > 48000 or self.bits > 16

    @property
    def quality_note(self) -> str:
        if self.is_high_res:
            return "Hi-Res источник → качественный ресемплинг в 48 кГц / 16 бит"
        if self.needs_resample:
            return "Ресемплинг SoXr → 48 кГц / 16 бит / стерео"
        if self.bits == 16 and self.channels == 2:
            return "Без ресемплинга: 48 кГц / 16 бит / стерео"
        return "Приведение к 48 кГц / 16 бит / стерео"


@dataclass
class Track:
    path: Path
    title: str
    artist: str
    album: str
    albumartist: str = ""
    track_number: int = 0
    disc_number: int = 1
    year: str = ""
    genre: str = ""
    duration: float = 0.0
    source: SourceInfo = field(default_factory=SourceInfo)
    size_bytes: int = 0
    tags_ok: bool = True
    mtime_ns: int = 0

    @property
    def display_artist(self) -> str:
        return self.artist or self.albumartist or "Неизвестный исполнитель"

    @property
    def display_album(self) -> str:
        return self.album or "Без альбома"

    @property
    def number_label(self) -> str:
        if self.track_number:
            return f"{self.track_number:02d}"
        return "—"

    def to_dict(self) -> dict:
        return {
            "path": str(self.path),
            "title": self.title,
            "artist": self.artist,
            "album": self.album,
            "albumartist": self.albumartist,
            "track_number": self.track_number,
            "disc_number": self.disc_number,
            "year": self.year,
            "genre": self.genre,
            "duration": self.duration,
            "source": {
                "sample_rate": self.source.sample_rate,
                "bits": self.source.bits,
                "channels": self.source.channels,
                "duration": self.source.duration,
                "bitrate": self.source.bitrate,
                "md5": self.source.md5,
            },
            "size_bytes": self.size_bytes,
            "tags_ok": self.tags_ok,
            "mtime_ns": self.mtime_ns,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Track":
        s = d.get("source") or {}
        return cls(
            path=Path(d["path"]),
            title=d.get("title") or Path(d["path"]).stem,
            artist=d.get("artist") or "",
            album=d.get("album") or "",
            albumartist=d.get("albumartist") or "",
            track_number=int(d.get("track_number") or 0),
            disc_number=int(d.get("disc_number") or 1),
            year=str(d.get("year") or ""),
            genre=d.get("genre") or "",
            duration=float(d.get("duration") or s.get("duration") or 0.0),
            source=SourceInfo(
                sample_rate=int(s.get("sample_rate") or 0),
                bits=int(s.get("bits") or 0),
                channels=int(s.get("channels") or 0),
                duration=float(s.get("duration") or d.get("duration") or 0.0),
                bitrate=int(s.get("bitrate") or 0),
                md5=s.get("md5") or "",
            ),
            size_bytes=int(d.get("size_bytes") or 0),
            tags_ok=bool(d.get("tags_ok", True)),
            mtime_ns=int(d.get("mtime_ns") or 0),
        )


@dataclass
class Album:
    artist: str
    title: str
    tracks: List[Track]
    year: str = ""
    genre: str = ""
    key: str = ""

    def __post_init__(self) -> None:
        self.tracks.sort(key=track_sort_key)
        if not self.year:
            self.year = next((t.year for t in self.tracks if t.year), "")
        if not self.genre:
            self.genre = next((t.genre for t in self.tracks if t.genre), "")
        if not self.key:
            self.key = f"{self.artist.casefold()}|{self.title.casefold()}"

    @property
    def duration(self) -> float:
        return sum(t.duration for t in self.tracks)

    @property
    def display_title(self) -> str:
        return f"{self.artist} — {self.title}"

    @property
    def quality_summary(self) -> str:
        rates = sorted({t.source.sample_rate for t in self.tracks if t.source.sample_rate})
        bits = sorted({t.source.bits for t in self.tracks if t.source.bits})
        parts = []
        if rates:
            parts.append(" / ".join(f"{r / 1000:g}" for r in rates) + " кГц")
        if bits:
            parts.append("/".join(str(b) for b in bits) + " бит")
        return " • ".join(parts) if parts else "характеристики неизвестны"


@dataclass
class Library:
    root: Path
    tracks: List[Track] = field(default_factory=list)
    albums: List[Album] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    scanned_files: int = 0

    @property
    def duration(self) -> float:
        return sum(t.duration for t in self.tracks)


@dataclass
class SearchCriteria:
    mode: str = "album"          # album | song
    query: str = ""             # свободный запрос по основным полям
    artist: str = ""
    album: str = ""              # в режиме song может использоваться как уточнение альбома
    title: str = ""              # название песни (режим song)
    genre: str = ""
    year: str = ""
    disc: str = ""
    track: str = ""

    def is_empty(self) -> bool:
        return not any(x.strip() for x in (self.query, self.artist, self.album, self.title, self.genre, self.year, self.disc, self.track))


@dataclass
class SearchResult:
    kind: str                    # album | song | manual
    title: str
    subtitle: str
    meta: str
    score: float
    album: Optional[Album] = None
    track: Optional[Track] = None
    tracks: List[Track] = field(default_factory=list)

    @property
    def kind_label(self) -> str:
        return {"album": "АЛЬБОМ", "song": "ПЕСНЯ", "manual": "ВРУЧНУЮ"}.get(self.kind, self.kind.upper())


@dataclass
class SelectedItem:
    kind: str                    # album | song
    artist: str
    album: str
    title: str
    tracks: List[Track]

    @property
    def duration(self) -> float:
        return sum(t.duration for t in self.tracks)

    @property
    def is_song(self) -> bool:
        return self.kind == "song" or len(self.tracks) == 1


def track_sort_key(t: Track):
    return (t.disc_number or 1, t.track_number if t.track_number > 0 else 9999, t.path.name.casefold(), t.title.casefold())


def estimate_track_bytes(duration: float, audio_mode_id: str) -> int:
    """Консервативная оценка размера AVI: аудио + статичное Xvid-видео + контейнер."""
    mode = AUDIO_MODES[audio_mode_id]
    # Видео: статичный кадр 720x576 с обложкой и текстом, Xvid (libxvid, -b:v 700k).
    # На практике выходит ~280–380 кбит/с; для расчёта места берём 450 кбит/с
    # и +5% на контейнер AVI — запас перекрывает реальный размер с избытком.
    video_kbps = 450
    total_kbps = (mode.bitrate_kbps + video_kbps) * 1.05
    return int(duration * total_kbps * 1000 / 8)


@dataclass
class TrackPlan:
    index: int
    track: Track
    output_name: str
    output_path: Path
    duration: float                 # выровненная длительность (кадры 25 к/с)
    est_bytes: int
    status: str = "pending"         # pending | done | skipped | error
    actual_bytes: int = 0
    error: str = ""
    mode_override: str = ""        # для тестового набора: lpcm | ac3 | mp3
    label: str = ""                # отображаемое имя (для тестового набора)

    def to_dict(self) -> dict:
        return {
            "index": self.index,
            "track": self.track.to_dict(),
            "output_name": self.output_name,
            "output_path": str(self.output_path),
            "duration": self.duration,
            "est_bytes": self.est_bytes,
            "status": self.status,
            "actual_bytes": self.actual_bytes,
            "error": self.error,
            "mode_override": self.mode_override,
            "label": self.label,
        }


@dataclass
class BuildPlan:
    kind: str                       # album | song | test
    artist: str
    album: str
    title: str
    tracks: List[TrackPlan]
    audio_mode: str
    output_dir: Path                # папка вывода (локальная или флешка), в неё кладётся папка альбома
    work_dir: Path
    verify_integrity: bool = True
    skip_existing: bool = False
    clip_seconds: Optional[float] = None
    test_modes: bool = False        # тестовый набор: три файла с разными аудиокодеками
    project_path: Optional[Path] = None
    log_path: Optional[Path] = None

    @property
    def duration(self) -> float:
        return sum(t.duration for t in self.tracks)

    @property
    def est_bytes(self) -> int:
        return sum(t.est_bytes for t in self.tracks)

    @property
    def audio_mode_obj(self) -> AudioMode:
        return AUDIO_MODES[self.audio_mode]

    def to_manifest(self) -> dict:
        return {
            "format_version": 1,
            "kind": self.kind,
            "artist": self.artist,
            "album": self.album,
            "title": self.title,
            "audio_mode": self.audio_mode,
            "output_dir": str(self.output_dir),
            "work_dir": str(self.work_dir),
            "verify_integrity": self.verify_integrity,
            "skip_existing": self.skip_existing,
            "clip_seconds": self.clip_seconds,
            "test_modes": self.test_modes,
            "project_path": str(self.project_path) if self.project_path else "",
            "log_path": str(self.log_path) if self.log_path else "",
            "tracks": [t.to_dict() for t in self.tracks],
        }

    @classmethod
    def from_manifest(cls, d: dict) -> "BuildPlan":
        tracks = []
        for td in d.get("tracks", []):
            tracks.append(
                TrackPlan(
                    index=int(td.get("index") or 0),
                    track=Track.from_dict(td["track"]),
                    output_name=td.get("output_name") or "",
                    output_path=Path(td.get("output_path") or ""),
                    duration=float(td.get("duration") or 0),
                    est_bytes=int(td.get("est_bytes") or 0),
                    status=td.get("status") or "pending",
                    actual_bytes=int(td.get("actual_bytes") or 0),
                    error=td.get("error") or "",
                    mode_override=td.get("mode_override") or "",
                    label=td.get("label") or "",
                )
            )
        return cls(
            kind=d.get("kind") or "album",
            artist=d.get("artist") or "",
            album=d.get("album") or "",
            title=d.get("title") or "",
            tracks=tracks,
            audio_mode=d.get("audio_mode") or DEFAULT_AUDIO_MODE,
            output_dir=Path(d.get("output_dir") or "."),
            work_dir=Path(d.get("work_dir") or "."),
            verify_integrity=bool(d.get("verify_integrity", True)),
            skip_existing=bool(d.get("skip_existing", False)),
            clip_seconds=d.get("clip_seconds"),
            test_modes=bool(d.get("test_modes", False)),
            project_path=Path(d["project_path"]) if d.get("project_path") else None,
            log_path=Path(d["log_path"]) if d.get("log_path") else None,
        )
