from __future__ import annotations

import logging
from typing import Any, Callable

from shared.scraping.motor import Motor

logger = logging.getLogger(__name__)

MotorFactory = Callable[..., Motor]
MotorEntry = dict[str, Any]


def build_motors(entries: list[MotorEntry], factories: dict[str, MotorFactory]) -> list[Motor]:
    """Build one :class:`Motor` per entry using the provider -> factory lookup in ``factories``.

    An entry whose provider has no matching factory, or whose factory raises,
    is logged and skipped so one bad job entry never blocks the rest.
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

        kwargs = {k: v for k, v in entry.items() if k != "provider"}

        try:
            motor = factory(**kwargs)
            motors.append(motor)
        except Exception as exc:
            logger.error(
                "Failed to build motor for provider '%s' with %r: %s", provider, kwargs, exc
            )

    return motors
