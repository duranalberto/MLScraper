import { fireEvent, render, screen, within } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { axe } from 'vitest-axe'
import type { PricePoint } from '../lib/priceSeries'
import { PriceChart } from './PriceChart'

const day = (n: number) => new Date(2026, 0, 1 + n).getTime()

const SERIES: PricePoint[] = [
  { at: day(0), price: 100 },
  { at: day(50), price: 80 },
  { at: day(55), price: 90 },
]

function renderChart(series = SERIES, end = day(60)) {
  return render(<PriceChart series={series} end={end} />)
}

const slider = () => screen.getByRole('slider', { name: 'Price history' })
const valueText = () => slider().getAttribute('aria-valuetext')
const press = (key: string) => fireEvent.keyDown(slider(), { key })
const rangeButton = (name: string) => screen.getByRole('button', { name })
// jsdom places the graph at the viewport origin and it falls back to 640 px wide,
// so `clientX` is the horizontal position inside the graph.
/** A mouse event. jsdom defaults `isPrimary` to false; browsers send true for a mouse. */
const mouse = (clientX: number) => ({ clientX, isPrimary: true })
const moveTo = (clientX: number) => fireEvent.pointerMove(slider(), mouse(clientX))
const tooltip = () => within(slider()).queryByText(/MXN since/)
const selectedText = () => screen.getByText(/^Selected /)

/** Focuses the graph. jsdom never matches `:focus-visible`, so say what a browser would. */
function focusSlider({ visible }: { visible: boolean }) {
  const graph = slider()
  const matches = graph.matches.bind(graph)
  vi.spyOn(graph, 'matches').mockImplementation((selector) =>
    selector === ':focus-visible' ? visible : matches(selector),
  )
  fireEvent.focus(graph)
}

const touch = (clientX: number, isPrimary = true) => ({
  clientX,
  isPrimary,
  pointerType: 'touch',
})

