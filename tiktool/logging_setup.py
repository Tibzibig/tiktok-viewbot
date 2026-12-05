"""Journaux : fichier tournant + console colorée (colorama, repris de l'original)."""

from __future__ import annotations

import logging
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path

from colorama import Fore, Style, just_fix_windows_console

LOGGER_NAME = "tiktool"

_SECRET_RE = re.compile(
    r"(access_token|refresh_token|client_secret|\bcode(?==))(['\"]?\s*[:=]\s*['\"]?)([^\s&'\",}]+)",
    re.IGNORECASE)


class RedactSecrets(logging.Filter):
    """Masque les jetons et secrets avant qu'ils n'arrivent dans un journal."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        redacted = _SECRET_RE.sub(r"\1\2***", message)
        if redacted != message:
            record.msg, record.args = redacted, None
        return True


class ColorFormatter(logging.Formatter):
    COLORS = {
        logging.DEBUG: Fore.CYAN,
        logging.INFO: Fore.GREEN,
        logging.WARNING: Fore.YELLOW,
        logging.ERROR: Fore.RED,
        logging.CRITICAL: Fore.RED + Style.BRIGHT,
    }

    def format(self, record: logging.LogRecord) -> str:
        color = self.COLORS.get(record.levelno, "")
        return f"{color}[{record.levelname}]{Style.RESET_ALL} {super().format(record)}"


def setup_logging(log_dir: Path, level: str = "INFO") -> logging.Logger:
    just_fix_windows_console()
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(level)
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()

    log_dir.mkdir(parents=True, exist_ok=True)
    file_handler = RotatingFileHandler(log_dir / "tiktool.log", maxBytes=1_000_000,
                                       backupCount=3, encoding="utf-8")
    file_handler.setFormatter(logging.Formatter(
        "%(asctime)s %(levelname)s %(name)s: %(message)s"))
    console = logging.StreamHandler()
    console.setFormatter(ColorFormatter("%(message)s"))

    for handler in (file_handler, console):
        handler.addFilter(RedactSecrets())
        logger.addHandler(handler)
    logger.propagate = False
    return logger


def get_logger(child: str | None = None) -> logging.Logger:
    return logging.getLogger(f"{LOGGER_NAME}.{child}" if child else LOGGER_NAME)
