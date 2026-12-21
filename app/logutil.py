"""Настройка журналирования приложения."""
from __future__ import annotations

import logging
import sys
from pathlib import Path

from .utils import user_data_dir

LOGGER_NAME = "flac2usb"


def logs_dir() -> Path:
    p = user_data_dir() / "logs"
    p.mkdir(parents=True, exist_ok=True)
    return p


def setup_logging(level: int = logging.INFO) -> logging.Logger:
    logger = logging.getLogger(LOGGER_NAME)
    if getattr(logger, "_flac2usb_configured", False):
        return logger
    logger.setLevel(level)
    logger.propagate = False
    fmt = logging.Formatter("%(asctime)s  %(levelname)-7s  %(message)s", "%Y-%m-%d %H:%M:%S")

    try:
        fh = logging.FileHandler(logs_dir() / "app.log", encoding="utf-8")
        fh.setFormatter(fmt)
        logger.addHandler(fh)
    except Exception:
        pass

    # В оконном режиме (PyInstaller --windowed) stderr может отсутствовать.
    if sys.stderr is not None:
        try:
            sh = logging.StreamHandler(sys.stderr)
            sh.setFormatter(fmt)
            logger.addHandler(sh)
        except Exception:
            pass

    logger._flac2usb_configured = True  # type: ignore[attr-defined]
    return logger


def get_logger() -> logging.Logger:
    return setup_logging()
