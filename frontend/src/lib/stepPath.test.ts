import { describe, expect, it } from 'vitest'
import { stepPath } from './stepPath'

describe('stepPath', () => {
  it('holds each price until the next one, then runs to the end', () => {
    expect(
      stepPath(
        [
          { x: 0, y: 10 },
          { x: 50, y: 20 },
        ],
        100,
      ),
    ).toBe('M0,10 H50 V20 H100')
  })

  it('draws a single point as a flat line', () => {
    expect(stepPath([{ x: 0, y: 10 }], 100)).toBe('M0,10 H100')
  })

  it('is empty without points', () => {
    expect(stepPath([], 100)).toBe('')
  })
})
