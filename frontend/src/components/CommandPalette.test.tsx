import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { describe, expect, it } from 'vitest'
import { server } from '../test/server'
import { routeObjects } from '../routes'
import type { JobOut } from '../api/types'

const ML_JOB: JobOut = {
  search_id: 1,
  provider: 'mercado_libre',
  job_id: 'xbox-series-x',
  query_text: 'xbox series x',
  last_status: 'ok',
  article_count: 5,
  resolved_schedule_interval_seconds: 300,
}

const LV_JOB: JobOut = {
  search_id: 2,
  provider: 'liverpool',
  job_id: 'ps5',
  query_text: 'playstation 5',
  last_status: 'ok',
  article_count: 2,
  resolved_schedule_interval_seconds: 300,
}

function mockJobsEndpoints(jobsByStore: Partial<Record<string, JobOut[]>> = {}) {
  server.use(
    http.get('http://localhost/api/stores/:storeKey/jobs', ({ params }) => {
      const storeKey = params.storeKey as string
      return HttpResponse.json(jobsByStore[storeKey] ?? [])
    }),
  )
}

function renderShellAt(path: string) {
  const router = createMemoryRouter(routeObjects, { initialEntries: [path] })
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  )
  return router
}

describe('CommandPalette', () => {
  it('opens on Ctrl+K and closes on Escape', async () => {
    mockJobsEndpoints()
    renderShellAt('/')

    expect(screen.queryByPlaceholderText('Search stores and jobs...')).not.toBeInTheDocument()

    fireEvent.keyDown(window, { key: 'k', ctrlKey: true })
    expect(await screen.findByPlaceholderText('Search stores and jobs...')).toBeInTheDocument()

    fireEvent.keyDown(document, { key: 'Escape' })
    await waitFor(() => {
      expect(screen.queryByPlaceholderText('Search stores and jobs...')).not.toBeInTheDocument()
    })
  })

  it('opens on Meta+K too', async () => {
    mockJobsEndpoints()
    renderShellAt('/')

    fireEvent.keyDown(window, { key: 'k', metaKey: true })
    expect(await screen.findByPlaceholderText('Search stores and jobs...')).toBeInTheDocument()
  })

  it('opens when the visible trigger button is clicked (not keyboard-only)', async () => {
    mockJobsEndpoints()
    renderShellAt('/')

    expect(screen.queryByPlaceholderText('Search stores and jobs...')).not.toBeInTheDocument()

    const triggers = screen.getAllByTestId('command-palette-trigger')
    fireEvent.click(triggers[0])

    expect(await screen.findByPlaceholderText('Search stores and jobs...')).toBeInTheDocument()
  })

  it('lists all 4 stores and narrows items by typed filter', async () => {
    mockJobsEndpoints({ ml: [ML_JOB], lv: [LV_JOB] })
    renderShellAt('/')

    fireEvent.click(screen.getAllByTestId('command-palette-trigger')[0])
    const input = await screen.findByPlaceholderText('Search stores and jobs...')

    expect(await screen.findByRole('option', { name: 'Amazon' })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: 'Mercado Libre' })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: 'Liverpool' })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: 'Palacio de Hierro' })).toBeInTheDocument()

    await waitFor(() => {
      expect(
        screen.getByRole('option', { name: 'Mercado Libre — xbox series x' }),
      ).toBeInTheDocument()
    })
    expect(screen.getByRole('option', { name: 'Liverpool — playstation 5' })).toBeInTheDocument()

    fireEvent.change(input, { target: { value: 'playstation' } })

    await waitFor(() => {
      expect(
        screen.queryByRole('option', { name: 'Mercado Libre — xbox series x' }),
      ).not.toBeInTheDocument()
    })
    expect(screen.getByRole('option', { name: 'Liverpool — playstation 5' })).toBeInTheDocument()
  })

  it('navigates to the store route when a store item is selected', async () => {
    mockJobsEndpoints()
    renderShellAt('/')

    fireEvent.click(screen.getAllByTestId('command-palette-trigger')[0])
    await screen.findByPlaceholderText('Search stores and jobs...')

    fireEvent.click(await screen.findByRole('option', { name: 'Liverpool' }))

    // Store.tsx's own heading renders the fetched store's display_name once
    // GET /api/stores/:storeKey resolves (server.ts's default handler).
    expect(await screen.findByRole('heading', { name: 'Liverpool' })).toBeInTheDocument()
    expect(screen.queryByPlaceholderText('Search stores and jobs...')).not.toBeInTheDocument()
  })

  it('navigates to the job route when a job item is selected', async () => {
    mockJobsEndpoints({ ml: [ML_JOB] })
    renderShellAt('/')

    fireEvent.click(screen.getAllByTestId('command-palette-trigger')[0])
    await screen.findByPlaceholderText('Search stores and jobs...')

    fireEvent.click(
      await screen.findByRole('option', { name: 'Mercado Libre — xbox series x' }),
    )

    // The breadcrumb resolves storeKey/jobId synchronously from the route
    // params themselves (not from a fetch), so it's the most robust way to
    // assert the navigation landed on the right job. Shell renders
    // Breadcrumb once for desktop and once for mobile, and jsdom doesn't
    // hide either (no real CSS layout), so this text is expected to appear
    // twice — use findAllByText rather than the ambiguity-sensitive
    // findByText.
    expect((await screen.findAllByText('Job xbox-series-x')).length).toBeGreaterThan(0)
    expect(screen.queryByPlaceholderText('Search stores and jobs...')).not.toBeInTheDocument()
  })
})
