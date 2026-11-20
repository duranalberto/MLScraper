import type { ArticleSummaryOut } from '../api/types'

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
 * `broadcast_type` values are `"new_element"` / `"is_updated"` — NOT
 * `"new_item"` / `"price_drop"` as an earlier paraphrase of this plan
 * guessed. This function does not branch on `broadcast_type` at all: both
 * cases map the same way (new vs. existing `article_id` is the caller's
 * concern when splicing into the cache, not this function's).
 *
 * There is NO `previous_price` or `percent_change` field on a live message
 * today — the orchestrator's broadcast path does not compute those (this
 * plan's documented Gap #1) — so they are only carried through if present,
 * and otherwise come back `null`. Don't fabricate them.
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

  const previousPrice = typeof data.previous_price === 'number' ? data.previous_price : null
  const percentChange = typeof data.percent_change === 'number' ? data.percent_change : null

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
  }
}
