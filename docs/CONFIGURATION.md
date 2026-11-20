# Configuration

Runtime configuration lives in `config/`. Secrets are optional and stay out of
Git.

## `config/jobs.yaml`

Defines the active scraping catalogue under a top-level `jobs` list.

Every job requires:

- `provider`: one of `ml`, `az`, `lv`, or `ph`.
- `job_id`: stable provider-local job identifier used for runtime labelling and
  storage naming. Keep the value stable to keep the same data source.

All provider factories must support these shared job parameters:

- `job_id`: required stable identity.
- `url`: optional explicit URL bypass.
- `query`: optional human-readable search text adapted by each provider.

When a non-blank `url` is present, it is the only authoritative route input.
Provider-specific generated option fields are ignored for URL generation even if
those option values are invalid or unsupported.

`job_id` must be unique within each provider. The same value can be reused by
different providers, such as one `Apple` job for Liverpool and one for Palacio,
but a provider cannot define two `Apple` jobs.

Provider-specific fields:

- Mercado Libre (`ml`): optional `url`, optional global or seller-scoped
  `query`, optional known `seller`, optional documented `category`, and optional
  `state` (`nuevo` or `usado`). Generated global searches require `query`.
  Known seller jobs can list all products, add a query,
  or use documented category routes. Store `state` filters require a category
  route in generated jobs; use explicit `url` for unmodeled Mercado Libre
  routes.
- Amazon (`az`): optional `url`, optional search `query`, optional known
  `seller`, and optional documented singular `brand`. Generated search text
  comes from `query`; refinement-only jobs can omit it when `seller` or `brand`
  already form the URL. Explicit `url` is used unchanged for unmodeled
  refinements or copied browser URLs.
- Liverpool (`lv`): optional `url`, optional `query`, optional Liverpool
  `page`, and optional seeded `talla` filters for `zapatos_hombre`. Generated URLs
  resolve Liverpool's seller filter at job creation.
  Page + query jobs use the root `N-` token route so Liverpool preserves both
  seller and page refinements.
  `talla` currently supports seeded `zapatos_hombre` combinations only and rejects
  unsupported values/combinations.
  Legacy `category` is accepted as an alias for `page`. Explicit `url` is the
  only bypass and is used unchanged, including custom sellers or unmodeled
  filter combinations.
- Palacio de Hierro (`ph`): optional `url`, optional global search `query`,
  optional Palacio `page`, and optional page-scoped `brands`. Generated global
  searches require `query`. Generated brand filters require a page route.
  Explicit `url` is used unchanged for unmodeled route or filter combinations.

Use `config/jobs.yaml.example` as a safe starting template.
See [Amazon](AMAZON.md) for the initial seller/Marca catalogue and URL rules.
See [Mercado Libre](MERCADO_LIBRE.md) for the initial seller/category catalogue
and URL rules.
See [Liverpool](LIVERPOOL.md) for the page catalogue and URL validation notes.
See [Palacio de Hierro](PALACIO_DE_HIERRO.md) for generated page and search URL
rules.

On-demand URL preview:

```bash
python app.py preview-url --provider lv --job-id "PlayStation"
```

This resolves and prints exactly one final job URL from `config/jobs.yaml`
without starting the FastAPI service or scraper loops.

## `config/motors.yaml`

Controls motor-level scraping policy. `defaults` apply to all providers unless
a provider class overrides them.

Important keys:

- `PAGE_DELAY_RANGE`: minimum and maximum delay between paginated pages.
- `FRESH_SESSION_PER_PAGE`: whether each page gets a new HTTP session.
- `MAX_RATE_LIMIT_RETRIES`: retry limit for rate-limit responses.
- `RATE_LIMIT_SLEEP_CAP`: maximum retry sleep from rate-limit handling.
- `BLOCKED_BACKOFF_SECONDS`: cooldown after a block or gate.
- `CONCURRENCY_LIMIT`: provider-level concurrent job limit.
- `FETCH_STRATEGY`: `aiohttp` or `browser`.
- `FETCH_TIMEOUT_SECONDS`: fetch timeout in seconds.
- `BROWSER_WAIT_SELECTOR`: selector that indicates a browser page is ready.
- `BROWSER_BLOCK_SELECTORS`: selectors or `url*=` fragments that indicate a
  blocked browser page.

Provider-specific sections use class names such as `Amazon`, `MercadoLibre`,
`Liverpool`, and `PalacioDeHierro`.

