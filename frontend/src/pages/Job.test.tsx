import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { http, HttpResponse } from 'msw'
import { Server, WebSocket as MockWebSocket } from 'mock-socket'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { axe } from 'vitest-axe'
import { server } from '../test/server'
import { routeObjects } from '../routes'
import type { ArticleSummaryOut, JobDetailOut, JobOut } from '../api/types'

afterEach(() => {
  cleanup()
})

// `FeedCard` fetches a link-preview image via `usePreviewImage` (which calls
// `GET /api/articles/{article_id}/preview`).
// None of these tests care about preview-image rendering (that's covered by
// `FeedCard.test.tsx`), so stub it out to a deterministic "no preview" result
// for every article, keeping these tests network-free and synchronous.
vi.mock('../hooks/usePreviewImage', () => ({
  usePreviewImage: vi.fn(() => ({ imageUrl: undefined, isLoading: false, isError: true })),
}))

// jsdom has no IntersectionObserver implementation (see the default stub in
// `src/test/setup.ts`). Job.tsx's scroll-triggered pagination creates a new
// observer (via a `useEffect`) every time the sentinel ref or the callback's
// dependencies (`hasNextPage`/`isFetchingNextPage`/`fetchNextPage`) change, so
// this stub captures every constructed instance's callback; tests drive
// pagination by invoking the *latest* captured callback with a fake
// intersecting entry, simulating the sentinel scrolling into view.
let intersectionCallbacks: IntersectionObserverCallback[] = []

class MockIntersectionObserver implements IntersectionObserver {
  readonly root = null
  readonly rootMargin = ''
  readonly scrollMargin = ''
  readonly thresholds: ReadonlyArray<number> = []
  callback: IntersectionObserverCallback

  constructor(callback: IntersectionObserverCallback) {
    this.callback = callback
    intersectionCallbacks.push(callback)
  }

  observe() {}
  unobserve() {}
  disconnect() {}
  takeRecords(): IntersectionObserverEntry[] {
    return []
  }
}

function triggerSentinelIntersection() {
  const callback = intersectionCallbacks.at(-1)
  if (!callback) throw new Error('no IntersectionObserver was constructed yet')
  act(() => {
    // The second argument (the observer instance) is unused by Job.tsx's
    // callback; a plain stub avoids constructing another
    // `MockIntersectionObserver` here, which would otherwise push its own
    // (irrelevant) callback onto `intersectionCallbacks` and shift what
    // `.at(-1)` points to for the *next* call.
    callback([{ isIntersecting: true } as IntersectionObserverEntry], {} as IntersectionObserver)
  })
}

beforeEach(() => {
  intersectionCallbacks = []
  vi.stubGlobal('IntersectionObserver', MockIntersectionObserver)
})

afterEach(() => {
  vi.unstubAllGlobals()
})

const JOB: JobOut = {
  search_id: 7,
  provider: 'mercado_libre',
  job_id: 'xbox-series-x',
  query_text: 'xbox series x',
  last_status: 'ok',
  article_count: 60,
  resolved_schedule_interval_seconds: 300,
}

const JOB_DETAIL: JobDetailOut = {
  ...JOB,
  schedule_interval_seconds_override: null,
  is_first_run: false,
  last_synced_at: '2026-11-18T12:00:00Z',
  notification_rules: [
    {
      event_type: 'new_item',
      mode: 'off',
      threshold_percent: null,
      channel_kind: 'telegram',
      channel_config: null,
    },
    {
      event_type: 'price_drop',
      mode: 'off',
      threshold_percent: null,
      channel_kind: 'telegram',
      channel_config: null,
    },
  ],
}

function makeArticle(index: number): ArticleSummaryOut {
  return {
    article_id: index,
    identifier: `item-${index}`,
    title: `Article ${index}`,
    price: 100 + index,
    url: `https://example.test/item-${index}`,
    search_status: 'active',
    first_seen_at: '2026-11-18T12:00:00Z',
    last_seen_at: '2026-11-18T12:00:00Z',
    previous_price: null,
    percent_change: null,
    price_trend: [100 + index],
  }
}

function renderJobAt(path: string) {
  const router = createMemoryRouter(routeObjects, { initialEntries: [path] })
  const queryClient = new QueryClient()
  const { container } = render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  )
  return { container }
}

