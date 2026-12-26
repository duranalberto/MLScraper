# Documentation Index

> Living documentation for **MLScraper**. Read selectively based on the task rather than loading all docs upfront.

## Core System & Operations

| Document | Read When |
| :--- | :--- |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Changing runtime flow, orchestrator/motor boundaries, FastAPI wiring, or observer notifications |
| [DATA_MODEL.md](DATA_MODEL.md) | Modifying the 12-table relational schema, in-memory catalog cache, lifecycle states, or dominance rules |
| [CONFIGURATION.md](CONFIGURATION.md) | Editing `config/*.yaml`, `PERSISTENCE_BACKEND`, `DB_*` env vars, or Telegram notification setup |
| [API.md](API.md) | Working on HTTP endpoints (`/health`, stores, jobs, articles) or the WebSocket `JobStreamHub` live feed |
| [OPERATIONS.md](OPERATIONS.md) | Running the Dev Container (`compose.yaml` + `db` sidecar), building the Web UI, or debugging failure modes |
| [TESTING.md](TESTING.md) | Running or extending the offline `unittest` suite (in-memory SQLite), fixtures, `ruff`, `black`, or `pyright` |

## Providers

| Document | Read When |
| :--- | :--- |
| [ADDING_PROVIDER.md](ADDING_PROVIDER.md) | Implementing a new store provider package and registering its factory/motor |
| [AMAZON.md](AMAZON.md) | Changing Amazon Mexico URL generation, search refinements, or explicit URL handling |
| [LIVERPOOL.md](LIVERPOOL.md) | Changing Liverpool URL rules, seller filtering invariants, or structured query fields |
| [MERCADO_LIBRE.md](MERCADO_LIBRE.md) | Changing Mercado Libre global/seller-store URL building, categories, or filter options |
| [PALACIO_DE_HIERRO.md](PALACIO_DE_HIERRO.md) | Changing Palacio de Hierro search URL rules or documented storefront page routes |
