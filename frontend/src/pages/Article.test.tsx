import { act, fireEvent, render, screen, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { describe, expect, it } from 'vitest'
import { axe } from 'vitest-axe'
import { server } from '../test/server'
import { routeObjects } from '../routes'
import type { ArticleDetailOut } from '../api/types'

const ARTICLE: ArticleDetailOut = {
  article_id: 42,
  provider: 'ml',
  identifier: 'xbox-series-x-42',
  title: 'Xbox Series X Console',
  price: 399.99,
  initial_price: 499.99,
  lowest_price: 379.99,
  lowest_price_at: '2026-10-01T12:00:00Z',
  highest_price: 499.99,
  highest_price_at: '2026-09-01T12:00:00Z',
  url: 'https://example.com/xbox-series-x',
  status: 'active',
  created_at: '2026-09-01T12:00:00Z',
  last_updated: '2026-11-01T12:00:00Z',
  // Newest first. Each price row is an old price, dated from when it began; the
  // current price began at `last_updated`.
  history: [
    { recorded_at: '2026-10-01T12:00:00Z', title: null, price: 379.99 },
    { recorded_at: '2026-09-01T12:00:00Z', title: null, price: 499.99 },
    { recorded_at: '2026-09-01T12:00:00Z', title: 'Xbox Series X Console (New)', price: null },
  ],
  appears_in: [
    {
      search_id: 7,
      provider: 'ml',
      job_id: 'xbox-search',
      query_text: 'xbox series x',
      search_status: 'active',
      last_seen_at: '2026-11-18T10:00:00Z',
    },
    {
      search_id: 8,
      provider: 'az',
      job_id: 'console-watch',
      query_text: null,
      search_status: 'on_hold',
      last_seen_at: '2026-11-18T10:00:00Z',
    },
  ],
}

function mockArticleEndpoint(article: ArticleDetailOut | null, options: { error?: boolean } = {}) {
  server.use(
    http.get('http://localhost/api/articles/:articleId', () => {
      if (options.error) {
        return HttpResponse.json({ detail: 'boom' }, { status: 500 })
      }
      return HttpResponse.json(article)
    }),
  )
}

function renderShellAt(path: string) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  const router = createMemoryRouter(routeObjects, { initialEntries: [path] })
  const { container } = render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  )
  return { router, container }
}

/** The block of current, initial, lowest and highest prices. */
function priceBlock() {
  return within(screen.getByText('Current price').closest('dl')!)
}

function currentPriceBlock() {
  return within(screen.getByText('Current price').parentElement!)
}

/** A finished article seen at these times, one `appears_in` entry each. */
function finishedArticle(...lastSeen: string[]): ArticleDetailOut {
  return {
    ...ARTICLE,
    status: 'finished',
    appears_in: lastSeen.map((last_seen_at, index) => ({
      ...ARTICLE.appears_in[0],
      search_id: index,
      last_seen_at,
    })),
  }
}

async function findTitle(name = 'Xbox Series X Console') {
  return screen.findByRole('heading', { name })
}