## `config/scrapper.yaml`

Controls scheduler-level backoff policy:

- `BACKOFF_INITIAL`: first scheduler backoff after a provider loop error.
- `BACKOFF_MAX`: maximum scheduler backoff after repeated provider loop errors.

Provider concurrency is configured with `CONCURRENCY_LIMIT` in
`config/motors.yaml`. Per-job **scheduling frequency** (how often a search
runs) is a separate concern, covered in
[Scheduling and notification overrides](#scheduling-and-notification-overrides)
below.

## Scheduling and notification overrides

Two settings can be customized per **system** (factory default), per
**store**, and per **job** (search), with the more specific level winning:
job override > store override > system default.

- **Scheduling frequency**: how often a job's search re-runs.
- **Notification rules**: whether a `new_item` or `price_drop` event pushes a
  message to a channel (e.g. Telegram), and under what condition.

System defaults are read once at startup from two new YAML files and are
meant to be edited by whoever operates the service, then deployed/restarted
like any other config file:

- `config/scheduling.yaml`: `default_interval_seconds` plus an optional
  per-store `stores:` map (seconds). See `shared/config/scheduling.py`.
- `config/notifications.yaml`: one rule per event type (`new_item`,
  `price_drop`), each with a `mode` (`off` | `always` | `threshold`) and, for
  `threshold`, a `threshold_percent`. See `shared/config/notifications.py`.

Store- and job-level **overrides** are *not* in YAML — they live in the
database (`stores`, `searches.schedule_interval_seconds`,
`store_notification_rules`, `job_notification_rules`; see
[DATA_MODEL.md](DATA_MODEL.md)) because the website's settings panels read
and write them live, and a database is the safe place for concurrent writes
that must persist across restarts. This is why every endpoint below
`/health` requires a database persistence backend — see [API.md](API.md).

The backend is selected by environment variables read in
`utils/db.py::DatabaseConfig.from_env()`: `PERSISTENCE_BACKEND`
(`auto` | `mysql` | `sqlite` | `none`, default `auto`), and for MySQL
`DB_HOST`, `DB_PORT`, `DB_USER`, `DB_PASSWORD`, `DB_NAME`; for `sqlite`,
`SQLITE_DB_PATH` (default `:memory:`). `auto` uses MySQL when reachable,
otherwise falls back to the legacy per-job JSON files under `DATA_PATH` —
in that fallback mode the override hierarchy still works for the
*scheduler* (system/store/job resolution degrades gracefully to system
defaults with no store/job rows to read), but the new API endpoints need an
actual database to query, so they return `503` until one is configured.

All three levels are resolved by `shared/settings/resolver.py::SettingsResolver`,
which both the scheduler (`scraper/runtime/orchestrator.py`) and the API read
from. Any write to a store/job override must call
`SettingsResolver.invalidate_store`/`invalidate_job` afterwards (the API
routers already do this) so the in-process cache picks up the new value.

"Silent" notifications (e.g. a job that should show new items on the website
but never ping Telegram) are simply `mode: off` for that job's `new_item`
rule — the live WebSocket feed (`/api/jobs/{search_id}/stream`) always shows
every scrape result regardless of notification rules; `mode` only controls
whether a channel message is sent.

## Telegram

Telegram notifications are optional. To enable them:

```bash
cp config/telegram.yaml.example config/telegram.yaml
```

Then fill in:

- `api_token`: bot token from BotFather.
- `chat_id`: destination chat ID.

`config/telegram.yaml` is ignored by Git and must not be committed.

When the file is missing or blank, the app logs a warning and notifications are
disabled without crashing the service.

`api_token` and the default `chat_id` are the one global secret/destination
and are never exposed through the API. A store or job notification rule can
still route to a *different* chat by setting `channel_config: {"chat_id":
"..."}` on that rule (see `PATCH /api/stores/{store_key}/settings` and
`PATCH /api/jobs/{search_id}/settings` in [API.md](API.md)) — the same bot
token is reused to send to that chat.

## Data Path

`utils/file_manager.py` reads `DATA_PATH` from the environment. If it is not set,
the app uses `./data`. Set `DATA_PATH` to point runtime JSON storage at another
directory. Storage paths must stay relative to `DATA_PATH`.

The historical tracked archive `data/data.zip` is left untouched by normal
config/helper maintenance. Remove it from tracking only as part of an explicit
data cleanup.
