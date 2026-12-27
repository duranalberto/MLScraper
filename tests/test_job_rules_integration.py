"""Job rules end to end: a temporary ``jobs.yaml`` through to the simulated clock.

The expected values come from an oracle written from the documented rules, not
from the code under test.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from datetime import time
import logging
import math
from pathlib import Path
import random
import socket
import tempfile
from typing import Any
from unittest.mock import patch

from fastapi.testclient import TestClient
import yaml

from app import app
from scraper.jobs.factories import DEFAULT_FACTORIES
from scraper.jobs.loader import DEFAULT_CONFIG_PATH, load_jobs
from scraper.jobs.registry import build_motors
from scraper.runtime.concurrency import ProviderConcurrencyLimiter
from scraper.runtime.notifications import NotificationDispatcher
from scraper.runtime.orchestrator import Scrapper
from shared.articles.catalog import reset_provider_catalogs
from shared.config.scheduling import CheckTimes, SchedulingDefaults, load_scheduling_defaults
from shared.scraping import motor_config
from shared.settings.resolver import SettingsResolver, set_settings_resolver
from tests import test_check_times_simulation as sim

STORES = ("az", "ml", "lv", "ph")
ZONE = "America/Mexico_City"
WARNING_LOGGERS = (
    "shared.config.job_rules",
    "scraper.jobs.registry",
    "scraper.jobs.loader",
    "shared.settings.resolver",
)
RANGE_KEYS = ("page_delay_range", "job_delay_range")


class Capture(logging.Handler):
    """Collect the warnings of the three modules that report rule problems."""

    def __init__(self) -> None:
        super().__init__(logging.WARNING)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(record.getMessage())


class RuleTestCase(sim.SimulationTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.block_the_network()
        self.log = Capture()
        for name in WARNING_LOGGERS:
            logger = logging.getLogger(name)
            logger.addHandler(self.log)
            self.addCleanup(logger.removeHandler, self.log)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "jobs.yaml"

    def block_the_network(self) -> None:
        """Keep every store unreachable and fail the test on any attempt.

        The Liverpool URL builder posts to the store for ``query`` jobs, so it is
        faked as well.
        """
        attempts: list[Any] = []

        def refuse(*args: Any, **kwargs: Any) -> None:
            attempts.append(args)
            raise OSError("tests must not reach the network")

        for patcher in (
            patch.object(socket, "getaddrinfo", refuse),
            patch.object(socket.socket, "connect", refuse),
            patch(
                "scraper.jobs.factories.build_liverpool_url",
                lambda **_: "https://example.invalid/liverpool",
            ),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(lambda: self.assertEqual(attempts, []))

    def load(self, document: Any) -> list[dict]:
        text = document if isinstance(document, str) else yaml.safe_dump(document)
        self.path.write_text(text, encoding="utf-8")
        return load_jobs(self.path)

    def resolver(self, defaults: SchedulingDefaults | None = None) -> SettingsResolver:
        return SettingsResolver(
            backend=self.backend, scheduling_defaults=defaults or load_scheduling_defaults()
        )

    def boot(self, motors: list[Any], resolver: SettingsResolver) -> Scrapper:
        return Scrapper(
            notifier=NotificationDispatcher(logging.getLogger("test")),
            motors=motors,
            runtime_config=sim.RuntimeConfig(1, 1),
            settings_resolver=resolver,
        )

    def warnings_for(self, job_id: str) -> list[str]:
        return [m for m in self.log.messages if f"Job {job_id!r}" in m]


class LoadedWorld(sim.World):
    """A simulated store whose jobs come out of ``load_jobs``."""

    def __init__(self, *args: Any, entries: list[dict], **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.entries = [e for e in entries if e["provider"] == self.store]

    def job_ids(self) -> list[str]:
        return [entry["job_id"] for entry in self.entries]

    def _boot(self) -> None:
        reset_provider_catalogs()
        self.motors = build_motors(self.entries, DEFAULT_FACTORIES)
        for motor in self.motors:
            self._fake(motor)
        self.resolver = SettingsResolver(backend=self.backend, scheduling_defaults=self.defaults)
        self.scrapper = Scrapper(
            notifier=NotificationDispatcher(sim.orchestrator_module.logger),
            motors=self.motors,
            runtime_config=self.runtime,
            settings_resolver=self.resolver,
        )


# ----------------------------------------------------------------------
# Oracle, from the rules in docs/CONFIGURATION.md
# ----------------------------------------------------------------------


def is_number(value: Any, minimum: float) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and value >= minimum
    )


def read_schedule(value: Any) -> float | list[str] | None:
    """Seconds, sorted unique ``HH:MM`` labels, or ``None`` when malformed."""
    if isinstance(value, list):
        valid = value and all(
            isinstance(t, str) and len(t) == 5 and t[2] == ":" and t[:2] <= "23" for t in value
        )
        return sorted(set(value)) if valid else None
    return float(value) if is_number(value, 0) and 0 < value <= 1e9 else None


def rate(schedule: float | list[str]) -> tuple[float, float]:
    """Average and smallest seconds between runs, around midnight."""
    if not isinstance(schedule, list):
        return schedule, schedule
    marks = [int(t[:2]) * 3600 + int(t[3:]) * 60 for t in schedule]
    gaps = [(b - a) % 86400 or 86400 for a, b in zip(marks, marks[1:] + marks[:1])]
    return 86400 / len(marks), min(gaps)


def too_fast(job: float | list[str], store: float | list[str]) -> bool:
    return rate(job)[0] < rate(store)[0] or rate(job)[1] < rate(store)[1]


class Expected:
    """What one job entry should end up with, and how many warnings it earns."""

    def __init__(self, entry: dict, levels: Any, delays: dict[str, tuple[float, float]]) -> None:
        self.load_warnings = 0
        self.importance: str | None = None
        self.own: float | list[str] | None = None
        check_every, factor = 1, 1.0

        name = entry.get("importance")
        if name is not None:
            level = levels.get(name) if isinstance(levels, dict) and isinstance(name, str) else None
            if not isinstance(level, dict):
                self.load_warnings += 1
            else:
                self.importance = name
                for key, value in level.items():
                    if value is None:
                        continue
                    if key == "check_every" and isinstance(value, int) and is_number(value, 1):
                        check_every = value
                    elif key == "delay_factor" and is_number(value, 1):
                        factor = value
                    else:
                        self.load_warnings += 1

        overrides = entry.get("overrides")
        if overrides is not None and not isinstance(overrides, dict):
            self.load_warnings += 1
            overrides = None
        self.delays = {k: (lo * factor, hi * factor) for k, (lo, hi) in delays.items()}
        for key, value in (overrides or {}).items():
            if value is None:
                continue
            if key == "schedule":
                self.own = read_schedule(value)
                if self.own is None:
                    self.load_warnings += 1
                    check_every = 1
            elif key in RANGE_KEYS:
                store = delays[key]
                valid = (
                    isinstance(value, list)
                    and len(value) == 2
                    and all(is_number(end, 0) for end in value)
                    and value[0] <= value[1]
                )
                if not valid or value[0] < store[0] or value[1] < store[1]:
                    self.load_warnings += 1
                    self.delays[key] = store
                else:
                    self.delays[key] = (value[0], value[1])
            else:
                self.load_warnings += 1
        self.check_every = check_every

    def resolve(
        self, store: float | list[str], saved: int | None
    ) -> tuple[float | list[str], set[str]]:
        """Return the schedule in effect and the sources broken against ``store``."""
        broken = set()
        if saved is not None and too_fast(float(saved), store):
            broken.add("Settings page interval")
            saved = None
        own = self.own
        if own is not None and too_fast(own, store):
            broken.add("overrides.schedule")
            own = store
        if saved is not None:
            return float(saved), broken
        if own is not None:
            return own, broken
        if isinstance(store, list):
            return store[:: self.check_every], broken
        return store * self.check_every, broken


# ----------------------------------------------------------------------
# Seeded generator
# ----------------------------------------------------------------------

JUNK: list[Any] = [None, True, False, 0, -1, -0.5, 0.5, "x", "", [], {}, [1], math.nan, math.inf]


def labels(rng: random.Random, count: int) -> list[str]:
    return [f"{rng.randrange(24):02d}:{rng.choice((0, 15, 30, 45)):02d}" for _ in range(count)]


def gen_level(rng: random.Random) -> Any:
    if rng.random() < 0.15:
        return rng.choice([None, [], "low", 3])
    level: dict[str, Any] = {}
    if rng.random() < 0.8:
        level["check_every"] = rng.choice([1, 2, 3, 6, 50, 1.5, None, rng.choice(JUNK)])
    if rng.random() < 0.8:
        level["delay_factor"] = rng.choice([1, 1.5, 2, 7.25, 1e6, 0.99, rng.choice(JUNK)])
    if rng.random() < 0.15:
        level["chek_every"] = 2
    return level


def gen_range(rng: random.Random) -> Any:
    ends = [0, 1, 5, 10, 15, 20, 45, 180, 360, 400, 1000, 1e300]
    if rng.random() < 0.3:
        return rng.choice([*JUNK, [30, 20], [1, 2, 3], ["1", "2"], [True, 500], [-1, 500]])
    low, high = sorted(rng.choice(ends) for _ in range(2))
    return [low, high]


def gen_schedule(rng: random.Random) -> Any:
    roll = rng.random()
    if roll < 0.45:
        chosen = labels(rng, rng.randrange(1, 8))
        # Unsorted and duplicated times are valid input.
        return chosen + chosen[: rng.randrange(2)]
    if roll < 0.7:
        return rng.choice([1, 60, 630, 3600, 14400, 43200, 86400, 172800, 1e9, 0.001])
    return rng.choice([*JUNK, [630], ["24:00"], ["9:30"], ["10:30", 630], "10:30"])


def gen_entry(rng: random.Random, provider: str, job_id: str) -> dict[str, Any]:
    entry: dict[str, Any] = {"provider": provider, "job_id": job_id}
    if rng.random() < 0.3:
        entry["url"] = f"https://example.invalid/{job_id}"
    else:
        entry["query"] = f"q {job_id}"
    if rng.random() < 0.75:
        entry["importance"] = rng.choice(["a", "b", "c", "a", "b", "missing", None, 2, ["a"], True])
    if rng.random() < 0.65:
        overrides: dict[str, Any] = {}
        if rng.random() < 0.7:
            overrides["schedule"] = gen_schedule(rng)
        for key in RANGE_KEYS:
            if rng.random() < 0.45:
                overrides[key] = gen_range(rng)
        if rng.random() < 0.1:
            overrides["page_delay"] = [1, 2]
        entry["overrides"] = rng.choice([overrides] * 9 + [[overrides], "no", None])
    return entry


class SweepTests(RuleTestCase):
    async def test_no_input_ever_beats_the_store(self) -> None:
        rng = random.Random(20261226)
        total = slowed = too_fast_seen = 0
        for round_number in range(25):
            self.fresh_database()
            self.log.messages.clear()

            config = {"defaults": dict(motor_config.load_motor_config()["defaults"])}
            for name in ("Amazon", "MercadoLibre", "Liverpool", "PalacioDeHierro"):
                config[name] = {
                    "PAGE_DELAY_RANGE": sorted(rng.choice([0, 1, 10, 15]) for _ in range(2)),
                    "JOB_DELAY_RANGE": sorted(rng.choice([0, 180, 360]) for _ in range(2)),
                }
            provider_class: dict[str, str] = dict(
                zip(STORES, ("Amazon", "MercadoLibre", "Liverpool"))
            )
            provider_class["ph"] = "PalacioDeHierro"

            times: dict[str, CheckTimes] = {}
            intervals: dict[str, float] = {}
            stores: dict[str, float | list[str]] = {}
            for store in STORES:
                if rng.random() < 0.7:
                    chosen = sorted(set(labels(rng, rng.randrange(1, 8))))
                    stores[store] = chosen
                    times[store] = CheckTimes(tuple(map(time.fromisoformat, chosen)), ZONE)
                else:
                    stores[store] = intervals[store] = float(rng.choice([400, 3600, 43200, 90000]))
            defaults = SchedulingDefaults(400.0, intervals, times, ZONE)

            levels: Any = {name: gen_level(rng) for name in "abc"}
            levels = rng.choice([levels] * 9 + [[levels], None])
            raw = [
                gen_entry(rng, rng.choice(STORES), f"r{round_number}-j{n:02d}") for n in range(14)
            ]

            with patch.object(motor_config, "load_motor_config", return_value=config):
                entries = self.load({"importance_levels": levels, "jobs": raw})
                motors = build_motors(entries, DEFAULT_FACTORIES)

            self.assertEqual([m.job_id for m in motors], [e["job_id"] for e in raw])

            expected: dict[str, Expected] = {}
            saved: dict[str, int | None] = {}
            for entry, motor in zip(raw, motors):
                section = config[provider_class[entry["provider"]]]
                store_delays = {
                    k: (float(section[k.upper()][0]), float(section[k.upper()][1]))
                    for k in RANGE_KEYS
                }
                want = expected[motor.job_id] = Expected(entry, levels, store_delays)
                for key in RANGE_KEYS:
                    got = getattr(motor, key.upper())
                    self.assertEqual(got, want.delays[key], (entry, levels, key))
                    self.assertGreaterEqual(got[0], store_delays[key][0], entry)
                    self.assertGreaterEqual(got[1], store_delays[key][1], entry)
                saved[motor.job_id] = rng.choice(
                    [None] * 6 + [-5, 0, 1, 3600, 12342, 43200, 86400, 10**9]
                )
                if saved[motor.job_id] is not None:
                    self.backend.set_job_schedule(motor.search_id, saved[motor.job_id])
                self.assertEqual(
                    len(self.warnings_for(motor.job_id)),
                    want.load_warnings,
                    (entry, levels, self.warnings_for(motor.job_id)),
                )

            resolver = self.resolver(defaults)
            self.boot(motors, resolver)
            broken_before: dict[str, set[str]] = {m.job_id: set() for m in motors}

            # Store override unset, set, set slower, cleared, set again.
            for override in (None, 3600, 172800, None, 172800):
                for store in STORES:
                    self.backend.upsert_store(store, display_name=store)
                    self.backend.set_store_schedule(store, override)
                    resolver.invalidate_store(store)
                for motor in motors:
                    store = float(override) if override else stores[motor.provider_key]
                    want = expected[motor.job_id]
                    schedule, broken = want.resolve(store, saved[motor.job_id])
                    count = len(self.warnings_for(motor.job_id))
                    for _ in range(3):
                        found = resolver.get_check_times(motor.provider_key, motor.search_id)
                        interval = resolver.get_schedule_interval(
                            motor.provider_key, motor.search_id
                        )
                    actual = found.labels if found else interval
                    context = (round_number, override, store, saved[motor.job_id], motor.job_id)
                    self.assertEqual(actual, schedule, context)
                    self.assertFalse(too_fast(actual, store), context)
                    new = broken - broken_before[motor.job_id]
                    messages = self.warnings_for(motor.job_id)[count:]
                    self.assertEqual(len(messages), len(new), (context, messages))
                    for source in new:
                        self.assertTrue(
                            any(
                                source in m and f"store {motor.provider_key!r}" in m
                                for m in messages
                            ),
                            (context, source, messages),
                        )
                    broken_before[motor.job_id] = broken
                    self.assertEqual(
                        resolver.get_job_importance(motor.search_id), want.importance, context
                    )
                    total += 1
                    too_fast_seen += bool(broken)
                    slowed += rate(actual)[0] > rate(store)[0]
        # The sweep really exercised both sides of the floor.
        self.assertGreater(total, 1500)
        self.assertGreater(too_fast_seen, 150)
        self.assertGreater(slowed, 300)


HAND_WRITTEN = """
importance_levels:
  low: &low {check_every: 2, delay_factor: 1.5}
  copy: *low
  merged: {<<: *low, check_every: 6}
  nothing:
  empty: {}
  nulls: {check_every: null, delay_factor: null}
  "bajo ñ": {check_every: 2}