describe('Article page', () => {
  it('renders the article header, prices, history, and tracked-by list', async () => {
    mockArticleEndpoint(ARTICLE)
    const { container } = renderShellAt('/articles/42')

    expect(await screen.findByRole('heading', { name: 'Xbox Series X Console' })).toBeInTheDocument()

    // Price block (initial_price and highest_price are both 499.99 here)
    expect(priceBlock().getByText('$399.99 MXN')).toBeInTheDocument()
    expect(priceBlock().getAllByText('$499.99 MXN').length).toBe(2)
    expect(priceBlock().getByText('$379.99 MXN')).toBeInTheDocument()

    // Article status (appears once for the article itself, once more for the
    // "active" appears_in row below)
    expect(screen.getAllByText('active').length).toBeGreaterThanOrEqual(1)

    // History entries: two price-only, one title-only
    expect(screen.getByText('Price: $379.99 MXN')).toBeInTheDocument()
    expect(screen.getByText('Price: $499.99 MXN')).toBeInTheDocument()
    expect(screen.queryByText('Price: $399.99 MXN')).not.toBeInTheDocument()
    expect(screen.getByText('Title: Xbox Series X Console (New)')).toBeInTheDocument()

    // Tracked-by rows with job links and statuses
    const mlLink = screen.getByRole('link', { name: /ml.*xbox series x/ })
    expect(mlLink).toHaveAttribute('href', '/stores/ml/jobs/xbox-search')
    const azLink = screen.getByRole('link', { name: /az.*console-watch/ })
    expect(azLink).toHaveAttribute('href', '/stores/az/jobs/console-watch')
    expect(screen.getByText('on hold')).toBeInTheDocument()

    // jsdom runs no real CSS layout, so Shell's mobile (`md:hidden`) and
    // desktop (`md:flex`) header/breadcrumb pairs are both present in the
    // accessibility tree at once here, which a real browser never shows
    // (one pair is always `display:none`). See the equivalent note in
    // Shell.test.tsx; disabled only for these two landmark rules.
    const results = await axe(container, {
      rules: {
        'landmark-no-duplicate-banner': { enabled: false },
        'landmark-unique': { enabled: false },
      },
    })
    expect(results).toHaveNoViolations()
  })

  it('shows the price graph before the history list', async () => {
    mockArticleEndpoint(ARTICLE)
    renderShellAt('/articles/42')
    await findTitle()

    const graphHeading = screen.getByRole('heading', { name: 'Price history' })
    const slider = screen.getByRole('slider', { name: 'Price history' })
    const historyHeading = screen.getByRole('heading', { name: 'History' })

    expect(graphHeading.compareDocumentPosition(slider)).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
    expect(slider.compareDocumentPosition(historyHeading)).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
  })

  it('describes the current price against the recorded ones', async () => {
    mockArticleEndpoint(ARTICLE)
    renderShellAt('/articles/42')
    await findTitle()

    expect(
      currentPriceBlock().getByText('5% above its lowest, 20% below its highest'),
    ).toBeInTheDocument()
  })

  it('starts the graph fresh for another article', async () => {
    server.use(
      http.get('http://localhost/api/articles/:articleId', ({ params }) => {
        const id = Number(params.articleId)
        return HttpResponse.json({ ...ARTICLE, article_id: id, title: `Console ${id}` })
      }),
    )
    const { router } = renderShellAt('/articles/42')
    await findTitle('Console 42')
    await act(() => router.navigate('/articles/43'))
    await findTitle('Console 43')
    fireEvent.click(screen.getByRole('button', { name: '30 days' }))

    // Article 42 is cached now, so the page never shows its loading state.
    await act(() => router.navigate('/articles/42'))
    await findTitle('Console 42')

    expect(screen.getByRole('button', { name: '90 days' })).toHaveAttribute('aria-pressed', 'true')
  })

  // Times without a zone are local, so the date is the same on every machine.
  it('shows when a finished article was last seen', async () => {
    mockArticleEndpoint(
      finishedArticle('2026-11-02T10:00:00', '2026-11-18 10:00:00.084073', 'not a date'),
    )
    renderShellAt('/articles/42')
    await findTitle()

    expect(screen.getByText('Last seen Nov 18, 2026')).toBeInTheDocument()
    // The graph's end label: the last sighting, not today.
    const graph = screen.getByRole('slider', { name: 'Price history' })
    expect(within(graph).getByText('Nov 18, 2026')).toBeInTheDocument()
  })

  it.each([
    ['the article is active', ARTICLE],
    ['no job tracks it', finishedArticle()],
    ['no sighting time is valid', finishedArticle('not a date')],
  ])('shows no last-seen time when %s', async (_reason, article) => {
    mockArticleEndpoint(article)
    renderShellAt('/articles/42')
    await findTitle()

    expect(screen.queryByText(/Last seen/)).not.toBeInTheDocument()
  })

  it('shows an empty state for history when there is none', async () => {
    mockArticleEndpoint({ ...ARTICLE, history: [] })
    renderShellAt('/articles/42')

    expect(await screen.findByRole('heading', { name: 'Xbox Series X Console' })).toBeInTheDocument()
    expect(screen.getByText('No history yet')).toBeInTheDocument()
    expect(screen.getByRole('slider', { name: 'Price history' })).toBeInTheDocument()
  })

  it.each([
    ['differ', {}, 'No dated price changes'],
    ['match', { lowest_price: 399.99, highest_price: 399.99 }, 'No price changes recorded'],
  ])(
    'describes an empty graph when the lowest and highest price %s',
    async (_name, prices, message) => {
      mockArticleEndpoint({ ...ARTICLE, ...prices, history: [] })
      renderShellAt('/articles/42')
      await findTitle()

      const graphSection = screen.getByRole('heading', { name: 'Price history' }).parentElement!
      expect(within(graphSection).getByText(message, { selector: 'p' })).toBeInTheDocument()
    },
  )

  it('dates a history row from a database timestamp, and shows an invalid one as sent', async () => {
    mockArticleEndpoint({
      ...ARTICLE,
      history: [
        { recorded_at: '2026-10-01 12:04:28.084073', title: null, price: 379.99 },
        { recorded_at: 'not a date', title: null, price: 499.99 },
      ],
    })
    renderShellAt('/articles/42')
    await findTitle()

    const local = new Date(2026, 9, 1, 12, 4, 28, 84).toLocaleString()
    expect(screen.getByText(local)).toBeInTheDocument()
    expect(screen.getByText('not a date')).toBeInTheDocument()
  })

  it('shows an empty state for tracked-by when appears_in is empty', async () => {
    mockArticleEndpoint({ ...ARTICLE, appears_in: [] })
    renderShellAt('/articles/42')

    expect(await screen.findByRole('heading', { name: 'Xbox Series X Console' })).toBeInTheDocument()
    expect(screen.getByText('Not tracked by any job')).toBeInTheDocument()
  })

  it('shows an empty state on fetch error', async () => {
    mockArticleEndpoint(null, { error: true })
    renderShellAt('/articles/42')

    expect(await screen.findByText("Couldn't load this article")).toBeInTheDocument()
  })
})
