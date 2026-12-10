"""Logging setup with file rotation and crash hooks."""

from __future__ import annotations

import logging
import os
import sys
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .constants import APP_NAME, LOG_DIR, LOG_FILE

_LOG = logging.getLogger("rgbapp")
_configured = False


def setup_logging(debug: bool = False) -> logging.Logger:
    global _configured
    if _configured:
        return _LOG

    LOG_DIR.mkdir(parents=True, exist_ok=True)

    # In a windowed PyInstaller build stdout/stderr are None. Redirect them so
    # libraries that print do not crash.
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(LOG_DIR / "stderr.log", "a", encoding="utf-8", buffering=1)

    _LOG.setLevel(logging.DEBUG if debug else logging.INFO)
    _LOG.propagate = False

    fmt = logging.Formatter(
        "%(asctime)s.%(msecs)03d | %(levelname)-7s | %(threadName)-14s | %(name)s | %(message)s",
        datefmt="%H:%M:%S",
    )

    file_handler = RotatingFileHandler(
        LOG_FILE, maxBytes=2_000_000, backupCount=3, encoding="utf-8"
    )
    file_handler.setFormatter(fmt)
    file_handler.setLevel(logging.DEBUG)
    _LOG.addHandler(file_handler)

    if debug:
        console = logging.StreamHandler(sys.stderr)
        console.setFormatter(fmt)
        console.setLevel(logging.DEBUG)
        _LOG.addHandler(console)

    _configured = True
    _LOG.info("=" * 78)
    _LOG.info("Starting %s", APP_NAME)
    return _LOG


def get_logger(name: str = "") -> logging.Logger:
    return _LOG.getChild(name) if name else _LOG


def install_excepthooks() -> None:
    def _hook(exc_type, exc_value, exc_tb):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_tb)
            return
        _LOG.critical("Unhandled exception", exc_info=(exc_type, exc_value, exc_tb))

    def _thread_hook(args: threading.ExceptHookArgs):
        _LOG.critical(
            "Unhandled exception in thread %s",
            args.thread.name if args.thread else "?",
            exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
        )

    sys.excepthook = _hook
    threading.excepthook = _thread_hook


def log_path() -> Path:
    return LOG_FILE