describe('PriceChart', () => {
  it('offers three ranges with 90 days chosen first', () => {
    renderChart()
    expect(screen.getByRole('group', { name: 'Price range' })).toBeInTheDocument()
    expect(rangeButton('90 days')).toHaveAttribute('aria-pressed', 'true')
    expect(rangeButton('30 days')).toHaveAttribute('aria-pressed', 'false')
    expect(rangeButton('All')).toHaveAttribute('aria-pressed', 'false')

    fireEvent.click(rangeButton('30 days'))

    expect(rangeButton('30 days')).toHaveAttribute('aria-pressed', 'true')
    expect(rangeButton('90 days')).toHaveAttribute('aria-pressed', 'false')
  })

  it('starts on the newest price', () => {
    renderChart()
    expect(valueText()).toBe('$90.00 MXN since Feb 25, 2026')
    expect(slider()).toHaveAttribute('aria-valuemin', '0')
    expect(slider()).toHaveAttribute('aria-valuemax', '2')
    expect(slider()).toHaveAttribute('aria-valuenow', '2')
  })

  it('moves between prices with the keyboard and stops at both ends', () => {
    renderChart()

    press('ArrowLeft')
    expect(valueText()).toContain('$80.00 MXN')
    press('Home')
    expect(valueText()).toContain('$100.00 MXN')
    press('ArrowLeft')
    expect(valueText()).toContain('$100.00 MXN')
    press('End')
    expect(valueText()).toContain('$90.00 MXN')
    press('ArrowRight')
    expect(valueText()).toContain('$90.00 MXN')
    press('ArrowDown')
    expect(valueText()).toContain('$80.00 MXN')
    press('ArrowUp')
    expect(valueText()).toContain('$90.00 MXN')
  })

  it('prevents page scrolling only for the keys it handles', () => {
    renderChart()
    for (const key of ['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'Home', 'End']) {
      expect(press(key)).toBe(false)
    }
    expect(press('PageDown')).toBe(true)
    expect(press('Tab')).toBe(true)
    expect(fireEvent.keyDown(slider(), { key: 'ArrowLeft', altKey: true })).toBe(true)
  })

  it('selects the newest price again when the range changes', () => {
    renderChart()
    press('Home')

    fireEvent.click(rangeButton('All'))

    expect(valueText()).toContain('$90.00 MXN')
  })

  it('selects the newest price when the selected one no longer exists', () => {
    const { rerender } = renderChart()
    press('Home')

    rerender(<PriceChart series={[{ at: day(55), price: 90 }]} end={day(60)} />)

    expect(valueText()).toContain('$90.00 MXN')
    expect(slider()).toHaveAttribute('aria-valuenow', '0')
  })

  it('dates a price carried into the range from when it really began', () => {
    renderChart(
      [
        { at: day(0), price: 100 },
        { at: day(10), price: 80 },
      ],
      day(200),
    )

    expect(valueText()).toBe('$80.00 MXN since Jan 11, 2026')
  })

  it('selects the price in effect under the pointer and keeps it on leave', () => {
    renderChart()

    moveTo(560) // about day 52: after the drop to 80, before the rise to 90
    expect(valueText()).toContain('$80.00 MXN')
    expect(tooltip()).toHaveTextContent('$80.00 MXN since Feb 20, 2026')

    moveTo(300)
    expect(valueText()).toContain('$100.00 MXN')
    moveTo(0)
    expect(valueText()).toContain('$100.00 MXN')
    moveTo(2000)
    expect(valueText()).toContain('$90.00 MXN')

    moveTo(560)
    fireEvent.pointerLeave(slider())
    expect(tooltip()).not.toBeInTheDocument()
    expect(valueText()).toContain('$80.00 MXN')
  })

  it('selects on a tap without pointer movement', () => {
    renderChart()
    fireEvent.pointerDown(slider(), mouse(560))
    expect(valueText()).toContain('$80.00 MXN')
  })

  it('shows the tooltip for keyboard focus', () => {
    renderChart()
    expect(tooltip()).not.toBeInTheDocument()

    focusSlider({ visible: true })
    expect(tooltip()).toHaveTextContent('$90.00 MXN since Feb 25, 2026')

    fireEvent.blur(slider())
    expect(tooltip()).not.toBeInTheDocument()
  })

  it('does not leave the tooltip up after a click focuses the graph', () => {
    renderChart()

    fireEvent.pointerDown(slider(), mouse(560))
    focusSlider({ visible: false })
    fireEvent.pointerUp(slider())
    fireEvent.pointerLeave(slider())

    expect(tooltip()).not.toBeInTheDocument()
  })

  it('does not leave the tooltip up after a tap, whose focus comes last', () => {
    renderChart()

    fireEvent.pointerDown(slider(), touch(560))
    fireEvent.pointerUp(slider(), touch(560))
    fireEvent.pointerLeave(slider(), touch(560))
    fireEvent.mouseDown(slider())
    focusSlider({ visible: false })

    expect(tooltip()).not.toBeInTheDocument()
    expect(valueText()).toContain('$80.00 MXN')
    expect(selectedText()).toBeVisible()
    expect(selectedText()).toHaveTextContent('Selected $80.00 MXN since Feb 20, 2026')
  })

  it('writes out the selected price under the graph without announcing it twice', () => {
    renderChart()
    expect(selectedText()).toHaveTextContent('Selected $90.00 MXN since Feb 25, 2026')

    press('Home')
    expect(selectedText()).toHaveTextContent('Selected $100.00 MXN since Jan 1, 2026')

    moveTo(560)
    expect(selectedText()).toHaveTextContent('Selected $80.00 MXN since Feb 20, 2026')

    expect(slider()).not.toContainElement(selectedText())
    expect(selectedText().closest('[aria-live], [role="status"], [role="alert"]')).toBeNull()
  })

  it('ignores a second finger, so a cancelled gesture restores the first selection', () => {
    renderChart()
    press('Home')

    fireEvent.pointerDown(slider(), touch(560))
    fireEvent.pointerDown(slider(), touch(2000, false))
    fireEvent.pointerMove(slider(), touch(2000, false))
    expect(valueText()).toContain('$80.00 MXN')

    fireEvent.pointerCancel(slider(), touch(560))
    fireEvent.pointerCancel(slider(), touch(2000, false))

    expect(valueText()).toContain('$100.00 MXN')
  })

  it('selects by dragging a finger sideways', () => {
    renderChart()

    fireEvent.pointerDown(slider(), touch(560))
    fireEvent.pointerMove(slider(), touch(300))
    fireEvent.pointerUp(slider(), touch(300))
    fireEvent.pointerLeave(slider(), touch(300))

    expect(valueText()).toContain('$100.00 MXN')
  })

  it.each([
    ['the newest price', []],
    ['an older price', ['Home']],
  ])('keeps %s selected when a touch turns into a page scroll', (_name, keys) => {
    renderChart()
    keys.forEach(press)
    const before = valueText()

    fireEvent.pointerDown(slider(), touch(560))
    fireEvent.pointerMove(slider(), touch(562))
    fireEvent.pointerCancel(slider(), touch(562))
    fireEvent.pointerLeave(slider(), touch(562))

    expect(valueText()).toBe(before)
  })

  it('shifts the tooltip by its relative position so it stays inside the graph', () => {
    renderChart()
    for (const clientX of [0, 560, 2000]) {
      moveTo(clientX)
      const { left, transform } = tooltip()!.style
      const share = (parseFloat(left) / 640) * 100
      expect(share).toBeGreaterThanOrEqual(0)
      expect(share).toBeLessThanOrEqual(100)
      expect(transform).toBe(`translateX(-${share}%)`)
    }
  })

  it('keeps the tooltip clear of the plot and its top label', () => {
    renderChart()
    press('Home') // the highest price, so the marker is at its highest
    const svgNumber = (element: Element, name: string) => Number(element.getAttribute(name))
    const gridlines = [...slider().querySelectorAll('line.stroke-border')].map((line) =>
      svgNumber(line, 'y1'),
    )
    // One line of `text-xs` with its padding and border, and half a label's height.
    const tooltipHeight = 26
    const halfLabel = 8
    const markerReach = 6

    expect(Math.min(...gridlines) - halfLabel).toBeGreaterThanOrEqual(tooltipHeight)
    expect(svgNumber(screen.getByTestId('mark-highest'), 'cy') - markerReach).toBeGreaterThan(
      tooltipHeight,
    )
    expect(Math.max(...gridlines) - Math.min(...gridlines)).toBe(200)
  })

  it('never puts the price axis below zero', () => {
    renderChart([
      { at: day(0), price: 100 },
      { at: day(30), price: 10000 },
    ])

    expect(within(slider()).getByText('$0.00 MXN')).toBeInTheDocument()
    expect(within(slider()).queryByText(/\$-/)).not.toBeInTheDocument()
  })

  it('names the lowest and highest price', () => {
    renderChart()
    expect(screen.getByText('Lowest $80.00 MXN')).toBeInTheDocument()
    expect(screen.getByText('Highest $100.00 MXN')).toBeInTheDocument()
  })

  it('marks the most recent of equal lowest and highest prices', () => {
    renderChart([
      { at: day(0), price: 100 },
      { at: day(10), price: 80 },
      { at: day(20), price: 100 },
      { at: day(30), price: 80 },
      { at: day(40), price: 90 },
    ])
    const x = (testId: string) => Number(screen.getByTestId(testId).getAttribute('cx'))

    moveTo(x('mark-highest'))
    expect(valueText()).toContain('since Jan 21, 2026')
    moveTo(x('mark-lowest'))
    expect(valueText()).toContain('since Jan 31, 2026')
  })

  it('says when the price has never changed', () => {
    renderChart([{ at: day(0), price: 100 }])
    expect(slider()).toBeInTheDocument()
    expect(screen.getByText('No price changes recorded')).toBeInTheDocument()
    expect(screen.queryByText('No dated price changes')).not.toBeInTheDocument()
  })

  it('says when the price changed at unknown times', () => {
    render(<PriceChart series={[{ at: day(0), price: 100 }]} end={day(60)} hasUndatedChanges />)
    expect(screen.getByText('No dated price changes')).toBeInTheDocument()
    expect(screen.queryByText('No price changes recorded')).not.toBeInTheDocument()
  })

  it.each([false, true])(
    'says when the price did not change within the range (undated changes: %s)',
    (hasUndatedChanges) => {
      render(
        <PriceChart
          series={SERIES.slice(0, 2)}
          end={day(200)}
          hasUndatedChanges={hasUndatedChanges}
        />,
      )
      expect(screen.getByText('No price changes in this range')).toBeInTheDocument()
      expect(screen.queryByText('No price changes recorded')).not.toBeInTheDocument()
      expect(screen.queryByText('No dated price changes')).not.toBeInTheDocument()
    },
  )

  it('draws a flat line when the window has no duration', () => {
    const { container } = renderChart([{ at: day(0), price: 100 }], day(0))
    moveTo(300)

    const attributes = [...container.querySelectorAll('*')].flatMap((element) =>
      [...element.attributes].map((attribute) => attribute.value),
    )
    expect(attributes.filter((value) => /NaN|Infinity/.test(value))).toEqual([])
    expect(screen.getByTestId('price-line').getAttribute('d')).toMatch(/^M[\d.]+,[\d.]+ H632$/)
    expect(valueText()).toContain('$100.00 MXN')
  })

  it('has no accessibility violations', async () => {
    const { container } = renderChart()
    focusSlider({ visible: true })
    // jsdom cannot measure contrast, and trying prints a canvas warning.
    const results = await axe(container, {
      rules: { 'color-contrast': { enabled: false } },
    })
    expect(results).toHaveNoViolations()
  })
})
