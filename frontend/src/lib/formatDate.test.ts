import { describe, expect, it } from 'vitest'
import { formatDate } from './formatDate'

describe('formatDate', () => {
  it('formats a time as a medium en-US date', () => {
    expect(formatDate(new Date(2026, 10, 18, 10).getTime())).toBe('Nov 18, 2026')
  })
})
