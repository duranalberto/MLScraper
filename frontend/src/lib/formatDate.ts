const MEDIUM_DATE_FORMATTER = new Intl.DateTimeFormat('en-US', { dateStyle: 'medium' })
const CLOCK_FORMATTER = new Intl.DateTimeFormat('en-US', {
  hour: '2-digit',
  minute: '2-digit',
  hourCycle: 'h23',
})
const MONTH_DAY_FORMATTER = new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric' })

/** Formats a time (epoch ms) as a local date, e.g. `"Nov 18, 2026"`. */
export function formatDate(at: number): string {
  return MEDIUM_DATE_FORMATTER.format(at)
}

/**
 * Formats a time (epoch ms) as a short local date and 24-hour clock time,
 * e.g. `"Dec 26, 13:09"`. Pass a finite `at`; `Intl` throws on NaN.
 */
export function formatDateTime(at: number): string {
  return `${MONTH_DAY_FORMATTER.format(at)}, ${CLOCK_FORMATTER.format(at)}`
}

/**
 * Formats a time (epoch ms) as a 24-hour local clock time, e.g. `"14:09"`.
 *
 * A time on another local day than `now` also gets its month and day, e.g.
 * `"Dec 28, 14:09"`. Pass a finite `at`; `Intl` throws on NaN.
 */
export function formatTime(at: number, now: number = Date.now()): string {
  const date = new Date(at)
  const current = new Date(now)
  const sameDay =
    date.getFullYear() === current.getFullYear() &&
    date.getMonth() === current.getMonth() &&
    date.getDate() === current.getDate()
  return sameDay ? CLOCK_FORMATTER.format(at) : formatDateTime(at)
}
