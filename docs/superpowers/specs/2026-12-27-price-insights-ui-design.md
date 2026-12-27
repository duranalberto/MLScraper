# Price insights UI: design and phased plan

Status: approved 2026-12-27. All phases implemented.

## Why

The site should answer "is this really cheap, or just marked down?" and make good prices easy to find. The database already holds the data; the UI shows it only as text.

## Scope

**Goals (ideas 1-8)**

1. Price graph on the product page
2. Price verdict beside the current price
3. Prices labelled as MXN
4. Sort and filter on search results
5. Deals on the home page
6. Mini graphs on product cards
7. Store health on the home page
8. Product search in the command palette

**Non-goals:** watchlists, target-price alerts, matching products between stores, scraper or notification changes, database schema changes.

**Must not happen**

- New pages must not send extra traffic to stores. A card's preview image can make the server fetch the product page, so the deals list has no images.
- Existing API calls must keep their behavior. New fields and parameters are additive.

## What the data looks like (measured 2026-12-26)

| Fact | Effect on the design |
|---|---|
| 53,657 history rows, 7,050 products, since 2026-04-21 | Enough for useful graphs |
| 9,075 of 18,068 products are active | Results need an availability filter |
| 319 active products whose latest price change was a drop in the last 7 days; 211 were 5% or more | A 5% minimum removes noise |
| 2,117 active products at their lowest price, 1,983 of them 5% or more below their highest | The list must be ranked and limited |
| 8 of 22 enabled searches had `blocked` as their last result | "Last check blocked" and "paused until" are different facts; show both |
| 3 Mercado Libre products cost over $1,000,000 (maximum $654,321,978) | Placeholder prices can distort graphs and rankings |

### How to read price history

An `article_history` row holds the **old** price, and `recorded_at` is when that old value took effect, not when it was replaced. The current price is not in the history.

A title-only change writes a row with a null price and also moves `last_updated`. So a price's real start is the `recorded_at` of the earliest title-only row directly before it, when there is one. The graph and the deals query must both handle this.

## Approaches

**Graph drawing**

| Option | Trade-off |
|---|---|
| **Own SVG component (chosen)** | No dependency, uses the existing theme colors, and one step-line function serves both graph sizes. We write the hover and keyboard handling. |
| Recharts | Hover and axes are ready-made, but it adds a large dependency for one chart type. |
| uPlot | Small and fast, but canvas-based, so accessibility and theming need extra work. Its speed isn't needed: the most distinct old prices on one product is 124. |

**Finding deals**

| Option | Trade-off |
|---|---|
| **Calculate on request (chosen)** | No schema change and works on existing data. A trial script with the join and six summary queries ran in 0.13 s in total. |
| Store the drop on each product | Faster reads, but needs a schema change, backfill and scraper changes. |
| Use `notification_events` | Already stored, but depends on notification rules: it has no price drops for the last 7 days, although prices did drop. |

## Design

### 1. Price graph (product page)

- Stepped line from the first known price to the current one.
- Ranges: 30 days, 90 days, All. The default is 90 days. The price in effect when the range starts is carried in from the left edge.
- Hover, touch or arrow keys show the exact price and date. The lowest and highest points in the range are marked.
- For an unavailable product, the line ends when it was last seen, not today. This needs `last_seen_at` added to each `appears_in` entry; the query already reads it.
- With no price change, show a flat line and "No price changes recorded".
- The history list stays below as the text equivalent.

### 2. Price verdict

- "Lowest price recorded", or "4% above its lowest, 22% below its highest".
- "No price changes recorded" when lowest equals highest.
- It describes recorded prices only and never says "buy".

### 3. Currency

One shared formatter replaces the two copies in the product page and card. Format: `$485.51 MXN`, matching the Telegram messages.

### 4. Sort and filter (search results)

`GET /api/jobs/{search_id}/results` gains:

| Parameter | Values | API default |
|---|---|---|
| `sort` | `recent`, `drop`, `price_asc`, `price_desc` | `recent` |
| `availability` | `all`, `available` (`active` and `on_hold`) | `all` |

- `drop` ranks by the latest price change; products without a drop come last.
- `recent` keeps today's cursor. Other sorts use an offset inside the opaque cursor, and the client removes duplicates. Prices changing mid-scroll can shift a row; reloading corrects it.
- A cursor from another sort, or a malformed one, returns `400`.
- **Visible change:** the site opens on "Available", so finished products are hidden until "All" is chosen. The choice is kept in the page URL.
- Live updates are inserted only in `recent` order. Other sorts show "N updates, refresh" so cards don't jump.

