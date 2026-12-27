import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { delay, http, HttpResponse } from 'msw'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { axe } from 'vitest-axe'
import type { DealOut } from '../api/types'
import { server } from '../test/server'
import { DealsPanel } from './DealsPanel'

// Sun Dec 27, 2026 14:00 in Mexico City (UTC-6, no DST), where the tests run.
const NOW = Date.parse('2026-12-27T14:00:00-06:00')

beforeEach(() => {
  // Only the clock is faked, so requests and queries still run.
  vi.useFakeTimers({ toFake: ['Date'], now: NOW })
})

afterEach(() => {
  cleanup()
  vi.useRealTimers()
})

const DROP: DealOut = {
  article_id: 7,
  provider: 'az',
  title: 'Nintendo Switch OLED',
  price: 518,
  old_price: 1000,
  percent_below: 48.2,
  last_seen_at: '2026-12-27 12:00:00',
}

const LOWEST: DealOut = {
  article_id: 9,
  provider: 'zz',
  title: 'Xbox Series X',
  price: 3380,
  old_price: 10000,
  percent_below: 66,
  last_seen_at: '2026-12-27 12:00:00',
}

/** Serves one deal per view and records each request's query string. */
function serveDeals(requests: string[] = []) {
  server.use(
    http.get('http://localhost/api/deals', ({ request }) => {
      const url = new URL(request.url)
      requests.push(url.search)
      return HttpResponse.json(url.searchParams.get('kind') === 'lowest' ? [LOWEST] : [DROP])
    }),
  )
  return requests
}

function renderPanel() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter>
        <DealsPanel />
      </MemoryRouter>
    </QueryClientProvider>,
  )
  return { ...view, queryClient }
}

const button = (name: string) => screen.getByRole('button', { name })

describe('DealsPanel', () => {
  it('shows the drops view first, with a labeled button group', async () => {
    const requests = serveDeals()

    renderPanel()

    expect(screen.getByRole('heading', { name: 'Deals' })).toBeInTheDocument()
    const group = screen.getByRole('group', { name: 'Deals to show' })
    expect(within(group).getAllByRole('button').map((b) => b.textContent)).toEqual([
      'Biggest drops',
      'Lowest prices',
    ])
    expect(button('Biggest drops')).toHaveAttribute('aria-pressed', 'true')
    expect(button('Lowest prices')).toHaveAttribute('aria-pressed', 'false')
    expect(screen.getByText('Price drops in the last 7 days')).toBeInTheDocument()
    await screen.findByRole('link')
    expect(requests).toEqual(['?kind=drops'])
  })

  it('shows a drop as one link to the product', async () => {
    serveDeals()

    const { container } = renderPanel()

    const row = await screen.findByRole('link')
    expect(row).toHaveAttribute('href', '/articles/7')
    expect(row).toHaveAccessibleName(
      'Nintendo Switch OLED Amazon was $1,000.00 MXN $518.00 MXN 48.2% off',
    )
    expect(within(row).getByText('was')).toHaveClass('sr-only')
    expect(await axe(container)).toHaveNoViolations()
  })

  it.each([
    ['3 days ago', '2026-12-24 14:00:00', ' Last seen Dec 24, 2026'],
    ['just over 2 days ago', '2026-12-25 13:59:59', ' Last seen Dec 25, 2026'],
    ['exactly 2 days ago', '2026-12-25 14:00:00', ''],
    ['1 day ago', '2026-12-26 14:00:00', ''],
    ['at an unreadable time', 'not a date', ''],
  ])('notes a product last seen %s only when it is old', async (_, lastSeenAt, note) => {
    server.use(
      http.get('http://localhost/api/deals', () =>
        HttpResponse.json([{ ...DROP, last_seen_at: lastSeenAt }]),
      ),
    )

    renderPanel()

    expect(await screen.findByRole('link')).toHaveAccessibleName(
      `Nintendo Switch OLED Amazon${note} was $1,000.00 MXN $518.00 MXN 48.2% off`,
    )
  })

  it('keeps the rows when a later request fails', async () => {
    serveDeals()
    const { queryClient } = renderPanel()
    await screen.findByRole('link')

    server.use(
      http.get('http://localhost/api/deals', () =>
        HttpResponse.json({ detail: 'boom' }, { status: 500 }),
      ),
    )
    await act(async () => {
      await queryClient.refetchQueries()
      // The query notifies the component on a timer; let it re-render.
      await new Promise((resolve) => setTimeout(resolve, 0))
    })

    expect(queryClient.getQueryState(['deals', 'drops'])?.status).toBe('error')
    expect(screen.getByRole('link', { name: /Nintendo Switch OLED/ })).toBeInTheDocument()
    expect(screen.queryByText("Couldn't load deals")).not.toBeInTheDocument()
  })

  it('switches to lowest prices, keeping the focused button while loading', async () => {
    const requests = serveDeals()
    renderPanel()
    await screen.findByRole('link')

    server.use(
      http.get('http://localhost/api/deals', async ({ request }) => {
        requests.push(new URL(request.url).search)
        await delay(50)
        return HttpResponse.json([LOWEST])
      }),
    )
    const lowest = button('Lowest prices')
    lowest.focus()
    fireEvent.click(lowest)

    expect(screen.getByRole('status')).toBeInTheDocument()
    expect(button('Lowest prices')).toBe(lowest)
    expect(lowest).toHaveFocus()
    expect(lowest).toHaveAttribute('aria-pressed', 'true')
    expect(button('Biggest drops')).toHaveAttribute('aria-pressed', 'false')
    expect(screen.getByText('Products at their lowest recorded price')).toBeInTheDocument()

    // An unknown store key shows as itself; a whole percentage keeps its decimal.
    const row = await screen.findByRole('link')
    expect(row).toHaveAttribute('href', '/articles/9')
    expect(row).toHaveAccessibleName(
      'Xbox Series X zz was $10,000.00 MXN $3,380.00 MXN 66.0% below its highest',
    )
    expect(lowest).toHaveFocus()
    expect(requests).toEqual(['?kind=drops', '?kind=lowest'])
  })

  it.each([
    [
      'Biggest drops',
      'No price drops of 5% or more in the last 7 days',
      'Price drops in the last 7 days',
    ],
    ['Lowest prices', 'No products at their lowest price', 'Products at their lowest recorded price'],
  ])('shows the empty state for %s', async (view, empty, line) => {
    const { container } = renderPanel()

    fireEvent.click(button(view))

    expect(await screen.findByText(empty)).toBeInTheDocument()
    expect(screen.getByText(line)).toBeInTheDocument()
    expect(await axe(container)).toHaveNoViolations()
  })

  it('shows an error with a working retry', async () => {
    server.use(
      http.get('http://localhost/api/deals', () =>
        HttpResponse.json({ detail: 'boom' }, { status: 500 }),
      ),
    )
    const { container } = renderPanel()

    expect(await screen.findByText("Couldn't load deals")).toBeInTheDocument()
    expect(screen.getByText('Price drops in the last 7 days')).toBeInTheDocument()
    expect(await axe(container)).toHaveNoViolations()

    serveDeals()
    fireEvent.click(button('Retry'))

    expect(await screen.findByRole('link', { name: /Nintendo Switch OLED/ })).toBeInTheDocument()
    expect(screen.queryByText("Couldn't load deals")).not.toBeInTheDocument()
  })
})
