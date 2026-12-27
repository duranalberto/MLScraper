import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { axe } from 'vitest-axe'
import { Sparkline } from './Sparkline'

/** The line's stroke width, and the box the graph is drawn in. */
const STROKE = 1.5
const WIDTH = 96
const HEIGHT = 28

function renderSparkline(prices: number[]) {
  return render(<Sparkline prices={prices} />)
}

/** The path's coordinates in order: M x,y then H x V y pairs, ending with H endX. */
function pathNumbers(container: HTMLElement): number[] {
  const d = container.querySelector('path')!.getAttribute('d')!
  return (d.match(/-?\d+(\.\d+)?/g) ?? []).map(Number)
}

describe('Sparkline', () => {
  it('names the image with the first and last price and the number of prices', () => {
    renderSparkline([100, 90, 80])

    expect(
      screen.getByRole('img', { name: 'Price trend: $100.00 MXN to $80.00 MXN, 3 prices' }),
    ).toBeInTheDocument()
  })

  it('is 96 by 28 with a 1.5 wide line', () => {
    const { container } = renderSparkline([100, 90, 80])

    const svg = screen.getByRole('img')
    expect(svg).toHaveAttribute('width', '96')
    expect(svg).toHaveAttribute('height', '28')
    expect(svg).toHaveAttribute('viewBox', '0 0 96 28')
    expect(container.querySelector('path')).toHaveAttribute('stroke-width', '1.5')
  })

  it('renders nothing with no prices or a single price', () => {
    const { container: none } = renderSparkline([])
    expect(none).toBeEmptyDOMElement()

    const { container: single } = renderSparkline([100])
    expect(single).toBeEmptyDOMElement()
  })

  it('puts the highest price at the top and the lowest at the bottom, inside the box', () => {
    const { container } = renderSparkline([100, 90, 80])
    const [x0, y0, x1, y1, x2, y2, endX] = pathNumbers(container)

    expect(y0).toBeCloseTo(STROKE / 2)
    expect(y2).toBeCloseTo(HEIGHT - STROKE / 2)
    for (const value of [x0, x1, x2, endX]) {
      expect(value).toBeGreaterThanOrEqual(STROKE / 2)
      expect(value).toBeLessThanOrEqual(WIDTH - STROKE / 2)
    }
    for (const value of [y0, y1, y2]) {
      expect(value).toBeGreaterThanOrEqual(STROKE / 2)
      expect(value).toBeLessThanOrEqual(HEIGHT - STROKE / 2)
    }
  })

  it('gives every price an equal step, with the current price running to the right edge', () => {
    const { container } = renderSparkline([100, 90, 80, 70])
    const [x0, , x1, , x2, , x3, , endX] = pathNumbers(container)

    const step = x1 - x0
    expect(x2 - x1).toBeCloseTo(step)
    expect(x3 - x2).toBeCloseTo(step)
    expect(endX - x3).toBeCloseTo(step)
    expect(endX).toBeCloseTo(WIDTH - STROKE / 2)
  })

  it('draws a flat line in the middle when every price is equal, without NaN', () => {
    const { container } = renderSparkline([50, 50, 50])
    const numbers = pathNumbers(container)

    expect(numbers.every(Number.isFinite)).toBe(true)
    const ys = [numbers[1], numbers[3], numbers[5]]
    for (const y of ys) expect(y).toBeCloseTo(HEIGHT / 2)
    expect(container.innerHTML).not.toContain('NaN')
  })

  it('has no accessibility violations', async () => {
    const { container } = renderSparkline([100, 90, 80])

    const results = await axe(container)
    expect(results).toHaveNoViolations()
  })
})
