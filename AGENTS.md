# MLScraper — Agent Operating Guide

Scheduled multi-store e-commerce scraper wrapped by a FastAPI HTTP/WebSocket API and React SPA, backed by a hybrid in-memory + relational database layer.

## Core Boundaries

- `app.py`: FastAPI entrypoint and background scraper startup (only Python module at repo root).
- `shared/`: Stable contracts (articles, stream, fetchers, `Motor`, settings, store keys). Must **never** import from `provider/` or `scraper/`.
- `scraper/`: Job assembly (`jobs/`), runtime orchestration (`runtime/`), and HTTP/WebSocket API (`api/`).
- `provider/`: Store-specific subpackages (`amazon`, `liverpool`, `mercado_libre`, `palacio_de_hierro`); package root contains only `__init__.py`.
- `utils/`: Relational DB backends (`utils/db/`), Telegram client, header profiles, OG image/SPA helpers.
- `config/`, `tests/`, `frontend/`: YAML runtime configs, offline `unittest` suite, and React/Vite SPA.

## Non-Negotiable Rules

- **Mandatory Database:** Relational persistence (MySQL/MariaDB or SQLite via `utils/db/`) is required. Never reintroduce a JSON/file persistence fallback, and do not mutate operational DB state unless explicitly requested.
- **Secrets:** Never commit `config/telegram.yaml`, `.env`, or real credentials.
- **Provider Isolation:** Keep parsing, URL building, options/enums, selectors, and helpers inside each provider subpackage. Avoid generic `utils.py` modules; prefer `parser.py`, `urls.py`, `options.py`, or `selectors.py`.
- **Job Registry & Configs:** Register providers through `scraper/jobs/factories.py` (`DEFAULT_FACTORIES`) and `scraper/jobs/registry.py` (`build_motors`). Keep config filenames aligned (`config/jobs.yaml`, `config/motors.yaml`, `config/scrapper.yaml`, `config/notifications.yaml`, `config/scheduling.yaml`).
- **Docstrings:** Follow Google-style docstrings (`CONTRIBUTING.md#documentation-and-docstrings`) on public modules, classes, methods, parsers, fetchers, factories, persistence, notifications, and orchestration. Do not add docstring lint enforcement until the existing public API is documented.
- **Verification & Docs:** Run `python -m unittest discover -v` after behavior changes. For docs-only changes, verify links and command names. Update docs whenever setup, config, provider interfaces, or operational expectations change.
- **Task Sizing & TDD:** Classify every task first: `Trivial` → direct check only; `Standard` → Red-Green-Refactor TDD via `tdd-workflow`; `Complex` (multi-layer, schema, or shared-contract changes) → gated 4-Agent Pipeline via `dev-pipeline`. Never weaken or skip assertions to force a pass.
- **Dev Container Boundary:** Run all Python, Playwright, and MySQL/MariaDB commands exclusively inside the Dev Container (`compose.yaml` + `.devcontainer/devcontainer.json`). Never create host `.venv/`/`venv/` or install Python dependencies on the host.

## Dev Container Workflow

The Tier 3 Dev Container runs two Compose services defined in `compose.yaml`:
- `workspace`: slim Python 3.14 + Playwright Chromium container running as non-root user `dev` (`/workspaces/MLScraper`), port `127.0.0.1:8000`.
- `db`: MariaDB 11 sidecar (`DB_HOST=db`, `DB_PORT=3306`, `mlscraper`/`mlscraper`/`mlscraper`) with durable volume `mysql_data`, port `127.0.0.1:3306`.

From the host (outside `/workspaces/MLScraper`):

```bash
# Start workspace + db sidecar (or use: devcontainer up --workspace-folder .)
docker compose up -d

# Run test, type-check, lint, and format checks inside the workspace container
docker compose exec -T workspace python -m unittest discover -v
docker compose exec -T workspace pyright
docker compose exec -T workspace ruff check .
docker compose exec -T workspace black --check .

# Stop stack when finished
docker compose down
```

If Docker is unavailable, report the block to the user instead of falling back to host Python or creating a host venv.

## Task → Doc Routing

Read `docs/README.md` first for the full index, then open only the relevant doc:

| Task | Read |
| :--- | :--- |
| Runtime flow, orchestrator, API/WS boundaries | `docs/ARCHITECTURE.md`, `docs/API.md` |
| Schema, lifecycle transitions, SQLite/MySQL parity | `docs/DATA_MODEL.md` |
| YAML configs, `PERSISTENCE_BACKEND`, env vars | `docs/CONFIGURATION.md` |
| Adding or modifying a store provider | `docs/ADDING_PROVIDER.md` + provider guide in `docs/README.md` |
| Running tests, fixtures, linters | `docs/TESTING.md` |
| Dev Container, Web UI build, `/health`, failure modes | `docs/OPERATIONS.md` |

## Context Discipline

- Search selectively with `rg` / `rg --files` (or `fd`).
- **Never read whole:** `frontend/package-lock.json`, `frontend/node_modules/`, `frontend/dist/`, `.ruff_cache/`, `.pipeline/`, or binary/media assets.

## Implementation Notes

- `Scrapper` (`scraper/runtime/orchestrator.py`) runs one loop per provider with per-provider concurrency limits.
- `Motor` (`shared/scraping/motor.py`) owns shared scrape, fetch (`aiohttp` or Playwright via `FETCH_STRATEGY`), persistence, and reconciliation flow.
- Persisted product records live solely in the relational database (`utils/db/`); see `PERSISTENCE_BACKEND` in `docs/CONFIGURATION.md`.
