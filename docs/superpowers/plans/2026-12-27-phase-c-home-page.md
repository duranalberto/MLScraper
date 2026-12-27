# Phase C: Home Page Deals and Store Health Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Show the best current prices on the home page, and whether each store is being checked normally.

**Architecture:** A new `/api/deals` endpoint calculates deals from existing tables on request. `/api/stores` gains health fields read from `searches` and `block_cooldowns`. The home page loads the two separately, so one can fail without hiding the other.

**Tech Stack:** FastAPI/Pydantic, MariaDB and SQLite, React 19, TanStack Query, React Router, Tailwind 4, Vitest, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-27-price-insights-ui-design.md` (sections 5 and 7)

## Global Constraints

- No new dependencies, no database schema changes, and no changes to saved data.
- New API fields and parameters are additive. Existing fields keep their values.
- Loading the home page must not request any preview image or contact a store.
- The deals cutoff comes from the app clock (`datetime.now()`), never from the database clock, which is UTC.
- Prices use `formatPrice`. Text uses text tokens. Color never carries meaning alone.
- SQL must work on both MariaDB and SQLite. Use the dialect's placeholders, never string-built values; `kind` picks from fixed queries.
- Google-style docstrings on public Python. Python runs only in the Dev Container: `docker compose exec -T workspace ...`. Frontend commands run on the host from `frontend/`.
- The commit hook needs the container, so commit there with the host's git identity.
- Conventional Commits, no attribution trailers. Never weaken an assertion to make a test pass.

## Review Focus

1. A product belongs only to searches that are turned off: it is still marked active, but must not be listed as a deal. Task 3.
2. A title change after a price drop: the drop keeps its real date and must not look new. Task 3.
3. A pause ends while the page stays open: the card must not keep saying "Paused until" a past time. Task 4.
4. A pause ends tomorrow: the card must show the date, not only the time. Task 4.
5. Deals fail to load: the stores stay visible and usable, and the reverse. Task 5.

## Decided by the user

The app moves from Los Angeles to Mexico City time for new records only. Times already saved stay as they are, 1-2 hours early.

## Measured on the real database (2026-12-27, read-only)

- 6,814 of 9,075 active products belong only to turned-off searches and were last seen in May 2026 or earlier. Without a filter they are 1,751 of the 1,983 "lowest price" deals; 232 remain with it.
- The drops query took 44 ms without that filter, and the lowest query 4 ms with it. No new index is needed.
- No active product has a lowest or highest price that contradicts its current price. One has a highest price over $1,000,000.
- Pauses are saved as Unix time, so the time zone change doesn't move them.
- All 482 backend tests pass with `TZ=America/Mexico_City`.

## Files

| File | Change |
|---|---|
| `.devcontainer/Dockerfile`, `docs/OPERATIONS.md` | Mexico City time |
| `utils/db/models.py`, `utils/db/relational_backend.py` | `list_block_cooldowns`, `list_deals` |
| `scraper/api/routers/stores.py`, `schemas.py`, `docs/API.md` | Store health fields |
| `scraper/api/routers/deals.py` (new), `app.py` | Deals endpoint |
| `frontend/src/components/StoreHealth.tsx` (new), `lib/formatDate.ts` | Health lines on a store card |
| `frontend/src/components/DealsPanel.tsx` (new), `api/deals.ts` (new) | Deals list |
| `frontend/src/pages/Home.tsx`, `api/types.ts`, `test/server.ts`, `e2e/walkthrough.spec.ts` | Use all of it |

---

### Task 1: Mexico City time

**Files:** Modify `.devcontainer/Dockerfile`, `docs/OPERATIONS.md`

- [ ] **Step 1: Look before recreating.** `docker compose exec -T workspace ps aux`. If the scraper or anything else besides `sleep infinity` is running, stop and tell the user.
- [ ] **Step 2: Set** `TZ=America/Mexico_City` in the Dockerfile.
- [ ] **Step 3: Document** in `docs/OPERATIONS.md`: times are saved without a zone, in the container's time; records from before this change are in Los Angeles time and were not converted. After the change, the scraper reads its last saved runs as 1-2 hours older, so the first start can check some searches early, once.
- [ ] **Step 4: Rebuild only the app container:** `docker compose up -d --build --no-deps workspace`. Don't touch `db` or its volume, and don't start the scraper.
- [ ] **Step 5: Verify.** `docker compose exec -T workspace date` shows `CST`; `python -c "from datetime import datetime; print(datetime.now().astimezone().utcoffset())"` prints `-1 day, 18:00:00`; `article_history` still has at least 53,657 rows; all backend tests pass.
- [ ] **Step 6: Commit** `build(devcontainer): use Mexico City time`

### Task 2: Store health in the API

**Files:**
- Modify: `utils/db/models.py`, `utils/db/relational_backend.py`, `scraper/api/routers/stores.py`, `scraper/api/schemas.py`, `docs/API.md`, `frontend/src/api/types.ts`
- Test: `tests/test_api.py`, in a new `StoreHealthApiTests(ApiTestCase)`

**Interfaces:**
- Produces: `list_block_cooldowns(provider: str) -> list[BlockCooldownRecord]` on the protocol and backend, and these `StoreOut` fields (so the store detail has them too):

```python
enabled_job_count: int
blocked_job_count: int                # enabled searches whose last_status is "blocked"
last_checked_at: Optional[str] = None # newest last_synced_at of the enabled searches
paused_until: Optional[str] = None    # UTC with offset, e.g. "2026-12-27T20:09:00+00:00"
pause_covers_all: bool = False        # every enabled search is paused until paused_until
```

In TypeScript, add them as optional like `check_times`, so existing fixtures still compile.

- [ ] **Step 1: Write failing tests.** Patch the clock used by the stores router.

| Setup | Expected |
|---|---|
| 2 enabled (1 `blocked`, 1 `ok`), 1 disabled and `blocked` | `job_count` 3, `enabled_job_count` 2, `blocked_job_count` 1 |
| the disabled search has the newest `last_synced_at` | `last_checked_at` comes from an enabled search |
| no searches | counts 0, `last_checked_at` and `paused_until` `null`, `pause_covers_all` false |
| store row (`search_id` 0) active | its end time, `pause_covers_all` true |
| 1 of 2 enabled searches paused | its end time, `pause_covers_all` false |
| both enabled searches paused until the same time | `pause_covers_all` true |
| store row until 14:00, one of two searches until 18:00 | 18:00, `pause_covers_all` false |
| only expired rows, or a row ending exactly now | `paused_until` `null` |
| the only active row belongs to a disabled search | `paused_until` `null` |
| a pause on another store | this store unaffected |

- [ ] **Step 2: Run** `docker compose exec -T workspace python -m unittest tests.test_api -v`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement.** One helper in `stores.py` builds the shared fields for both endpoints. A search's pause end is the later of its own row and the store row.
- [ ] **Step 4: Run the tests again.** Expected: PASS.
- [ ] **Step 5: Document** the fields in `docs/API.md`, including that `last_checked_at` has no zone and `paused_until` does.
- [ ] **Step 6: Verify and commit.** `python -m unittest discover -v`, `pyright`, `ruff check .`, `black --check .`, and `npm run typecheck`. Commit `feat(api): report store health`

### Task 3: Deals in the API

**Files:**
- Create: `scraper/api/routers/deals.py`
- Modify: `app.py`, `utils/db/models.py`, `utils/db/relational_backend.py`, `scraper/api/schemas.py`, `docs/API.md`
- Test: `tests/test_api.py`, in a new `DealsApiTests(ApiTestCase)`

**Interfaces:**
- Produces: `GET /api/deals?kind=drops|lowest&days=7&min_percent=5&store=&limit=12` returning `list[DealOut]`

```python
DealKind = Literal["drops", "lowest"]

