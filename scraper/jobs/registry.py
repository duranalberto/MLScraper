from __future__ import annotations

import inspect
import logging
from typing import Any, Callable

from shared.config.job_rules import DELAY_KEYS, JobRule
from shared.scraping.motor import Motor

logger = logging.getLogger(__name__)

MotorFactory = Callable[..., Motor]
MotorEntry = dict[str, Any]

_OVERRIDE_KEYS = ("schedule", *DELAY_KEYS)


def _warn_unknown_keys(where: str, keys: list[str], factory: MotorFactory) -> None:
    """Warn about entry keys the factory would silently swallow."""
    known = {
        name
        for name, parameter in inspect.signature(factory).parameters.items()
        if parameter.kind is not inspect.Parameter.VAR_KEYWORD
    }
    for key in keys:
        if key not in known:
            hint = " It belongs under 'overrides'." if key in _OVERRIDE_KEYS else ""
            logger.warning("%s: unknown key %r; it is ignored.%s", where, key, hint)


def _apply_job_rule(where: str, motor: Motor, rule: JobRule) -> None:
    """Slow the motor's delays by its rule, never below the store's ranges."""
    for key in DELAY_KEYS:
        attribute = key.upper()
        low, high = store = getattr(motor, attribute)
        if key in rule.delays:
            chosen = rule.delays[key] or store
        else:
            chosen = (low * rule.delay_factor, high * rule.delay_factor)
        if chosen[0] < low or chosen[1] < high:
            logger.warning(
                "%s: overrides.%s %s is faster than the store's %s; using the store value.",
                where,
                key,
                list(chosen),
                list(store),
            )
            chosen = store
        setattr(motor, attribute, chosen)
    motor.job_rule = rule


def build_motors(entries: list[MotorEntry], factories: dict[str, MotorFactory]) -> list[Motor]:
    """Build one :class:`Motor` per entry using the provider -> factory lookup in ``factories``.

    An entry whose provider has no matching factory, or whose factory raises,
    is logged and skipped so one bad job entry never blocks the rest. Keys the
    factory does not take are warned about, and an entry's ``job_rule`` is
    applied to the built motor.
    """
    motors: list[Motor] = []

    for entry in entries:
        provider = entry.get("provider")
        factory = factories.get(provider) if provider is not None else None

        if factory is None:
            logger.error(
                "No factory registered for provider '%s' — skipping entry: %r", provider, entry
            )
            continue

        kwargs = {k: v for k, v in entry.items() if k not in ("provider", "job_rule")}

        try:
            where = f"Job {entry.get('job_id')!r} (store {provider!r})"
            _warn_unknown_keys(where, list(kwargs), factory)
            motor = factory(**kwargs)
            rule = entry.get("job_rule")
            if rule is not None:
                _apply_job_rule(where, motor, rule)
            motors.append(motor)
        except Exception as exc:
            logger.error(
                "Failed to build motor for provider '%s' with %r: %s", provider, kwargs, exc
            )

    return motors
