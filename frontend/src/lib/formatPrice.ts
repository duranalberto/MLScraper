const PRICE_NUMBER_FORMATTER = new Intl.NumberFormat('en-US', {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
})

/**
 * Formats a Mexican peso price for display, e.g. `485.51` -> `"$485.51 MXN"`.
 * Uses en-US grouping with exactly two decimals, prefixed with `$` and
 * suffixed with ` MXN` so the currency is explicit.
 */
export function formatPrice(value: number): string {
  return `$${PRICE_NUMBER_FORMATTER.format(value)} MXN`
}
