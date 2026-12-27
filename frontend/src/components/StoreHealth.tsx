import clsx from 'clsx'
import { useEffect, useState } from 'react'
import type { StoreOut } from '../api/types'
import { formatDateTime, formatTime } from '../lib/formatDate'
import { validDate } from '../lib/priceSeries'

/** Longest delay `setTimeout` accepts; a longer pause re-arms when this fires. */
const MAX_TIMER_MS = 2_147_483_647

interface HealthLine {
  key: string
  text: string
  /** Tailwind background class for the decorative dot; omitted for plain lines. */
  dotClassName?: string
}

/**
 * Plain-text health lines for a store card: blocked searches, incomplete
 * searches, a pause, and the last check. Renders nothing when there is nothing to report.
 *
 * The pause line is removed by a single timer that fires when the pause ends.
 * The timer is cleared on unmount and re-armed when `paused_until` changes.
 */
export function StoreHealth({ store }: { store: StoreOut }) {
  const [now, setNow] = useState(() => Date.now())
  const pausedUntil = validDate(store.paused_until)

  useEffect(() => {
    if (pausedUntil === null || pausedUntil <= now) return
    const delay = Math.min(Math.max(pausedUntil - Date.now(), 0), MAX_TIMER_MS)
    const timer = setTimeout(() => setNow(Date.now()), delay)
    return () => clearTimeout(timer)
  }, [pausedUntil, now])

  const lines: HealthLine[] = []
  const enabled = typeof store.enabled_job_count === 'number' ? store.enabled_job_count : null
  const blocked = typeof store.blocked_job_count === 'number' ? store.blocked_job_count : 0

  const incomplete =
    typeof store.incomplete_job_count === 'number' ? store.incomplete_job_count : 0
  const noun = enabled === 1 ? 'search' : 'searches'

  if (enabled === 0) {
    lines.push({ key: 'none-enabled', text: 'No searches turned on' })
  } else if (enabled !== null) {
    if (blocked > 0) {
      lines.push({
        key: 'blocked',
        text: `${blocked} of ${enabled} ${noun} blocked at last check`,
        dotClassName: 'bg-danger',
      })
    }
    if (incomplete > 0) {
      lines.push({
        key: 'incomplete',
        text: `${incomplete} of ${enabled} ${noun} incomplete at last check`,
        dotClassName: 'bg-warn',
      })
    }
  }

  if (pausedUntil !== null && pausedUntil > now) {
    // The real clock, not `now`: a card left open past midnight still dates correctly.
    const until = formatTime(pausedUntil)
    lines.push({
      key: 'paused',
      text: store.pause_covers_all === true ? `Paused until ${until}` : `Some searches paused until ${until}`,
      dotClassName: 'bg-warn',
    })
  }

  const checkedAt = validDate(store.last_checked_at)
  if (checkedAt !== null) {
    lines.push({ key: 'checked', text: `Last checked ${formatDateTime(checkedAt)}` })
  }

  if (lines.length === 0) return null

  return (
    <div className="flex flex-col gap-1 text-sm text-muted">
      {lines.map((line) => (
        <p key={line.key} className="flex items-center gap-1.5">
          {line.dotClassName ? (
            <span
              aria-hidden="true"
              className={clsx('inline-block h-2 w-2 shrink-0 rounded-full', line.dotClassName)}
            />
          ) : null}
          <span>{line.text}</span>
        </p>
      ))}
    </div>
  )
}
