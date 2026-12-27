import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { describe, expect, it } from 'vitest'
import { axe } from 'vitest-axe'
import { server } from '../test/server'
import { routeObjects } from '../routes'
import type { JobDetailOut, JobOut, StoreDetailOut } from '../api/types'

const STORE_DETAIL: StoreDetailOut = {
  store_key: 'ml',
  display_name: 'Mercado Libre',
  is_enabled: true,
  job_count: 1,
  resolved_schedule_interval_seconds: 300,
  schedule_interval_seconds_override: null,
  notification_rules: [],
}

const JOB: JobOut = {
  search_id: 1,
  provider: 'mercado_libre',
  job_id: 'xbox-series-x',
  query_text: 'xbox series x',
  last_status: 'ok',
  article_count: 5,
  resolved_schedule_interval_seconds: 300,
}

function mockStoreEndpoints(options: {
  store?: StoreDetailOut
  jobs?: JobOut[]
  storeError?: boolean
  onPatch?: (body: unknown) => void
  patchedStore?: StoreDetailOut
} = {}) {
  const {
    store = STORE_DETAIL,
    jobs = [JOB],
    storeError = false,
    onPatch,
    patchedStore,
  } = options

  let currentStore = store

  server.use(
    http.get('http://localhost/api/stores/:storeKey', () => {
      if (storeError) {
        return HttpResponse.json({ detail: 'boom' }, { status: 500 })
      }
      return HttpResponse.json(currentStore)
    }),
    http.get('http://localhost/api/stores/:storeKey/jobs', () => {
      return HttpResponse.json(jobs)
    }),
    http.patch('http://localhost/api/stores/:storeKey/settings', async ({ request }) => {
      const body = await request.json()
      onPatch?.(body)
      if (patchedStore) {
        currentStore = patchedStore
      }
      return HttpResponse.json(currentStore)
    }),
  )
}

/** Job.tsx resolves job_id -> search_id via listJobsForStore, then
 * fetches job detail + results; mock those too so navigating there doesn't
 * leave unhandled MSW requests. */
function mockJobDetailEndpoints(job: JobOut) {
  const detail: JobDetailOut = {
    ...job,
    schedule_interval_seconds_override: null,
    is_first_run: false,
    last_synced_at: null,
    notification_rules: [],
  }
  server.use(
    http.get(`http://localhost/api/jobs/${job.search_id}`, () => HttpResponse.json(detail)),
    http.get(`http://localhost/api/jobs/${job.search_id}/results`, () =>
      HttpResponse.json({ items: [], next_cursor: null }),
    ),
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

describe('Store page', () => {
  it('shows a loading skeleton, then the store header and job list', async () => {
    mockStoreEndpoints()
    const { container } = renderShellAt('/stores/ml')

    expect(screen.getAllByRole('status').length).toBeGreaterThan(0)

    expect(await screen.findByRole('heading', { name: 'Mercado Libre' })).toBeInTheDocument()
    expect(screen.getByText('xbox series x')).toBeInTheDocument()
    expect(screen.getByText('ok')).toBeInTheDocument()
    expect(screen.getByTestId('store-resolved-schedule')).toHaveTextContent('300s')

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

  it('shows an empty state when the store has no jobs', async () => {
    mockStoreEndpoints({ jobs: [] })
    renderShellAt('/stores/ml')

    expect(await screen.findByText('No jobs yet')).toBeInTheDocument()
  })

  it('shows an empty state on fetch error', async () => {
    mockStoreEndpoints({ storeError: true })
    renderShellAt('/stores/ml')

    expect(await screen.findByText("Couldn't load this store")).toBeInTheDocument()
  })

  it('shows check times in the header and job rows when present', async () => {
    const checked = { check_times: ['10:00', '18:00'], check_timezone: 'America/Mexico_City' }
    mockStoreEndpoints({
      store: { ...STORE_DETAIL, ...checked },
      jobs: [{ ...JOB, ...checked }],
    })
    renderShellAt('/stores/ml')

    expect(await screen.findByTestId('store-resolved-schedule')).toHaveTextContent(
      'at 10:00, 18:00 (Mexico City time)',
    )
    expect(await screen.findByText(/5 articles · at 10:00, 18:00/)).toBeInTheDocument()
    expect(screen.queryByText(/300s/)).not.toBeInTheDocument()
  })

  it('shows the importance on a job row only when the job has one', async () => {
    mockStoreEndpoints({
      jobs: [
        { ...JOB, importance: 'low' },
        { ...JOB, search_id: 2, job_id: 'ps5', query_text: 'ps5', importance: null },
      ],
    })
    renderShellAt('/stores/ml')

    expect(await screen.findByText(/300s · importance: low/)).toBeInTheDocument()
    expect(screen.getAllByText(/importance/)).toHaveLength(1)
  })

  it('navigates to the job route when a job row is clicked', async () => {
    mockStoreEndpoints()
    mockJobDetailEndpoints(JOB)
    renderShellAt('/stores/ml')

    fireEvent.click(await screen.findByText('xbox series x'))

    await waitFor(() => {
      expect(screen.getByRole('heading', { name: 'xbox series x' })).toBeInTheDocument()
    })
  })

  it('submits a settings change via PATCH and re-renders the resolved value after invalidation', async () => {
    let patchBody: unknown
    mockStoreEndpoints({
      onPatch: (body) => {
        patchBody = body
      },
      patchedStore: { ...STORE_DETAIL, resolved_schedule_interval_seconds: 600 },
    })
    renderShellAt('/stores/ml')

    expect(await screen.findByRole('heading', { name: 'Mercado Libre' })).toBeInTheDocument()
    expect(screen.getByTestId('store-resolved-schedule')).toHaveTextContent('300s')

    fireEvent.click(screen.getByRole('button', { name: 'Store settings' }))

    const scheduleInput = await screen.findByLabelText(/Seconds between scraper runs/)
    fireEvent.click(screen.getByRole('button', { name: 'Override' }))
    fireEvent.change(scheduleInput, { target: { value: '600' } })

    fireEvent.click(screen.getByRole('button', { name: 'Save settings' }))

    await waitFor(() => {
      expect(patchBody).toMatchObject({ schedule_interval_seconds: 600 })
    })

    await waitFor(() => {
      expect(screen.getByTestId('store-resolved-schedule')).toHaveTextContent('600s')
    })
  })
})
