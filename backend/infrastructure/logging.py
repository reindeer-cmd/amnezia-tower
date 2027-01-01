"""Logging setup: stdout plus rotating file logs with env-controlled path."""
from __future__ import annotations

import logging
import logging.handlers
import sys
from pathlib import Path

from .config import Settings

_HANDLER_MARKER = "_amnezia_tower_handler"
_LOG_FORMAT = "%(asctime)s %(levelname)-8s [%(name)s] %(message)s"
_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


def _level(value: str) -> int:
    return getattr(logging, str(value or "INFO").upper(), logging.INFO)


def configure_logging(settings: Settings) -> Path:
    """Configure console + rotating-file logging; return the resolved log path.

    Every handler installed here is marked so repeated ``create_app`` calls in
    tests replace only the handlers owned by the application.
    """
    level = _level(settings.log_level)
    formatter = logging.Formatter(_LOG_FORMAT, datefmt=_DATE_FORMAT)
    root = logging.getLogger()

    for handler in list(root.handlers):
        if getattr(handler, _HANDLER_MARKER, False):
            root.removeHandler(handler)
            try:
                handler.close()
            except Exception:
                pass

    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setFormatter(formatter)
    stream_handler.setLevel(level)
    setattr(stream_handler, _HANDLER_MARKER, True)
    root.addHandler(stream_handler)

    log_path = settings.resolved_log_file
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        file_handler = logging.handlers.RotatingFileHandler(
            log_path,
            maxBytes=settings.log_max_bytes,
            backupCount=settings.log_backup_count,
            encoding="utf-8",
            delay=False,
        )
        file_handler.setFormatter(formatter)
        file_handler.setLevel(level)
        setattr(file_handler, _HANDLER_MARKER, True)
        root.addHandler(file_handler)
    except OSError as exc:
        root.warning("File logging disabled (%s): %s", log_path, exc)

    root.setLevel(level)
    # Uvicorn loggers propagate to the root logger configured above.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logger = logging.getLogger(name)
        logger.handlers = []
        logger.propagate = True
        logger.setLevel(level)

    logging.getLogger("amnezia").setLevel(level)
    return log_path


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)


__all__ = ["configure_logging", "get_logger"]
