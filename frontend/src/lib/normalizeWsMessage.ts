import type { ArticleSummaryOut } from '../api/types'

const PRICE_TREND_POINTS = 12

/** The priced entries of a message's history, newest first. */
function recordedPrices(history: unknown): number[] {
  if (!Array.isArray(history)) return []
  return history.flatMap((entry: unknown) => {
    const price = (entry as { price?: unknown } | null)?.price
    // Stored prices can be strings such as "1,499.50".
    const text = typeof price === 'string' ? price.replaceAll(',', '').trim() : ''
    const value = typeof price === 'number' ? price : text ? Number(text) : NaN
    return Number.isFinite(value) ? [value] : []
  })
}

/** One decimal, with exact ties going to the even digit like Python's `round`. */
function roundPercent(value: number): number {
  // The only exact ties a binary number can hold are x.25 and x.75.
  const isTie = Number.isInteger(value * 4) && !Number.isInteger(value * 2)
  if (!isTie) return Number(value.toFixed(1))
  const below = Math.floor(value * 10)
  return (below % 2 === 0 ? below : below + 1) / 10
}

function priceTrend(oldPrices: number[], price: number): number[] {
  const recent = oldPrices.slice(0, PRICE_TREND_POINTS).reverse()
  return [...recent.filter((old) => old > 0), price]
    .filter((point, index, points) => point !== points[index - 1])
    .slice(-PRICE_TREND_POINTS)
}

/**
 * Pure mapper from a raw, already-JSON-parsed WebSocket payload (as
 * broadcast by `Scrapper._broadcast` -> `JobStreamHub.publish` in
 * `scraper/runtime/orchestrator.py`) into the `ArticleSummaryOut` shape the
 * UI renders.
 *
 * Confirmed real payload shape (read from the backend source, not inferred):
 *
 * ```
 * {
 *   broadcast_type: "new_element" | "is_updated",
 *   identifier: string,
 *   title: string,
 *   price: number,
 *   url: string | null,
 *   datetime: string,
 *   status: string,
 *   job_id: string,
 *   provider: string,
 *   article_id?: number,      // present once the article has a DB row
 *   search_id?: number,       // present once search_id > 0
 *   is_initial_scrape?: boolean, // only on "new_element"
 *   initial_price?: number,
 *   lowest_price?: number,
 *   highest_price?: number,
 *   last_updated?: string,
 *   history?: Array<{ datetime: string; title?: string; price?: string }>,
 *   status_history?: Array<{ datetime: string; status: string }>,
 *   hold_misses?: number,
 * }
 * ```
 *
 * (See `shared/scraping/motor.py`'s `Motor._article_payload`, which wraps
 * `Article.dump()` from `shared/articles/article.py`.) Note the real
 * `broadcast_type` values are `"new_element"` / `"is_updated"` — NOT the
 * notification rule names `"new_item"` / `"price_drop"`. This function does
 * not branch on `broadcast_type` at all: both cases map the same way (new vs.
 * existing `article_id` is the caller's concern when splicing into the cache,
 * not this function's).
 *
 * A live message has no `previous_price`, `percent_change` or `price_trend`,
 * so they are worked out from its `history` (old prices, newest first) by the
 * same rules as the results endpoint (`scraper/api/routers/jobs.py`); values
 * sent explicitly win. The backend leaves `history` out only when the article
 * has no recorded change, so a missing one means there is no old price.
 *
 * `datetime` is the single timestamp a live message carries for the
 * article's last-seen moment; it populates BOTH `first_seen_at` and
 * `last_seen_at` on the returned object. That's only correct for a
 * genuinely new article. When the caller is updating an already-known
 * `article_id`, it should keep that entry's EXISTING `first_seen_at` and
 * only take `last_seen_at` (and the other fields) from this function's
 * result.
 *
 * Returns `null` (never throws) when `raw` isn't for `searchId`, or is
 * missing/malformed required fields — including when `article_id` is
 * absent, since there's no stable id to dedupe/key a row on.
 */
export function normalizeWsMessage(raw: unknown, searchId: number): ArticleSummaryOut | null {
  if (typeof raw !== 'object' || raw === null) return null
  const data = raw as Record<string, unknown>

  if ('search_id' in data && data.search_id != null) {
    const rawSearchId = data.search_id
    const numericSearchId = typeof rawSearchId === 'number' ? rawSearchId : Number(rawSearchId)
    if (!Number.isFinite(numericSearchId) || numericSearchId !== searchId) {
      return null
    }
  }

  const { identifier, title, price, url, status, datetime, article_id } = data

  if (typeof identifier !== 'string' || identifier.length === 0) return null
  if (typeof title !== 'string') return null
  if (typeof price !== 'number' || !Number.isFinite(price)) return null
  if (typeof url !== 'string') return null
  if (typeof status !== 'string') return null
  if (typeof datetime !== 'string') return null
  if (typeof article_id !== 'number' || !Number.isFinite(article_id)) return null

  const oldPrices = recordedPrices(data.history)
  const previousPrice =
    typeof data.previous_price === 'number' ? data.previous_price : (oldPrices[0] ?? null)
  const percentChange =
    typeof data.percent_change === 'number'
      ? data.percent_change
      : previousPrice
        ? roundPercent(((price - previousPrice) / previousPrice) * 100)
        : null

  return {
    article_id,
    identifier,
    title,
    price,
    url,
    search_status: status,
    first_seen_at: datetime,
    last_seen_at: datetime,
    previous_price: previousPrice,
    percent_change: percentChange,
    price_trend: priceTrend(oldPrices, price),
  }
}
