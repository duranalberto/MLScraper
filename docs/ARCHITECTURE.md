# Architecture

MLScraper is a scheduled scraper service wrapped by a FastAPI application with
a hybrid in-memory + relational persistence layer (MySQL/MariaDB or SQLite), an asynchronous queue-backed
observer notification system, and an HTTP + WebSocket API for the website
(stores, jobs/searches, articles, and a live per-job feed).

## Runtime Flow

1. `app.py` creates the FastAPI app (or runs the `preview-url` CLI subcommand)
   and mounts the stores/jobs/articles API routers (`scraper/api/routers/`),
   then the built web UI from `frontend/dist/` when that folder exists.
2. The FastAPI lifespan hook starts `Scrapper.run()` as a background task.
3. `Scrapper` loads configured motors from `config/jobs.yaml`.
4. Each store/provider (`az`, `lv`, `ml`, `ph`) hydrates a shared in-memory
   `ProviderCatalog` Identity Map from the database (`utils/db/`) and attaches
   canonical `Article` references into each `Motor`'s search streams.
5. Each provider runs one scheduler loop that polls every job, but only
   scrapes the jobs that are actually due. The schedule comes from
   `SettingsResolver` — the system -> store -> job override hierarchy described
   in [CONFIGURATION.md](CONFIGURATION.md#scheduling-and-notification-overrides)
   — and is either a store's daily check times or an interval, so jobs on the
   same provider can run on different schedules. Next runs are recomputed on
   every tick. A job's `jobs.yaml` `importance`/`overrides` are parsed by the
   loader, its delays are applied to the motor by the registry, and `Scrapper`
   registers its rule with `SettingsResolver`, which keeps the schedule at or
   above the store's floor. Last attempts and their results are restored from the database at
   startup, so a restart does not re-scrape. Due jobs without a rule start before
   those with one, each group least recently
   attempted first (ties keep config order), spaced by `JOB_DELAY_RANGE`. A
   failed check-time run is retried a bounded number of times. A job under a
   cooldown is not due before it ends, and a store pause holds every job of that
   store. A failing job is logged and waits for its own next run without
   affecting its siblings; the `config/scrapper.yaml` backoff applies only when
   the provider loop itself fails.
6. Each `Motor` first checks `block_cooldowns` (the store row, plus its own row
   when job-scoped) and skips
   the cycle while a cooldown is active. Because the check happens after the
   concurrency slot is acquired, it covers queued sibling jobs and restarts;
   every motor also re-checks the store row after each page delay. A job-scoped
   motor may create that row (see
   [OPERATIONS.md](OPERATIONS.md#block-cooldowns)). Otherwise the
   `Motor` fetches pages (`aiohttp` or Playwright `browser`), parses pages
   via its `PageScrapeStrategy`, synchronizes discoveries/updates through
   `ProviderCatalog` (First-Writer-Wins & Compare-And-Swap), reconciles missing
   items in $O(N + M)$ in-memory set operations, flushes cycle state and
   `scrape_runs` telemetry to the database, and reports each new/updated article back
   to `Scrapper._broadcast`.
7. `Scrapper._broadcast` fans every event out to two independent consumers:
   `NotificationDispatcher` (which resolves the applicable notification rule
   via `SettingsResolver`, deduplicates/logs in `notification_events`, and
   fans actionable alerts out to registered `NotificationObserver`s such as
   `TelegramObserver`) and `JobStreamHub` (`scraper/api/websocket.py`), which
   pushes the raw event to every WebSocket subscribed to that job's
   `/api/jobs/{search_id}/stream`, unconditionally — the live feed always
   shows everything, regardless of notification rules.

`GET /health` returns the service status plus per-provider cycle and queue
details. It returns `503` while the scraper is still starting. The
stores/jobs/articles endpoints are documented in [API.md](API.md).

## Core Modules

- `app.py`: FastAPI entrypoint, `/health` endpoint, `preview-url` CLI
  subcommand, and the mounted API routers.
- `scraper/runtime/orchestrator.py`: scraper orchestrator running a per-job
  scheduler tick per provider and managing `NotificationDispatcher` +
  `JobStreamHub`; delegates concurrency and health tracking to
  `ProviderConcurrencyLimiter` and `ProviderHealthTracker`.
- `scraper/runtime/concurrency.py`: `ProviderConcurrencyLimiter` — owns each
  provider's semaphore, configured limit, and active/queued job counts.
- `scraper/runtime/health.py`: `ProviderHealthTracker` — owns per-provider
  cycle status and the `GET /health` snapshot.
- `scraper/runtime/notifications.py`: `NotificationDispatcher` (`asyncio.Queue`
  producer-consumer), `NotificationObserver` protocol, and the
  `SettingsResolver`-driven `evaluate_notification_event`.
- `scraper/runtime/telegram_notifications.py`: `TelegramObserver` and
  `TelegramNotifier`.
- `scraper/runtime/config.py`: loader for the scheduler backoff and retry values in
  `config/scrapper.yaml`.
- `scraper/runtime/url_preview.py`: provider previewer registry behind the
  `preview-url` subcommand.
- `scraper/jobs/`: YAML job loading and enum coercion (`loader.py`), job-to-motor
  factories (`factories.py`), and motor assembly (`registry.py`,
  `generator.py`).
- `shared/settings/resolver.py`: `SettingsResolver`, the system -> store -> job
  override hierarchy for scheduling and notification rules.
- `shared/config/scheduling.py`, `shared/config/notifications.py`: YAML
  loaders for the system-level defaults (`config/scheduling.yaml`,
  `config/notifications.yaml`).
- `shared/stores.py`: canonical store key -> display name registry.
- `scraper/api/`: HTTP + WebSocket API (`routers/stores.py`, `routers/jobs.py`,
  `routers/articles.py`, `schemas.py`, `deps.py`) and `websocket.py`'s
  `JobStreamHub` live-feed fan-out.
- `shared/scraping/motor.py`: shared motor base coordinating fetchers,
  `PageScrapeStrategy`, `ProviderCatalog`, `ArticleLifecycle`, and
  `ArticleRepository`.
- `shared/scraping/page_strategy.py`: `PageScrapeStrategy` protocol and
  `PageScrapeResult`.
- `shared/scraping/fetchers.py`: `aiohttp` and Playwright browser fetch
  strategies with an Open/Closed fetcher registry.
- `shared/articles/article.py`: `Article` model with automatic price watermarks
  (`initial_price`, `lowest_price`, `highest_price`) and history management.
- `shared/articles/catalog.py`: per-store `ProviderCatalog` Identity Map and
  Compare-And-Swap synchronization; delegates per-article locking to
  `shared/articles/locks.py`'s `ArticleLockRegistry` and the Strict Status
  Dominance calculation to `shared/articles/dominance.py`'s
  `compute_dominant_status`.
- `shared/articles/lifecycle.py`: `ArticleLifecycle` state machine.
- `shared/articles/repository.py`: `ArticleRepository` supporting relational
  catalog persistence.
- `utils/db/`: MySQL / SQLite relational persistence backends, split by
  responsibility across `schema.py`, `models.py`, `dialect.py`,
  `relational_backend.py`, `mysql_backend.py`, `sqlite_backend.py`, and
  `registry.py`. `relational_backend.py`'s `RelationalPersistenceBackend`
  implements every `PersistenceBackend` method once, parameterized by a
  small `SqlDialect` (`dialect.py`); `MySQLPersistenceBackend` and
  `SQLitePersistenceBackend` each add only their connection handling,
  `ensure_schema` DDL, and `upsert_search` (the one method that can't be
  shared — see that module's docstring for why). See
  [DATA_MODEL.md](DATA_MODEL.md) for the schema.

- `utils/og_image.py`: resolves the article preview images served by
  `/api/articles/{article_id}/preview`.
- `utils/spa_static.py`: serves the web UI with an `index.html` fallback for
  client-side routes.
- `utils/telegram.py`, `utils/headers.py`: Telegram client and browser-like
  request headers.

## Fetching

Motors use `FETCH_STRATEGY` from `config/motors.yaml`:

- `aiohttp` is the default lightweight HTTP fetcher.
- `browser` uses Playwright Chromium for pages that need browser rendering or
  selector-based readiness checks.

Browser mode can mark a motor as blocked when configured selectors or URL
fragments indicate a gate, timeout, or anti-bot page. A navigation response with
`cf-mitigated: challenge` or status 429/503 is reported immediately, without
waiting for page selectors. Challenges are never solved or waited out:
challenges and rate limits start a persisted, escalating cooldown (see
[OPERATIONS.md](OPERATIONS.md#block-cooldowns)).

## Provider Boundaries

Each provider owns its URL construction, `PageScrapeStrategy` implementation,
enums/options, selectors, and provider-specific fallbacks inside `provider/<name>/`:

- `az`: Amazon (`provider/amazon/`)
- `ml`: Mercado Libre (`provider/mercado_libre/`)
- `lv`: Liverpool (`provider/liverpool/`)
- `ph`: Palacio de Hierro (`provider/palacio_de_hierro/`)

Shared contracts used by both provider implementations and scraper
orchestration live in `shared/`. `shared/` must not import from `provider/` or
`scraper/`.
