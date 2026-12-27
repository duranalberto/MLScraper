"""Per-job importance levels and overrides read from ``config/jobs.yaml``.

A rule can only make a job run less often or wait longer than its store. This
module checks the format; the floor is enforced where the store values are
known (``scraper/jobs/registry.py`` for delays, ``shared/settings/resolver.py``
for schedules).
"""

from __future__ import annotations

from dataclasses import dataclass, field
import logging
import sys
from typing import Any

from shared.config.scheduling import Schedule, parse_schedule

logger = logging.getLogger(__name__)

DelayRange = tuple[float, float]
DELAY_KEYS = ("page_delay_range", "job_delay_range")
# Keeps a level times a store value from overflowing to infinity.
_MAX_LEVEL_FACTOR = 1_000_000


@dataclass(frozen=True)
class JobRule:
    """How one job differs from its store.

    Attributes:
        importance: Level name, only when that level exists.
        check_every: Run one of every this many store checks.
        delay_factor: Multiplier of the store's delay ranges.
        schedule: The job's own schedule, which replaces ``check_every``.
        delays: The job's own delay ranges by key. An absent key follows
            ``delay_factor``; ``None`` marks a broken value that uses the
            store's range.
    """

    importance: str | None = None
    check_every: int = 1
    delay_factor: float = 1.0
    schedule: Schedule | None = None
    delays: dict[str, DelayRange | None] = field(default_factory=dict)


def _is_number(value: Any, minimum: float, maximum: float = sys.float_info.max) -> bool:
    # NaN and infinity fail the comparison.
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and minimum <= value <= maximum
    )


def _parse_level(name: Any, levels: Any, where: str) -> tuple[str | None, int, float]:
    """Return the level's name, ``check_every`` and ``delay_factor``."""
    defined = levels if isinstance(levels, dict) else {}
    defined = {key: level for key, level in defined.items() if isinstance(level, dict)}
    level = defined.get(name) if isinstance(name, str) else None
    if level is None:
        logger.warning(
            "%s: importance %r is not a defined level (defined: %s); using the store values.",
            where,
            name,
            ", ".join(sorted(str(key) for key in defined)) or "none",
        )
        return None, 1, 1.0

    prefix = f"{where}: importance_levels.{name}"
    check_every, delay_factor = 1, 1.0
    for key, value in level.items():
        if value is None:
            continue
        if (
            key == "check_every"
            and isinstance(value, int)
            and _is_number(value, 1, _MAX_LEVEL_FACTOR)
        ):
            check_every = value
        elif key == "delay_factor" and _is_number(value, 1, _MAX_LEVEL_FACTOR):
            delay_factor = float(value)
        else:
            logger.warning("%s.%s %r is not valid; using the store value.", prefix, key, value)
    return name, check_every, delay_factor


def parse_job_rule(
    entry: dict[str, Any], levels: Any, zone: str | None, where: str
) -> JobRule | None:
    """Read the ``importance`` and ``overrides`` keys of one job entry.

    Every unusable value is logged once and replaced by the store's value.

    Args:
        entry: Raw job entry.
        levels: The ``importance_levels`` value of ``config/jobs.yaml``.
        zone: Time zone name of the job's check times.
        where: Prefix naming the job and store in warnings.

    Returns:
        The rule, or ``None`` when the entry changes nothing.
    """
    importance, check_every, delay_factor = None, 1, 1.0
    if entry.get("importance") is not None:
        importance, check_every, delay_factor = _parse_level(entry["importance"], levels, where)

    overrides = entry.get("overrides")
    if overrides is not None and not isinstance(overrides, dict):
        logger.warning("%s: overrides must be a mapping; ignoring it.", where)
        overrides = None

    schedule: Schedule | None = None
    delays: dict[str, DelayRange | None] = {}
    for key, value in (overrides or {}).items():
        if value is None:
            continue
        setting = f"{where}: overrides.{key}"
        if key == "schedule":
            try:
                schedule = parse_schedule(value, zone, setting)
            except ValueError as exc:
                logger.warning("%s Using the store value.", exc)
                check_every = 1
        elif key in DELAY_KEYS:
            if (
                isinstance(value, list)
                and len(value) == 2
                and all(_is_number(end, 0) for end in value)
                and value[0] <= value[1]
            ):
                delays[key] = (float(value[0]), float(value[1]))
            else:
                logger.warning(
                    "%s %r is not a [low, high] range of seconds; using the store value.",
                    setting,
                    value,
                )
                delays[key] = None
        else:
            logger.warning("%s is not a known setting; ignoring it.", setting)

    if (
        importance is None
        and schedule is None
        and check_every == 1
        and delay_factor == 1
        and not any(delays.values())
    ):
        return None
    return JobRule(importance, check_every, delay_factor, schedule, delays)
