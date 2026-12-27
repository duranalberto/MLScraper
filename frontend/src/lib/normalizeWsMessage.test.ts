import { describe, expect, it } from 'vitest'
import { normalizeWsMessage } from './normalizeWsMessage'

const SEARCH_ID = 7

// Matches the real payload shape produced by
// `Motor._article_payload` (shared/scraping/motor.py), wrapping
// `Article.dump()` (shared/articles/article.py), and broadcast by
// `Scrapper._broadcast` (scraper/runtime/orchestrator.py).
const NEW_ITEM_RAW = {
  broadcast_type: 'new_element',
  identifier: 'MLA123456',
  title: 'Nintendo Switch 2',
  price: 499.99,
  url: 'https://listado.mercadolibre.com.mx/MLA123456',
  datetime: '2026-11-19T10:00:00',
  status: 'active',
  job_id: 'switch-2',
  provider: 'mercado_libre',
  article_id: 101,
  search_id: SEARCH_ID,
  is_initial_scrape: false,
  initial_price: 499.99,
  lowest_price: 499.99,
  highest_price: 499.99,
}

// A price update broadcast. The orchestrator does not compute
// previous_price/percent_change for the live broadcast path, so a realistic
// "price drop" message looks the same shape as any other update — it just
// carries a different `price`.
const PRICE_UPDATE_RAW = {
  broadcast_type: 'is_updated',
  identifier: 'MLA123456',
  title: 'Nintendo Switch 2',
  price: 449.99,
  url: 'https://listado.mercadolibre.com.mx/MLA123456',
  datetime: '2026-11-19T11:00:00',
  status: 'active',
  job_id: 'switch-2',
  provider: 'mercado_libre',
  article_id: 101,
  search_id: SEARCH_ID,
  last_updated: '2026-11-19T11:00:00',
  initial_price: 499.99,
  lowest_price: 449.99,
  highest_price: 499.99,
}

describe('normalizeWsMessage', () => {
  it('normalizes a new-item broadcast', () => {
    expect(normalizeWsMessage(NEW_ITEM_RAW, SEARCH_ID)).toEqual({
      article_id: 101,
      identifier: 'MLA123456',
      title: 'Nintendo Switch 2',
      price: 499.99,
      url: 'https://listado.mercadolibre.com.mx/MLA123456',
      search_status: 'active',
      first_seen_at: '2026-11-19T10:00:00',
      last_seen_at: '2026-11-19T10:00:00',
      previous_price: null,
      percent_change: null,
      price_trend: [499.99],
    })
  })

  it('normalizes a price-update broadcast', () => {
    expect(normalizeWsMessage(PRICE_UPDATE_RAW, SEARCH_ID)).toEqual({
      article_id: 101,
      identifier: 'MLA123456',
      title: 'Nintendo Switch 2',
      price: 449.99,
      url: 'https://listado.mercadolibre.com.mx/MLA123456',
      search_status: 'active',
      first_seen_at: '2026-11-19T11:00:00',
      last_seen_at: '2026-11-19T11:00:00',
      previous_price: null,
      percent_change: null,
      price_trend: [449.99],
    })
  })

  it('carries through previous_price/percent_change when actually present', () => {
    const raw = { ...PRICE_UPDATE_RAW, previous_price: 499.99, percent_change: -10.0 }
    const result = normalizeWsMessage(raw, SEARCH_ID)
    expect(result?.previous_price).toBe(499.99)
    expect(result?.percent_change).toBe(-10.0)
  })

  it('returns null for a different search_id', () => {
    expect(normalizeWsMessage(NEW_ITEM_RAW, SEARCH_ID + 1)).toBeNull()
  })

  it('returns null when article_id is missing', () => {
    const { article_id, ...rest } = NEW_ITEM_RAW
    expect(article_id).toBeDefined()
    expect(normalizeWsMessage(rest, SEARCH_ID)).toBeNull()
  })

  it('returns null when a required field is missing', () => {
    const { price, ...rest } = NEW_ITEM_RAW
    expect(price).toBeDefined()
    expect(normalizeWsMessage(rest, SEARCH_ID)).toBeNull()
  })

  it('does not throw and returns null for garbage input', () => {
    expect(normalizeWsMessage(null, SEARCH_ID)).toBeNull()
    expect(normalizeWsMessage(undefined, SEARCH_ID)).toBeNull()
    expect(normalizeWsMessage('not an object', SEARCH_ID)).toBeNull()
    expect(normalizeWsMessage(42, SEARCH_ID)).toBeNull()
    expect(normalizeWsMessage([], SEARCH_ID)).toBeNull()
    expect(normalizeWsMessage({}, SEARCH_ID)).toBeNull()
    expect(normalizeWsMessage({ price: 'not a number' }, SEARCH_ID)).toBeNull()
  })

  const entry = (price?: number | string) => ({
    datetime: '2026-11-19T09:00:00',
    ...(price === undefined ? { title: 'Old title' } : { price }),
  })
  const update = (history: unknown, price = 449.99) =>
    normalizeWsMessage({ ...PRICE_UPDATE_RAW, price, history }, SEARCH_ID)

  it('reads the old price, change and trend from the history', () => {
    expect(update([entry(499.99)])).toMatchObject({
      previous_price: 499.99,
      percent_change: -10,
      price_trend: [499.99, 449.99],
    })
  })

  it('takes the newest priced entry and reads string prices as numbers', () => {
    expect(update([entry(), entry('1,499.50'), entry('1600')], 1199.6)).toMatchObject({
      previous_price: 1499.5,
      percent_change: -20,
      price_trend: [1600, 1499.5, 1199.6],
    })
  })

  it('ignores malformed history entries', () => {
    const history = [null, 'x', 7, {}, entry(''), entry('n/a'), { price: null }, entry(499.99)]
    expect(update(history)).toMatchObject({
      previous_price: 499.99,
      price_trend: [499.99, 449.99],
    })
    expect(update('not a list')).toMatchObject({ previous_price: null, price_trend: [449.99] })
  })

  it('skips zero prices and merges equal neighbors in the trend', () => {
    // Newest first, so the current price repeats the newest recorded one.
    const history = [449.99, 0, 500, 500, -1, 600].map(entry)
    expect(update(history)).toMatchObject({
      previous_price: 449.99,
      percent_change: 0,
      price_trend: [600, 500, 449.99],
    })
  })

  it('reports no percentage when the old price is 0', () => {
    expect(update([entry(0), entry(500)])).toMatchObject({
      previous_price: 0,
      percent_change: null,
      price_trend: [500, 449.99],
    })
  })

  it('builds the trend from the newest 12 prices and keeps 12 points', () => {
    const history = Array.from({ length: 20 }, (_, i) => entry(100 + i))
    expect(update(history, 50)?.price_trend).toEqual([
      110, 109, 108, 107, 106, 105, 104, 103, 102, 101, 100, 50,
    ])
    // A zero uses up one of the 12, as in the API.
    history[0] = entry(0)
    expect(update(history, 50)?.price_trend).toEqual([
      111, 110, 109, 108, 107, 106, 105, 104, 103, 102, 101, 50,
    ])
  })

  it.each([
    [80, 75, -6.2],
    [80, 65, -18.8],
    [80, 85, 6.2],
    [300, 200, -33.3],
  ])('rounds the change from %d to %d like the API', (old, price, percent) => {
    expect(update([entry(old)], price)?.percent_change).toBe(percent)
  })
})
