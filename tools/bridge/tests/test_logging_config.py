from __future__ import annotations

import logging
import time
from pathlib import Path

from bridge.logging_config import RetentionRotatingFileHandler, configure_bridge_logging


def test_bridge_logging_settings_reconfigure_existing_handler(tmp_path: Path):
    logger = configure_bridge_logging(
        tmp_path,
        {"log_level": "DEBUG", "log_max_mb": 3, "log_retention_days": 14},
    )
    handlers = [handler for handler in logger.handlers if isinstance(handler, RetentionRotatingFileHandler)]
    assert len(handlers) == 1
    handler = handlers[0]
    assert logger.level == logging.DEBUG
    assert handler.maxBytes == 3 * 1024 * 1024
    assert handler.retention_days == 14

    same_logger = configure_bridge_logging(
        tmp_path,
        {"log_level": "WARNING", "log_max_mb": 1, "log_retention_days": 3},
    )
    next_handlers = [entry for entry in same_logger.handlers if isinstance(entry, RetentionRotatingFileHandler)]
    assert same_logger is logger
    assert len(next_handlers) == 1
    assert next_handlers[0] is handler
    assert logger.level == logging.WARNING
    assert handler.maxBytes == 1024 * 1024
    assert handler.retention_days == 3


def test_bridge_logging_removes_archives_older_than_configured_retention(tmp_path: Path):
    log_dir = tmp_path / "logs"
    log_dir.mkdir(parents=True)
    old_archive = log_dir / "bridge.log.1"
    recent_archive = log_dir / "bridge.log.2"
    unrelated = log_dir / "bridge.log.notes"
    old_archive.write_text("old", encoding="utf-8")
    recent_archive.write_text("recent", encoding="utf-8")
    unrelated.write_text("leave this file alone", encoding="utf-8")
    old_time = time.time() - 3 * 24 * 60 * 60
    import os
    os.utime(old_archive, (old_time, old_time))

    logger = configure_bridge_logging(tmp_path, {"log_retention_days": 1, "log_level": "INFO"})
    handler = next(entry for entry in logger.handlers if isinstance(entry, RetentionRotatingFileHandler))
    handler.flush()

    assert not old_archive.exists()
    assert recent_archive.exists()
    assert unrelated.exists()
