import { act, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { StoreHealth } from './StoreHealth'
import type { StoreOut } from '../api/types'

// Wed Dec 27, 2026 14:00 in Mexico City (UTC-6, no DST), where the tests run.
const NOW = Date.parse('2026-12-27T14:00:00-06:00')
const MINUTE = 60_000

const BASE: StoreOut = {
  store_key: 'az',
  display_name: 'Amazon',
  is_enabled: true,
  job_count: 12,
  resolved_schedule_interval_seconds: 300,
}

function renderHealth(overrides: Partial<StoreOut>) {
  return render(<StoreHealth store={{ ...BASE, ...overrides }} />)
}

beforeEach(() => {
  vi.useFakeTimers({ now: NOW })
})

afterEach(() => {
  vi.useRealTimers()
})

describe('StoreHealth', () => {
  it('reports blocked searches out of the enabled ones', () => {
    renderHealth({ enabled_job_count: 12, blocked_job_count: 2 })

    expect(screen.getByText('2 of 12 searches blocked at last check')).toBeInTheDocument()
  })

  it('uses the singular search when one enabled search is blocked', () => {
    renderHealth({ enabled_job_count: 1, blocked_job_count: 1 })

    expect(screen.getByText('1 of 1 search blocked at last check')).toBeInTheDocument()
  })

  it('shows no blocked line when no searches are blocked', () => {
    renderHealth({ enabled_job_count: 12, blocked_job_count: 0 })

    expect(screen.queryByText(/blocked/)).not.toBeInTheDocument()
  })

  it('reports incomplete searches out of the enabled ones, with the warn dot', () => {
    renderHealth({ enabled_job_count: 12, incomplete_job_count: 3 })

    const line = screen.getByText('3 of 12 searches incomplete at last check')
    expect(line.previousElementSibling).toHaveClass('bg-warn')
    expect(line.previousElementSibling).toHaveAttribute('aria-hidden', 'true')
  })

  it('uses the singular search when one enabled search is incomplete', () => {
    renderHealth({ enabled_job_count: 1, incomplete_job_count: 1 })

    expect(screen.getByText('1 of 1 search incomplete at last check')).toBeInTheDocument()
  })

  it.each([0, undefined])('shows no incomplete line when the count is %s', (count) => {
    renderHealth({ enabled_job_count: 12, incomplete_job_count: count })

    expect(screen.queryByText(/incomplete/)).not.toBeInTheDocument()
  })

  it('says when no searches are turned on, without a blocked line', () => {
    renderHealth({ enabled_job_count: 0, blocked_job_count: 1 })

    expect(screen.getByText('No searches turned on')).toBeInTheDocument()
    expect(screen.queryByText(/blocked/)).not.toBeInTheDocument()
  })

  it('shows a pause that covers every search', () => {
    renderHealth({
      enabled_job_count: 3,
      paused_until: '2026-12-27T20:09:00+00:00',
      pause_covers_all: true,
    })

    expect(screen.getByText('Paused until 14:09')).toBeInTheDocument()
  })

  it('shows a pause that covers only some searches', () => {
    renderHealth({
      enabled_job_count: 3,
      paused_until: '2026-12-27T20:09:00+00:00',
      pause_covers_all: false,
    })

    expect(screen.getByText('Some searches paused until 14:09')).toBeInTheDocument()
  })

  it('includes the date when a pause ends on another day', () => {
    renderHealth({
      enabled_job_count: 3,
      paused_until: '2026-12-28T20:09:00+00:00',
      pause_covers_all: true,
    })

    expect(screen.getByText('Paused until Dec 28, 14:09')).toBeInTheDocument()
  })

  it('shows no pause when the pause has already ended', () => {
    renderHealth({
      enabled_job_count: 3,
      paused_until: '2026-12-27T19:00:00+00:00',
      pause_covers_all: true,
    })

    expect(screen.queryByText(/paused/i)).not.toBeInTheDocument()
  })

  it('removes the pause when its end is reached while the card is open', () => {
    renderHealth({
      enabled_job_count: 3,
      paused_until: '2026-12-27T20:09:00+00:00',
      pause_covers_all: true,
    })
    expect(screen.getByText('Paused until 14:09')).toBeInTheDocument()

    act(() => {
      vi.advanceTimersByTime(9 * MINUTE - 1)
    })
    expect(screen.getByText('Paused until 14:09')).toBeInTheDocument()

    act(() => {
      vi.advanceTimersByTime(1)
    })
    expect(screen.queryByText(/paused/i)).not.toBeInTheDocument()
  })

  it('restarts the timer when the pause end changes', () => {
    const { rerender } = renderHealth({
      enabled_job_count: 3,
      paused_until: '2026-12-27T20:09:00+00:00',
      pause_covers_all: true,
    })

    act(() => {
      vi.advanceTimersByTime(5 * MINUTE)
    })
    rerender(
      <StoreHealth
        store={{
          ...BASE,
          enabled_job_count: 3,
          paused_until: '2026-12-27T20:30:00+00:00',
          pause_covers_all: true,
        }}
      />,
    )
    expect(screen.getByText('Paused until 14:30')).toBeInTheDocument()

    // The first pause would have ended by now; the new one is still running.
    act(() => {
      vi.advanceTimersByTime(10 * MINUTE)
    })
    expect(screen.getByText('Paused until 14:30')).toBeInTheDocument()

    act(() => {
      vi.advanceTimersByTime(15 * MINUTE)
    })
    expect(screen.queryByText(/paused/i)).not.toBeInTheDocument()
  })

  it('clears the pause timer on unmount', () => {
    const { unmount } = renderHealth({
      enabled_job_count: 3,
      paused_until: '2026-12-27T20:09:00+00:00',
      pause_covers_all: true,
    })
    expect(vi.getTimerCount()).toBe(1)

    unmount()
    expect(vi.getTimerCount()).toBe(0)
  })

  it('shows when the store was last checked, as local time', () => {
    renderHealth({ enabled_job_count: 3, last_checked_at: '2026-12-26T13:09:00' })

    expect(screen.getByText('Last checked Dec 26, 13:09')).toBeInTheDocument()
  })

  it('dates a check from today too', () => {
    renderHealth({ enabled_job_count: 3, last_checked_at: '2026-12-27T13:09:00' })

    expect(screen.getByText('Last checked Dec 27, 13:09')).toBeInTheDocument()
  })

  it('shows no last-checked line when there is no check time', () => {
    renderHealth({ enabled_job_count: 3, last_checked_at: null })

    expect(screen.queryByText(/Last checked/)).not.toBeInTheDocument()
  })

  it('keeps a pause and the last check when no searches are turned on', () => {
    renderHealth({
      enabled_job_count: 0,
      paused_until: '2026-12-27T20:09:00+00:00',
      pause_covers_all: true,
      last_checked_at: '2026-12-27T13:09:00',
    })

    expect(screen.getByText('No searches turned on')).toBeInTheDocument()
    expect(screen.getByText('Paused until 14:09')).toBeInTheDocument()
    expect(screen.getByText('Last checked Dec 27, 13:09')).toBeInTheDocument()
  })

  it('lists the last check after the blocked and pause lines', () => {
    const { container } = renderHealth({
      enabled_job_count: 3,
      blocked_job_count: 1,
      incomplete_job_count: 2,
      paused_until: '2026-12-27T20:09:00+00:00',
      pause_covers_all: true,
      last_checked_at: '2026-12-27T13:09:00',
    })

    const lines = Array.from(container.querySelectorAll('p')).map((line) => line.textContent)
    expect(lines).toEqual([
      '1 of 3 searches blocked at last check',
      '2 of 3 searches incomplete at last check',
      'Paused until 14:09',
      'Last checked Dec 27, 13:09',
    ])
  })

  it('keeps the real end of a pause longer than the timer limit', () => {
    const DAY = 86_400_000
    // Longest delay setTimeout accepts; the component must not treat it as the end.
    const TIMER_LIMIT = 2_147_483_647
    const end = NOW + 30 * DAY
    renderHealth({
      enabled_job_count: 3,
      paused_until: new Date(end).toISOString(),
      pause_covers_all: true,
    })

    act(() => {
      vi.advanceTimersByTime(TIMER_LIMIT)
    })
    expect(screen.getByText(/^Paused until/)).toBeInTheDocument()

    act(() => {
      vi.advanceTimersByTime(end - NOW - TIMER_LIMIT - 1)
    })
    expect(screen.getByText(/^Paused until/)).toBeInTheDocument()

    act(() => {
      vi.advanceTimersByTime(1)
    })
    expect(screen.queryByText(/paused/i)).not.toBeInTheDocument()
  })

  it('shows only the time of a pause that ends later the same day the card is open', () => {
    vi.setSystemTime(Date.parse('2026-12-27T23:50:00-06:00'))
    const { rerender } = renderHealth({
      enabled_job_count: 3,
      paused_until: '2026-12-28T06:30:00+00:00',
      pause_covers_all: true,
    })

    vi.setSystemTime(Date.parse('2026-12-28T00:10:00-06:00'))
    rerender(
      <StoreHealth
        store={{
          ...BASE,
          enabled_job_count: 3,
          paused_until: '2026-12-28T07:00:00+00:00',
          pause_covers_all: true,
        }}
      />,
    )

    expect(screen.getByText('Paused until 01:00')).toBeInTheDocument()
  })

  it('renders nothing when the health fields are missing', () => {
    const { container } = renderHealth({})

    expect(container).toBeEmptyDOMElement()
  })

  it('ignores null or malformed values without rendering NaN or undefined', () => {
    const { container } = renderHealth({
      enabled_job_count: null as unknown as number,
      blocked_job_count: null as unknown as number,
      paused_until: 'not a date',
      last_checked_at: 'not a date',
    })

    expect(container).toBeEmptyDOMElement()
  })
})
