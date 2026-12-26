# Operations

## Dev Container

Use "Reopen in Container" in VS Code, or run `docker compose up -d` from the
host. The container stack is defined in `compose.yaml` and
`.devcontainer/devcontainer.json`:

- `workspace`: Python 3.14 slim image running as non-root user `dev` with
  runtime/dev dependencies, search CLIs (`rg`, `fd`, `jq`), and Playwright
  Chromium (`127.0.0.1:8000`).
- `db`: MariaDB 11 sidecar (`DB_HOST=db`, `DB_PORT=3306`) with durable named
  volume `mysql_data` (`127.0.0.1:3306`).

Personal Zsh themes and plugins are not baked into the Dockerfile; inject them
via VS Code User Dotfiles while persistent shell history is preserved in
`/commandhistory`.

## Running the App

The `workspace` container starts idle. Dependencies and Playwright Chromium are
already in its image, so start the app directly (defaults to `0.0.0.0:8000`;
override with `HOST` / `PORT`):

```bash
docker compose exec workspace python app.py
```

This starts scraping immediately and sends Telegram messages when
`config/telegram.yaml` is configured. Startup fails if the database is
unreachable.

## Web UI

When `frontend/dist/` is present at startup, FastAPI serves the React SPA
directly at:

```text
http://localhost:8000
```

The `workspace` container has no Node.js, so the bundle is built outside it. See
[frontend/README.md](../frontend/README.md) for build, dev server, and check
commands.

## Health Checks

Check service health:

```bash
curl http://localhost:8000/health
```

The endpoint returns:

- top-level scraper status.
- last cycle completion time and duration.
- motor count.
- per-provider status, job count, active jobs, queued jobs, blocked jobs, and
  block reasons.

During startup it returns `503` until the scraper leaves the `starting` state.

## Common Failure Modes

- No jobs loaded: check `config/jobs.yaml` and provider keys.
- Telegram warning at startup: expected when `config/telegram.yaml` is absent.
- Startup fails with a database error: check that the `db` service is healthy
  (`docker compose ps`) and the `DB_*` variables.
- API returns `500` on every endpoint: the database became unreachable after
  startup.
- `Bind for 127.0.0.1:8000 failed`: another process or container holds the port.
- Browser startup error: rebuild the `workspace` image
  (`docker compose up -d --build`) so Playwright Chromium matches the installed
  package.
- `browser_timeout`: increase `FETCH_TIMEOUT_SECONDS` or adjust
  `BROWSER_WAIT_SELECTOR`.
- `browser_blocked`: review provider block selectors and backoff settings.
- `amazon_bot_challenge`, `amazon_captcha_blocked`, `cloudflare_challenge`,
  `http_429_rate_limited`, `http_503_rate_limited`: the store refused the
  request. The scraper does not solve or wait out challenges; it starts a
  cooldown (see [Block Cooldowns](#block-cooldowns)).
- `store_cooldown`: a sibling job was blocked while this one was paginating, so
  it stopped early without reconciling.
- `repeated_page`: a page brought no new products, so pagination stopped
  without reconciling.
- Provider concurrency: adjust `CONCURRENCY_LIMIT` in `config/motors.yaml`.
- Empty persisted results: check provider parser tests and source markup.

## Block Cooldowns

Bot challenges, gate pages and rate limits start a cooldown stored in the
`block_cooldowns` table, so a restart does not clear it. The wait starts at
`BLOCKED_BACKOFF_SECONDS` (or `Retry-After` when longer, itself capped by
`RATE_LIMIT_SLEEP_CAP`) and doubles per block
episode up to `BLOCK_COOLDOWN_MAX_SECONDS`. `BLOCK_COOLDOWN_SCOPE` decides
whether it covers the store (`search_id` 0) or one job. Skipped jobs make no
request and write no `scrape_runs` row; `/health` shows the stored reason.
`/health` also counts `repeated_page` as a blocked job. That is expected for
multi-page Palacio listings and is not a cooldown. A run
that starts after expiry and gets real pages removes the row and resets the
escalation.

Timeouts, navigation or startup errors, empty content and empty result pages are
not persisted: their wait is per job and held in memory.

To clear a cooldown by hand (here the whole Amazon store):

```sql
DELETE FROM block_cooldowns WHERE provider = 'az';
```

A job that was blocked in the running process also keeps an in-memory wait of
one base step, which ends by itself or on restart.

## Data Safety

All scraped product data lives in the relational database (MySQL/MariaDB or
SQLite; see [CONFIGURATION.md](CONFIGURATION.md)). In the Dev Container that is
the `mysql_data` volume: `docker compose down` keeps it, and
`docker compose down -v` deletes it. Treat the database as operational state,
not source code.
