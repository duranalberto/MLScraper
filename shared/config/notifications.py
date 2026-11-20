"""System-level notification rule defaults, loaded once from ``config/notifications.yaml``."""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

import yaml

CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "notifications.yaml"

VALID_MODES = ("off", "always", "threshold")
VALID_EVENT_TYPES = ("new_item", "price_drop")


@dataclass(frozen=True)
class NotificationRuleDefault:
    """One system-default rule for a given event type."""

    mode: str
    threshold_percent: Optional[float] = None


@dataclass(frozen=True)
class NotificationDefaults:
    """Factory-default notification rules, keyed by event type."""

    rules: dict[str, NotificationRuleDefault] = field(default_factory=dict)

    def for_event(self, event_type: str) -> NotificationRuleDefault:
        try:
            return self.rules[event_type]
        except KeyError:
            raise KeyError(
                f"No system-default notification rule configured for event type '{event_type}'."
            ) from None


@lru_cache(maxsize=1)
def load_notification_defaults(config_path: Path | str = CONFIG_PATH) -> NotificationDefaults:
    path = Path(config_path)
    if not path.exists():
        raise FileNotFoundError(
            f"Notifications config file not found: '{path.resolve()}'. "
            "Create config/notifications.yaml to define notification defaults."
        )

    with path.open("r", encoding="utf-8") as fh:
        data: Any = yaml.safe_load(fh) or {}

    if not isinstance(data, dict):
        raise ValueError(f"'{path}' must contain a YAML mapping at the top level.")

    rules_raw = data.get("rules") or {}
    if not isinstance(rules_raw, dict):
        raise ValueError(f"'rules' in '{path}' must be a mapping of event_type -> rule.")

    rules: dict[str, NotificationRuleDefault] = {}
    for event_type, rule_raw in rules_raw.items():
        if not isinstance(rule_raw, dict) or "mode" not in rule_raw:
            raise ValueError(
                f"Notification rule for '{event_type}' in '{path}' must be a mapping with a 'mode' key."
            )
        mode = str(rule_raw["mode"]).strip().lower()
        if mode not in VALID_MODES:
            raise ValueError(
                f"Invalid mode '{mode}' for event type '{event_type}' in '{path}'; "
                f"must be one of {VALID_MODES}."
            )
        threshold = rule_raw.get("threshold_percent")
        rules[str(event_type)] = NotificationRuleDefault(
            mode=mode,
            threshold_percent=float(threshold) if threshold is not None else None,
        )

    missing = [et for et in VALID_EVENT_TYPES if et not in rules]
    if missing:
        raise KeyError(f"Missing required notification rule(s) {missing!r} in '{path}'.")

    return NotificationDefaults(rules=rules)