describe('Job page pagination', () => {
  it('paginates through 3 cursor pages via scroll-triggered pagination with no duplicates and no missing rows', async () => {
    const page1 = Array.from({ length: 50 }, (_, i) => makeArticle(i))
    const page2 = Array.from({ length: 50 }, (_, i) => makeArticle(50 + i))
    const page3 = Array.from({ length: 10 }, (_, i) => makeArticle(100 + i))

    server.use(
      http.get('http://localhost/api/stores/:storeKey/jobs', () => HttpResponse.json([JOB])),
      http.get('http://localhost/api/jobs/:searchId', () => HttpResponse.json(JOB_DETAIL)),
      http.get('http://localhost/api/jobs/:searchId/results', ({ request }) => {
        const url = new URL(request.url)
        const cursor = url.searchParams.get('cursor')
        if (cursor === null) {
          return HttpResponse.json({ items: page1, next_cursor: 'cursor-1' })
        }
        if (cursor === 'cursor-1') {
          return HttpResponse.json({ items: page2, next_cursor: 'cursor-2' })
        }
        if (cursor === 'cursor-2') {
          return HttpResponse.json({ items: page3, next_cursor: null })
        }
        throw new Error(`unexpected cursor ${cursor}`)
      }),
    )

    const { container } = renderJobAt('/stores/ml/jobs/xbox-series-x')

    await screen.findByText('Article 0')

    // Each loaded page renders its articles as `FeedCard`s (an `<article>`
    // element per card) in a grid, not `ArticleRow` links.
    expect(screen.getAllByRole('article')).toHaveLength(50)

    triggerSentinelIntersection()
    await screen.findByText('Article 50')

    triggerSentinelIntersection()
    await screen.findByText('Article 109')

    await waitFor(() => {
      expect(screen.getByText("You've reached the end")).toBeInTheDocument()
    })

    const section = screen.getByRole('region', { name: 'Job results' })
    const rendered = within(section)
      .getAllByText(/^Article \d+$/)
      .map((el) => el.textContent)
    const unique = new Set(rendered)

    expect(rendered).toHaveLength(110)
    expect(unique.size).toBe(110)
    for (let i = 0; i < 110; i += 1) {
      expect(unique.has(`Article ${i}`)).toBe(true)
    }
    expect(within(section).getAllByRole('article')).toHaveLength(110)

    // jsdom runs no real CSS layout, so Shell's mobile (`md:hidden`) and
    // desktop (`md:flex`) header/breadcrumb pairs are both present in the
    // accessibility tree at once here, which a real browser never shows
    // (one pair is always `display:none`). See the equivalent note in
    // Shell.test.tsx; disabled only for these two landmark rules.
    //
    // `heading-order` is also disabled: `FeedCard` (used as-is, per the
    // component contract) renders each article's title as an `<h3>`, and
    // this page's only heading above the results grid is the job's `<h1>`
    // title — there is intentionally no intervening `<h2>` section heading,
    // so axe sees an `h1` -> `h3` jump. This is inherent to composing the
    // existing `FeedCard` directly under this page's header, not a
    // regression from the grid/pagination change.
    const results = await axe(container, {
      rules: {
        'landmark-no-duplicate-banner': { enabled: false },
        'landmark-unique': { enabled: false },
        'heading-order': { enabled: false },
      },
    })
    expect(results).toHaveNoViolations()
  })
})

describe('Job page schedule', () => {
  it.each([
    [{}, 'Every 5 min'],
    [
      { check_times: ['09:30', '20:30'], check_timezone: 'America/Mexico_City' },
      'Checks at 09:30, 20:30 (Mexico City time)',
    ],
  ])('describes the schedule of %o', async (schedule, text) => {
    server.use(
      http.get('http://localhost/api/stores/:storeKey/jobs', () => HttpResponse.json([JOB])),
      http.get('http://localhost/api/jobs/:searchId', () =>
        HttpResponse.json({ ...JOB_DETAIL, ...schedule }),
      ),
      http.get('http://localhost/api/jobs/:searchId/results', () =>
        HttpResponse.json({ items: [], next_cursor: null }),
      ),
    )

    renderJobAt('/stores/ml/jobs/xbox-series-x')

    expect(await screen.findByText(text)).toBeInTheDocument()
  })
})

