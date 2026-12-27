import { describe, expect, it } from 'vitest'
import { formatPrice } from './formatPrice'

describe('formatPrice', () => {
  it.each([
    [485.51, '$485.51 MXN'],
    [1000, '$1,000.00 MXN'],
    [0, '$0.00 MXN'],
  ])('formats %s', (value, expected) => expect(formatPrice(value)).toBe(expected))
})
