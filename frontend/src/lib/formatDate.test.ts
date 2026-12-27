import { describe, expect, it, vi } from 'vitest'
import { formatDate, formatDateTime, formatTime } from './formatDate'

describe('formatDate', () => {
  it('formats a time as a medium en-US date', () => {
    expect(formatDate(new Date(2026, 10, 18, 10).getTime())).toBe('Nov 18, 2026')
  })
})

describe('formatTime', () => {
  const now = new Date(2026, 11, 27, 16, 30).getTime()

  it('shows only the 24-hour clock time on the same local day', () => {
    expect(formatTime(new Date(2026, 11, 27, 14, 9).getTime(), now)).toBe('14:09')
  })

  it('pads midnight as 00, not 24', () => {
    expect(formatTime(new Date(2026, 11, 27, 0, 5).getTime(), now)).toBe('00:05')
  })

  it('adds the short month and day on another local day', () => {
    expect(formatTime(new Date(2026, 11, 28, 14, 9).getTime(), now)).toBe('Dec 28, 14:09')
    expect(formatTime(new Date(2026, 11, 26, 13, 9).getTime(), now)).toBe('Dec 26, 13:09')
  })

  it('compares against the current clock when now is omitted', () => {
    vi.useFakeTimers({ now: new Date(2026, 11, 27, 16, 30).getTime() })
    try {
      expect(formatTime(new Date(2026, 11, 27, 14, 9).getTime())).toBe('14:09')
      expect(formatTime(new Date(2026, 11, 26, 13, 9).getTime())).toBe('Dec 26, 13:09')
    } finally {
      vi.useRealTimers()
    }
  })
})

describe('formatDateTime', () => {
  it('always includes the short month and day, even for today', () => {
    expect(formatDateTime(new Date(2026, 11, 26, 13, 9).getTime())).toBe('Dec 26, 13:09')
    expect(formatDateTime(new Date(2026, 11, 27, 13, 9).getTime())).toBe('Dec 27, 13:09')
  })

  it('pads midnight as 00', () => {
    expect(formatDateTime(new Date(2026, 11, 27, 0, 5).getTime())).toBe('Dec 27, 00:05')
  })
})
