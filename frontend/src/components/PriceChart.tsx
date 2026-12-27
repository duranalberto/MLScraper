import { useEffect, useRef, useState } from 'react'
import type { KeyboardEvent, PointerEvent } from 'react'
import { formatDate } from '../lib/formatDate'
import { formatPrice } from '../lib/formatPrice'
import { windowSeries } from '../lib/priceSeries'
import type { PricePoint, PriceRange } from '../lib/priceSeries'
import { stepPath } from '../lib/stepPath'

const RANGES: { value: PriceRange; label: string }[] = [
  { value: '30d', label: '30 days' },
  { value: '90d', label: '90 days' },
  { value: 'all', label: 'All' },
]
const FALLBACK_WIDTH = 640
const HEIGHT = 268
/** Leaves room for the tooltip above the plot and its top label. */
const PLOT_TOP = 40
const PLOT_BOTTOM = HEIGHT - 28
const PLOT_RIGHT_GAP = 8
/** Rough width of one tick label character, to size the price axis. */
const CHAR_WIDTH = 7

/** Price axis limits: the data with 8% padding, or 5% of the price when flat; never below 0. */
function priceDomain(prices: number[]): [number, number] {
  const min = Math.min(...prices)
  const max = Math.max(...prices)
  // The last fallback keeps a flat price of zero from collapsing the axis.
  const padding = max > min ? (max - min) * 0.08 : max * 0.05 || 1
  return [Math.max(0, min - padding), max + padding]
}

/** Maps a value in `[from, to]` onto `[left, right]`; an empty domain maps to `left`. */
function scale(from: number, to: number, left: number, right: number) {
  return (value: number) =>
    to === from ? left : left + ((value - from) / (to - from)) * (right - left)
}

/** Index of the last position at or before `x`, or 0 when `x` precedes them all. */
function indexInEffect(positions: number[], x: number): number {
  return Math.max(
    0,
    positions.findLastIndex((position) => position <= x),
  )
}

/** The width of an element, following its size. */
function useWidth() {
  const ref = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(FALLBACK_WIDTH)

  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => {
      if (entry.contentRect.width > 0) setWidth(entry.contentRect.width)
    })
    observer.observe(ref.current!)
    return () => observer.disconnect()
  }, [])

  return [ref, width] as const
}

/**
 * Step-line graph of a product's price over a chosen range. The graph is a
 * slider over the prices, driven by pointer or keyboard.
 *
 * @param series Price steps, oldest first; at least one.
 * @param end Time (epoch ms) where the line stops.
 * @param hasUndatedChanges Whether the price is known to have changed, for when
 *   `series` holds no change.
 */
