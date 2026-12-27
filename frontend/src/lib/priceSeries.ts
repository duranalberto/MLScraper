import type { ArticleAppearsInOut, ArticleDetailOut } from '../api/types'

/** A price and the moment (epoch ms) it began. */
export interface PricePoint {
  at: number
  price: number
}

export type PriceRange = '30d' | '90d' | 'all'

/** The part of a series visible in a chosen range. */
export interface PriceWindow {
  start: number
  end: number
  points: PricePoint[]
}

const DAY_MS = 86_400_000
const RANGE_DAYS = { '30d': 30, '90d': 90 }

/** Parses an API timestamp; one without a zone is local time. NaN when invalid. */
export function parseApiDate(value: string): number {
  // Database values use a space and microseconds, which `Date` need not accept.
  return new Date(value.replace(' ', 'T').replace(/(\.\d{3})\d+/, '$1')).getTime()
}

/** `parseApiDate` that gives `null` for a missing or invalid value. */
export function validDate(value: string | null | undefined): number | null {
  const at = value === null || value === undefined ? NaN : parseApiDate(value)
  return Number.isNaN(at) ? null : at
}

/**
 * Builds the price steps of a product, oldest first.
 *
 * A history row holds an old price dated when it took effect. A title-only row
 * directly before a price means that price was already in effect then. Rows with
 * an invalid date or a price of 0 or less are skipped.
 */
export function buildPriceSeries(
  article: Pick<ArticleDetailOut, 'price' | 'created_at' | 'last_updated' | 'history'>,
): PricePoint[] {
  const points: PricePoint[] = []
  let pendingStart: number | null = null

  // The API sends history newest first.
  for (const row of [...article.history].reverse()) {
    const recordedAt = validDate(row.recorded_at)
    if (recordedAt === null || (row.price !== null && row.price <= 0)) {
      // A skipped price also ends the title change that would have dated it.
      if (row.price !== null) pendingStart = null
      continue
    }
    if (row.price === null) {
      pendingStart ??= recordedAt
    } else {
      points.push({ at: pendingStart ?? recordedAt, price: row.price })
      pendingStart = null
    }
  }

  points.push({
    at:
      pendingStart ??
      validDate(article.last_updated) ??
      validDate(article.created_at) ??
      points.at(-1)?.at ??
      0,
    price: article.price,
  })

  // Dates never run backwards.
  let latest = -Infinity
  const ordered = points.map(({ at, price }) => {
    latest = Math.max(latest, at)
    return { at: latest, price }
  })

  return ordered.filter((point, index) => point.price !== ordered[index - 1]?.price)
}

/** The latest valid sighting across the jobs tracking a product, or `null`. */
export function lastSeenAt(entries: Pick<ArticleAppearsInOut, 'last_seen_at'>[]): number | null {
  const times = entries
    .map((entry) => validDate(entry.last_seen_at))
    .filter((at) => at !== null)
  return times.length === 0 ? null : Math.max(...times)
}

/**
 * Where the price line stops: `now` for an active product, otherwise its last
 * sighting. Never before the last price change.
 */
export function seriesEnd(
  article: Pick<ArticleDetailOut, 'status' | 'appears_in'>,
  series: PricePoint[],
  now: number,
): number {
  const lastChange = series[series.length - 1].at
  const seen = article.status === 'active' ? now : lastSeenAt(article.appears_in)
  return Math.max(lastChange, seen ?? lastChange)
}

/**
 * Cuts a series to a range ending at `end`. The price in effect at the start is
 * carried in there; the window never starts before the first price.
 */
export function windowSeries(series: PricePoint[], end: number, range: PriceRange): PriceWindow {
  const first = series[0].at
  const start = range === 'all' ? first : Math.max(first, end - RANGE_DAYS[range] * DAY_MS)
  const carried = series.filter((point) => point.at <= start).at(-1) ?? series[0]
  const points = [{ at: start, price: carried.price }, ...series.filter((point) => point.at > start)]
  return { start, end, points }
}
