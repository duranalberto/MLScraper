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

### Importance levels and job overrides

A job can run less often and/or wait longer than its store, through a named
level, its own values, or both. All of these keys are optional:

```yaml
importance_levels:
  low:     {check_every: 2, delay_factor: 1.5}
  minimal: {check_every: 6, delay_factor: 2}
jobs:
  - provider: ph
    job_id: Example
    query: example
    importance: low
    overrides:
      schedule: ["10:30"]        # or seconds between runs
      page_delay_range: [20, 40]
      job_delay_range: [300, 600]
```

- `check_every` (integer, at least 1) runs every n-th store check time, starting
  with the first, or multiplies a store interval by n.
- `delay_factor` (number, at least 1) multiplies both ends of
  `PAGE_DELAY_RANGE` and `JOB_DELAY_RANGE`. A store range of `[0, 0]`, such as
  the Mercado Libre job delay, stays zero.
- Both default to 1 and go up to 1,000,000. Level names are case-sensitive. A key set to `null` counts
  as not set. The keys also apply to jobs with an explicit `url`.
- `overrides.schedule` has the format of a `stores:` entry in
  `config/scheduling.yaml` and uses its top-level `timezone`. Seconds go up to
  1,000,000,000.

**The store is the floor.** A job schedule may not average more runs than its
store, or ever run closer to the previous run (across midnight too). A delay
range may not start or end below the store's range.

Precedence:

- Schedule: Settings page interval > `overrides.schedule` > level > store.
- Delays: `overrides` > level > store.

A value that breaks the floor or is malformed never drops the job: it is logged
once and that one setting uses the **store** value, not the level's. A Settings
page interval faster than the store counts as not set. A level follows a store
override set or cleared from the web UI. Entry keys that the provider does not
take, including `schedule` or a delay range outside `overrides`, are warned
about.

On-demand URL preview:

```bash
docker compose exec -T workspace python app.py preview-url --provider lv --job-id "PlayStation"
```

This resolves and prints exactly one final job URL from `config/jobs.yaml`
without starting the FastAPI service or scraper loops.

## `config/motors.yaml`

Controls motor-level scraping policy. `defaults` apply to all providers unless
a provider class overrides them.

Important keys:

- `PAGE_DELAY_RANGE`: minimum and maximum delay between paginated pages.
- `JOB_DELAY_RANGE`: minimum and maximum wait between two jobs of one store
  (default `[0, 0]`). There is no wait after the last due job, after a skipped
  job, or during a store pause. A batch lasts as long as its jobs plus these
  waits.
- `FRESH_SESSION_PER_PAGE`: whether each page gets a new HTTP session.
- `MAX_RATE_LIMIT_RETRIES`: retry limit for rate-limit responses.
- `RATE_LIMIT_SLEEP_CAP`: maximum retry sleep from rate-limit handling.
- `BLOCKED_BACKOFF_SECONDS`: first cooldown step after a block or gate. For bot
  challenges and rate limits the cooldown is persisted and doubles with each
  further block episode; timeouts, navigation errors and empty pages use this
  value in memory only.
- `BLOCK_COOLDOWN_SCOPE`: `store` pauses every job of the store after a
  challenge or rate limit; `job` pauses only the blocked job. Default `store`;
  Palacio de Hierro uses `job`.
- `BLOCK_COOLDOWN_MAX_SECONDS`: cap for the doubling cooldown (default `21600`).
  It never shortens a `BLOCKED_BACKOFF_SECONDS` or `Retry-After` wait that is
  already longer (`Retry-After` is capped by `RATE_LIMIT_SLEEP_CAP`).
- `STOP_ON_REPEATED_PAGE`: stop pagination when a page adds no new product
  identifier. The run is recorded as `incomplete` with `repeated_page`, so
  missing items are not reconciled. Default `false`; Palacio de Hierro uses
  `true`.
