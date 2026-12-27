# API

HTTP + WebSocket API exposed by `app.py` for the website (home page = stores,
store page, search/job page, article page). Mounted from
`scraper/api/routers/` (`stores.py`, `jobs.py`, `articles.py`, `deals.py`); the live feed
hub is `scraper/api/websocket.py::JobStreamHub`.

`GET /health` returns `503` while the scraper is starting and never queries the
database. Every endpoint below it reads the database, which is mandatory: the app
does not start without one (see
[CONFIGURATION.md](CONFIGURATION.md#environment-variables)). If the database
becomes unreachable while the app is running, these endpoints return `500`.

No endpoint requires authentication. The Dev Container publishes the app on
`127.0.0.1` only; keep it on a trusted network if you run it elsewhere.

## Stores

| Method | Path | Notes |
|---|---|---|
| GET | `/api/stores` | Lists the 4 canonical stores (`az`, `ml`, `lv`, `ph`), seeding a `stores` row for any not yet created. Each entry has `job_count` (disabled jobs included), `resolved_schedule_interval_seconds` (store override > system default), and `check_times` (`["HH:MM", ...]`) with `check_timezone`, both `null` while an interval is in effect. With check times, the resolved interval is 86400 divided by their number. Each entry also has the [store health](#store-health) fields. |
| GET | `/api/stores/{store_key}` | Store detail: the same fields plus `schedule_interval_seconds_override` (the raw store-level override, `null` if unset) and the resolved `notification_rules` for `new_item` and `price_drop`. |
| PATCH | `/api/stores/{store_key}/settings` | Body: `{"schedule_interval_seconds": <int|null>, "notification_rules": [{"event_type", "mode", "threshold_percent"?, "channel_kind"?, "channel_config"?, "is_enabled"?}]}`. Any field left out of the body is untouched; `schedule_interval_seconds: null` explicitly clears the store override. An unknown `event_type` returns `400`. Returns the updated store detail. |

### Store health

Both store reads and the settings PATCH report these. Only enabled jobs count
toward them, except in `job_count`.

| Field | Meaning |
|---|---|
| `enabled_job_count` | Enabled jobs. |
| `blocked_job_count` | Enabled jobs whose `last_status` is `blocked`. |
| `incomplete_job_count` | Enabled jobs whose `last_status` is `incomplete`, except those stopped by a repeated page (`blocked_reason` `repeated_page`), which the scraper counts as served. A job is never counted here and in `blocked_job_count`. |
| `last_checked_at` | Newest `last_synced_at` of the enabled jobs, or `null`. It is the stored string, the app's local time without a time zone. |
| `paused_until` | Latest end of an active block cooldown, of the whole store or of an enabled job, or `null`. UTC with offset, rounded up to a whole second (`2026-12-27T20:09:00+00:00`). |
| `pause_covers_all` | `true` when every enabled job is paused until `paused_until`, allowing one second between their ends. Also `true` for a store-wide cooldown with no enabled jobs. `false` when `paused_until` is `null`. |

## Jobs (searches)

| Method | Path | Notes |
|---|---|---|
| GET | `/api/stores/{store_key}/jobs` | Every job (search) under a store, including those no longer in `config/jobs.yaml`, with `article_count`, the resolved schedule interval (Settings page > `jobs.yaml` `overrides.schedule` > importance level > store), `check_times`, `check_timezone` and `importance` (the job's level name, or `null`) for each. |
| GET | `/api/jobs/{search_id}` | Job detail: resolved config (merged job -> store -> system), `check_times`, `check_timezone`, `importance`, `is_first_run`, `last_synced_at`, `last_status`, and the resolved `notification_rules`. `404` if the id doesn't exist. |
| PATCH | `/api/jobs/{search_id}/settings` | Same body shape as the store settings PATCH, scoped to this job. A `schedule_interval_seconds` lower than the store's resolved interval returns `400` with a message naming the minimum, and nothing in the request is written. `null` always clears. |
| GET | `/api/jobs/{search_id}/results?cursor=&limit=20&sort=recent&availability=all` | Paginated article listing. Each item includes `previous_price` and `percent_change`, `null` when the price never changed, and [`price_trend`](#price-trend). `limit` is 1-100, default 20. See [Sorting, filtering and pages](#sorting-filtering-and-pages) for `sort`, `availability` and `cursor`. |
| WS | `/api/jobs/{search_id}/stream` | Live feed: every new/updated article for this job is pushed as JSON the moment it's scraped, **regardless of notification rules** — this is what makes a job's notifications "silent" (no Telegram push) without hiding anything from the website. The connection only receives; it ignores anything the client sends. |

### Price trend

`price_trend` holds up to 12 prices, oldest first, ending with the current one.
It is built from the newest 12 recorded old prices: prices of 0 or less are
skipped, the current price is added and equal neighbors are merged. An item
without history has only its current price.

`previous_price` is the newest recorded old price as stored, even when it is 0
(`percent_change` is then `null`) or equal to the current price.

### Sorting, filtering and pages

| `sort` | Order |
|---|---|
| `recent` (default) | Newest `last_seen_at` first, then `article_id`. |
| `drop` | Largest percentage drop from the last recorded price first. Items without a drop follow, newest `article_id` first. |
| `price_asc` | Lowest current price first; equal prices by newest `article_id`. |
| `price_desc` | Highest current price first; equal prices by newest `article_id`. |

`availability` is `all` (default) or `available`, which keeps only items whose
status in this search is `active` or `on_hold`.

The response's `next_cursor` is an opaque string: pass it back as `cursor`, with
the same `sort` and `availability`, for the next page. It is `null` on the last
page. `recent` uses keyset pagination. The other sorts use offset pagination, so
their pages can shift while prices or statuses change: an item can appear twice
or be skipped between two requests.

- `400`: the cursor is malformed, comes from another `sort`, or (for offset
  sorts) from another `availability`. The message is `This page link has expired.
  Reload the results.`
- `422`: unknown `sort` or `availability` value, or `limit` out of range.

### Pagination and the live feed together

The server never hides or expires rows: `GET .../results` always has the
full history available via `cursor` (with the default `availability=all`). A
page that wants a single
"news feed"-style view combines a `.../stream` subscription (prepend new
items as they arrive) with `.../results` (infinite-scroll backwards through
history) and caps how many rows it keeps rendered/mounted — that cap is a
client-side concern, not something the API enforces.

## Articles

| Method | Path | Notes |
|---|---|---|
| GET | `/api/articles/search?q=&limit=10` | Saved products whose title matches `q`; see below. No store is contacted. |
| GET | `/api/articles/{article_id}` | Article detail: current fields (price, watermarks, status, etc.), `history` (prior title/price snapshots, most recent first; `recorded_at` is when that old value took effect), and `appears_in` (every search/job this article is linked to, via the `search_articles` table; each entry carries `search_id`, `provider`, `job_id`, `query_text`, `search_status` and `last_seen_at`, the time the article was last seen in that search). Times are server-local, without a zone. `404` if the id doesn't exist. |
| GET | `/api/articles/{article_id}/preview` | `{"image_url": <string\|null>}`: the product page's Open Graph image. The first call fetches the product page; the result is cached in `articles` for 30 days, or 7 days when no image was found. Add `?cached_only=true` to answer only from the stored result, even when it has expired: the store page is never fetched and nothing is written, and the image is `null` when none is stored. `404` if the id doesn't exist. |

### Title search

`GET /api/articles/search` returns a list of
`{article_id, provider, title, price, is_current, last_seen_at}`.

| Parameter | Values |
|---|---|
| `q` | Required. 2-100 characters after trimming. Split on whitespace; every word must be in the title, in any order, also as part of a longer word. Characters such as `%` and `_` match literally. |
| `limit` | 1-20, default 10. |

`is_current` is true when the product is `active` and also `active` in at least
one enabled search. `last_seen_at` is the newest time any job saw the product,
including turned-off ones, as stored (local time without a time zone), or `null`.
Current products come first, then the most recently updated, then the newest
`article_id`. An out-of-range value returns `422`.

Case and accents depend on the database. MariaDB ignores both (`edicion` finds
`Edición`). SQLite ignores case only for unaccented letters and never ignores
accents.

## Deals

| Method | Path | Notes |
|---|---|---|
| GET | `/api/deals?kind=drops&days=7&min_percent=5&store=&limit=12` | List of `{article_id, provider, title, price, old_price, percent_below, last_seen_at}`, largest percentage first; equal percentages by newest `article_id`. |

| Parameter | Values |
|---|---|
| `kind` | `drops` (default): the latest price change is a drop dated within `days`; `old_price` is the price before it. `lowest`: the price is the lowest recorded, however old; `old_price` is the highest recorded. |
| `days` | 1-90, default 7. Only `drops` uses it. A later title change does not move a drop's date. A drop with no known date is left out. |
| `min_percent` | 0-100, default 5. Compared with the unrounded percentage, inclusive. The price must be strictly below `old_price`, also with 0. |
| `store` | `az`, `ml`, `lv` or `ph`; empty or omitted for all. Any other value returns `400`. |
| `limit` | 1-50, default 12. |

`last_seen_at` is the newest time the product was seen by an enabled job where it
is `active`, as stored: the app's local time without a time zone.

`percent_below` is positive, rounded to one decimal. Both kinds list only
products that are `active` and also `active` in at least one enabled search.
Products priced at 0, or whose highest recorded price is over 1,000,000
(placeholder prices), are left out. Times already saved in another time zone are
not converted. An unknown `kind` or an out-of-range number returns `422`.

## Notification rule shape

```json
{
  "event_type": "new_item",       // "new_item" | "price_drop"
  "mode": "always",               // "off" | "always" | "threshold"
  "threshold_percent": null,      // only meaningful for price_drop + threshold
  "channel_kind": "telegram",
  "channel_config": null          // e.g. {"chat_id": "..."} to override the default chat
}
```

`mode: "off"` on a job's `new_item` rule is how a job becomes "silent": the
website's live feed and history still show the item, but no Telegram
message is sent for it.
