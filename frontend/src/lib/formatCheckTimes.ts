/**
 * Formats a store's daily check times for display, e.g.
 * `(['10:30', '20:30'], 'America/Mexico_City')` ->
 * `"at 10:30, 20:30 (Mexico City time)"`.
 */
export function formatCheckTimes(times: string[], timezone?: string | null): string {
  const city = timezone?.split('/').pop()?.replaceAll('_', ' ')
  return `at ${times.join(', ')}${city ? ` (${city} time)` : ''}`
}
