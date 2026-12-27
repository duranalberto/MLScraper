"""
scraper/jobs/loader.py

YAML Job Catalogue Loader
─────────────────────────
Loads scraping job entries from a YAML file and coerces provider-specific
string values (category, seller, and provider page names) into their proper
enum types using a per-provider field-coercer lookup.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable

import yaml

from provider.amazon.options import Brand as AmazonBrand
from provider.amazon.options import Seller as AmazonSeller
from provider.liverpool.options import Page as LiverpoolPage
from provider.liverpool.options import resolve_page
from provider.mercado_libre.options import Category as MercadoLibreCategory
from provider.mercado_libre.options import Seller as MercadoLibreSeller
from provider.mercado_libre.options import State as MercadoLibreState
from provider.palacio_de_hierro.options import Page as PalacioPage
from provider.palacio_de_hierro.options import resolve_page as resolve_palacio_page
from shared.config.job_rules import parse_job_rule
from shared.config.scheduling import load_scheduling_defaults

logger = logging.getLogger(__name__)

_REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_PATH = _REPO_ROOT / "config" / "jobs.yaml"

ProviderFieldCoercer = Callable[[dict, dict], dict | None]


def _coerce_enum(raw: str, entry: dict, enum_type, field_name: str):
    """Convert a YAML string to a provider enum member, or return None on error."""
    try:
        return enum_type[raw]
    except KeyError:
        valid = [m.name for m in enum_type]
        logger.warning(
            "Unknown %s %r in entry %r. Valid values: %s",
            field_name,
            raw,
            entry,
            valid,
        )
        return None


def _coerce_liverpool_page(raw: str, entry: dict, field_name: str) -> LiverpoolPage | None:
    """Convert a Liverpool page string to a Page enum member, or return None."""
    try:
        return resolve_page(raw)
    except ValueError as exc:
        logger.warning(
            "Unknown %s %r in entry %r. %s",
            field_name,
            raw,
            entry,
            exc,
        )
        return None


def _coerce_palacio_page(raw: str, entry: dict, field_name: str) -> PalacioPage | None:
    """Convert a Palacio page string to a Page enum member, or return None."""
    try:
        return resolve_palacio_page(raw)
    except ValueError as exc:
        logger.warning(
            "Unknown %s %r in entry %r. %s",
            field_name,
            raw,
            entry,
            exc,
        )
        return None


def _coerce_palacio_brands(raw: Any, entry: dict) -> str | list[str] | None:
    """Validate Palacio brand filters without choosing URL path semantics."""
    if isinstance(raw, str):
        value = raw.strip()
        if value:
            return value
    elif isinstance(raw, list):
        values = [value.strip() for value in raw if isinstance(value, str)]
        if len(values) == len(raw) and values and all(values):
            return values

    logger.warning(
        "Palacio entry %r has invalid 'brands'; use one brand string or a non-empty list "
        "of brand strings.",
        entry,
    )
    return None


def _coerce_liverpool_talla(raw: Any, entry: dict) -> str | list[str] | None:
    """Validate Liverpool talla filters as one string or a non-empty list."""
    if isinstance(raw, str):
        value = raw.strip()
        if value:
            return value
    elif isinstance(raw, list):
        values = [value.strip() for value in raw if isinstance(value, str)]
        if len(values) == len(raw) and values and all(values):
            return values

    logger.warning(
        "Liverpool entry %r has invalid 'talla'; use one talla string or a non-empty list "
        "of talla strings.",
        entry,
    )
    return None


def _coerce_ml_fields(clean: dict, entry: dict) -> dict | None:
    if "category" in clean:
        coerced = _coerce_enum(str(clean["category"]), entry, MercadoLibreCategory, "category")
        if coerced is None:
            return None
        clean["category"] = coerced

    if "state" in clean:
        state = _coerce_enum(str(clean["state"]), entry, MercadoLibreState, "state")
        if state is None:
            return None
        clean["state"] = state

    if "seller" in clean:
        seller = _coerce_enum(str(clean["seller"]), entry, MercadoLibreSeller, "seller")
        if seller is None:
            return None
        clean["seller"] = seller

    return clean


def _coerce_az_fields(clean: dict, entry: dict) -> dict | None:
    if "brand" in clean:
        brand = _coerce_enum(str(clean["brand"]), entry, AmazonBrand, "brand")
        if brand is None:
            return None
        clean["brand"] = brand

    if "seller" in clean:
        seller = _coerce_enum(str(clean["seller"]), entry, AmazonSeller, "seller")
        if seller is None:
            return None
        clean["seller"] = seller

    return clean


def _coerce_lv_fields(clean: dict, entry: dict) -> dict | None:
    page_value = None
    if "page" in clean:
        page_value = _coerce_liverpool_page(str(clean["page"]), entry, "page")
        if page_value is None:
            return None
        clean["page"] = page_value

    if "category" in clean:
        category_value = _coerce_liverpool_page(str(clean["category"]), entry, "category")
        if category_value is None:
            return None
        if page_value is not None and page_value != category_value:
            logger.warning(
                "Liverpool entry %r has conflicting 'page' and legacy 'category' values.",
                entry,
            )
            return None
        clean["page"] = category_value
        clean.pop("category", None)

    if "talla" in clean:
        talla = _coerce_liverpool_talla(clean["talla"], entry)
        if talla is None:
            return None
        clean["talla"] = talla

    if "seller" in clean:
        clean.pop("seller")
        logger.warning(
            "Liverpool job %r includes unsupported 'seller'; generated Liverpool URLs "
            "always filter to Liverpool seller. Use explicit 'url' for custom sellers.",
            clean["job_id"],
        )

    return clean


def _coerce_ph_fields(clean: dict, entry: dict) -> dict | None:
    if "page" in clean:
        page_value = _coerce_palacio_page(str(clean["page"]), entry, "page")
        if page_value is None:
            return None
        clean["page"] = page_value

    if "brands" in clean:
        brands = _coerce_palacio_brands(clean["brands"], entry)
        if brands is None:
            return None
        clean["brands"] = brands

    return clean


_PROVIDER_FIELD_COERCERS: dict[str, ProviderFieldCoercer] = {
    "ml": _coerce_ml_fields,
    "az": _coerce_az_fields,
    "lv": _coerce_lv_fields,
    "ph": _coerce_ph_fields,
}


def _coerce_provider_fields(clean: dict, entry: dict) -> dict | None:
    """Coerce provider-owned YAML fields using the provider's field coercer."""
    provider = clean["provider"]
    coercer = _PROVIDER_FIELD_COERCERS.get(provider)
    if coercer is None:
        return clean
    return coercer(clean, entry)


