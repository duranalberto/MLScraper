# Phase D: Product Search Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Find any saved product by typing part of its title in the command palette, and open its page.

**Architecture:** A new `/api/articles/search` endpoint matches titles with `LIKE` on the existing table. A small hook waits for a pause in typing, cancels outdated requests and feeds a "Products" group in the palette. Stores and jobs keep their present local filtering.

**Tech Stack:** FastAPI/Pydantic, MariaDB and SQLite, React 19, TanStack Query, cmdk 1.1, Vitest, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-27-price-insights-ui-design.md` (section 8)

## Global Constraints

- No new dependencies, no database schema changes, and no changes to saved data.
- Searching never contacts a store and requests no preview image.
- Existing endpoints keep their behavior. `GET /api/articles/search` must not be captured by `/{article_id}`.
- SQL must work on both MariaDB and SQLite. Use the dialect's placeholders, never string-built values.
- Prices use `formatPrice`. Text uses text tokens. Color never carries meaning alone.
- Google-style docstrings on public Python. Python runs only in the Dev Container: `docker compose exec -T workspace ...`. Frontend commands run on the host from `frontend/`.
- Don't start, stop or recreate containers. The app container is on port 8010, because another project uses 8000.
- Commit with `git add` and `git commit` in **one** container command, using the host's git identity, then confirm with `git show --stat HEAD` that only the intended files changed. In phase C, adding on the host and committing in the container once recorded an empty commit.
- Conventional Commits, no attribution trailers. Never weaken an assertion to make a test pass.

## Review Focus

1. Someone types without an accent ("edicion") for a title that has one: MariaDB finds it, but the palette's own filter would then hide it. Task 2.
2. A slow answer for "nin" arrives after "nintendo" was typed: it must never be shown. Task 2.
3. Someone presses Enter before products arrive, or while they arrive: the highlighted item must not change under them. Task 2.
4. Old listings from turned-off searches are still marked active: they must not outrank current products, and must show their age. Tasks 1 and 2.
5. The search fails or the database is down: stores and jobs still work, and "No results found" isn't shown for a failure. Task 2.

## Measured on the real database (2026-12-27, read-only)

- 18,068 products, longest title 307 characters. 33 titles contain `%` or `_`; none contains a backslash.
- "nintendo switch" matches 1,872 products. 685 are marked active, but only 146 are active in a search that is turned on. So "active" here uses the same rule as deals.
- With that rule, the query took 10 ms for "nintendo switch" and 16 ms for "de" (6,126 matches). No index is needed.
- MariaDB ignores accents and case ("edicion" and "edición" both find 417). SQLite ignores case for plain letters only, so accent matching is checked on MariaDB, not in the unit tests.

## Files

| File | Change |
|---|---|
| `utils/db/models.py`, `utils/db/relational_backend.py` | `search_articles_by_title` |
| `scraper/api/routers/articles.py`, `schemas.py`, `docs/API.md` | Search endpoint |
| `frontend/src/api/articles.ts`, `api/types.ts` | `searchArticles` |
| `frontend/src/hooks/useArticleSearch.ts` (new) | Typing delay, cancellation, states |
| `frontend/src/components/CommandPalette.tsx` | Products group |
| `frontend/src/test/server.ts`, `e2e/walkthrough.spec.ts` | Default handler, one search |

---

### Task 1: Search in the API

**Files:**
- Modify: `utils/db/models.py`, `utils/db/relational_backend.py`, `scraper/api/routers/articles.py`, `scraper/api/schemas.py`, `docs/API.md`
- Test: `tests/test_api.py`, in a new `ArticleSearchApiTests(ApiTestCase)`

**Interfaces:**
- Produces: `GET /api/articles/search?q=&limit=10` returning `list[ArticleSearchOut]`

```python
class ArticleSearchOut(BaseModel):
    article_id: int
    provider: str
    title: str
    price: float
    is_current: bool             # active, and active in a search that is turned on
    last_seen_at: Optional[str]  # newest sighting in any search, as stored

def search_articles_by_title(
    self, words: Sequence[str], *, limit: int = 10,
) -> list[dict[str, Any]]: ...
```

`q` is trimmed, then must have 2-100 characters. `limit` is 1-20.

- [ ] **Step 1: Write failing tests**

| Case | Expected |
|---|---|
| title `Consola Nintendo Switch OLED`, `q=switch nintendo` | found; also with `SWITCH`, part of a word (`nint`), and extra spaces |
| `q=nintendo xbox` | not found: every word must match |
| `q=100%` with titles `Funda 100% algodón` and `Funda 1000 piezas` | only the first |
| `q=a_b` with titles `a_b` and `axb`; the same for `!` and `\` | only the literal match |
| a word containing a quote (`d'or`) | matched literally, no error |
| current product last updated in May; `finished` one updated today | the current one first |
| active only in a disabled search, updated today; current one older | the current one first, the other with `is_current` false |
| two current products | newest `last_updated` first, using `created_at` when it is null; equal times by newest id |
| product in two enabled searches | listed once, with the newest `last_seen_at` |
| 12 matches | 10 by default, 3 with `limit=3` |
| no match | `[]` |
| `q` missing, `" a "`, 101 characters, `limit=0`, `limit=21` | `422` |
| `/api/articles/{id}` and its `404` | unchanged |

