const MEDIUM_DATE_FORMATTER = new Intl.DateTimeFormat('en-US', { dateStyle: 'medium' })

/** Formats a time (epoch ms) as a local date, e.g. `"Nov 18, 2026"`. */
export function formatDate(at: number): string {
  return MEDIUM_DATE_FORMATTER.format(at)
}
