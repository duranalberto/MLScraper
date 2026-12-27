# MLScraper

MLScraper is a Python and FastAPI product tracker for online stores. It runs
configured scraping jobs on a schedule, stores product data in a relational
database, serves a React web UI, and can send Telegram notifications for new
listings and price drops.

Supported providers:

- `az`: Amazon Mexico
- `ml`: Mercado Libre
- `lv`: Liverpool
- `ph`: Palacio de Hierro

## Quick Start

All Python, Playwright, and database commands run inside the Dev Container
(`compose.yaml` + `.devcontainer/`). Its image already contains Python, the
runtime and developer dependencies, and Playwright Chromium, and a MariaDB
sidecar provides the mandatory database. You need Docker with Compose on the
host.

Start the stack (or use "Reopen in Container" in VS Code), then start the app:

```bash
docker compose up -d
```

```bash
docker compose exec workspace python app.py
```

Starting the app also starts the scraper, which runs the jobs that are due and
sends Telegram messages when
`config/telegram.yaml` is configured. It listens on port `8000` by default
(configurable via `HOST` and `PORT`) and serves:

- **Web UI (React SPA):** `http://localhost:8000`, when the bundle in
  `frontend/dist/` has been built (see [frontend/README.md](frontend/README.md))
- **Health endpoint:** `GET http://localhost:8000/health`
- **API & live feed:** `/api/stores`, `/api/jobs`, `/api/articles`,
  `/api/deals` (see [docs/API.md](docs/API.md))

Generate one configured job URL on demand (without running scraper loops):

```bash
docker compose exec -T workspace python app.py preview-url --provider lv --job-id "PlayStation"
```

Run tests:

```bash
docker compose exec -T workspace python -m unittest discover -v
```

Developer checks are listed in [docs/TESTING.md](docs/TESTING.md).

## Configuration

Runtime configuration lives in `config/`:

- `config/jobs.yaml` defines the scraping jobs to run
  (`config/jobs.yaml.example` is a safe starting template).
- `config/motors.yaml` defines provider fetch, delay, backoff, and concurrency policy.
- `config/scheduling.yaml` defines when each store's jobs run by default (daily
  check times or an interval).
- `config/notifications.yaml` defines the default notification rules.
- `config/scrapper.yaml` defines scheduler-level backoff and retry values.
- `config/telegram.yaml.example` is the template for optional Telegram credentials.

Scheduling and notification defaults can be overridden per store and per job
from the web UI; those overrides are stored in the database.
A job can also run less often than its store through `importance` and
`overrides` in `config/jobs.yaml`.

Copy the Telegram example only if you want notifications:

```bash
cp config/telegram.yaml.example config/telegram.yaml
```

`config/telegram.yaml` is ignored by Git and must never be committed.

A database is mandatory. The Dev Container sets the `DB_*` variables for its
MariaDB sidecar. See [docs/CONFIGURATION.md](docs/CONFIGURATION.md) for every
key, job field, and environment variable.

## Project Map

- `app.py` creates the FastAPI app, starts the background scraper task, and
  serves the built web UI.
- `scraper/` contains job assembly (`jobs/`), runtime orchestration
  (`runtime/`), and the HTTP/WebSocket API (`api/`).
- `shared/` contains the article, stream, fetcher, motor, lifecycle, settings,
  and config contracts used by both providers and scraper orchestration.
- `provider/` contains provider-specific motors, parsers, URLs, and options.
- `utils/` contains the database backends (`utils/db/`), Telegram client, header
  profiles, preview-image resolver, and static-file helper.
- `frontend/` contains the React/Vite web UI.
- `tests/` contains the offline Python test suite.

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the runtime flow and module
responsibilities.

## Documentation

- [Architecture](docs/ARCHITECTURE.md)
- [Data Model](docs/DATA_MODEL.md)
- [Configuration](docs/CONFIGURATION.md)
- [API](docs/API.md)
- [Amazon](docs/AMAZON.md)
- [Mercado Libre](docs/MERCADO_LIBRE.md)
- [Liverpool](docs/LIVERPOOL.md)
- [Palacio de Hierro](docs/PALACIO_DE_HIERRO.md)
- [Testing](docs/TESTING.md)
- [Adding a Provider](docs/ADDING_PROVIDER.md)
- [Operations](docs/OPERATIONS.md)
- [Frontend](frontend/README.md)
- [Contributing](CONTRIBUTING.md), including the
  [docstring convention](CONTRIBUTING.md#documentation-and-docstrings)
- [Security](SECURITY.md)

## Working With LLM Agents

This repository includes root guidance files for coding agents:

- `AGENTS.md` — canonical operating guide (rules, Dev Container workflow, task-to-doc routing)
- `CLAUDE.md` — single-line pointer (`@AGENTS.md`) for Claude Code compatibility

See [docs/README.md](docs/README.md) for the living documentation index.
