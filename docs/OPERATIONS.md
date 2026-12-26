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
- `browser_blocked`: review provider block selectors and backoff settings. The
  `BLOCKED_BACKOFF_SECONDS` wait is per job and held in memory, so a restart
  clears it.
- Provider concurrency: adjust `CONCURRENCY_LIMIT` in `config/motors.yaml`.
- Empty persisted results: check provider parser tests and source markup.

## Data Safety

All scraped product data lives in the relational database (MySQL/MariaDB or
SQLite; see [CONFIGURATION.md](CONFIGURATION.md)). In the Dev Container that is
the `mysql_data` volume: `docker compose down` keeps it, and
`docker compose down -v` deletes it. Treat the database as operational state,
not source code.
