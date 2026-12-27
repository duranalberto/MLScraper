# Phase B: Search Results Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let people sort search results, hide unavailable products, and see each product's price trend on its card.

**Architecture:** The results endpoint gains `sort`, `availability` and a `price_trend` field, calculated from existing tables. The page keeps the choice in its URL and treats each combination as its own query. Live updates are inserted only in the "recent" order; other orders offer a refresh button.

**Tech Stack:** FastAPI/Pydantic, MariaDB and SQLite, React 19, TanStack Query, React Router, Tailwind 4, Vitest, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-27-price-insights-ui-design.md` (sections 4 and 6)

## Global Constraints

- No new dependencies and no database schema changes.
- API defaults stay `sort=recent` and `availability=all`; calls without the new parameters return the same rows, order and cursors as today, plus `price_trend`.
- The page opens on `recent` and `available`. `available` means a per-search status of `active` or `on_hold`.
- `price_trend` holds up to 12 prices, oldest first, ending with the current one.
- New views must not make the server fetch store pages (Task 3).
- Prices use `formatPrice`. The SVG line uses `stepPath`. Text uses text tokens.
- SQL must work on both MariaDB and SQLite. Use the dialect's placeholders, never string-built values; `sort` picks from a fixed map.
- Python runs only in the Dev Container: `docker compose exec -T workspace ...`. Frontend commands run on the host from `frontend/`.
- The commit hook needs the container, so commit there with the host's git identity.
- Conventional Commits, no attribution trailers. Never weaken an assertion to make a test pass.

## Review Focus

1. Many products share the same price or have no drop: paging must not repeat or skip any. Task 1.
2. A page link with an unknown `sort` or `availability` value: use the default, don't show an error. Task 4.
3. A product moves between pages while someone scrolls: never show the same card twice. Task 4.
4. A product becomes unavailable while the "Available" list is open: remove its card. Task 5.
5. The first live price change on a product that had none: the card gains the old price, percentage and mini graph without a reload. Task 5.

## Measured on the real database

- Largest search: 2,604 products, 2,095 of them available. Sorting it by drop took 8 ms, and 12 recent prices for 100 products took 2 ms, so no new index is needed.
- Only 396 of 9,075 active products have a cached image. A card without one makes the server fetch the product's store page, up to 50 per page of results.
- 29 products have a last recorded price equal to the current one. They aren't drops.

## Files

| File | Change |
|---|---|
| `utils/db/models.py`, `utils/db/relational_backend.py` | Sorting, filter, cursors, recent prices |
| `scraper/api/routers/jobs.py`, `routers/articles.py`, `schemas.py` | Parameters, `price_trend`, cached-only previews |
| `frontend/src/lib/resultsView.ts` (new) | Allowed values, defaults, URL parsing |
| `frontend/src/components/ResultsControls.tsx` (new) | Sort and availability controls |
| `frontend/src/components/Sparkline.tsx` (new) | Mini graph |
| `frontend/src/lib/normalizeWsMessage.ts` | Old price and trend from a live message |
| `frontend/src/pages/Job.tsx`, `components/FeedCard.tsx`, `hooks/usePreviewImage.ts` | Use all of it |

---

### Task 1: Sort and filter in the API

**Files:**
- Modify: `utils/db/models.py`, `utils/db/relational_backend.py`, `scraper/api/routers/jobs.py`, `docs/API.md`
- Test: `tests/test_api.py`, in a new `JobResultsSortTests(ApiTestCase)`

**Interfaces:**
- Produces, on the protocol and the backend:

```python
ResultsSort = Literal["recent", "drop", "price_asc", "price_desc"]
ResultsAvailability = Literal["all", "available"]

