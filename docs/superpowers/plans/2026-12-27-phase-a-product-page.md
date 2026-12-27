# Phase A: Product Page Price Insights Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Show how a product's price changed over time, say how the current price compares, and label prices as MXN.

**Architecture:** Pure functions turn the article API response into a clean price series, and a dependency-free SVG component draws it. The only API change adds `last_seen_at` to each `appears_in` entry, so an unavailable product's line ends when it was last seen.

**Tech Stack:** FastAPI/Pydantic, React 19, TypeScript, Tailwind 4, Vitest, Testing Library, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-27-price-insights-ui-design.md` (sections 1-3)

## Global Constraints

- No new dependencies and no database schema changes.
- Price format is exactly `$485.51 MXN`.
- Ranges are 30 days, 90 days and All; the default is 90 days.
- The history list stays below the graph.
- Verdicts describe recorded prices only; never say "buy".
- Use existing theme tokens (`accent`, `border`, `muted`, `fg`, `surface`). Text uses text tokens, not the line color.
- Python runs only in the Dev Container, from the repo root: `docker compose exec -T workspace ...`
- Frontend commands run on the host from `frontend/`; the container has no Node.
- Conventional Commits, no attribution trailers. Never weaken an assertion to make a test pass.

## Review Focus

1. Database timestamps look like `2026-12-26 12:04:28.084073` (space, microseconds, no zone): read as local time. Task 3.
2. A finished product with no `appears_in` entries: the line ends at the last price change, not today. Task 3.
3. A last-seen time earlier than the last price change: the graph never runs backwards. Task 3.
4. A product tracked for less time than the chosen range: the graph starts at its first price, with no empty space. Task 3.
5. A price that rises or falls by less than 0.5% from a record: say "less than 1%", never "0%". Task 3.

## Files

| File | Responsibility |
|---|---|
| `frontend/src/lib/formatPrice.ts` (new) | The one price formatter |
| `frontend/src/lib/priceSeries.ts` (new) | History to price points, end time, range slicing |
| `frontend/src/lib/priceVerdict.ts` (new) | Verdict sentence |
| `frontend/src/lib/stepPath.ts` (new) | SVG step-line path; phase B's mini graph reuses it |
| `frontend/src/components/PriceChart.tsx` (new) | Graph, ranges, hover and keyboard |
| `frontend/src/pages/Article.tsx` | Puts it together |
| `scraper/api/schemas.py`, `scraper/api/routers/articles.py` | `last_seen_at` |

---

### Task 1: Branch and shared MXN formatter

**Files:**
- Create: `frontend/src/lib/formatPrice.ts`, `frontend/src/lib/formatPrice.test.ts`
- Modify: `frontend/src/pages/Article.tsx`, `frontend/src/components/FeedCard.tsx`
- Test: `Article.test.tsx`, `Job.test.tsx`, `FeedCard.test.tsx`, `e2e/walkthrough.spec.ts`

**Interfaces:**
- Produces: `formatPrice(value: number): string`

- [ ] **Step 1: Create the branch and commit the approved documents**

```bash
git switch -c feat/price-insights-ui fix/bot-challenge-cooldowns
git add docs/superpowers
git commit -m "docs: add price insights design and phase a plan"
```

- [ ] **Step 2: Write the failing test**

```ts
it.each([
  [485.51, '$485.51 MXN'],
  [1000, '$1,000.00 MXN'],
  [0, '$0.00 MXN'],
])('formats %s', (value, expected) => expect(formatPrice(value)).toBe(expected))
```

- [ ] **Step 3: Run `npm test -- formatPrice`.** Expected: FAIL, module not found.
- [ ] **Step 4: Implement `formatPrice`** with `en-US` number formatting and exactly two decimals. Remove both local `CURRENCY_FORMATTER`/`formatPrice` copies and import this one.
- [ ] **Step 5: Add ` MXN` to every existing price expectation** in the four test files (find them with `rg -n '\$[0-9]' src e2e`). Change nothing else in those assertions.
- [ ] **Step 6: Run `npm test && npm run typecheck && npm run lint`.** Expected: all pass.
- [ ] **Step 7: Commit** `feat(frontend): label prices as mxn`

### Task 2: Expose when a product was last seen

**Files:**
- Modify: `scraper/api/schemas.py`, `scraper/api/routers/articles.py`, `docs/API.md`, `frontend/src/api/types.ts`
- Test: `tests/test_api.py`; fixtures in `Article.test.tsx`, `e2e/walkthrough.spec.ts`, and any other the type checker reports

**Interfaces:**
- Produces: `ArticleAppearsInOut.last_seen_at: str` (Python) and `last_seen_at: string` (TypeScript)

- [ ] **Step 1: Add the failing assertion** to `test_article_detail_includes_history_and_appears_in`:

```python
self.assertEqual(body["appears_in"][0]["last_seen_at"], "2026-01-01T00:00:00Z")
```

- [ ] **Step 2: Run** `docker compose exec -T workspace python -m unittest tests.test_api -v`. Expected: FAIL with `KeyError: 'last_seen_at'`.
- [ ] **Step 3: Add the field** to the schema and fill it with `str(row["last_seen_at"])`. `list_searches_for_article` already selects it, so no SQL changes.
- [ ] **Step 4: Mirror it in `types.ts`**, add `last_seen_at: '2026-11-18T10:00:00Z'` to fixtures, and add the field to the `GET /api/articles/{article_id}` row in `docs/API.md`.
- [ ] **Step 5: Verify.** In the container: `python -m unittest discover -v`, `pyright`, `ruff check .`, `black --check .`. In `frontend/`: `npm test && npm run typecheck`. Expected: all pass.
- [ ] **Step 6: Commit** `feat(api): expose when a product was last seen`

### Task 3: Price series and verdict

**Files:**
- Create: `frontend/src/lib/priceSeries.ts`, `priceSeries.test.ts`, `priceVerdict.ts`, `priceVerdict.test.ts`

**Interfaces:**
- Consumes: `ArticleDetailOut` including `appears_in[].last_seen_at`
- Produces:

```ts
export interface PricePoint { at: number; price: number }   // at: epoch ms when the price began
export type PriceRange = '30d' | '90d' | 'all'
export interface PriceWindow { start: number; end: number; points: PricePoint[] }

