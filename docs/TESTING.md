# Testing

MLScraper uses the standard library `unittest` runner. Tests are offline by
default: `tests/__init__.py` pins persistence to a throwaway in-memory SQLite
database, overriding the Dev Container's `DB_*` settings, so the suite never
reaches the real MariaDB database. It also refuses connections beyond the
machine from Python, so a test that forgets to fake a store cannot contact it. A
real Playwright browser is a separate process and is not covered; fake it.
`tests/test_isolation.py` guards both.

Run the commands below in a Dev Container terminal, or prefix each one with
`docker compose exec -T workspace` from the host.

Run the suite:

```bash
python -m unittest discover -v
```

Developer checks:

```bash
pyright
ruff check .
black --check .
```

## Test Library Layout

- `tests/test_isolation.py` verifies that the persistence fallback stays in memory.
- `tests/test_api.py` covers the stores, jobs, and articles endpoints and the
  WebSocket route.
- `tests/test_articles.py` covers `Article`, history, status history, streams,
  and lifecycle transitions.
- `tests/test_config.py` covers runtime and motor configuration parsing,
  coercion, defaults, and provider override precedence.
- `tests/test_fetchers.py` covers HTTP/browser fetch retry, rate-limit, timeout,
  blocked-page, and selector behavior with fakes.
- `tests/test_job_stream_hub.py` covers the live-feed WebSocket hub.
- `tests/test_jobs.py` covers job YAML loading, enum coercion, factory
  behavior, slugging, and provider storage path generation.
- `tests/test_motor_flow.py` covers shared `Motor` scrape flow, incomplete-page
  safeguards, missing-item reconciliation, blocked cooldowns, and broadcast
  payloads.
- `tests/test_notifications.py` covers notification routing, price parsing, and
  price-drop threshold behavior.
- `tests/test_job_rules.py` covers importance levels and job overrides: the
  floor comparison, dividing a store schedule and parsing.
- `tests/test_job_rules_integration.py` covers them from a temporary `jobs.yaml`
  through to the simulated clock.
- `tests/test_check_times.py` covers check-time calculation and the scheduler:
  restarts, retries, store pauses and clock changes.
- `tests/test_check_times_simulation.py` and `tests/test_cooldown_simulation.py`
  run the real scheduler over several simulated days.
- `tests/test_db_persistence.py` covers the relational persistence contract:
  Compare-And-Swap semantics, cross-search Identity Map rules, and the MySQL
  backend's SQL.
- `tests/test_og_image.py` covers the article preview-image resolver.
- `tests/test_provider_parsers.py` covers provider parser and URL edge cases.
- `tests/test_settings_resolver.py` covers the system -> store -> job override
  hierarchy.
- `tests/test_spa_static.py` covers SPA fallback serving and `HOST` / `PORT`
  parsing.
- `tests/test_threading_and_providers.py` is the existing regression suite for
  package boundaries, provider scheduling, core parser fixtures, and historical
  behavior that has not yet been split into narrower modules.
- `tests/test_url_preview.py` covers the `preview-url` command's URL resolution.

The web UI has its own Vitest and Playwright tests; see
[frontend/README.md](../frontend/README.md#checks).

`tests/helpers.py` contains test-only utilities, notably
`empty_article_storage()`, which gives a real `Motor` construction a fresh,
empty in-memory SQLite backend (a database is mandatory — see
`utils/db/registry.py`). Keep helpers small and only add them when two or
more modules need the same fake or fixture.

## Practices

- Prefer pure parser/config/lifecycle tests before orchestration tests.
- Use `tests.helpers.empty_article_storage()` when a test constructs a real
  provider `Motor` and doesn't care which (empty) backend it gets.
- Patch sleeps in retry and scheduler tests so the suite stays fast.
- Do not start Playwright or make live network requests from unit tests.
- Keep provider HTML fixtures small and focused on the contract under test.
- Add or update parser tests whenever provider selectors, URL rules, or item
  fields change.
