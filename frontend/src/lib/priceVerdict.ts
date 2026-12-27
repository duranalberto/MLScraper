/** A nonzero share as a whole percentage, never "0%". */
function percent(difference: number, base: number): string {
  const rounded = Math.round((difference / base) * 100)
  return rounded === 0 ? 'less than 1%' : `${rounded}%`
}

/** Describes the current price against the lowest and highest recorded ones. */
export function priceVerdict(price: number, lowest: number, highest: number): string {
  if (lowest === highest) return 'No price changes recorded'
  if (price <= lowest) return 'Lowest price recorded'

  // A percentage above a zero price has no meaning.
  const above = lowest > 0 ? `${percent(price - lowest, lowest)} above its lowest` : null
  if (price >= highest) return ['Highest price recorded', above].filter(Boolean).join(', ')

  const below = `${percent(highest - price, highest)} below its highest`
  return [above, below].filter(Boolean).join(', ')
}
