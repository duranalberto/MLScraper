from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from scraper.runtime.config import RuntimeConfig, load_runtime_config
from shared.config.scheduling import load_scheduling_defaults
from shared.scraping import motor_config


class RuntimeConfigTests(unittest.TestCase):
    def test_load_runtime_config_reads_required_backoff_values(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "scrapper.yaml"
            path.write_text("BACKOFF_INITIAL: 5\nBACKOFF_MAX: 30\n", encoding="utf-8")

            config = load_runtime_config.__wrapped__(path)

        self.assertEqual(config, RuntimeConfig(backoff_initial=5, backoff_max=30))

    def test_load_runtime_config_retry_settings_are_optional(self) -> None:
        base = "BACKOFF_INITIAL: 5\nBACKOFF_MAX: 30\n"
        cases = {
            "defaults": ("", (1800, 2)),
            "set": ("RETRY_DELAY_SECONDS: 60\nRETRY_LIMIT: 0\n", (60, 0)),
        }
        for name, (extra, expected) in cases.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as tmpdir:
                path = Path(tmpdir) / "scrapper.yaml"
                path.write_text(base + extra, encoding="utf-8")

                config = load_runtime_config.__wrapped__(path)

                self.assertEqual((config.retry_delay_seconds, config.retry_limit), expected)

    def test_load_runtime_config_rejects_negative_retry_settings(self) -> None:
        for key in ("RETRY_DELAY_SECONDS", "RETRY_LIMIT"):
            with self.subTest(key), tempfile.TemporaryDirectory() as tmpdir:
                path = Path(tmpdir) / "scrapper.yaml"
                path.write_text(
                    f"BACKOFF_INITIAL: 5\nBACKOFF_MAX: 30\n{key}: -1\n", encoding="utf-8"
                )

                with self.assertRaisesRegex(ValueError, key):
                    load_runtime_config.__wrapped__(path)

    def test_load_runtime_config_rejects_missing_required_keys(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "scrapper.yaml"
            path.write_text("BACKOFF_INITIAL: 5\n", encoding="utf-8")

            with self.assertRaisesRegex(KeyError, "BACKOFF_MAX"):
                load_runtime_config.__wrapped__(path)

    def test_load_runtime_config_rejects_non_mapping_yaml(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "scrapper.yaml"
            path.write_text("- nope\n", encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "YAML mapping"):
                load_runtime_config.__wrapped__(path)


class MotorConfigTests(unittest.TestCase):
    def test_lookup_class_config_merges_defaults_with_direct_provider_override(self) -> None:
        config = {
            "defaults": {"FETCH_STRATEGY": "aiohttp", "CONCURRENCY_LIMIT": 2},
            "Amazon": {"CONCURRENCY_LIMIT": 1},
        }

        self.assertEqual(
            motor_config.lookup_class_config(config, "Amazon"),
            {"FETCH_STRATEGY": "aiohttp", "CONCURRENCY_LIMIT": 1},
        )

    def test_lookup_class_config_supports_nested_providers_mapping(self) -> None:
        config = {
            "defaults": {"FETCH_STRATEGY": "aiohttp", "CONCURRENCY_LIMIT": 2},
            "providers": {"MercadoLibre": {"FETCH_STRATEGY": "browser"}},
        }

        self.assertEqual(
            motor_config.lookup_class_config(config, "MercadoLibre"),
            {"FETCH_STRATEGY": "browser", "CONCURRENCY_LIMIT": 2},
        )

    def test_get_setting_prefers_subclass_override_before_yaml_config(self) -> None:
        class DummyMotor:
            FETCH_STRATEGY = "browser"

        value = motor_config.get_setting(
            DummyMotor(),
            "FETCH_STRATEGY",
            {"FETCH_STRATEGY": "aiohttp"},
        )

        self.assertEqual(value, "browser")

    def test_get_setting_reports_missing_required_motor_setting(self) -> None:
        with self.assertRaisesRegex(KeyError, "Missing motor setting 'FETCH_STRATEGY'"):
            motor_config.get_setting(SimpleNamespace(), "FETCH_STRATEGY", {})

    def test_apply_motor_config_coerces_all_supported_values(self) -> None:
        config = {
            "defaults": {
                "PAGE_DELAY_RANGE": [0, 0],
                "JOB_DELAY_RANGE": ["1", 2],
                "FRESH_SESSION_PER_PAGE": False,
                "MAX_RATE_LIMIT_RETRIES": "4",
                "RATE_LIMIT_SLEEP_CAP": 90,
                "BLOCKED_BACKOFF_SECONDS": 10,
                "CONCURRENCY_LIMIT": 2,
                "FETCH_STRATEGY": "BROWSER",
                "FETCH_TIMEOUT_SECONDS": 30,
                "BROWSER_WAIT_SELECTOR": "  section.results  ",
                "BROWSER_BLOCK_SELECTORS": [" body.blocked ", "", "url*=gate"],
                "BLOCK_COOLDOWN_SCOPE": " JOB ",
                "BLOCK_COOLDOWN_MAX_SECONDS": "7200",
                "STOP_ON_REPEATED_PAGE": True,
                "STORE_PAUSE_AFTER_BLOCKED_JOBS": "3",
            }
        }
        motor = SimpleNamespace()

        with patch("shared.scraping.motor_config.load_motor_config", return_value=config):
            motor_config.apply_motor_config(motor)

        self.assertEqual(motor.PAGE_DELAY_RANGE, (0.0, 0.0))
        self.assertEqual(motor.JOB_DELAY_RANGE, (1.0, 2.0))
        self.assertEqual(motor.MAX_RATE_LIMIT_RETRIES, 4)
        self.assertEqual(motor.FETCH_STRATEGY, "browser")
        self.assertEqual(motor.BROWSER_WAIT_SELECTOR, "section.results")
        self.assertEqual(motor.BROWSER_BLOCK_SELECTORS, ("body.blocked", "url*=gate"))
        self.assertEqual(motor.BLOCK_COOLDOWN_SCOPE, "job")
        self.assertEqual(motor.BLOCK_COOLDOWN_MAX_SECONDS, 7200)
        self.assertIs(motor.STOP_ON_REPEATED_PAGE, True)
        self.assertEqual(motor.STORE_PAUSE_AFTER_BLOCKED_JOBS, 3)

    def test_shipped_store_pause_is_enabled_only_for_palacio(self) -> None:
        config = motor_config.load_motor_config()
        expected = {"Amazon": 0, "MercadoLibre": 0, "Liverpool": 0, "PalacioDeHierro": 2}

        for class_name, threshold in expected.items():
            with self.subTest(provider=class_name):
                merged = motor_config.lookup_class_config(config, class_name)
                self.assertEqual(merged["STORE_PAUSE_AFTER_BLOCKED_JOBS"], threshold)

    def test_shipped_delays_and_liverpool_concurrency(self) -> None:
        config = motor_config.load_motor_config()
        expected = {
            "Amazon": ([180, 360], [15, 45]),
            "MercadoLibre": ([0, 0], [10, 20]),
            "Liverpool": ([180, 360], [10, 20]),
            "PalacioDeHierro": ([180, 360], [10, 20]),
        }

        for class_name, delays in expected.items():
            with self.subTest(provider=class_name):
                merged = motor_config.lookup_class_config(config, class_name)
                self.assertEqual((merged["JOB_DELAY_RANGE"], merged["PAGE_DELAY_RANGE"]), delays)
        liverpool = motor_config.lookup_class_config(config, "Liverpool")
        self.assertEqual(liverpool["CONCURRENCY_LIMIT"], 1)

    def test_cooldown_scope_rejects_unknown_values(self) -> None:
        for value in ("provider", "", None, 0):
            with self.subTest(value=value):
                with self.assertRaisesRegex(ValueError, "BLOCK_COOLDOWN_SCOPE"):
                    motor_config.coerce_cooldown_scope(value)

    def test_shipped_cooldown_settings_scope_palacio_per_job(self) -> None:
        config = motor_config.load_motor_config()
        expected = {
            "Amazon": ("store", False),
            "MercadoLibre": ("store", False),
            "Liverpool": ("store", False),
            "PalacioDeHierro": ("job", True),
        }

        for class_name, (scope, stop_on_repeat) in expected.items():
            with self.subTest(provider=class_name):
                merged = motor_config.lookup_class_config(config, class_name)
                self.assertEqual(merged["BLOCK_COOLDOWN_SCOPE"], scope)
                self.assertEqual(merged["BLOCK_COOLDOWN_MAX_SECONDS"], 21600)
                self.assertIs(merged["STOP_ON_REPEATED_PAGE"], stop_on_repeat)

    def test_shipped_palacio_block_selectors(self) -> None:
        merged = motor_config.lookup_class_config(
            motor_config.load_motor_config(), "PalacioDeHierro"
        )

        self.assertEqual(
            merged["BROWSER_BLOCK_SELECTORS"],
            ["url*=__cf_chl_", "body:has-text('Verificación de seguridad en curso')"],
        )

    def test_coercers_reject_invalid_values(self) -> None:
        invalid_calls = [
            lambda: motor_config.coerce_bool("true"),
            lambda: motor_config.coerce_int(True),
            lambda: motor_config.coerce_page_delay([1]),
            lambda: motor_config.coerce_fetch_strategy("spaceship"),
            lambda: motor_config.coerce_optional_str(123),
            lambda: motor_config.coerce_string_tuple(123),
        ]

        for call in invalid_calls:
            with self.subTest(call=call):
                with self.assertRaises(ValueError):
                    call()


def load_scheduling(text: str):
    with tempfile.TemporaryDirectory() as tmpdir:
        path = Path(tmpdir) / "scheduling.yaml"
        path.write_text(text, encoding="utf-8")
        return load_scheduling_defaults.__wrapped__(path)


class SchedulingConfigTests(unittest.TestCase):
    HEADER = "timezone: America/Mexico_City\ndefault_interval_seconds: 400\n"

    def test_shipped_check_times(self) -> None:
        defaults = load_scheduling_defaults()
        expected = {
            "az": ["00:30", "09:30", "12:00", "14:30", "17:30", "20:30"],
            "ml": ["10:00", "14:00", "18:00", "22:00"],
            "lv": ["09:30", "15:00", "20:30"],
            "ph": ["10:30", "20:30"],
        }

        for store, labels in expected.items():
            with self.subTest(store):
                times = defaults.check_times_for(store)
                assert times is not None
                self.assertEqual((times.labels, times.timezone), (labels, "America/Mexico_City"))
        self.assertEqual(defaults.default_interval_seconds, 400)

    def test_a_number_stays_an_interval(self) -> None:
        defaults = load_scheduling("default_interval_seconds: 400\nstores:\n  ml: 300\n")

        self.assertEqual(defaults.for_store("ml"), 300)
        self.assertIsNone(defaults.check_times_for("ml"))
        self.assertIsNone(defaults.check_times_for("unknown"))

    def test_a_list_is_sorted_and_deduplicated(self) -> None:
        defaults = load_scheduling(
            self.HEADER + 'stores:\n  PH: ["20:30", "10:30", "20:30", "00:00"]\n'
        )

        times = defaults.check_times_for("ph")
        assert times is not None
        self.assertEqual(times.labels, ["00:00", "10:30", "20:30"])
        self.assertEqual(times.timezone, "America/Mexico_City")
        self.assertEqual(defaults.for_store("ph"), 86400 / 3)

    def test_invalid_check_times_fail_naming_the_file_and_store(self) -> None:
        cases = {
            "empty list": ("[]", "empty"),
            "unquoted time": ("[10:30]", "quote it"),
            "number item": ("[600]", "quote it"),
            "out of range": ('["24:00"]', "HH:MM"),
            "bad minutes": ('["10:60"]', "HH:MM"),
            "one digit hour": ('["9:30"]', "HH:MM"),
            "not a time": ('["noon"]', "HH:MM"),
            "time without a list": ('"10:30"', "list"),
            "nothing": ("", "list"),
            "zero seconds": ("0", "positive"),
            "negative seconds": ("-60", "positive"),
            "boolean": ("true", "positive"),
        }
        for name, (value, message) in cases.items():
            with self.subTest(name):
                with self.assertRaisesRegex(ValueError, message) as raised:
                    load_scheduling(self.HEADER + f"stores:\n  ph: {value}\n")
                self.assertIn("scheduling.yaml", str(raised.exception))
                self.assertIn("'ph'", str(raised.exception))

    def test_the_timezone_is_exposed(self) -> None:
        self.assertEqual(load_scheduling(self.HEADER).timezone, "America/Mexico_City")
        self.assertIsNone(load_scheduling("default_interval_seconds: 400\n").timezone)

    def test_non_finite_store_intervals_are_rejected(self) -> None:
        for value in (".nan", ".inf"):
            with self.subTest(value):
                with self.assertRaisesRegex(ValueError, "positive"):
                    load_scheduling(self.HEADER + f"stores:\n  ph: {value}\n")

    def test_a_list_requires_a_known_timezone(self) -> None:
        for name, zone in (("missing", ""), ("unknown", "timezone: Mars/Olympus\n")):
            with self.subTest(name):
                with self.assertRaisesRegex(ValueError, "timezone") as raised:
                    load_scheduling(
                        zone + 'default_interval_seconds: 400\nstores:\n  ph: ["10:30"]\n'
                    )
                self.assertIn("scheduling.yaml", str(raised.exception))
                self.assertIn("'ph'", str(raised.exception))
