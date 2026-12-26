# Changelog

All notable changes to this project should be documented in this file.

## Unreleased

### Added

- React web UI served by FastAPI, with article preview images.
- Stores, jobs, and articles HTTP API, and a live per-job WebSocket feed.
- System -> store -> job overrides for scheduling and notification rules.
- `preview-url` command and Liverpool `talla` filters.
- Dev Container stack with a MariaDB sidecar.
- Project documentation, agent guidance, and developer tooling configuration.

### Changed

- Product data moved from JSON files to a mandatory relational database
  (MySQL/MariaDB or SQLite).
- Palacio de Hierro uses the browser fetch strategy and waits one hour after a
  block.
- The web server listens on port `8000` by default.
- The test suite always runs on an in-memory SQLite database.

### Removed

- JSON file storage and the `data/` directory.
