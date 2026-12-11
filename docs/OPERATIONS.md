# Operations

## Dev Container

For VS Code dev container development, rebuild and reopen the repository in the
container. The container stack is defined in `compose.yaml` and
`.devcontainer/devcontainer.json`:

- `workspace`: Python 3.14 slim image running as non-root user `dev` with
  runtime/dev dependencies, search CLIs (`rg`, `fd`, `jq`), and Playwright
  Chromium (`127.0.0.1:8000`).
- `db`: MariaDB 11 sidecar (`DB_HOST=db`, `DB_PORT=3306`) with durable named
  volume `mysql_data` (`127.0.0.1:3306`).

Personal Zsh themes and plugins are not baked into the Dockerfile; inject them
via VS Code User Dotfiles while persistent shell history is preserved in
`/commandhistory`.

## Local Run

Install dependencies:

```bash
python -m pip install -r requirements.txt
```

Install Playwright Chromium for browser fetch mode:

```bash
python -m playwright install --only-shell --with-deps chromium
```

Start the app (defaults to `0.0.0.0:8000`; override with `HOST` / `PORT`):

```bash
python app.py
```

## Web UI

When `frontend/dist/` is present, FastAPI serves the React SPA directly at:

```text
http://localhost:8000
```

To rebuild the frontend bundle after UI changes (or run the Vite dev server on
`http://localhost:5173`):

```bash
cd frontend
npm run build
```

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
- Browser startup error: install Playwright browser dependencies.
- `browser_timeout`: increase `FETCH_TIMEOUT_SECONDS` or adjust
  `BROWSER_WAIT_SELECTOR`.
- `browser_blocked`: review provider block selectors and backoff settings.
- Provider concurrency: adjust `CONCURRENCY_LIMIT` in `config/motors.yaml`.
- Empty persisted results: check provider parser tests and source markup.

## Data Safety

All scraped product data lives in the relational database (MySQL or SQLite;
see [CONFIGURATION.md](CONFIGURATION.md)) — there is no runtime JSON file
storage to back up or exclude from version control. Treat the database as
operational state, not source code.
