import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { describe, expect, it } from 'vitest'
import { server } from './test/server'
import { routeObjects } from './routes'
import type { ArticleDetailOut } from './api/types'

function renderAt(path: string) {
  const router = createMemoryRouter(routeObjects, { initialEntries: [path] })
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  )
}

describe('routing', () => {
  it('renders the Home page at /', () => {
    renderAt('/')
    expect(screen.getByRole('heading', { name: 'Home' })).toBeInTheDocument()
  })

  it('navigates to the Store page via a nav link and resolves :storeKey', async () => {
    renderAt('/')
    fireEvent.click(screen.getByRole('link', { name: 'Liverpool' }))

    // Store.tsx's own heading renders the fetched store's display_name once
    // GET /api/stores/:storeKey resolves (server.ts's default handler maps
    // storeKey -> the same KNOWN_STORES display name).
    expect(await screen.findByRole('heading', { name: 'Liverpool' })).toBeInTheDocument()
  })

  it('deep-links to the Job page and resolves :storeKey/:jobId', async () => {
    renderAt('/stores/ml/jobs/job-123')

    // The breadcrumb resolves storeKey/jobId synchronously from the route
    // params themselves (not from a fetch), so it's the most robust way to
    // assert the route matched and resolved both params correctly. Shell
    // renders Breadcrumb once for desktop and once for mobile, and jsdom
    // doesn't hide either (no real CSS layout), so this text is expected to
    // appear twice — use findAllByText rather than the ambiguity-sensitive
    // findByText.
    expect((await screen.findAllByText('Job job-123')).length).toBeGreaterThan(0)
  })

  it('deep-links to the Article page and resolves :articleId', async () => {
    // Article.tsx (Task D6) fetches GET /api/articles/:articleId itself;
    // mock a minimal response so the route's real page renders rather than
    // staying in a loading/error state.
    const article: ArticleDetailOut = {
      article_id: 42,
      provider: 'ml',
      identifier: 'widget-42',
      title: 'Deep-linked Widget',
      price: 10,
      initial_price: 10,
      lowest_price: 10,
      lowest_price_at: null,
      highest_price: 10,
      highest_price_at: null,
      url: 'https://example.com/widget-42',
      status: 'active',
      created_at: '2026-01-01T00:00:00Z',
      last_updated: null,
      history: [],
      appears_in: [],
    }
    server.use(
      http.get('http://localhost/api/articles/:articleId', () => HttpResponse.json(article)),
    )

    renderAt('/articles/42')

    expect(await screen.findByRole('heading', { name: 'Deep-linked Widget' })).toBeInTheDocument()
  })
})
