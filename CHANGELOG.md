# Changelog

All notable changes to this project should be documented in this file.

## Unreleased

### Added

- React web UI served by FastAPI, with article preview images.
- Stores, jobs, and articles HTTP API, and a live per-job WebSocket feed.
- System -> store -> job overrides for scheduling and notification rules.
- `preview-url` command and Liverpool `talla` filters.
- Daily check times per store in `config/scheduling.yaml`, a wait between jobs
  (`JOB_DELAY_RANGE`) and bounded retries of failed runs.
- Importance levels and per-job overrides in `config/jobs.yaml` that make a job
  run less often or wait longer than its store.
- Dev Container stack with a MariaDB sidecar.
- Project documentation, agent guidance, and developer tooling configuration.

### Changed

- Stores are checked at fixed Mexico City times instead of every few minutes,
  restarts no longer re-scrape everything, page delays are longer and Liverpool
  runs one job at a time.
- Product data moved from JSON files to a mandatory relational database
  (MySQL/MariaDB or SQLite).
- Palacio de Hierro uses the browser fetch strategy and waits one hour after a
  block.
- The web server listens on port `8000` by default.
- A job override can no longer run a job more often than its store.
- The test suite always runs on an in-memory SQLite database and refuses
  connections beyond the machine it runs on.

### Removed

- JSON file storage and the `data/` directory.
