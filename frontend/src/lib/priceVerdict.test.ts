import { describe, expect, it } from 'vitest'
import { priceVerdict } from './priceVerdict'

describe('priceVerdict', () => {
  it.each([
    [100, 100, 100, 'No price changes recorded'],
    [80, 80, 100, 'Lowest price recorded'],
    [100, 80, 100, 'Highest price recorded, 25% above its lowest'],
    [104, 100, 133, '4% above its lowest, 22% below its highest'],
    [100.2, 100, 200, 'less than 1% above its lowest, 50% below its highest'],
    [199.8, 100, 200, '100% above its lowest, less than 1% below its highest'],
    [100.2, 0, 100.2, 'Highest price recorded'],
    [100.2, 100, 100.2, 'Highest price recorded, less than 1% above its lowest'],
    [50, 0, 100, '50% below its highest'],
  ])('%s in %s-%s', (price, low, high, text) => expect(priceVerdict(price, low, high)).toBe(text))
})