export function parseApiDate(value: string): number          // NaN when invalid
export function buildPriceSeries(
  article: Pick<ArticleDetailOut, 'price' | 'created_at' | 'last_updated' | 'history'>,
): PricePoint[]                                              // oldest first, never empty
export function seriesEnd(
  article: Pick<ArticleDetailOut, 'status' | 'appears_in'>, series: PricePoint[], now: number,
): number
export function windowSeries(series: PricePoint[], end: number, range: PriceRange): PriceWindow
export function priceVerdict(price: number, lowest: number, highest: number): string
```

- [ ] **Step 1: Write failing series tests.** `t(day)` returns `2026-12-<day>T00:00:00Z`; history is newest first, as the API sends it.

| Test | Input | Expected |
|---|---|---|
| no history | price 100, created `t(1)`, last_updated null | `[{t1, 100}]` |
| price changes | history `(t3, 90)`, `(t1, 100)`; now 80, updated `t(5)` | `[{t1,100}, {t3,90}, {t5,80}]` |
| title change before a price change | `(t3, 100)`, `(t1, title only)`; now 80, updated `t(5)` | `[{t1,100}, {t5,80}]` |
| title change after the last price change | `(t3, title only)`, `(t1, 100)`; now 80, updated `t(5)` | `[{t1,100}, {t3,80}]` |
| equal neighbors | `(t3, 100)`, `(t1, 100)`; now 80, updated `t(5)` | `[{t1,100}, {t5,80}]` |
| invalid date | a row with `recorded_at: 'bad'` | that row is skipped |
| out-of-order dates | a later row dated before its predecessor | its `at` is raised to the predecessor's |

`parseApiDate('2026-12-26 12:04:28.084073')` equals `new Date(2026, 11, 26, 12, 4, 28, 84).getTime()`.

- [ ] **Step 2: Write failing end and range tests**

- `seriesEnd`: `active` gives `now`. Any other status gives the latest `last_seen_at`; with no `appears_in`, the last point's `at`. The result is never before the last point.
- `windowSeries`, points at day 0 (100) and day 50 (80), end day 60: `30d` gives start day 30 and points `[{day30,100}, {day50,80}]`; `90d` and `all` start at day 0.
- A point exactly at the range start isn't duplicated.

- [ ] **Step 3: Write failing verdict tests**

```ts
it.each([
  [100, 100, 100, 'No price changes recorded'],
  [80, 80, 100, 'Lowest price recorded'],
  [100, 80, 100, 'Highest price recorded, 25% above its lowest'],
  [104, 100, 133, '4% above its lowest, 22% below its highest'],
  [100.2, 100, 200, 'less than 1% above its lowest, 50% below its highest'],
  [50, 0, 100, '50% below its highest'],
])('%s in %s-%s', (price, low, high, text) => expect(priceVerdict(price, low, high)).toBe(text))
```

- [ ] **Step 4: Run `npm test -- priceSeries priceVerdict`.** Expected: FAIL, modules not found.
- [ ] **Step 5: Implement.** The series rule: walk history oldest to newest, holding `pendingStart`. A title-only row sets `pendingStart` if it's empty. A priced row starts at `pendingStart ?? recorded_at`, then clears it. The current price starts at `pendingStart ?? last_updated ?? created_at`. Then clamp dates and merge equal neighbors.
- [ ] **Step 6: Run the same tests.** Expected: PASS.
- [ ] **Step 7: Commit** `feat(frontend): derive price series and verdict`

### Task 4: Price graph component

**Files:**
- Create: `frontend/src/lib/stepPath.ts`, `stepPath.test.ts`, `frontend/src/components/PriceChart.tsx`, `PriceChart.test.tsx`

**Interfaces:**
- Consumes: `PricePoint`, `PriceRange`, `windowSeries`, `formatPrice`
- Produces: `stepPath(points: { x: number; y: number }[], endX: number): string` and `PriceChart({ series, end }: { series: PricePoint[]; end: number })`

- [ ] **Step 1: Write the failing path test**

```ts
expect(stepPath([{ x: 0, y: 10 }, { x: 50, y: 20 }], 100)).toBe('M0,10 H50 V20 H100')
expect(stepPath([{ x: 0, y: 10 }], 100)).toBe('M0,10 H100')
expect(stepPath([], 100)).toBe('')
```

- [ ] **Step 2: Write failing component tests.** Series: 100 at day 0, 80 at day 50, 90 at day 55; end day 60.

- The group "Price range" has buttons `30 days`, `90 days` and `All`; `90 days` starts with `aria-pressed="true"`, and choosing another moves it.
- `getByRole('slider', { name: 'Price history' })` starts on the newest price; its `aria-valuetext` contains `$90.00 MXN`.
- ArrowLeft moves to `$80.00 MXN`, Home to `$100.00 MXN`, End back to `$90.00 MXN`. Moving past either end stays put.
- Changing range selects the newest price again.
- Text shows `Lowest $80.00 MXN` and `Highest $100.00 MXN`.
- One point: the graph renders and shows `No price changes recorded`.
- Several points overall but one in the range: shows `No price changes in this range`.
- `axe` finds no violations.

- [ ] **Step 3: Run `npm test -- stepPath PriceChart`.** Expected: FAIL, modules not found.
- [ ] **Step 4: Implement `stepPath`, then `PriceChart`:**
  - The wrapper around the SVG is the focusable slider; the SVG is `aria-hidden`.
  - Measure width with `ResizeObserver`, falling back to 640 px; height is 240 px. This keeps text readable on phones.
  - 2 px `accent` line, three price gridlines, first and last date on the time axis. The price axis fits the data with 8% padding, or 5% either side when flat. It doesn't start at zero.
  - Mark the lowest and highest points. Put their labels in a line under the graph so they can't collide with it.
  - Pointer movement selects the price **in effect** at that time (the latest point at or before it), with a vertical guide and a tooltip kept inside the graph. Use pointer events and `touch-action: pan-y` so phones can still scroll.
  - Tooltip and `aria-valuetext`: price first, then "since" and the date.
- [ ] **Step 5: Run the same tests, then `npm run typecheck && npm run lint`.** Expected: PASS.
- [ ] **Step 6: Commit** `feat(frontend): add accessible price history graph`

### Task 5: Put it on the product page

**Files:**
- Modify: `frontend/src/pages/Article.tsx`, `Article.test.tsx`, `frontend/e2e/walkthrough.spec.ts`

**Interfaces:**
- Consumes: everything produced by Tasks 1-4

- [ ] **Step 1: Write failing page tests**

- A `Price history` heading and slider appear, and the `History` heading still follows them.
- The fixture (399.99, lowest 379.99, highest 499.99) shows `5% above its lowest, 20% below its highest` inside the current-price block.
- With `history: []`, the graph and `No history yet` both appear.
- With `status: 'finished'` and `last_seen_at: '2026-11-18T10:00:00Z'`, the text `Last seen Nov 18, 2026` appears.

Scope existing price assertions to the price block where the graph now repeats a value.

- [ ] **Step 2: Run `npm test -- Article`.** Expected: the new tests FAIL.
- [ ] **Step 3: Implement.** Put the "Price history" section between the price block and "History". Read the clock once per page load, so re-rendering doesn't move the graph. Show the last-seen text only when the product isn't `active` and has an `appears_in` entry.
- [ ] **Step 4: Update the e2e check.** `getByText('History')` now matches two headings: use exact heading names for both, and check that the slider is visible.
- [ ] **Step 5: Run everything.** In `frontend/`: `npm test && npm run typecheck && npm run lint && npm run build && npm run test:e2e`. In the container: `python -m unittest discover -v`. Expected: all pass.
- [ ] **Step 6: Look at it with real data.** Open an active product with many price changes, a finished one, and one with no price changes. Check desktop and 375 px width, light and dark, hover and arrow keys. Serve the built page without starting the scraper: `docker compose exec workspace uvicorn app:app --host 0.0.0.0 --port 8000 --lifespan off`, then open `http://127.0.0.1:8010` (check the port with `docker compose ps`). A preview image that isn't cached makes the server fetch that product's store page, so pick products with a recent `preview_checked_at`.
- [ ] **Step 7: Commit** `feat(frontend): show price history on product page`

## Not in this phase

Phases B (results), C (home) and D (search) get their own plans. A placeholder price can still flatten a graph in "All"; the design excludes those products only from deals.