export function PriceChart({
  series,
  end,
  hasUndatedChanges = false,
}: {
  series: PricePoint[]
  end: number
  hasUndatedChanges?: boolean
}) {
  const [range, setRange] = useState<PriceRange>('90d')
  // `null` follows the newest price. `index` is the position in `series`.
  const [selected, setSelected] = useState<(PricePoint & { index: number }) | null>(null)
  const [hovered, setHovered] = useState(false)
  const [focused, setFocused] = useState(false)
  // The selection when a touch began, restored if the touch becomes a page scroll.
  const beforeTouch = useRef(selected)
  const [ref, width] = useWidth()

  const view = windowSeries(series, end, range)
  // The window is the tail of the series, with its first price moved to the range start.
  const offset = series.length - view.points.length
  const last = view.points.length - 1

  const kept = selected && series[selected.index]
  const isKept =
    selected !== null &&
    kept?.at === selected.at &&
    kept.price === selected.price &&
    selected.index >= offset
  const current = isKept ? selected.index - offset : last

  const prices = view.points.map((point) => point.price)
  const [low, high] = priceDomain(prices)
  const ticks = [low, (low + high) / 2, high]
  const plotLeft = Math.max(...ticks.map((tick) => formatPrice(tick).length)) * CHAR_WIDTH + 8
  const plotRight = Math.max(plotLeft, width - PLOT_RIGHT_GAP)
  const toX = scale(view.start, view.end, plotLeft, plotRight)
  const toY = scale(low, high, PLOT_BOTTOM, PLOT_TOP)
  const coords = view.points.map((point) => ({
    x: toX(point.at),
    y: toY(point.price),
  }))

  const lowest = prices.lastIndexOf(Math.min(...prices))
  const highest = prices.lastIndexOf(Math.max(...prices))

  // A carried price keeps the date it really began, not the range start.
  const valueText = `${formatPrice(prices[current])} since ${formatDate(series[offset + current].at)}`
  const startDate = formatDate(view.start)
  const endDate = formatDate(view.end)
  const showTooltip = hovered || focused
  const marker = coords[current]

  function select(index: number) {
    const seriesIndex = offset + index
    setSelected(index === last ? null : { ...series[seriesIndex], index: seriesIndex })
  }

  function chooseRange(value: PriceRange) {
    setRange(value)
    setSelected(null)
  }

  function handleKeyDown(event: KeyboardEvent) {
    if (event.altKey || event.ctrlKey || event.metaKey) return
    const targets: Record<string, number> = {
      ArrowLeft: current - 1,
      ArrowDown: current - 1,
      ArrowRight: current + 1,
      ArrowUp: current + 1,
      Home: 0,
      End: last,
    }
    if (!(event.key in targets)) return
    event.preventDefault()
    setFocused(true)
    select(Math.min(last, Math.max(0, targets[event.key])))
  }

  function handlePointer(event: PointerEvent<HTMLDivElement>) {
    // Further fingers don't move the selection.
    if (!event.isPrimary) return
    const x = event.clientX - event.currentTarget.getBoundingClientRect().left
    setHovered(true)
    select(
      indexInEffect(
        coords.map((point) => point.x),
        x,
      ),
    )
  }

  return (
    <div className="flex min-w-0 flex-col gap-3">
      <div role="group" aria-label="Price range" className="flex gap-2">
        {RANGES.map(({ value, label }) => (
          <button
            key={value}
            type="button"
            aria-pressed={range === value}
            onClick={() => chooseRange(value)}
            className={`rounded-md border px-3 py-1 text-sm ${
              range === value ? 'border-accent text-fg' : 'border-border text-muted'
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      <div
        ref={ref}
        role="slider"
        tabIndex={0}
        aria-label="Price history"
        aria-valuemin={0}
        aria-valuemax={last}
        aria-valuenow={current}
        aria-valuetext={valueText}
        onKeyDown={handleKeyDown}
        onPointerMove={handlePointer}
        onPointerDown={(event) => {
          if (!event.isPrimary) return
          beforeTouch.current = selected
          setFocused(false)
          handlePointer(event)
        }}
        onPointerCancel={(event) => {
          if (event.isPrimary && event.pointerType === 'touch') setSelected(beforeTouch.current)
          setHovered(false)
        }}
        onPointerLeave={() => setHovered(false)}
        // A click or tap also focuses the graph; only keyboard focus keeps the tooltip up.
        onFocus={(event) => setFocused(event.currentTarget.matches(':focus-visible'))}
        onBlur={() => setFocused(false)}
        className="relative w-full touch-pan-y select-none rounded-md"
        style={{ height: HEIGHT }}
      >
        {/* Out of flow, so a wide drawing never stops the wrapper from shrinking. */}
        <svg aria-hidden="true" width={width} height={HEIGHT} className="absolute inset-0">
          {ticks.map((tick) => (
            <g key={tick}>
              <line
                x1={plotLeft}
                x2={plotRight}
                y1={toY(tick)}
                y2={toY(tick)}
                className="stroke-border"
              />
              <text x={0} y={toY(tick)} dy="0.32em" className="fill-muted text-xs tabular-nums">
                {formatPrice(tick)}
              </text>
            </g>
          ))}
          <text x={plotLeft} y={HEIGHT - 8} className="fill-muted text-xs">
            {startDate}
          </text>
          {endDate !== startDate && (
            <text x={plotRight} y={HEIGHT - 8} textAnchor="end" className="fill-muted text-xs">
              {endDate}
            </text>
          )}
          {(showTooltip || isKept) && (
            <line
              x1={marker.x}
              x2={marker.x}
              y1={PLOT_TOP}
              y2={PLOT_BOTTOM}
              className="stroke-muted"
            />
          )}
          <path
            data-testid="price-line"
            d={stepPath(coords, plotRight)}
            fill="none"
            strokeWidth={2}
            strokeLinecap="round"
            strokeLinejoin="round"
            className="stroke-accent"
          />
          {[
            { id: 'mark-lowest', point: coords[lowest] },
            { id: 'mark-highest', point: coords[highest] },
          ].map(({ id, point }) => (
            <circle
              key={id}
              data-testid={id}
              cx={point.x}
              cy={point.y}
              r={4}
              strokeWidth={2}
              className="fill-accent stroke-surface"
            />
          ))}
          {(showTooltip || isKept) && (
            <circle
              cx={marker.x}
              cy={marker.y}
              r={5}
              strokeWidth={2}
              className="fill-surface stroke-accent"
            />
          )}
        </svg>
        {showTooltip && (
          <div
            className="pointer-events-none absolute top-0 whitespace-nowrap rounded-md border border-border bg-surface px-2 py-1 text-xs text-fg"
            // Shifting by its own share of the width keeps it inside at both edges.
            style={{
              left: marker.x,
              transform: `translateX(-${(marker.x / width) * 100}%)`,
            }}
          >
            {valueText}
          </div>
        )}
      </div>

      <p className="flex flex-wrap gap-x-4 text-sm text-muted">
        <span>{`Lowest ${formatPrice(prices[lowest])}`}</span>
        <span>{`Highest ${formatPrice(prices[highest])}`}</span>
        {/* Stays readable after a touch, when the tooltip is gone. */}
        <span>{`Selected ${valueText}`}</span>
      </p>
      {view.points.length === 1 && (
        <p className="text-sm text-muted">
          {series.length > 1
            ? 'No price changes in this range'
            : hasUndatedChanges
              ? 'No dated price changes'
              : 'No price changes recorded'}
        </p>
      )}
    </div>
  )
}
