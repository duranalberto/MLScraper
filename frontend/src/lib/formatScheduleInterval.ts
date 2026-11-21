/**
 * Formats a schedule interval given in seconds into a short, human-readable
 * cadence string, e.g. `300` -> `"5 min"`, `3600` -> `"1 hr"`, `45` ->
 * `"45 sec"`. Falls back to the finest unit that divides the value evenly
 * so the output never shows a fraction.
 *
 * Shared by `Home.tsx` (store cards: "every {interval}") and `Job.tsx`
 * ("Every {interval}") so the two pages describe the same underlying value
 * with the same vocabulary, instead of one saying "every 5 min" and the
 * other "5m".
 */
export function formatScheduleInterval(seconds: number): string {
  if (seconds > 0 && seconds % 3600 === 0) {
    const hours = seconds / 3600
    return `${hours} hr${hours === 1 ? '' : 's'}`
  }
  if (seconds > 0 && seconds % 60 === 0) {
    const minutes = seconds / 60
    return `${minutes} min`
  }
  return `${seconds} sec`
}
