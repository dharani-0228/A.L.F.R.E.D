"""Small, privacy-conscious rotating log setup for ALFRED."""
from __future__ import annotations

import logging
import shutil
from logging.handlers import RotatingFileHandler

from core.storage import PROJECT_ROOT, data_directory


def configure_logging() -> None:
    """Write diagnostic events locally without recording prompts or secrets."""
    root_logger = logging.getLogger()
    log_dir = data_directory() / "logs"
    log_path = log_dir / "alfred.log"
    legacy_log_path = PROJECT_ROOT / "logs" / "alfred.log"
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        # Preserve the previous log history by copying it once; never remove
        # the legacy file or overwrite an existing central log.
        if legacy_log_path.is_file() and not log_path.exists():
            shutil.copy2(legacy_log_path, log_path)
    except OSError:
        pass

    if root_logger.handlers:
        return

    try:
        handler = RotatingFileHandler(
            log_path,
            maxBytes=1_000_000,
            backupCount=3,
            encoding="utf-8",
        )
        logging.basicConfig(
            level=logging.INFO,
            handlers=[handler],
            format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        )
    except OSError:
        logging.basicConfig(
            level=logging.WARNING,
            format="%(levelname)s %(name)s: %(message)s",
        )