def _validate_and_coerce(entry: Any, index: int) -> dict | None:
    """
    Validate a single raw YAML entry and coerce enum strings.
    Returns a clean dict ready for the registry, or None if the entry is invalid.
    """
    if not isinstance(entry, dict):
        logger.warning("Job #%d is not a mapping — skipped: %r", index, entry)
        return None

    provider = entry.get("provider")
    if not provider or not isinstance(provider, str):
        logger.warning("Job #%d is missing a valid 'provider' key — skipped: %r", index, entry)
        return None

    if "search_term" in entry:
        logger.warning(
            "Job #%d (provider=%r) uses legacy 'search_term'; replace it with 'job_id' — skipped.",
            index,
            provider,
        )
        return None

    job_id = entry.get("job_id")
    if not job_id or not str(job_id).strip():
        logger.warning(
            "Job #%d (provider=%r) is missing a non-blank 'job_id' — skipped.",
            index,
            provider,
        )
        return None

    clean: dict = dict(entry)

    # Normalise job_id to str (YAML may parse numeric-looking values as int).
    clean["job_id"] = str(job_id).strip()

    # Explicit non-blank URLs bypass provider option coercion and validation.
    raw_url = clean.get("url")
    explicit_url = str(raw_url).strip() if raw_url is not None else ""
    if explicit_url:
        clean["url"] = explicit_url
        return clean

    return _coerce_provider_fields(clean, entry)


