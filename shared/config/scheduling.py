"""System-level scheduling defaults, loaded once from ``config/scheduling.yaml``."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from functools import lru_cache
from pathlib import Path
import re
from typing import Any
from zoneinfo import ZoneInfo

import yaml

CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "scheduling.yaml"

_HH_MM = re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]")
_SECONDS_PER_DAY = 86400


@dataclass(frozen=True)
class CheckTimes:
    """Clock times of one time zone at which a store is checked every day."""

    times: tuple[time, ...]
    timezone: str

    @property
    def labels(self) -> list[str]:
        """Return the times as ``HH:MM`` strings."""
        return [value.strftime("%H:%M") for value in self.times]

    def next_after(self, epoch: float) -> float:
        """Return the first check strictly after ``epoch``.

        A time skipped by a DST change is shifted by the gap; a repeated time
        counts only at its first occurrence.

        Args:
            epoch: Unix timestamp to search from.

        Returns:
            Unix timestamp of the next check.
        """
        zone = ZoneInfo(self.timezone)
        today = datetime.fromtimestamp(epoch, zone).date()
        candidates = (
            datetime.combine(day, value, tzinfo=zone).timestamp()
            for day in (today, today + timedelta(days=1))
            for value in self.times
        )
        # min, not the first match: a DST gap can reorder the times.
        return min(candidate for candidate in candidates if candidate > epoch)


@dataclass(frozen=True)
class SchedulingDefaults:
    """Factory-default scrape schedule, global and per store."""

    default_interval_seconds: float
    store_interval_seconds: dict[str, float] = field(default_factory=dict)
    store_check_times: dict[str, CheckTimes] = field(default_factory=dict)

    def for_store(self, store_key: str) -> float:
        """Return the store's interval; with check times, the average one."""
        times = self.store_check_times.get(store_key)
        if times is not None:
            return _SECONDS_PER_DAY / len(times.times)
        return self.store_interval_seconds.get(store_key, self.default_interval_seconds)

    def check_times_for(self, store_key: str) -> CheckTimes | None:
        """Return the store's check times, or ``None`` for an interval store."""
        return self.store_check_times.get(store_key)


@lru_cache(maxsize=1)
def load_scheduling_defaults(config_path: Path | str = CONFIG_PATH) -> SchedulingDefaults:
    path = Path(config_path)
    if not path.exists():
        raise FileNotFoundError(
            f"Scheduling config file not found: '{path.resolve()}'. "
            "Create config/scheduling.yaml to define scheduling defaults."
        )

    with path.open("r", encoding="utf-8") as fh:
        data: Any = yaml.safe_load(fh) or {}

    if not isinstance(data, dict):
        raise ValueError(f"'{path}' must contain a YAML mapping at the top level.")

    if "default_interval_seconds" not in data:
        raise KeyError(f"Missing required key 'default_interval_seconds' in '{path}'.")

    stores_raw = data.get("stores") or {}
    if not isinstance(stores_raw, dict):
        raise ValueError(
            f"'stores' in '{path}' must be a mapping of store_key -> seconds or check times."
        )

    intervals: dict[str, float] = {}
    check_times: dict[str, CheckTimes] = {}
    for key, value in stores_raw.items():
        store = str(key).strip().lower()
        if isinstance(value, list):
            check_times[store] = _parse_check_times(value, data.get("timezone"), path, store)
        else:
            # Zero or less would make the store due on every scheduler tick.
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
                raise ValueError(
                    f"'{path}', store '{store}': {value!r} is neither a positive number "
                    "of seconds nor a list of times."
                )
            intervals[store] = float(value)

    return SchedulingDefaults(
        default_interval_seconds=float(data["default_interval_seconds"]),
        store_interval_seconds=intervals,
        store_check_times=check_times,
    )


def _parse_check_times(values: list[Any], zone: Any, path: Path, store: str) -> CheckTimes:
    where = f"'{path}', store '{store}'"
    if not values:
        raise ValueError(f"{where}: the list of check times is empty.")
    for value in values:
        # PyYAML reads an unquoted 10:30 as the integer 630.
        if not isinstance(value, str):
            raise ValueError(f"{where}: check time {value!r} is not a string; quote it.")
        if not _HH_MM.fullmatch(value):
            raise ValueError(f'{where}: check time {value!r} must be "HH:MM".')
    if not zone:
        raise ValueError(f"{where}: check times need a top-level 'timezone'.")
    try:
        ZoneInfo(str(zone))
    except (KeyError, ValueError) as exc:
        raise ValueError(f"{where}: unknown timezone {zone!r}.") from exc
    return CheckTimes(tuple(time.fromisoformat(value) for value in sorted(set(values))), str(zone))
