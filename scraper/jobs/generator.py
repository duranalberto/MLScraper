from __future__ import annotations

import logging
from pathlib import Path

from shared.scraping.motor import Motor
from utils.db import get_persistence_backend

from .factories import DEFAULT_FACTORIES
from .loader import DEFAULT_CONFIG_PATH, load_jobs
from .registry import build_motors

logger = logging.getLogger(__name__)


def get_motors(config_path: Path | str = DEFAULT_CONFIG_PATH) -> list[Motor]:
    try:
        entries = load_jobs(config_path)
    except FileNotFoundError as exc:
        logger.error("%s — returning empty motor list.", exc)
        return []
    except Exception as exc:
        logger.error("Unexpected error loading jobs from '%s': %s", config_path, exc)
        return []

    if not entries:
        logger.warning("No job entries were loaded from '%s'.", config_path)
        return []

    motors = build_motors(entries, DEFAULT_FACTORIES)
    backend = get_persistence_backend()
    enabled_paths = {motor.storage_path for motor in motors if getattr(motor, "storage_path", None)}
    backend.mark_unlisted_searches_disabled(enabled_paths)
    return motors
