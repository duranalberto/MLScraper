import { describe, expect, it } from 'vitest'
import { parseResultsView, withResultsView } from './resultsView'

describe('parseResultsView', () => {
  it.each(['', 'sort=&availability=', 'sort=cheapest&availability=sold', 'sort=DROP&availability=All'])(
    'falls back to recent and available for "%s"',
    (query) => {
      expect(parseResultsView(new URLSearchParams(query))).toEqual({
        sort: 'recent',
        availability: 'available',
      })
    },
  )

  it.each(['recent', 'drop', 'price_asc', 'price_desc'])('keeps sort=%s', (sort) => {
    expect(parseResultsView(new URLSearchParams({ sort })).sort).toBe(sort)
  })

  it.each(['available', 'all'])('keeps availability=%s', (availability) => {
    expect(parseResultsView(new URLSearchParams({ availability })).availability).toBe(availability)
  })
})

describe('withResultsView', () => {
  it('writes values that differ from the defaults', () => {
    const params = withResultsView(new URLSearchParams(), { sort: 'drop', availability: 'all' })
    expect(params.toString()).toBe('sort=drop&availability=all')
  })

  it('leaves defaults out and keeps unrelated parameters without changing the input', () => {
    const before = new URLSearchParams('ref=mail&sort=drop&availability=all')
    const after = withResultsView(before, { sort: 'recent', availability: 'available' })
    expect(after.toString()).toBe('ref=mail')
    expect(before.toString()).toBe('ref=mail&sort=drop&availability=all')
  })
})
