const SORTS = ['recent', 'drop', 'price_asc', 'price_desc'] as const
const AVAILABILITIES = ['available', 'all'] as const

export type ResultsSort = (typeof SORTS)[number]
export type ResultsAvailability = (typeof AVAILABILITIES)[number]

export interface ResultsView {
  sort: ResultsSort
  availability: ResultsAvailability
}

const DEFAULT_VIEW: ResultsView = { sort: 'recent', availability: 'available' }

/** The view a page link asks for; a missing or unknown value takes its default. */
export function parseResultsView(params: URLSearchParams): ResultsView {
  const sort = params.get('sort')
  const availability = params.get('availability')
  return {
    sort: SORTS.find((value) => value === sort) ?? DEFAULT_VIEW.sort,
    availability:
      AVAILABILITIES.find((value) => value === availability) ?? DEFAULT_VIEW.availability,
  }
}

/** A copy of `params` that asks for `view`, with default values left out. */
export function withResultsView(params: URLSearchParams, view: ResultsView): URLSearchParams {
  const next = new URLSearchParams(params)
  for (const key of ['sort', 'availability'] as const) {
    if (view[key] === DEFAULT_VIEW[key]) next.delete(key)
    else next.set(key, view[key])
  }
  return next
}
