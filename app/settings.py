"""Сохранение и загрузка настроек пользователя."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Optional

from .logutil import get_logger
from .models import AUDIO_MODES, DEFAULT_AUDIO_MODE
from .utils import default_output_dir, default_work_dir, user_data_dir

log = get_logger()


@dataclass
class Settings:
    library_root: str = ""
    output_dir: str = ""            # пусто → default_output_dir() / "BBK_USB"
    work_dir: str = ""              # пусто → default_work_dir()
    audio_mode: str = DEFAULT_AUDIO_MODE
    theme: str = "light"           # light | dark
    verify_integrity: bool = True
    skip_existing: bool = True
    short_names: bool = False       # True → файлы 01.avi вместо "01 - Название.avi"
    last_drive: str = ""            # буква диска, выбранного в прошлый раз
    window_width: int = 1340
    window_height: int = 880

    def resolved_work_dir(self) -> Path:
        p = Path(self.work_dir).expanduser() if self.work_dir.strip() else default_work_dir()
        try:
            p.mkdir(parents=True, exist_ok=True)
            # Проверка записи
            probe = p / ".write_test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink(missing_ok=True)
            return p
        except Exception as exc:
            log.warning("Рабочая папка %s недоступна (%s), использую папку по умолчанию", p, exc)
            return default_work_dir()

    def resolved_output_dir(self) -> Path:
        if self.output_dir.strip():
            return Path(self.output_dir).expanduser()
        return default_output_dir() / "BBK_USB"


SETTINGS_FILE = user_data_dir() / "settings.json"


def load_settings() -> Settings:
    s = Settings()
    if not SETTINGS_FILE.exists():
        return s
    try:
        data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return s
        names = {f.name for f in fields(Settings)}
        for name in names:
            if name in data:
                current = getattr(s, name)
                value = data[name]
                try:
                    if isinstance(current, bool):
                        setattr(s, name, bool(value))
                    elif isinstance(current, int):
                        setattr(s, name, int(value))
                    else:
                        setattr(s, name, str(value) if value is not None else "")
                except (TypeError, ValueError):
                    pass
        if s.audio_mode not in AUDIO_MODES:
            s.audio_mode = DEFAULT_AUDIO_MODE
        if s.theme not in ("light", "dark"):
            s.theme = "light"
    except Exception as exc:
        log.warning("Не удалось прочитать настройки: %s", exc)
    return s


def save_settings(s: Settings) -> None:
    try:
        SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = SETTINGS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(s), ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(SETTINGS_FILE)
    except Exception as exc:
        log.warning("Не удалось сохранить настройки: %s", exc)