- [ ] **Step 2: Run** `docker compose exec -T workspace python -m unittest tests.test_api -v`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement.** One `a.title LIKE {p} ESCAPE '!'` per distinct word, with `!`, `%` and `_` escaped by `!` in the bound value. Reuse `_ACTIVE_MEMBERSHIPS`. Order by `is_current`, then `COALESCE(a.last_updated, a.created_at)`, then id, all descending. Declare the route before `/{article_id}`.
- [ ] **Step 4: Run the tests again.** Expected: PASS.
- [ ] **Step 5: Check MariaDB, read-only,** through the MySQL backend: `nintendo switch`, `edicion` and `edición` (same ids), `100%`, and `de` with `limit=20`. Expected: each under 100 ms, no repeats, current products first.
- [ ] **Step 6: Document** the endpoint in `docs/API.md`, including that accents are ignored on MariaDB but not on SQLite.
- [ ] **Step 7: Verify and commit.** `python -m unittest discover -v`, `pyright`, `ruff check .`, `black --check .`. Commit `feat(api): search products by title`

### Task 2: Products in the command palette

**Files:**
- Create: `frontend/src/hooks/useArticleSearch.ts`, `useArticleSearch.test.tsx`
- Modify: `frontend/src/api/articles.ts`, `articles.test.ts`, `api/types.ts`, `components/CommandPalette.tsx`, `CommandPalette.test.tsx`, `test/server.ts`, `e2e/walkthrough.spec.ts`, the design document's status line

**Interfaces:**
- Consumes: Task 1's endpoint
- Produces: `searchArticles(q: string, signal?: AbortSignal): Promise<ArticleSearchOut[]>` and

```ts
export function useArticleSearch(text: string): {
  products: ArticleSearchOut[]   // only for exactly this text, otherwise []
  isSearching: boolean           // from the first valid character until the answer
  isError: boolean
}
```

- [ ] **Step 1: Write failing hook tests** with fake timers.
  - Fewer than 2 characters after trimming: no request, `isSearching` false.
  - Typing `n`, `ni`, `nin` within 250 ms sends one request, for `nin`, 250 ms after the last key.
  - Changing the text empties `products` at once and cancels the request in flight. A late answer for older text is never returned.
  - A failure sets `isError` without automatic retries; typing something else clears it.
- [ ] **Step 2: Write failing palette tests**
  - The placeholder becomes `Search stores, jobs and products...`.
  - Typing `switch` shows a `Products` group below Stores and Jobs, in the API's order, also after a second search. Each row shows title, store name and price.
  - A row with `is_current` false also shows `Last seen May 24, 2026`; without a valid date it shows `No longer tracked`.
  - A title the palette's own filter wouldn't match (`Edición` for `edicion`) is still listed.
  - Choosing a product, by click or by arrow keys and Enter, opens `/articles/{id}` and closes the palette.
  - An item highlighted before products arrive stays highlighted. When nothing else matches, the first product becomes highlighted.
  - While searching: `Searching products…`, and no `No results found.`. No match anywhere: `No results found.`.
  - On failure: `Couldn't search products.`, no `No results found.`, and stores and jobs still filter and open.
  - Closing and reopening starts with an empty box and no products.
  - No `/preview` request is sent, and `axe` finds no violations.
- [ ] **Step 3: Run the affected tests.** Expected: the new ones FAIL.
- [ ] **Step 4: Implement.**
  - Give product items the value `product:{id}` and pass `Command.Dialog` a `filter` that returns the smallest positive score for them and calls cmdk's exported `defaultFilter` for the rest. Don't use `forceMount`: cmdk would then put products first and count them as no results.
  - The input becomes controlled, and is cleared when the palette closes.
  - Query key `['articleSearch', text]`, `retry: false`, passing TanStack's `signal`.
  - Titles are cut at two lines. Update the component's comment, which says product search is out of scope. Add a default empty handler to `test/server.ts`.
- [ ] **Step 5: Extend the e2e walkthrough.** Open the palette, search with a mocked answer, check the request's `q`, choose the product and land on its page.
- [ ] **Step 6: Run everything.** Backend checks, then `npm test`, `typecheck`, `lint`, `build` and `test:e2e`, with independent checks at the same time. If another project holds port 5173, run e2e with a temporary config and `npm run dev -- --port 5199 --strictPort`, and don't commit it.
- [ ] **Step 7: Look at it with real data, scraper off:** `docker compose exec workspace uvicorn app:app --host 0.0.0.0 --port 8000 --lifespan off`, at `localhost:8010`. Block `/preview` requests in the browser before opening a product. Try `nintendo switch`, `edicion`, `100%` and a search with no match, at desktop and 375 px, light and dark, by keyboard and pointer.
- [ ] **Step 8: Set the design status** to `All phases implemented.` and commit `feat(frontend): find products in the command palette`

## Suggested models

Both tasks and their reviews: Sonnet. Final review: Opus.