def list_search_articles_page(
    self, search_id: int, *, cursor: str | None = None, limit: int = 20,
    sort: ResultsSort = "recent", availability: ResultsAvailability = "all",
) -> tuple[list[dict[str, Any]], str | None]: ...
# Raises ValueError for a malformed cursor or one from another sort or availability.
```

- [ ] **Step 1: Write failing tests.** Seed 7 products through a small helper: two with the same price, one 50% drop, one 10% drop, one price rise, one whose last recorded price is 0, and one never changed. One of them is `on_hold`, one `finished`, the rest `active`.

| Test | Expected |
|---|---|
| each sort, `limit=2`, following `next_cursor` | every product exactly once, in the order a single `limit=100` call returns |
| `sort=drop` | the 50% drop, the 10% drop, then the other five by newest id |
| `price_asc` / `price_desc` | ordered by price; equal prices by newest id |
| `availability=available` | the `finished` product is missing, the `on_hold` one is present |
| no parameters | same ids, order and cursor as `sort=recent&availability=all` |
| cursor from another sort, or from the same offset sort with another availability | `400` |
| cursors `garbage`, `x::y`, `drop:all:-1`, `drop:all:abc` | `400` |
| `sort=bogus` | `422` |

- [ ] **Step 2: Run** `docker compose exec -T workspace python -m unittest tests.test_api -v`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement.**
  - The previous price is the newest `article_history` row with a price, joined with `p.id = (SELECT MAX(h.id) ... WHERE h.price IS NOT NULL)`. A drop counts only when that price is above 0 and above the current one.
  - `recent` keeps its present cursor, now validated: the date must parse and the id must be a number. Other sorts use `"<sort>:<availability>:<offset>"`.
  - Every sort ends with `a.id DESC`, so ties are stable (`recent` keeps `sa.article_id DESC`, which is the same value).
  - The route turns `ValueError` into a `400` with the message `This page link has expired. Reload the results.`
- [ ] **Step 4: Run the tests again.** Expected: PASS.
- [ ] **Step 5: Check MariaDB, read-only.** Run every sort and availability on search 111 through the MySQL backend. Expected: pages of 100 return each product once, and each call takes under 100 ms.
- [ ] **Step 6: Document** both parameters, the `400` and `422` responses, and that offset pages can shift while prices change, in `docs/API.md`.
- [ ] **Step 7: Verify and commit.** `python -m unittest discover -v`, `pyright`, `ruff check .`, `black --check .`. Commit `feat(api): sort and filter search results`

### Task 2: Price trend in the API

**Files:**
- Modify: `utils/db/models.py`, `utils/db/relational_backend.py`, `scraper/api/routers/jobs.py`, `scraper/api/schemas.py`, `docs/API.md`, `frontend/src/api/types.ts`
- Test: `tests/test_api.py`; frontend fixtures the type checker reports

**Interfaces:**
- Produces: `get_recent_prices(article_ids: Sequence[int], *, limit: int = 12) -> dict[int, list[float]]` (recorded old prices, newest first), `ArticleSummaryOut.price_trend: list[float]`, and `price_trend: number[]` in TypeScript

- [ ] **Step 1: Write failing tests**

| Recorded old prices, oldest first | Current | `price_trend` |
|---|---|---|
| none | 50 | `[50]` |
| 100 | 85 | `[100, 85]` |
| 100, 100, 90 | 90 | `[100, 90]` |
| 100, 0, 90 | 80 | `[100, 90, 80]` |
| 1 to 15 | 16 | `[5, 6, ..., 16]` |
| 100, then a title-only change | 85 | `[100, 85]` |

Also test that `get_recent_prices([])` returns `{}`, and that a results page calls `get_recent_prices` once and `get_article_history` never.

- [ ] **Step 2: Run** `tests.test_api`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement** with one `ROW_NUMBER() OVER (PARTITION BY article_id ORDER BY id DESC)` query. The trend skips prices of 0 or less, adds the current price, merges equal neighbors, then keeps the last 12. `previous_price` and `percent_change` now come from the same query and must keep their present values, including `null` percent when the old price is 0.
- [ ] **Step 4: Update** `docs/API.md`, `types.ts` and the fixtures.
- [ ] **Step 5: Verify and commit.** All backend checks from Task 1, plus `npm test && npm run typecheck`. Commit `feat(api): add price trend to search results`

### Task 3: Previews that never contact a store

**Files:**
- Modify: `scraper/api/routers/articles.py`, `docs/API.md`, `frontend/src/api/articles.ts`, `frontend/src/hooks/usePreviewImage.ts`, `frontend/src/components/FeedCard.tsx`
- Test: `tests/test_api.py`, `usePreviewImage.test.tsx`, `FeedCard.test.tsx`, `api/articles.test.ts`

**Interfaces:**
- Produces: `GET /api/articles/{id}/preview?cached_only=true`, `getArticlePreview(articleId, options?: { cachedOnly?: boolean })`, `usePreviewImage(articleId, options?: { cachedOnly?: boolean })`, and an optional `cachedPreviewOnly?: boolean` prop on `FeedCard` (default `false`)

- [ ] **Step 1: Write failing tests**
  - With `cached_only=true` and nothing cached: returns `{"image_url": null}`, `fetch_og_image` isn't awaited, and the stored check time stays empty.
  - With `cached_only=true` and a cached image, even an expired one: returns that image.
  - Without the parameter: today's behavior (existing tests stay unchanged).
  - The hook uses a different query key for cached-only results, so a "no image" answer there doesn't hide an image on the normal view.
- [ ] **Step 2: Run the affected tests.** Expected: the new ones FAIL.
- [ ] **Step 3: Implement**, and document the parameter in `docs/API.md`.
- [ ] **Step 4: Verify and commit.** Backend checks, `npm test && npm run typecheck && npm run lint`. Commit `feat(api): serve cached previews without contacting stores`

### Task 4: Sort and availability controls

**Files:**
- Create: `frontend/src/lib/resultsView.ts`, `resultsView.test.ts`, `frontend/src/components/ResultsControls.tsx`, `ResultsControls.test.tsx`
- Modify: `frontend/src/api/jobs.ts`, `frontend/src/pages/Job.tsx`, `jobs.test.ts`, `Job.test.tsx`

**Interfaces:**
- Consumes: Tasks 1 and 3
- Produces:

```ts
export type ResultsSort = 'recent' | 'drop' | 'price_asc' | 'price_desc'
export type ResultsAvailability = 'available' | 'all'
export interface ResultsView { sort: ResultsSort; availability: ResultsAvailability }
export function parseResultsView(params: URLSearchParams): ResultsView
export function withResultsView(params: URLSearchParams, view: ResultsView): URLSearchParams
```

`ResultsControls({ view, onChange }: { view: ResultsView; onChange: (view: ResultsView) => void })`. `GetJobResultsOptions` gains `sort` and `availability`.

- [ ] **Step 1: Write failing tests**
  - `parseResultsView`: empty and unknown values give `recent` and `available`; valid values are kept.
  - `withResultsView`: leaves defaults out of the URL and keeps unrelated parameters.
  - Controls: a select labeled `Sort by` with `Most recent`, `Biggest drop`, `Price: low to high`, `Price: high to low`; a button group labeled `Availability` with `Available` and `All`, using `aria-pressed`. `axe` finds no violations.
  - Page: the first request sends `sort=recent&availability=available`. Choosing `Biggest drop` sends `sort=drop` without a cursor, puts `sort=drop` in the URL, and keeps the controls on screen and focused while loading.
  - Opening `?sort=price_asc&availability=all` requests exactly that.
  - Two pages that both contain article 5 show one card, from the earlier page.
  - An empty `Available` list says `No available products` with a `Show all` button that switches to `All`. An empty `All` list keeps today's message.
  - Cards get `cachedPreviewOnly` in every order except `recent`.
- [ ] **Step 2: Run the affected tests.** Expected: the new ones FAIL.
- [ ] **Step 3: Implement.** The query key becomes `['jobResults', searchId, sort, availability]`. URL changes replace the history entry, so Back leaves the page. The loading skeleton covers the cards only. Update the page's comment about query keys.
- [ ] **Step 4: Verify and commit.** `npm test && npm run typecheck && npm run lint`. Commit `feat(frontend): sort and filter search results`

### Task 5: Live updates that respect the view

**Files:**
- Modify: `frontend/src/lib/normalizeWsMessage.ts`, `frontend/src/pages/Job.tsx`, `normalizeWsMessage.test.ts`, `Job.test.tsx`

**Interfaces:**
- Consumes: `price_trend`, `ResultsView`
- Produces: `normalizeWsMessage` fills `previous_price`, `percent_change` and `price_trend` from the message's own `history` (newest first, old prices)

- [ ] **Step 1: Write failing message tests**
  - History `[{price: 499.99}]`, current 449.99: previous 499.99, change -10, trend `[499.99, 449.99]`.
  - Newest entry is title-only: the next priced entry is used. Prices sent as strings are read as numbers.
  - No history: previous and change are `null`, trend is `[price]`.
  - The trend follows Task 2's rules: zeros skipped, equal neighbors merged, 12 at most.
  - `previous_price` and `percent_change` sent explicitly still win.
- [ ] **Step 2: Write failing page tests**
  - In `recent`, a live price change on a listed product keeps the card in place and shows the new old price and percentage. This is the existing bug.
  - In `recent` with `available`, a `finished` message removes a listed card and never adds one. With `all`, the card stays.
  - In `drop`, messages about two different products, one of them sent twice, change no cards and show a button `2 updates, refresh`. Pressing it loads the first page again and removes the button.
  - Changing the sort clears the count and shows freshly loaded results.
  - The count is announced through the existing live region: `2 updates available`.
- [ ] **Step 3: Run the affected tests.** Expected: the new ones FAIL.
- [ ] **Step 4: Implement.** Round the percentage to one decimal, as the API does. Count updates by distinct `article_id`; in `available`, ignore `finished` products that aren't in the list. Refresh with TanStack's query reset, so only the first page reloads.
- [ ] **Step 5: Verify and commit.** `npm test && npm run typecheck && npm run lint`. Commit `fix(frontend): keep old prices on live updates`

### Task 6: Mini graph on cards

**Files:**
- Create: `frontend/src/components/Sparkline.tsx`, `Sparkline.test.tsx`
- Modify: `frontend/src/components/FeedCard.tsx`, `FeedCard.test.tsx`, `frontend/e2e/walkthrough.spec.ts`, the design document's status line

**Interfaces:**
- Consumes: `price_trend`, `stepPath`, `formatPrice`
- Produces: `Sparkline({ prices }: { prices: number[] })`

- [ ] **Step 1: Write failing tests**
  - `[100, 90, 80]` gives an image named `Price trend: $100.00 MXN to $80.00 MXN, 3 prices`.
  - `[]` and `[100]` render nothing.
  - The highest price sits at the top and the lowest at the bottom, inside the image with room for the line's width. No attribute contains NaN.
  - A card shows the mini graph beside its price when the trend has two or more prices, and `axe` finds no violations.
- [ ] **Step 2: Run the affected tests.** Expected: the new ones FAIL.
- [ ] **Step 3: Implement.** 96 by 28 px, equal steps, 1.5 px `accent` line, no axes or hover. It must not squeeze the price: on narrow cards it wraps below.
- [ ] **Step 4: Extend the e2e walkthrough.** Choose `Biggest drop`, check the URL and that the mocked request received `sort=drop`, and check that the mini graph is visible.
- [ ] **Step 5: Run everything.** Backend checks, then `npm test`, `typecheck`, `lint`, `build` and `test:e2e`. If another project holds port 5173, run e2e with a temporary config on a free port and don't commit it.
- [ ] **Step 6: Look at it with real data, scraper off:** `docker compose exec workspace uvicorn app:app --host 0.0.0.0 --port 8000 --lifespan off`. Block preview requests without `cached_only=true` in the browser, so no store is contacted. Check search 111 in every order, both availability choices, desktop and 375 px, light and dark.
- [ ] **Step 7: Set the design status** to `Phases A and B implemented; phases C-D not started.` and commit `feat(frontend): show price trends on result cards`

## Suggested models

Tasks 3 and 6 are small and fully specified: Haiku. Tasks 1, 2, 4 and 5: Sonnet. Final review: Opus.
