import { describe, expect, it } from 'vitest'
import type { ArticleAppearsInOut, ArticleDetailOut, ArticleHistoryEntryOut } from '../api/types'
import {
  buildPriceSeries,
  lastSeenAt,
  parseApiDate,
  seriesEnd,
  windowSeries,
} from './priceSeries'

const t = (day: number) => `2026-12-${String(day).padStart(2, '0')}T00:00:00Z`
const ms = (day: number) => Date.parse(t(day))
const DAY = 86_400_000

const priced = (day: number, price: number): ArticleHistoryEntryOut => ({
  recorded_at: t(day),
  title: null,
  price,
})
const titleOnly = (day: number): ArticleHistoryEntryOut => ({
  recorded_at: t(day),
  title: 'Old title',
  price: null,
})

/** A product now at 80, updated on day 5; history is newest first, as the API sends it. */
const article = (
  history: ArticleHistoryEntryOut[],
  overrides: Partial<ArticleDetailOut> = {},
) => ({ price: 80, created_at: t(1), last_updated: t(5), history, ...overrides })

describe('parseApiDate', () => {
  it('reads a database timestamp as local time', () => {
    // The test run's zone (vite.config.ts) is not UTC, so reading it as UTC would fail here.
    expect(new Date(2026, 11, 26).getTimezoneOffset()).toBe(360)
    expect(parseApiDate('2026-12-26 12:04:28.084073')).toBe(
      new Date(2026, 11, 26, 12, 4, 28, 84).getTime(),
    )
  })

  it('returns NaN for an invalid value', () => {
    expect(parseApiDate('bad')).toBeNaN()
    expect(parseApiDate('')).toBeNaN()
  })
})

describe('buildPriceSeries', () => {
  it('gives a single point without history', () => {
    expect(buildPriceSeries(article([], { price: 100, last_updated: null }))).toEqual([
      { at: ms(1), price: 100 },
    ])
  })

  it.each([
    [
      'follows price changes',
      [priced(3, 90), priced(1, 100)],
      [
        [1, 100],
        [3, 90],
        [5, 80],
      ],
    ],
    [
      'starts a price at a title change before its row',
      [priced(3, 100), titleOnly(1)],
      [
        [1, 100],
        [5, 80],
      ],
    ],
    [
      'starts the current price at a later title change',
      [titleOnly(3), priced(1, 100)],
      [
        [1, 100],
        [3, 80],
      ],
    ],
    [
      'starts a price at the earliest of consecutive title changes',
      [titleOnly(4), titleOnly(3), priced(1, 100)],
      [
        [1, 100],
        [3, 80],
      ],
    ],
    [
      'merges equal neighbors, keeping the earlier date',
      [priced(3, 100), priced(1, 100)],
      [
        [1, 100],
        [5, 80],
      ],
    ],
    [
      'skips a row with an invalid date',
      [{ recorded_at: 'bad', title: null, price: 90 }, priced(1, 100)],
      [
        [1, 100],
        [5, 80],
      ],
    ],
    [
      "drops a skipped row's title change instead of dating an older price with it",
      [priced(3, 100), { recorded_at: 'bad', title: null, price: 90 }, titleOnly(1)],
      [
        [3, 100],
        [5, 80],
      ],
    ],
    [
      'skips a recorded price of zero or less, along with its title change',
      [priced(4, -1), priced(3, 100), priced(2, 0), titleOnly(1)],
      [
        [3, 100],
        [5, 80],
      ],
    ],
    [
      'raises an out-of-order date to its predecessor',
      [priced(2, 90), priced(3, 100)],
      [
        [3, 100],
        [3, 90],
        [5, 80],
      ],
    ],
  ])('%s', (_name, history, expected) => {
    expect(buildPriceSeries(article(history))).toEqual(
      expected.map(([day, price]) => ({ at: ms(day), price })),
    )
  })

  it.each([
    ['last_updated', { last_updated: 'bad', created_at: t(2) }, 2],
    ['every product date', { last_updated: 'bad', created_at: 'bad' }, 1],
  ])('dates the current price when %s is invalid', (_name, dates, day) => {
    expect(buildPriceSeries(article([priced(1, 100)], dates))).toEqual([
      { at: ms(1), price: 100 },
      { at: ms(day), price: 80 },
    ])
  })

  it('never yields NaN when no date is valid', () => {
    const series = buildPriceSeries(article([], { last_updated: null, created_at: 'bad' }))
    expect(series).toEqual([{ at: 0, price: 80 }])
  })
})

describe('lastSeenAt', () => {
  const seen = (...times: string[]) => times.map((last_seen_at) => ({ last_seen_at }))

  it('gives the latest valid sighting', () => {
    expect(lastSeenAt(seen(t(9), 'bad', t(7)))).toBe(ms(9))
  })

  it('is null without a valid sighting', () => {
    expect(lastSeenAt([])).toBeNull()
    expect(lastSeenAt(seen('bad'))).toBeNull()
  })
})

describe('seriesEnd', () => {
  const series = [
    { at: ms(1), price: 100 },
    { at: ms(5), price: 80 },
  ]
  const seen = (lastSeenAt: string): ArticleAppearsInOut => ({
    search_id: 1,
    provider: 'amazon',
    job_id: 'job',
    query_text: null,
    search_status: 'finished',
    last_seen_at: lastSeenAt,
  })
  const end = (status: string, lastSeen: string[]) =>
    seriesEnd({ status, appears_in: lastSeen.map(seen) }, series, ms(20))

  it('runs an active product up to now', () => {
    expect(end('active', [t(9)])).toBe(ms(20))
  })

  it('ends another product at its latest valid sighting', () => {
    expect(end('finished', [t(7), 'bad', t(9)])).toBe(ms(9))
  })

  it('ends at the last price change without sightings', () => {
    expect(end('finished', [])).toBe(ms(5))
    expect(end('finished', ['bad'])).toBe(ms(5))
  })

  it('never ends before the last price change', () => {
    expect(end('finished', [t(3)])).toBe(ms(5))
  })
})

describe('windowSeries', () => {
  const day = (n: number) => n * DAY
  const series = [
    { at: day(0), price: 100 },
    { at: day(50), price: 80 },
  ]

  it('carries the earlier price in at the range start', () => {
    expect(windowSeries(series, day(60), '30d')).toEqual({
      start: day(30),
      end: day(60),
      points: [
        { at: day(30), price: 100 },
        { at: day(50), price: 80 },
      ],
    })
  })

  it.each(['90d', 'all'] as const)('starts at the first price for %s', (range) => {
    expect(windowSeries(series, day(60), range)).toEqual({
      start: day(0),
      end: day(60),
      points: series,
    })
  })

  it('cuts off prices older than 90 days', () => {
    expect(windowSeries(series, day(100), '90d').points).toEqual([
      { at: day(10), price: 100 },
      { at: day(50), price: 80 },
    ])
  })

  it('does not duplicate a point at the range start', () => {
    expect(windowSeries(series, day(80), '30d').points).toEqual([{ at: day(50), price: 80 }])
  })
})
