# Claude Guidance for MLScraper

This file is the operating guide for Claude and other LLM coding assistants
working in this repository.

## Project Rules

- Preserve the current runtime layout. `app.py`, `shared/`, `scraper/`,
  `provider/`, `utils/`, `config/`, and `tests/` are the core boundaries.
- Keep the repository root free of Python modules except `app.py`.
- A database (MySQL or SQLite) is mandatory; there is no file-based
  persistence fallback. Do not reintroduce one.
- Never commit `config/telegram.yaml` or real Telegram credentials.
- Use fast repository search such as `rg` or `rg --files`.
- Prefer the existing provider factory-map pattern in `scraper/jobs/`
  (`factories.py`'s `DEFAULT_FACTORIES`, `registry.py`'s `build_motors`).
- Keep `provider/` limited to provider implementation subpackages. The package
  root should contain only `__init__.py`.
- Keep provider parsing, URL building, options/enums, selectors, and
  provider-local helpers inside the provider subpackage.
- Avoid new generic provider `utils.py` modules; prefer names such as
  `parser.py`, `urls.py`, `options.py`, or `selectors.py`.
- Put stable contracts used by both providers and scraper orchestration in
  `shared/`. `shared/` must not import from `provider/` or `scraper/`.
- Keep `scraper/` for scraper-owned job assembly and runtime orchestration.
- Keep config names aligned with the current YAML files:
  `config/jobs.yaml`, `config/motors.yaml`, and `config/scrapper.yaml`.
- Run `python -m unittest discover -v` after behavior changes.
- For docs-only changes, verify links and command names against the repo.
- Develop and run all Python, Playwright, and MySQL commands exclusively inside
  the Dev Container (`.devcontainer/devcontainer.json`). Never create host
  virtual environments (`.venv/`, `venv/`) or install Python dependencies on
  the host.

## Dev Container Workflow

When working from the host (outside `/workspaces/MLScraper`):

1. Check if the Dev Container is already running:

   ```bash
   docker ps --filter "label=devcontainer.local_folder=$(pwd)" --format "{{.ID}}"
   ```

2. If it is not running, start or create it first:

   ```bash
   devcontainer up --workspace-folder .
   ```

   If Docker or the `devcontainer` CLI is unavailable, report the block to the
   user instead of falling back to host Python or creating a host venv.

3. Run all Python, test, lint, format, type-check, and database commands inside
   the running container (using `docker exec -w /workspaces/MLScraper <id> ...`
   or `devcontainer exec --workspace-folder . ...`).

## Common Commands

Run these inside the Dev Container (runtime and dev dependencies are
preinstalled by `.devcontainer/Dockerfile`):

```bash
python -m unittest discover -v
pyright
ruff check .
black --check .
```

## Implementation Notes

- `Scrapper` in `scraper/runtime/orchestrator.py` runs one loop per provider
  and limits concurrency per provider.
- `Motor` in `shared/scraping/` owns shared scrape, fetch, persistence, and
  reconciliation flow.
- Provider factories in `scraper/jobs/` convert job entries into concrete motors
  and storage paths.
- Fetching uses either `aiohttp` or Playwright browser mode based on
  `FETCH_STRATEGY`.
- Persisted product records live only in the relational database
  (`utils/db/`); see `PERSISTENCE_BACKEND` in docs/CONFIGURATION.md.

When adding or changing behavior, update the docs if setup, config, provider
interfaces, or operational expectations change.