class DealOut(BaseModel):
    article_id: int
    provider: str
    title: str
    price: float
    old_price: float        # drops: the price before; lowest: the highest recorded
    percent_below: float    # positive, one decimal

def list_deals(
    self, kind: DealKind, *, since: str, min_percent: float,
    provider: str | None = None, limit: int = 12,
) -> list[dict[str, Any]]: ...   # since is used only by "drops"
```

`kind` defaults to `drops`. `days` is 1-90, `min_percent` 0-100, `limit` 1-50.

- [ ] **Step 1: Write failing tests**

| Case | Expected |
|---|---|
| drops of 10%, 50% and 20% | 50, 20, 10; equal percentages by newest id |
| last change is a rise, or the last recorded price equals the current one | not in `drops` |
| drop at exactly the cutoff / one second before | listed / not listed |
| drop 10 days ago, title changed yesterday (one and two title changes) | not listed with `days=7`, listed with `days=30` |
| drop yesterday, title changed today | listed |
| drop of exactly 5%, and of 4.9% | listed, not listed |
| `lowest`: at its lowest, 40% below its highest | listed with the highest as `old_price`, however old the change |
| `lowest`: above its lowest, or never changed | not listed, also with `min_percent=0` |
| highest price 1,000,000 / 1,000,000.01 | listed / not listed, in both kinds |
| current or previous price of 0 | not listed |
| product `on_hold` or `finished` | not listed |
| active only in a disabled search, or `finished` in its only enabled search | not listed |
| active in two enabled searches | listed once |
| `store=az` / `store=bogus` | only Amazon / `400` |
| `kind=bogus`, `days=0`, `days=91`, `min_percent=101`, `limit=51` | `422` |

- [ ] **Step 2: Run** `tests.test_api`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement.**
  - "Active" means `articles.status = 'active'` and an `EXISTS` match on an enabled search where the product is `active`.
  - The previous price is the newest history row with a price; reuse `_PREVIOUS_PRICE_JOIN` if it fits. The change date is the `recorded_at` of the earliest row after it (those are all title-only), otherwise `articles.last_updated`.
  - Filter on the unrounded percentage. The route computes `since` as `str(datetime.now() - timedelta(days=days))`.
  - Register the router in `app.py` before the SPA mount.
- [ ] **Step 4: Run the tests again.** Expected: PASS.
- [ ] **Step 5: Check MariaDB, read-only.** Run both kinds through the MySQL backend with `limit=50`. Expected: each under 200 ms, no repeats, and every product belongs to an enabled search.
- [ ] **Step 6: Document** the endpoint in `docs/API.md` and add `deals.py` to its router list.
- [ ] **Step 7: Verify and commit.** All backend checks from Task 2. Commit `feat(api): list price drops and lowest prices`

### Task 4: Store health on the cards

**Files:**
- Create: `frontend/src/components/StoreHealth.tsx`, `StoreHealth.test.tsx`
- Modify: `frontend/src/lib/formatDate.ts`, `formatDate.test.ts`, `frontend/src/pages/Home.tsx`, `Home.test.tsx`

**Interfaces:**
- Consumes: Task 2's fields, `parseApiDate`
- Produces: `StoreHealth({ store }: { store: StoreOut })` and `formatTime(at: number, now?: number): string`, which gives `14:09` today and `Dec 28, 14:09` on another day

- [ ] **Step 1: Write failing tests**

| Fields | Text |
|---|---|
| 2 blocked of 12 | `2 of 12 searches blocked at last check` |
| 1 blocked of 1 | `1 of 1 search blocked at last check` |
| 0 blocked of 12 | no blocked line |
| 0 enabled | `No searches turned on` |
| pause, covers all | `Paused until 14:09` |
| pause, doesn't cover all | `Some searches paused until 14:09` |
| pause ends tomorrow | includes the date |
| `paused_until` already past, or reached while the card is open (fake timers) | no pause line |
| `last_checked_at` set / `null` | `Last checked Dec 26, 13:09` / no line |
| fields missing | renders nothing |

Also: the card's accessible name still starts with the store name, and `axe` finds no violations.

- [ ] **Step 2: Run the affected tests.** Expected: the new ones FAIL.
- [ ] **Step 3: Implement.** Plain text lines under the card's existing details, with a small decorative dot: `danger` for blocked, `warn` for paused. A timer removes the pause line when it ends.
- [ ] **Step 4: Verify and commit.** `npm test && npm run typecheck && npm run lint`. Commit `feat(frontend): show store health on the home page`

### Task 5: Deals on the home page

**Files:**
- Create: `frontend/src/api/deals.ts`, `deals.test.ts`, `frontend/src/components/DealsPanel.tsx`, `DealsPanel.test.tsx`
- Modify: `frontend/src/api/types.ts`, `api/index.ts`, `pages/Home.tsx`, `Home.test.tsx`, `test/server.ts`, `e2e/walkthrough.spec.ts`, the design document's status line

**Interfaces:**
- Consumes: Task 3's endpoint, `formatPrice`, `KNOWN_STORES`
- Produces: `listDeals(kind: DealKind): Promise<DealOut[]>` and `DealsPanel()`

- [ ] **Step 1: Write failing tests**
  - A `Deals` heading below the store cards, with a button group labeled `Deals to show`: `Biggest drops` (selected first) and `Lowest prices`, using `aria-pressed` like `ResultsControls`.
  - The first request sends `kind=drops`. Pressing `Lowest prices` sends `kind=lowest`; the buttons stay on screen and focused while loading.
  - A row links to `/articles/{id}` and shows title, store name, old price, current price, and `48.2% off` for drops or `66.2% below its highest` for lowest. Screen readers hear `was` before the old price.
  - Below the buttons: `Price drops in the last 7 days` or `Products at their lowest recorded price`.
  - Empty: `No price drops of 5% or more in the last 7 days`, or `No products at their lowest price`.
  - Error: `Couldn't load deals` with a `Retry` that works. The store cards stay. When stores fail, deals stay.
  - Loading home, in both views, requests no `/preview` URL and renders no image.
  - `axe` finds no violations.
