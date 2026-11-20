"""System-level scheduling defaults, loaded once from ``config/scheduling.yaml``."""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "scheduling.yaml"


@dataclass(frozen=True)
class SchedulingDefaults:
    """Factory-default scrape interval, global and per store."""

    default_interval_seconds: float
    store_interval_seconds: dict[str, float] = field(default_factory=dict)

    def for_store(self, store_key: str) -> float:
        return self.store_interval_seconds.get(store_key, self.default_interval_seconds)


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
        raise ValueError(f"'stores' in '{path}' must be a mapping of store_key -> seconds.")

    return SchedulingDefaults(
        default_interval_seconds=float(data["default_interval_seconds"]),
        store_interval_seconds={
            str(key).strip().lower(): float(value) for key, value in stores_raw.items()
        },
    )