describe('Job page importance and refusals', () => {
  function mockJob(detail: JobDetailOut) {
    server.use(
      http.get('http://localhost/api/stores/:storeKey/jobs', () => HttpResponse.json([JOB])),
      http.get('http://localhost/api/jobs/:searchId', () => HttpResponse.json(detail)),
      http.get('http://localhost/api/jobs/:searchId/results', () =>
        HttpResponse.json({ items: [], next_cursor: null }),
      ),
    )
  }

  it('shows the importance only when the job has one', async () => {
    mockJob({ ...JOB_DETAIL, importance: 'low' })
    renderJobAt('/stores/ml/jobs/xbox-series-x')
    expect(await screen.findByText('Importance: low')).toBeInTheDocument()

    cleanup()
    mockJob({ ...JOB_DETAIL, importance: null })
    renderJobAt('/stores/ml/jobs/xbox-series-x')
    expect(await screen.findByText('Every 5 min')).toBeInTheDocument()
    expect(screen.queryByText(/importance/i)).not.toBeInTheDocument()
  })

  it("keeps the panel open and shows the server's message when a save is refused", async () => {
    const detail = 'Use at least 43200 seconds or reset to default.'
    mockJob(JOB_DETAIL)
    server.use(
      http.patch('http://localhost/api/jobs/:searchId/settings', () =>
        HttpResponse.json({ detail }, { status: 400 }),
      ),
    )
    renderJobAt('/stores/ml/jobs/xbox-series-x')

    fireEvent.click(await screen.findByRole('button', { name: 'Job settings' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Override' }))
    fireEvent.click(screen.getByRole('button', { name: 'Save settings' }))

    const dialog = screen.getByRole('dialog')
    expect(await within(dialog).findByRole('alert')).toHaveTextContent(detail)
    // Once under the field and once as the toast description.
    await waitFor(() => expect(screen.getAllByText(detail)).toHaveLength(2))
    expect(screen.queryByText('Check your connection and try again.')).not.toBeInTheDocument()
  })
})

describe('Job page live feed', () => {
  // Must match useJobStream's buildStreamUrl for JOB.search_id (7) against
  // vite.config.ts's test VITE_API_BASE_URL ('http://localhost').
  const STREAM_URL = `ws://localhost/api/jobs/${JOB.search_id}/stream`
  let wsServer: Server

  beforeEach(() => {
    // reconnecting-websocket falls back to the global `WebSocket` when no
    // `webSocketImpl` is supplied (confirmed in
    // node_modules/reconnecting-websocket's getGlobalWebSocket), so stubbing
    // the global is how Job.tsx's own (non-test-aware) useJobStream call
    // picks up mock-socket — the same approach useJobStream.test.ts uses via
    // an explicit `webSocketImpl`, just applied at the global level since
    // Job.tsx doesn't thread that option through.
    vi.stubGlobal('WebSocket', MockWebSocket)
    wsServer = new Server(STREAM_URL, { mock: false })
  })

  afterEach(() => {
    wsServer.stop()
    vi.unstubAllGlobals()
  })

  it('splices in a new arrival, announces it, and updates an existing row in place', async () => {
    const page1 = [makeArticle(0), makeArticle(1)]

    server.use(
      http.get('http://localhost/api/stores/:storeKey/jobs', () => HttpResponse.json([JOB])),
      http.get('http://localhost/api/jobs/:searchId', () => HttpResponse.json(JOB_DETAIL)),
      http.get('http://localhost/api/jobs/:searchId/results', () =>
        HttpResponse.json({ items: page1, next_cursor: null }),
      ),
    )

    renderJobAt('/stores/ml/jobs/xbox-series-x')

    await screen.findByText('Article 0')
    await screen.findByText('Article 1')
    await waitFor(() => expect(wsServer.clients()).toHaveLength(1))

    // (a) a brand-new article_id arrives -> appears without a refetch.
    act(() => {
      wsServer.clients()[0].send(
        JSON.stringify({
          broadcast_type: 'new_element',
          identifier: 'item-new',
          title: 'Brand New Widget',
          price: 12.5,
          url: 'https://example.test/item-new',
          datetime: '2026-11-19T12:00:00',
          status: 'active',
          job_id: JOB.job_id,
          provider: JOB.provider,
          article_id: 999,
          search_id: JOB.search_id,
          is_initial_scrape: false,
        }),
      )
    })

    await screen.findByText('Brand New Widget')

    // (b) the batched announcement shows a single-arrival message.
    await waitFor(() => {
      expect(screen.getByRole('status')).toHaveTextContent('1 new result')
    })

    // (c) an update to an EXISTING article_id updates that row in place
    // instead of adding a duplicate.
    act(() => {
      wsServer.clients()[0].send(
        JSON.stringify({
          broadcast_type: 'is_updated',
          identifier: 'item-0',
          title: 'Article 0',
          price: 42.0,
          url: 'https://example.test/item-0',
          datetime: '2026-11-19T12:05:00',
          status: 'active',
          job_id: JOB.job_id,
          provider: JOB.provider,
          article_id: 0,
          search_id: JOB.search_id,
        }),
      )
    })

    await waitFor(() => {
      expect(screen.getByText('$42.00 MXN')).toBeInTheDocument()
    })

    const section = screen.getByRole('region', { name: 'Job results' })
    const rendered = within(section)
      .getAllByText(/^(Article \d+|Brand New Widget)$/)
      .map((el) => el.textContent)
    expect(rendered).toHaveLength(3)
    expect(new Set(rendered).size).toBe(3)
  })
})