jobs:
  - {provider: ph, job_id: anchor, query: a, importance: copy}
  - {provider: ph, job_id: merged, query: b, importance: merged}
  - {provider: ph, job_id: null-level, query: c, importance: nothing}
  - {provider: ph, job_id: empty-level, query: d, importance: empty}
  - {provider: ph, job_id: null-parts, query: e, importance: nulls}
  - {provider: ph, job_id: "Teléfonos 手机", query: f, importance: "bajo ñ"}
  - {provider: ph, job_id: case, query: g, importance: LOW}
  - {provider: ph, job_id: blank, query: h, importance:, overrides:}
  - {provider: ph, job_id: empty-blocks, query: i, overrides: {}}
  - {provider: ph, job_id: null-values, query: j, overrides: {schedule: , page_delay_range: ~}}
  - {provider: ph, job_id: bare-time, query: k, overrides: {schedule: 10:30}}
  - {provider: ph, job_id: dup-times, query: l, overrides: {schedule: ["21:00","09:00","21:00"]}}
  - {provider: ph, job_id: huge-neg, query: m, overrides: {schedule: -1.0e+300}}
  - {provider: ph, job_id: nan, query: n, overrides: {schedule: .nan, job_delay_range: [.nan, .inf]}}
  - provider: ph
    job_id: aliased
    url: https://example.invalid/x
    overrides: &own
      page_delay_range: [30, 40]
  - {provider: ph, job_id: aliased-twice, query: o, overrides: *own}
  - {provider: ph, job_id: own-rule-key, query: p, job_rule: {check_every: 0}}