def _attach_job_rule(clean: dict, levels: Any) -> dict:
    """Replace ``importance`` and ``overrides`` with the parsed ``job_rule``."""
    where = f"Job {clean['job_id']!r} (store {clean['provider']!r})"
    # ``job_rule`` is built here; a user-written one must not pass as a rule.
    if "job_rule" in clean:
        del clean["job_rule"]
        logger.warning("%s: unknown key 'job_rule'; it is ignored.", where)

    keys = {key: clean.pop(key) for key in ("importance", "overrides") if key in clean}
    if any(value is not None for value in keys.values()):
        rule = parse_job_rule(keys, levels, load_scheduling_defaults().timezone, where)
        if rule is not None:
            clean["job_rule"] = rule
    return clean


def _validate_unique_job_ids(entries: list[dict]) -> None:
    """Require each provider-local job identifier to map to one job."""
    seen: set[tuple[str, str]] = set()
    duplicates: set[tuple[str, str]] = set()

    for entry in entries:
        key = (entry["provider"], entry["job_id"])
        if key in seen:
            duplicates.add(key)
        seen.add(key)

    if duplicates:
        values = ", ".join(
            f"(provider={provider!r}, job_id={job_id!r})" for provider, job_id in sorted(duplicates)
        )
        raise ValueError(
            "Duplicate job_id values within the same provider are not allowed: " f"{values}."
        )


def load_jobs(config_path: Path | str = DEFAULT_CONFIG_PATH) -> list[dict]:
    """
    Load and validate scraping job entries from a YAML file.

    The optional ``importance`` and ``overrides`` keys of an entry become its
    ``job_rule``, using the top-level ``importance_levels`` mapping.

    Parameters
    ----------
    config_path:
        Path to the YAML file (default: ``config/jobs.yaml``).

    Returns
    -------
    list[dict]
        A list of validated, coerced entry dicts ready to pass to the registry.

    Raises
    ------
    FileNotFoundError
        If *config_path* does not exist.
    ValueError
        If the YAML document is structurally invalid (no `jobs` list).
    yaml.YAMLError
        If the file cannot be parsed as valid YAML.
    """
    path = Path(config_path)

    if not path.exists():
        raise FileNotFoundError(
            f"Jobs config file not found: '{path.resolve()}'. "
            "Create the file or pass a different path to load_jobs()."
        )

    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise yaml.YAMLError(f"Failed to parse YAML from '{path}': {exc}") from exc

    if raw is None:
        logger.warning("'%s' is empty — no jobs loaded.", path)
        return []

    if not isinstance(raw, dict) or "jobs" not in raw:
        raise ValueError(
            f"'{path}' must contain a top-level 'jobs' key with a list of job entries."
        )

    jobs_raw = raw["jobs"]

    if jobs_raw is None:
        logger.warning("'jobs' key in '%s' is empty — no jobs loaded.", path)
        return []

    if not isinstance(jobs_raw, list):
        raise ValueError(f"'jobs' in '{path}' must be a list, got {type(jobs_raw).__name__}.")

    entries: list[dict] = []
    for index, raw_entry in enumerate(jobs_raw, start=1):
        clean = _validate_and_coerce(raw_entry, index)
        if clean is not None:
            entries.append(_attach_job_rule(clean, raw.get("importance_levels")))

    _validate_unique_job_ids(entries)

    loaded = len(entries)
    skipped = len(jobs_raw) - loaded
    logger.info(
        "Loaded %d job(s) from '%s'%s.",
        loaded,
        path,
        f" ({skipped} skipped due to errors)" if skipped else "",
    )

    return entries