- [ ] **Step 2: Run the affected tests.** Expected: the new ones FAIL.
- [ ] **Step 3: Implement.** Query key `['deals', kind]`. Rows in one bordered list; on narrow screens the prices wrap below the title, and long titles are cut at two lines. Add a default empty `/api/deals` handler to `test/server.ts`.
- [ ] **Step 4: Extend the e2e walkthrough.** Mock `/api/deals`, check one deal on the home page, switch to `Lowest prices`, and check the request. Mock it in the other home page tests too.
- [ ] **Step 5: Run everything.** Backend checks, then `npm test`, `typecheck`, `lint`, `build` and `test:e2e`. Run the backend and frontend groups at the same time. If another project holds port 5173, run e2e with a temporary config and `npm run dev -- --port 5199 --strictPort`, and don't commit it.
- [ ] **Step 6: Look at it with real data, scraper off:** `docker compose exec workspace uvicorn app:app --host 0.0.0.0 --port 8000 --lifespan off`. Check both deal views and the store cards, desktop and 375 px, light and dark. Confirm the server log has no `/preview` request from the home page, and open one deal's product page with preview requests blocked to compare its prices. Real pauses may have expired by then; test an active one with a mocked response, never by changing the database.
- [ ] **Step 7: Set the design status** to `Phases A, B and C implemented; phase D not started.` and commit `feat(frontend): show deals on the home page`

## Suggested models

Task 1: done by the coordinating session, because it recreates the container. Task 4 is small and fully specified: Haiku. Tasks 2, 3 and 5, and the task reviews: Sonnet. Final review: Opus.
