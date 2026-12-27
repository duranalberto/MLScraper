import type { ResultsAvailability, ResultsSort, ResultsView } from '../lib/resultsView'

const SORT_OPTIONS: { value: ResultsSort; label: string }[] = [
  { value: 'recent', label: 'Most recent' },
  { value: 'drop', label: 'Biggest drop' },
  { value: 'price_asc', label: 'Price: low to high' },
  { value: 'price_desc', label: 'Price: high to low' },
]

const AVAILABILITY_OPTIONS: { value: ResultsAvailability; label: string }[] = [
  { value: 'available', label: 'Available' },
  { value: 'all', label: 'All' },
]

/** Order and availability choices for a search's results. */
export function ResultsControls({
  view,
  onChange,
}: {
  view: ResultsView
  onChange: (view: ResultsView) => void
}) {
  return (
    <div className="flex flex-wrap items-center gap-3">
      <label className="flex items-center gap-2 text-sm text-muted">
        Sort by
        {/* 16px text on small screens stops iOS from zooming in on focus. */}
        <select
          value={view.sort}
          onChange={(event) => onChange({ ...view, sort: event.target.value as ResultsSort })}
          className="min-h-11 rounded-md border border-border bg-surface px-2 text-base text-fg sm:min-h-8 sm:text-sm"
        >
          {SORT_OPTIONS.map(({ value, label }) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
      </label>

      <div role="group" aria-label="Availability" className="flex gap-2">
        {AVAILABILITY_OPTIONS.map(({ value, label }) => (
          <button
            key={value}
            type="button"
            aria-pressed={view.availability === value}
            onClick={() => onChange({ ...view, availability: value })}
            className={`min-h-11 rounded-md border px-3 py-1 text-sm sm:min-h-8 ${
              view.availability === value ? 'border-accent text-fg' : 'border-border text-muted'
            }`}
          >
            {label}
          </button>
        ))}
      </div>
    </div>
  )
}
