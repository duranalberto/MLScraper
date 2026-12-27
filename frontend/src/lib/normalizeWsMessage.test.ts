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
})