- `STORE_PAUSE_AFTER_BLOCKED_JOBS`: with `BLOCK_COOLDOWN_SCOPE: job`, pause
  the whole store once this many different jobs are refused without any job
  being served in between. A job that was already refused before only counts
  while nothing has been served since the last store pause. `0` (default)
  turns it off; use 2 or more, since `1` pauses the store on any first refusal.
  Palacio de Hierro uses `2`. It has no effect with scope `store`. See
  [OPERATIONS.md](OPERATIONS.md#block-cooldowns).
- `CONCURRENCY_LIMIT`: provider-level concurrent job limit.
- `FETCH_STRATEGY`: `aiohttp` or `browser`.
- `FETCH_TIMEOUT_SECONDS`: fetch timeout in seconds.
- `BROWSER_WAIT_SELECTOR`: selector that indicates a browser page is ready.
- `BROWSER_BLOCK_SELECTORS`: selectors or `url*=` fragments that indicate a
  blocked browser page.

Provider-specific sections use class names such as `Amazon`, `MercadoLibre`,
`Liverpool`, and `PalacioDeHierro`.

## `config/scrapper.yaml`

Controls scheduler-level backoff and retry policy:

- `BACKOFF_INITIAL`: first scheduler backoff after a provider loop error.
- `BACKOFF_MAX`: maximum scheduler backoff after repeated provider loop errors.
- `RETRY_DELAY_SECONDS`: wait after a batch before a failed run of a
  check-time job is retried (default `1800`). A persisted cooldown replaces it:
  the job retries when the cooldown ends.
- `RETRY_LIMIT`: retries per check time (default `2`, `0` turns them off).

Provider concurrency is configured with `CONCURRENCY_LIMIT` in
`config/motors.yaml`. Per-job **scheduling** (when a search runs)
is a separate concern, covered in
[Scheduling and notification overrides](#scheduling-and-notification-overrides)
below.

## Scheduling and notification overrides

Two settings can be customized per **system** (factory default), per
**store**, and per **job** (search). For notification rules the more specific
level wins: job override > store override > system default. A job's schedule
follows the same order but cannot be faster than its store; see
[Importance levels and job overrides](#importance-levels-and-job-overrides).

- **Scheduling frequency**: how often a job's search re-runs.
- **Notification rules**: whether a `new_item` or `price_drop` event pushes a
  message to a channel (e.g. Telegram), and under what condition.

System defaults are read once at startup from two YAML files and are
meant to be edited by whoever operates the service, then deployed/restarted
like any other config file:

- `config/scheduling.yaml`: `default_interval_seconds`, an optional per-store
  `stores:` map and `timezone`. See [Check times](#check-times) below.
- `config/notifications.yaml`: one rule per event type (`new_item`,
  `price_drop`), each with a `mode` (`off` | `always` | `threshold`) and, for
  `threshold`, a `threshold_percent`. See `shared/config/notifications.py`.

Store- and job-level **overrides** edited from the website live in the
database (`stores`, `searches.schedule_interval_seconds`,
`store_notification_rules`, `job_notification_rules`; see
[DATA_MODEL.md](DATA_MODEL.md)) because the website's settings panels read
and write them live, and a database is the safe place for concurrent writes
that must persist across restarts. A job's `importance` and `overrides` keys are
the exception: they are read from `config/jobs.yaml` at startup.

### Check times

A `stores:` entry is one of:

- a number: seconds between the end of one batch and the next run;
- a list of daily clock times, read in the top-level `timezone`.

```yaml
timezone: America/Mexico_City
default_interval_seconds: 400 # stores without an entry
stores:
  az: ["00:30", "09:30", "12:00", "14:30", "17:30", "20:30"]
  ml: 3600
```

Quote every time. YAML reads an unquoted `10:30` as the number 630: inside a
list startup fails and says so, but a bare `ph: 10:30` cannot be told apart from
an interval of 630 seconds. Times must be `HH:MM`; they are sorted and
duplicates are dropped. An empty list, a bad time, a list without `timezone` or
an unknown time zone stops startup with the store named.

A job with check times is due at the first one after its last run. A run that
started less than 60 minutes before a check time covers that check, so keep the
times more than an hour apart. Missed checks become one run. A time skipped by a
DST change runs shifted by the gap, and a repeated time runs once.

A store override beats the check times, and a job's Settings page interval or
`jobs.yaml` rule applies on top without going faster. Settings page overrides
are always intervals; clearing one brings the inherited schedule back. See
[OPERATIONS.md](OPERATIONS.md#restarts-and-retries) for restarts and retries.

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

## Environment Variables

The app reads these from the process environment. It does not load `.env` files;
`compose.yaml` sets the `DB_*` values for the Dev Container, and `.env.example`
lists the defaults for reference.

- `HOST`, `PORT`: web server bind address (default `0.0.0.0:8000`).
- `PERSISTENCE_BACKEND`, `DB_*`, `SQLITE_DB_PATH`: database selection, below.

A database is mandatory — there is no file-based fallback. The backend is
selected by environment variables read in
`utils/db/models.py::DatabaseConfig.from_env()`: `PERSISTENCE_BACKEND`
(`auto` | `mysql` | `sqlite`, default `auto`), and for MySQL `DB_HOST`,
`DB_PORT`, `DB_USER`, `DB_PASSWORD`, `DB_NAME`; for `sqlite`,
`SQLITE_DB_PATH` (default `:memory:`, which is lost when the process exits).
Both `auto` and `mysql` need a reachable MySQL/MariaDB server: the app fails at
startup without one. Set `PERSISTENCE_BACKEND=sqlite` for a local/test database
instead. See [API.md](API.md) for how the API behaves if the database becomes
unreachable mid-run.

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