"""


class HandWrittenYamlTests(RuleTestCase):
    async def test_odd_yaml_loads_every_job_and_warns_once_per_problem(self) -> None:
        entries = self.load(HAND_WRITTEN)
        motors = build_motors(entries, DEFAULT_FACTORIES)
        resolver = self.resolver()
        self.boot(motors, resolver)
        got = {}
        for motor in motors:
            for _ in range(3):
                found = resolver.get_check_times("ph", motor.search_id)
            got[motor.job_id] = (
                found.labels if found else resolver.get_schedule_interval("ph", motor.search_id),
                motor.PAGE_DELAY_RANGE,
                len(self.warnings_for(motor.job_id)),
            )

        both, one, store = ["10:30", "20:30"], ["10:30"], (10.0, 20.0)
        self.assertEqual(
            got,
            {
                "anchor": (one, (15.0, 30.0), 0),
                "merged": (one, (15.0, 30.0), 0),
                "null-level": (both, store, 1),
                "empty-level": (both, store, 0),
                "null-parts": (both, store, 0),
                "Teléfonos 手机": (one, store, 0),
                "case": (both, store, 1),
                "blank": (both, store, 0),
                "empty-blocks": (both, store, 0),
                "null-values": (both, store, 0),
                "bare-time": (both, store, 1),
                "dup-times": (["09:00", "21:00"], store, 0),
                "huge-neg": (both, store, 1),
                "nan": (both, store, 2),
                "aliased": (both, (30.0, 40.0), 0),
                "aliased-twice": (both, (30.0, 40.0), 0),
                "own-rule-key": (both, store, 1),
            },
        )


def full_path_document() -> dict[str, Any]:
    """Four jobs per store: plain explicit url, level only, own only, both."""
    own = {
        "az": ["06:00", "18:00"],
        "ml": ["12:00"],
        "lv": ["12:00"],
        "ph": ["12:00"],
    }
    filters: dict[str, dict[str, Any]] = {
        "az": {"query": "x"},
        "ml": {"query": "x"},
        "lv": {"page": "Apple"},
        "ph": {"query": "x"},
    }
    jobs = []
    for store in STORES:
        base = {"provider": store, **filters[store]}
        url = {"provider": store, "url": f"https://example.invalid/{store}"}
        jobs += [
            {**base, "job_id": f"{store}-plain"},
            {**url, "job_id": f"{store}-level", "importance": "low"},
            {**base, "job_id": f"{store}-own", "overrides": {"schedule": own[store]}},
            {
                **url,
                "job_id": f"{store}-both",
                "importance": "low",
                "overrides": {"schedule": own[store], "job_delay_range": [900, 900]},
            },
        ]
    return {"importance_levels": {"low": {"check_every": 2, "delay_factor": 1.5}}, "jobs": jobs}


class FullPathTests(RuleTestCase):
    async def test_every_provider_follows_its_rules_on_the_clock(self) -> None:
        entries = self.load(full_path_document())
        own_per_day = {"az": 2, "ml": 1, "lv": 1, "ph": 1}
        level_per_day = {"az": 3, "ml": 2, "lv": 2, "ph": 1}
        for store in STORES:
            with self.subTest(store):
                self.fresh_database()
                self.log.messages.clear()
                world = LoadedWorld(
                    self.backend, store, sim.at(9, "23:00"), entries=entries, pages=2
                )

                await world.run(sim.at(12, "23:00"))

                per_day = {
                    "plain": sim.CHECKS_PER_DAY[store],
                    "level": level_per_day[store],
                    "own": own_per_day[store],
                    "both": own_per_day[store],
                }
                for kind, count in per_day.items():
                    starts = [s for s in world.starts(f"{store}-{kind}") if s >= sim.at(10)]
                    self.assertEqual(
                        len(starts), 3 * count, (kind, [sim.clock_label(s) for s in starts])
                    )
                self.assertEqual(world.violations, [])
                self.assertEqual(self.log.messages, [])

    async def test_the_shipped_config_runs_without_a_single_warning(self) -> None:
        entries = load_jobs(DEFAULT_CONFIG_PATH)
        self.assertFalse([e for e in entries if "job_rule" in e])
        for store in STORES:
            with self.subTest(store):
                self.fresh_database()
                world = LoadedWorld(self.backend, store, sim.at(9, "21:00"), entries=entries)

                await world.run(sim.at(11, "23:30"))

                for job in world.job_ids():
                    starts = [s for s in world.starts(job) if s >= sim.at(10)]
                    self.assertEqual(len(starts), 2 * sim.CHECKS_PER_DAY[store], job)
                self.assertEqual(self.log.messages, [])

    async def test_slowing_and_restoring_the_store_at_runtime_warns_once_each_time(self) -> None:
        entries = self.load(
            {
                "jobs": [
                    {"provider": "ph", "job_id": "noon", "query": "x",
                     "overrides": {"schedule": ["12:00"]}},
                ]
            }
        )  # fmt: skip
        self.backend.upsert_store("ph", display_name="Palacio")
        world = LoadedWorld(self.backend, "ph", sim.at(9, "23:00"), entries=entries)

        def set_store(seconds: int | None) -> None:
            self.backend.set_store_schedule("ph", seconds)
            world.resolver.invalidate_store("ph")

        world.events = [
            (sim.at(11, "01:00"), lambda: set_store(172800)),
            (sim.at(14, "01:00"), lambda: set_store(None)),
            (sim.at(16, "01:00"), lambda: set_store(172800)),
        ]

        await world.run(sim.at(19, "01:00"))

        messages = self.warnings_for("noon")
        self.assertEqual(len(messages), 2, messages)
        during = [s for s in world.starts("noon") if sim.at(11, "01:00") <= s < sim.at(14, "01:00")]
        for earlier, later in zip(world.starts("noon"), world.starts("noon")[1:]):
            if earlier >= sim.at(11, "01:00") and later < sim.at(14, "01:00"):
                self.assertGreaterEqual(later - earlier, 172800)
        self.assertLessEqual(len(during), 2)

    async def test_once_a_day_and_every_two_days_jobs(self) -> None:
        entries = self.load(
            {
                "importance_levels": {"daily": {"check_every": 3}},
                "jobs": [
                    {"provider": "lv", "job_id": "daily", "page": "Apple", "importance": "daily"},
                    {"provider": "lv", "job_id": "alt", "category": "playstation",
                     "overrides": {"schedule": 172800}},
                ],
            }
        )  # fmt: skip
        for outcome, daily, alternate in (("ok", 6, 3), ("timeout", 18, 3)):
            with self.subTest(outcome):
                self.fresh_database()
                world = LoadedWorld(
                    self.backend,
                    "lv",
                    sim.at(9, "22:00"),
                    entries=entries,
                    outcome=lambda job, result=outcome: result,
                )

                await world.run(sim.at(16, "06:00"))

                recent = [s for s in world.starts("daily") if s >= sim.at(10, "06:00")]
                self.assertEqual(len(recent), daily, [sim.clock_label(s) for s in recent])
                starts = world.starts("alt")
                self.assertEqual(len(starts), alternate + 1)
                for earlier, later in zip(starts, starts[1:]):
                    self.assertGreaterEqual(later - earlier, 172800)

    async def test_a_long_job_delay_follows_only_its_own_job(self) -> None:
        entries = self.load(
            {
                "jobs": [
                    {"provider": "lv", "job_id": "a", "page": "Apple"},
                    {"provider": "lv", "job_id": "b", "category": "playstation",
                     "overrides": {"job_delay_range": [2000, 2000]}},
                    {"provider": "lv", "job_id": "c", "category": "juegos_nintendo",
                     "overrides": {"job_delay_range": [500, 500]}},
                ]
            }
        )  # fmt: skip
        world = LoadedWorld(self.backend, "lv", sim.at(10, "09:00"), entries=entries)

        await world.run(sim.at(10, "11:00"))

        a, b, c = (world.starts(job)[0] for job in "abc")
        self.assertTrue(180 <= b - a - sim.FETCH_SECONDS <= 360 + sim.TICK, b - a)
        self.assertAlmostEqual(c - b - sim.FETCH_SECONDS, 2000, delta=1)


class OrderAndStarvationTests(RuleTestCase):
    async def test_occasional_store_blocks_starve_no_job(self) -> None:
        """Rule jobs differ only in delays, so every job has the same checks."""
        jobs: list[dict[str, Any]] = [
            {"provider": "az", "job_id": f"j{n:02d}", "query": f"q {n}"} for n in range(12)
        ]
        for job in (jobs[0], jobs[5], jobs[6]):
            job["overrides"] = {"page_delay_range": [50, 60]}
        entries = self.load({"jobs": jobs})
        rng = random.Random(7)
        world = LoadedWorld(
            self.backend,
            "az",
            sim.at(9, "22:00"),
            entries=entries,
            outcome=lambda job: "blocked" if rng.random() < 0.08 else "ok",
        )

        # Two processes: the restart reloads the order from the run history.
        await world.run(sim.at(11, "12:10"))
        await world.run(sim.at(14, "06:00"))

        served = Counter(run.job for run in world.runs if run.served)
        self.assertEqual(world.violations, [])
        self.assertGreaterEqual(min(served[j] for j in world.job_ids()), 12, served)

    async def test_at_a_shared_check_rule_jobs_start_last_oldest_attempt_first(self) -> None:
        jobs: list[dict[str, Any]] = [
            {"provider": "az", "job_id": f"j{n}", "query": f"q {n}"} for n in range(5)
        ]
        for job in (jobs[0], jobs[2]):
            job["overrides"] = {"page_delay_range": [50, 60]}
        motors = build_motors(self.load({"jobs": jobs}), DEFAULT_FACTORIES)
        for motor, attempted in zip(motors, ("1", "5", "0", "3", "4")):
            motor.last_attempt_at = attempted
        scrapper = self.boot(motors, self.resolver())
        order: list[str] = []

        async def record(limiter: Any, motor: Any, broadcast: Any) -> None:
            order.append(motor.job_id)
            await asyncio.sleep(0)

        with patch.object(ProviderConcurrencyLimiter, "run", record):
            await scrapper._run_due_motors("az", motors)

        self.assertEqual(order, ["j3", "j4", "j1", "j2", "j0"])


class DatabaseFailureTests(RuleTestCase):
    async def test_a_failed_read_holds_the_job_and_warns_once_after_recovery(self) -> None:
        entries = self.load(
            {"jobs": [{"provider": "ph", "job_id": "fast", "query": "x",
                       "overrides": {"schedule": 60}}]}
        )  # fmt: skip
        motors = build_motors(entries, DEFAULT_FACTORIES)
        resolver = self.resolver()
        scrapper = self.boot(motors, resolver)
        for name in ("get_store", "get_job_schedule", "get_search"):
            with self.subTest(name):
                resolver.invalidate_job(motors[0].search_id)
                with patch.object(self.backend, name, side_effect=RuntimeError("down")):
                    with patch("scraper.runtime.orchestrator.logger"):
                        due = scrapper._due_motors(motors, sim.at(10, "12:00"))
                self.assertEqual(due, [])
        for _ in range(3):
            scrapper._due_motors(motors, sim.at(10, "12:00"))

        self.assertEqual(len(self.warnings_for("fast")), 1, self.log.messages)


class PatchFloorTests(RuleTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.addCleanup(set_settings_resolver, None)

    async def test_rounding_at_non_integer_averages(self) -> None:
        search = self.backend.upsert_search(provider="ph", job_id="j", storage_path="ph/j.json")
        client = TestClient(app)
        url = f"/api/jobs/{search.id}/settings"
        for checks in (7, 11, 13):
            with self.subTest(checks):
                times = CheckTimes(tuple(time(hour) for hour in range(checks)), ZONE)
                set_settings_resolver(self.resolver(SchedulingDefaults(400, {}, {"ph": times})))
                minimum = math.ceil(86400 / checks)
                self.backend.set_job_schedule(search.id, None)

                refused = client.patch(
                    url,
                    json={
                        "schedule_interval_seconds": minimum - 1,
                        "notification_rules": [{"event_type": "new_item", "mode": "off"}],
                    },
                )
                self.assertEqual(refused.status_code, 400)
                self.assertIn(f"at least {minimum} seconds", refused.json()["detail"])
                self.assertIsNone(self.backend.get_job_schedule(search.id))
                self.assertEqual(self.backend.list_job_notification_rules(search.id), [])

                accepted = client.patch(url, json={"schedule_interval_seconds": minimum})
                self.assertEqual(accepted.status_code, 200)
                self.assertEqual(accepted.json()["resolved_schedule_interval_seconds"], minimum)
                self.assertIsNone(accepted.json()["check_times"])


class OverflowTests(RuleTestCase):
    """Finite level values that would overflow if multiplied by a store value."""

    async def test_a_huge_delay_factor_never_shortens_a_wait(self) -> None:
        entries = self.load(
            {
                "importance_levels": {"huge": {"delay_factor": 1.0e308}},
                "jobs": [{"provider": "az", "job_id": "a", "query": "x", "importance": "huge"}],
            }
        )
        (motor,) = build_motors(entries, DEFAULT_FACTORIES)

        for key in RANGE_KEYS:
            drawn = random.uniform(*getattr(motor, key.upper()))
            # A NaN delay makes asyncio.sleep raise, so the wait is skipped.
            self.assertFalse(math.isnan(drawn), f"{key} {getattr(motor, key.upper())}")

    async def test_a_huge_check_every_keeps_the_job_list_readable(self) -> None:
        entries = self.load(
            {
                "importance_levels": {"never": {"check_every": 10**308}},
                "jobs": [{"provider": "az", "job_id": "a", "query": "x", "importance": "never"}],
            }
        )
        motors = build_motors(entries, DEFAULT_FACTORIES)
        self.backend.upsert_store("az", display_name="Amazon")
        self.backend.set_store_schedule("az", 3600)
        resolver = self.resolver()
        self.boot(motors, resolver)
        set_settings_resolver(resolver)
        self.addCleanup(set_settings_resolver, None)

        response = TestClient(app, raise_server_exceptions=False).get("/api/stores/az/jobs")

        self.assertEqual(response.status_code, 200)
        # JobOut declares a number; an infinite interval is serialised as null.
        self.assertIsInstance(response.json()[0]["resolved_schedule_interval_seconds"], float)
