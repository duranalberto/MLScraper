import { render, screen } from '@testing-library/react'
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
  created_at: '2026-08-01T12:00:00Z',
  last_updated: '2026-11-01T12:00:00Z',
  history: [
    { recorded_at: '2026-11-01T12:00:00Z', title: null, price: 399.99 },
    { recorded_at: '2026-10-01T12:00:00Z', title: 'Xbox Series X Console (New)', price: null },
  ],
  appears_in: [
    {
      search_id: 7,
      provider: 'ml',
      job_id: 'xbox-search',
      query_text: 'xbox series x',
      search_status: 'active',
    },
    {
      search_id: 8,
      provider: 'az',
      job_id: 'console-watch',
      query_text: null,
      search_status: 'on_hold',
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

describe('Article page', () => {
  it('renders the article header, prices, history, and tracked-by list', async () => {
    mockArticleEndpoint(ARTICLE)
    const { container } = renderShellAt('/articles/42')

    expect(await screen.findByRole('heading', { name: 'Xbox Series X Console' })).toBeInTheDocument()

    // Price block (initial_price and highest_price are both 499.99 here)
    expect(screen.getByText('$399.99 MXN')).toBeInTheDocument()
    expect(screen.getAllByText('$499.99 MXN').length).toBe(2)
    expect(screen.getByText('$379.99 MXN')).toBeInTheDocument()

    // Article status (appears once for the article itself, once more for the
    // "active" appears_in row below)
    expect(screen.getAllByText('active').length).toBeGreaterThanOrEqual(1)

    // History entries: one price-only, one title-only
    expect(screen.getByText('Price: $399.99 MXN')).toBeInTheDocument()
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

  it('shows an empty state for history when there is none', async () => {
    mockArticleEndpoint({ ...ARTICLE, history: [] })
    renderShellAt('/articles/42')

    expect(await screen.findByRole('heading', { name: 'Xbox Series X Console' })).toBeInTheDocument()
    expect(screen.getByText('No history yet')).toBeInTheDocument()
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
