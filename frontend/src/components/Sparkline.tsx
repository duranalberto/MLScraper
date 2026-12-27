import { formatPrice } from '../lib/formatPrice'
import { stepPath } from '../lib/stepPath'

const WIDTH = 96
const HEIGHT = 28
const STROKE_WIDTH = 1.5
/** Keeps the whole stroke inside the box. */
const INSET = STROKE_WIDTH / 2

/**
 * A small step-line graph of a product's recent prices, with no axes or
 * interaction. Each price holds for one equal step, and the current price
 * runs to the right edge. Renders nothing below two prices.
 *
 * @param prices Prices, oldest first, ending with the current price.
 */
export function Sparkline({ prices }: { prices: number[] }) {
  if (prices.length < 2) return null

  const min = Math.min(...prices)
  const max = Math.max(...prices)
  const step = (WIDTH - 2 * INSET) / prices.length
  const toY = (price: number) =>
    max === min
      ? HEIGHT / 2
      : INSET + ((max - price) / (max - min)) * (HEIGHT - 2 * INSET)
  const points = prices.map((price, index) => ({
    x: INSET + index * step,
    y: toY(price),
  }))
  const label = `Price trend: ${formatPrice(prices[0])} to ${formatPrice(prices[prices.length - 1])}, ${prices.length} prices`

  return (
    <svg
      role="img"
      aria-label={label}
      width={WIDTH}
      height={HEIGHT}
      viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
      className="shrink-0"
    >
      <path
        d={stepPath(points, WIDTH - INSET)}
        fill="none"
        strokeWidth={STROKE_WIDTH}
        strokeLinecap="round"
        strokeLinejoin="round"
        className="stroke-accent"
      />
    </svg>
  )
}