### 5. Deals (home page)

`GET /api/deals?kind=drops|lowest&days=7&min_percent=5&store=&limit=12`

- "Active" here also means active in a search that is turned on. 6,814 of the 9,075 active products belong only to turned-off searches and were last seen in May 2026 or earlier.
- `drops`: active products whose latest price change is a drop inside the window, biggest percentage first.
- `lowest`: active products at their lowest recorded price, ranked by percentage below their highest.
- Limits: `days` 1-90, `min_percent` 0-100, `limit` 1-50.
- The time cutoff comes from the app clock: stored times are app-local, while the database clock is UTC. The app moves to Mexico City time in phase C; times already saved in Los Angeles time are not converted (decided 2026-12-27).
- Leave out products whose highest price is over $1,000,000, so placeholder prices don't rank first.
- Shown as compact rows: title, store, old and new price, percentage. Two tabs, no images.
- Each deal carries `last_seen_at`, and a row unseen for more than 2 days says "Last seen" with the date.

### 6. Mini graphs (cards)

- Each result gains `price_trend`: up to 12 prices, oldest first, ending with the current one.
- Shown only with two or more prices. It shows shape, not time scale, and has a text label for screen readers.
- One history query per page replaces the current one per product.
- **Existing bug fixed here:** a live update currently clears a card's old price and percentage. The card will keep them, and a live price change will update both along with the mini graph.

### 7. Store health (home page)

`GET /api/stores` gains `enabled_job_count`, `blocked_job_count`, `last_checked_at`, `paused_until` and `pause_covers_all`.

- The card reads, for example, "2 of 12 searches blocked at last check", plus "Paused until 14:09" only while a pause is active.
- `paused_until` is the latest active pause for the store. If not every enabled search is paused until then (`pause_covers_all` is false), the card says "Some searches paused until".
- `incomplete_job_count` adds "3 of 12 searches incomplete at last check" for enabled searches that stopped early without being blocked, not counting repeated pages.

### 8. Product search (command palette)

`GET /api/articles/search?q=&limit=10`

- Matches every word in the title, in any order. Minimum 2 characters, maximum limit 20. `%` and `_` are treated as ordinary characters.
- Active products come first, then the most recently updated. "Active" follows the same rule as deals: active in a search that is turned on. The rest show when they were last seen.
- The palette waits 250 ms after typing and ignores outdated responses. Stores and jobs still work if this request fails.

## Build order

Each phase is test-first, works on its own, and is one commit or PR.

| Phase | Ideas | Main files | Done when |
|---|---|---|---|
| **A. Product page** | 1, 2, 3 | New `lib/formatPrice.ts`, `lib/priceSeries.ts`, `components/PriceChart.tsx`; `pages/Article.tsx`; `appears_in` in `schemas.py` and `routers/articles.py` | Title-only changes, range edges, no-change and unavailable products are tested; the graph works by keyboard in both themes |
| **B. Results** | 4, 6 | `relational_backend.py`, `models.py`, `routers/jobs.py`; `pages/Job.tsx`, `FeedCard.tsx`, `normalizeWsMessage.ts`; new `Sparkline.tsx` | Every sort pages through a fixed data set without gaps or repeats; default API results are unchanged; live updates keep the old price |
| **C. Home page** | 5, 7 | New `routers/deals.py`, registered in `app.py`; `routers/stores.py`, `relational_backend.py`; `pages/Home.tsx`; new `DealsPanel.tsx` | Title change after a drop, window edge, placeholder price, and active versus expired pause are tested; loading home requests no previews |
| **D. Search** | 8 | `routers/articles.py`, `relational_backend.py`; `CommandPalette.tsx` | Word order, special characters, outdated responses and request failure are tested; `/search` is not captured by `/{article_id}` |

A goes first because it is the main request. B, C and D don't depend on each other, but B and C share backend files, so they run one after another.

## Checks for every phase

- Backend, in the Dev Container: `python -m unittest discover -v`, `pyright`, `ruff check .`, `black --check .`
- Frontend, in `frontend/`: `npm test`, `npm run typecheck`, `npm run lint`, `npm run build`, `npm run test:e2e`
- New SQL is tested on SQLite and also run read-only against the MariaDB container.
- Look at the result in the browser at desktop and phone width, light and dark.
- Update `docs/API.md` in the same phase as any API change.

## Branch

Start `feat/price-insights-ui` from `fix/bot-challenge-cooldowns`, which has four commits not yet in `main`. Store health needs the saved pauses from that branch.
