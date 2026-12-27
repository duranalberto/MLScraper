import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { focusManager, onlineManager, QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { http, HttpResponse } from 'msw'
import { Server, WebSocket as MockWebSocket } from 'mock-socket'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { axe } from 'vitest-axe'
import { server } from '../test/server'
import { usePreviewImage } from '../hooks/usePreviewImage'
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
// observer (via a `useEffect`) every time the sentinel or the callback's
// dependencies (`hasNextPage`/`isFetching`/`isError`/`fetchNextPage`) change, so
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

// An announcement waits out the 750 ms batching window on a real timer, so its
// waits get more than the default 1000 ms, and their tests more than 5000 ms.
const ANNOUNCEMENT_WAIT = { timeout: 3000 }
const ANNOUNCEMENT_TEST_TIMEOUT = 10_000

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

function renderJobAt(path: string, queryClient = new QueryClient()) {
  const router = createMemoryRouter(routeObjects, { initialEntries: [path] })
  const { container } = render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  )
  return { container, router }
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
    }, ANNOUNCEMENT_WAIT)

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
  }, ANNOUNCEMENT_TEST_TIMEOUT)

  it('ignores live messages in other orders', async () => {
    server.use(
      http.get('http://localhost/api/stores/:storeKey/jobs', () => HttpResponse.json([JOB])),
      http.get('http://localhost/api/jobs/:searchId', () => HttpResponse.json(JOB_DETAIL)),
      http.get('http://localhost/api/jobs/:searchId/results', () =>
        HttpResponse.json({ items: [makeArticle(0)], next_cursor: null }),
      ),
    )

    renderJobAt('/stores/ml/jobs/xbox-series-x?sort=price_asc')

    await screen.findByText('Article 0')
    await waitFor(() => expect(wsServer.clients()).toHaveLength(1))
    act(() => {
      for (const [articleId, price] of [
        [999, 12.5],
        [0, 42],
      ]) {
        wsServer.clients()[0].send(
          JSON.stringify({
            broadcast_type: 'new_element',
            identifier: `item-${articleId}`,
            title: `Article ${articleId}`,
            price,
            url: `https://example.test/item-${articleId}`,
            datetime: '2026-11-19T12:00:00',
            status: 'active',
            job_id: JOB.job_id,
            provider: JOB.provider,
            article_id: articleId,
            search_id: JOB.search_id,
            is_initial_scrape: false,
          }),
        )
      }
    })
    // mock-socket delivers on a timer; let it run before asserting nothing changed.
    await act(() => new Promise((resolve) => setTimeout(resolve, 50)))

    expect(screen.getAllByRole('article')).toHaveLength(1)
    expect(screen.getByText('$100.00 MXN')).toBeInTheDocument()
  })
})

describe('Job page sort and availability', () => {
  const JOB_PATH = '/stores/ml/jobs/xbox-series-x'
  let wsServer: Server

  // A mock socket keeps the live feed off the network; only the live-update tests send on it.
  beforeEach(() => {
    vi.stubGlobal('WebSocket', MockWebSocket)
    wsServer = new Server(`ws://localhost/api/jobs/${JOB.search_id}/stream`, { mock: false })
  })

  afterEach(() => {
    wsServer.stop()
  })

  type Page = { items: ArticleSummaryOut[]; next_cursor: string | null }

  /** Serves the job and records the query of every results request. */
  function mockResults(respond: (params: URLSearchParams) => Page | Response | Promise<Page | Response>) {
    const requests: string[] = []
    server.use(
      http.get('http://localhost/api/stores/:storeKey/jobs', () => HttpResponse.json([JOB])),
      http.get('http://localhost/api/jobs/:searchId', () => HttpResponse.json(JOB_DETAIL)),
      http.get('http://localhost/api/jobs/:searchId/results', async ({ request }) => {
        const params = new URL(request.url).searchParams
        requests.push(params.toString())
        const result = await respond(params)
        return result instanceof Response ? result : HttpResponse.json(result)
      }),
    )
    return requests
  }

  const onePage = (...ids: number[]): Page => ({ items: ids.map(makeArticle), next_cursor: null })

  const sortSelect = () => screen.getByRole('combobox', { name: 'Sort by' })

  it('opens on recent and available, then re-sorts from the first page keeping the controls', async () => {
    let release = () => {}
    const gate = new Promise<void>((resolve) => {
      release = resolve
    })
    const requests = mockResults(async (params) => {
      if (params.get('sort') === 'recent') return { items: [makeArticle(1)], next_cursor: 'c1' }
      await gate
      return onePage(2)
    })
    const { router } = renderJobAt(`${JOB_PATH}?ref=mail`)

    await screen.findByText('Article 1')
    expect(requests).toEqual(['limit=50&sort=recent&availability=available'])

    const select = sortSelect()
    select.focus()
    fireEvent.change(select, { target: { value: 'drop' } })

    await waitFor(() => expect(requests).toHaveLength(2))
    expect(requests[1]).toBe('limit=50&sort=drop&availability=available')
    expect(router.state.location.search).toBe('?ref=mail&sort=drop')
    expect(router.state.historyAction).toBe('REPLACE')
    expect(screen.queryByText('Article 1')).not.toBeInTheDocument()
    expect(sortSelect()).toBe(select)
    expect(select).toHaveFocus()
    expect(screen.getByRole('group', { name: 'Availability' })).toBeInTheDocument()

    release()
    await screen.findByText('Article 2')
    expect(select).toHaveFocus()
  })

  it('requests exactly the view in the link', async () => {
    const requests = mockResults(() => onePage(1))
    renderJobAt(`${JOB_PATH}?sort=price_asc&availability=all`)

    await screen.findByText('Article 1')
    expect(requests).toEqual(['limit=50&sort=price_asc&availability=all'])
    expect(sortSelect()).toHaveValue('price_asc')
    expect(screen.getByRole('button', { name: 'All' })).toHaveAttribute('aria-pressed', 'true')
  })

  it('uses the defaults, without an error, for unknown values in the link', async () => {
    const requests = mockResults(() => onePage(1))
    renderJobAt(`${JOB_PATH}?sort=bogus&availability=sold`)

    await screen.findByText('Article 1')
    expect(requests).toEqual(['limit=50&sort=recent&availability=available'])
  })

  it('shows a product repeated across pages once, from the earlier page', async () => {
    mockResults((params) =>
      params.get('cursor') === null
        ? { items: [makeArticle(5), makeArticle(6)], next_cursor: 'c1' }
        : { items: [{ ...makeArticle(5), title: 'Later copy' }, makeArticle(7)], next_cursor: null },
    )
    renderJobAt(JOB_PATH)

    await screen.findByText('Article 5')
    triggerSentinelIntersection()
    await screen.findByText('Article 7')

    expect(screen.getAllByRole('article')).toHaveLength(3)
    expect(screen.getByText('Article 5')).toBeInTheDocument()
    expect(screen.queryByText('Later copy')).not.toBeInTheDocument()
  })

  it('offers "Show all" for an empty available list, keeping the sort and the focus', async () => {
    const requests = mockResults(() => onePage())
    const { router } = renderJobAt(`${JOB_PATH}?sort=drop`)

    expect(await screen.findByText('No available products')).toBeInTheDocument()
    const showAll = screen.getByRole('button', { name: 'Show all' })
    showAll.focus()
    fireEvent.click(showAll)

    expect(await screen.findByText('No results yet')).toBeInTheDocument()
    expect(screen.getByText("This job hasn't found any articles yet.")).toBeInTheDocument()
    expect(requests.at(-1)).toBe('limit=50&sort=drop&availability=all')
    expect(router.state.location.search).toBe('?sort=drop&availability=all')
    expect(screen.getByRole('button', { name: 'All' })).toHaveFocus()
    expect(sortSelect()).toHaveValue('drop')
  })

  it.each([
    ['recent', false],
    ['drop', true],
    ['price_asc', true],
    ['price_desc', true],
  ])('asks for cached previews only, in %s order: %s', async (sort, cachedOnly) => {
    vi.mocked(usePreviewImage).mockClear()
    mockResults(() => onePage(1))
    renderJobAt(`${JOB_PATH}?sort=${sort}`)

    await screen.findByText('Article 1')
    expect(usePreviewImage).toHaveBeenLastCalledWith(1, { cachedOnly })
  })

  it('shows a failed request as an error and retries from the first page', async () => {
    let failing = true
    const requests = mockResults(() =>
      failing ? HttpResponse.json({ detail: 'boom' }, { status: 500 }) : onePage(1),
    )
    renderJobAt(JOB_PATH, new QueryClient({ defaultOptions: { queries: { retry: false } } }))

    expect(await screen.findByText("Couldn't load results")).toBeInTheDocument()
    expect(screen.queryByText('No available products')).not.toBeInTheDocument()
    expect(sortSelect()).toBeInTheDocument()

    failing = false
    const retry = screen.getByRole('button', { name: 'Retry' })
    retry.focus()
    fireEvent.click(retry)

    await screen.findByText('Article 1')
    expect(requests).toHaveLength(2)
    expect(sortSelect()).toHaveFocus()
    expect(screen.queryByText("Couldn't load results")).not.toBeInTheDocument()
  })

  it.each([
    [400, 1],
    [500, 4],
  ])('requests results that fail with %s %s times', async (status, times) => {
    const requests = mockResults(() => HttpResponse.json({ detail: 'boom' }, { status }))
    renderJobAt(JOB_PATH, new QueryClient({ defaultOptions: { queries: { retryDelay: 0 } } }))

    expect(await screen.findByText("Couldn't load results")).toBeInTheDocument()
    expect(requests).toHaveLength(times)
  })

  it('stops loading more after a failed page and retries from the first page', async () => {
    let expired = true
    const requests = mockResults((params) => {
      if (params.get('cursor') === null) return { items: [makeArticle(1)], next_cursor: 'c1' }
      return expired
        ? HttpResponse.json({ detail: 'This page link has expired.' }, { status: 400 })
        : onePage(2)
    })
    renderJobAt(JOB_PATH, new QueryClient({ defaultOptions: { queries: { retry: false } } }))

    await screen.findByText('Article 1')
    triggerSentinelIntersection()
    expect(await screen.findByText("Couldn't load results")).toBeInTheDocument()
    expect(screen.getByText('Article 1')).toBeInTheDocument()

    triggerSentinelIntersection()
    // Give a wrongly sent request time to reach the mock server.
    await act(() => new Promise((resolve) => setTimeout(resolve, 50)))
    expect(requests).toHaveLength(2)

    expired = false
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }))
    await waitFor(() => expect(requests).toHaveLength(3))
    expect(requests[2]).toBe('limit=50&sort=recent&availability=available')
    expect(screen.queryByText("Couldn't load results")).not.toBeInTheDocument()
  })

  it('hides the error and loads no more while refetching after a failed page', async () => {
    let refetching = false
    let release = () => {}
    const gate = new Promise<void>((resolve) => {
      release = resolve
    })
    const requests = mockResults(async (params) => {
      if (params.get('cursor') !== null) {
        return HttpResponse.json({ detail: 'This page link has expired.' }, { status: 400 })
      }
      if (refetching) await gate
      return { items: [makeArticle(1)], next_cursor: 'c1' }
    })
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    renderJobAt(JOB_PATH, queryClient)

    await screen.findByText('Article 1')
    triggerSentinelIntersection()
    await screen.findByText("Couldn't load results")

    // The same full refetch a window focus or a return to this view starts.
    refetching = true
    act(() => {
      void queryClient.refetchQueries({ queryKey: ['jobResults'] })
    })
    await waitFor(() => expect(requests).toHaveLength(3))
    await waitFor(() =>
      expect(screen.queryByText("Couldn't load results")).not.toBeInTheDocument(),
    )
    triggerSentinelIntersection()
    await act(() => new Promise((resolve) => setTimeout(resolve, 50)))
    expect(requests).toHaveLength(3)
    expect(queryClient.isFetching({ queryKey: ['jobResults'] })).toBe(1)

    release()
    await waitFor(() => expect(queryClient.isFetching({ queryKey: ['jobResults'] })).toBe(0))
    expect(screen.queryByText("Couldn't load results")).not.toBeInTheDocument()
  })

  it('loads more when the results arrive before the job detail', async () => {
    const requests = mockResults((params) =>
      params.get('cursor') === null
        ? { items: [makeArticle(1)], next_cursor: 'c1' }
        : onePage(2),
    )
    let release = () => {}
    const gate = new Promise<void>((resolve) => {
      release = resolve
    })
    server.use(
      http.get('http://localhost/api/jobs/:searchId', async () => {
        await gate
        return HttpResponse.json(JOB_DETAIL)
      }),
    )
    const queryClient = new QueryClient()
    renderJobAt(JOB_PATH, queryClient)

    const resultsKey = ['jobResults', JOB.search_id, 'recent', 'available']
    await waitFor(() => expect(queryClient.getQueryData(resultsKey)).toBeDefined())
    expect(screen.queryByText('Article 1')).not.toBeInTheDocument()

    release()
    await screen.findByText('Article 1')
    triggerSentinelIntersection()

    await screen.findByText('Article 2')
    expect(requests).toHaveLength(2)
  })

  async function sendLive(articleId: number, fields: Record<string, unknown> = {}) {
    await waitFor(() => expect(wsServer.clients()).toHaveLength(1))
    act(() => {
      wsServer.clients()[0].send(
        JSON.stringify({
          broadcast_type: 'is_updated',
          identifier: `item-${articleId}`,
          title: `Article ${articleId}`,
          price: 80,
          url: `https://example.test/item-${articleId}`,
          datetime: '2026-11-19T12:00:00',
          status: 'active',
          article_id: articleId,
          search_id: JOB.search_id,
          history: [{ datetime: '2026-11-18T12:00:00', price: 100 }],
          ...fields,
        }),
      )
    })
    // mock-socket delivers on a timer.
    await act(() => new Promise((resolve) => setTimeout(resolve, 20)))
  }

  const titles = () =>
    screen.getAllByRole('article').map((card) => within(card).getByRole('heading').textContent)

  const announcement = () => screen.getAllByRole('status')[0]

  const updatesButton = () => screen.queryByRole('button', { name: /updates?, refresh$/ })

  const noRetry = () => new QueryClient({ defaultOptions: { queries: { retry: false } } })

  it('keeps a changed card in place and shows its old price and percentage', async () => {
    mockResults(() => onePage(1, 2, 3))
    renderJobAt(JOB_PATH)
    await screen.findByText('Article 2')

    await sendLive(2)

    expect(titles()).toEqual(['Article 1', 'Article 2', 'Article 3'])
    const card = screen.getAllByRole('article')[1]
    expect(card).toHaveTextContent('$100.00 MXN')
    expect(card).toHaveTextContent('$80.00 MXN')
    expect(card).toHaveTextContent('20%')
    expect(
      within(card).getByRole('img', {
        name: 'Price trend: $100.00 MXN to $80.00 MXN, 2 prices',
      }),
    ).toBeInTheDocument()
    expect(updatesButton()).not.toBeInTheDocument()
  })

  it.each([
    ['available', ['Article 2']],
    ['all', ['Article 9', 'Article 1', 'Article 2']],
  ])('handles finished products with availability=%s', async (availability, expected) => {
    mockResults(() => onePage(1, 2))
    renderJobAt(`${JOB_PATH}?availability=${availability}`)
    await screen.findByText('Article 1')

    await sendLive(1, { status: 'finished' })
    await sendLive(9, { status: 'finished' })

    expect(titles()).toEqual(expected)
  })

  it('keeps a listed product that goes on hold in the available list', async () => {
    mockResults(() => onePage(1))
    renderJobAt(JOB_PATH)
    await screen.findByText('Article 1')

    await sendLive(1, { status: 'on_hold' })

    expect(screen.getByRole('article')).toHaveTextContent('$80.00 MXN')
  })

  it('counts changed products in other orders and reloads the first page on request', async () => {
    const requests = mockResults((params) =>
      params.get('cursor') === null ? { items: [makeArticle(1)], next_cursor: 'c1' } : onePage(2),
    )
    renderJobAt(`${JOB_PATH}?sort=drop`)
    await screen.findByText('Article 1')
    triggerSentinelIntersection()
    await screen.findByText('Article 2')

    await sendLive(1)
    expect(screen.getByRole('button', { name: '1 update, refresh' })).toBeInTheDocument()
    await waitFor(
      () => expect(announcement()).toHaveTextContent('1 update available'),
      ANNOUNCEMENT_WAIT,
    )
    await sendLive(9)
    await sendLive(9, { price: 70 })

    expect(titles()).toEqual(['Article 1', 'Article 2'])
    expect(screen.getByText('$101.00 MXN')).toBeInTheDocument()
    await waitFor(
      () => expect(announcement()).toHaveTextContent('2 updates available'),
      ANNOUNCEMENT_WAIT,
    )
    expect(requests).toHaveLength(2)

    const refresh = screen.getByRole('button', { name: '2 updates, refresh' })
    refresh.focus()
    fireEvent.click(refresh)

    expect(updatesButton()).not.toBeInTheDocument()
    expect(sortSelect()).toHaveFocus()
    expect(announcement()).toBeEmptyDOMElement()
    await screen.findByText('Article 1')
    expect(requests).toHaveLength(3)
    expect(requests[2]).toBe('limit=50&sort=drop&availability=available')
    expect(titles()).toEqual(['Article 1'])
  }, ANNOUNCEMENT_TEST_TIMEOUT)

  it('removes a product that finished in another order and ignores unlisted ones', async () => {
    mockResults(() => onePage(1, 2))
    renderJobAt(`${JOB_PATH}?sort=price_asc`)
    await screen.findByText('Article 1')

    await sendLive(9, { status: 'finished' })
    expect(updatesButton()).not.toBeInTheDocument()
    await sendLive(1, { status: 'finished' })

    expect(titles()).toEqual(['Article 2'])
    expect(screen.getByRole('button', { name: '1 update, refresh' })).toBeInTheDocument()
  })

  it('clears the count on a new view and reloads a sorted view on return', async () => {
    let release = () => {}
    let gate = Promise.resolve()
    const requests = mockResults(async (params) => {
      await gate
      return onePage(params.get('sort') === 'drop' ? 1 : 2)
    })
    renderJobAt(`${JOB_PATH}?sort=drop`)
    await screen.findByText('Article 1')
    await sendLive(9)
    expect(updatesButton()).toBeInTheDocument()

    fireEvent.change(sortSelect(), { target: { value: 'price_asc' } })
    await screen.findByText('Article 2')
    expect(updatesButton()).not.toBeInTheDocument()

    gate = new Promise<void>((resolve) => {
      release = resolve
    })
    fireEvent.change(sortSelect(), { target: { value: 'drop' } })
    await waitFor(() => expect(requests).toHaveLength(3))
    expect(screen.queryByRole('article')).not.toBeInTheDocument()
    expect(updatesButton()).not.toBeInTheDocument()

    release()
    await screen.findByText('Article 1')
  })

  /** Loads a first page with more to come, then makes the refetch of it fail. */
  async function failRefresh() {
    let failing = false
    const requests = mockResults((params) => {
      if (failing) return HttpResponse.json({ detail: 'boom' }, { status: 500 })
      return params.get('cursor') === null
        ? { items: [makeArticle(1)], next_cursor: 'c1' }
        : onePage(2)
    })
    const queryClient = noRetry()
    renderJobAt(JOB_PATH, queryClient)
    await screen.findByText('Article 1')

    failing = true
    await act(() => queryClient.refetchQueries({ queryKey: ['jobResults'] }))
    await screen.findByText("Couldn't load results")
    failing = false
    return requests
  }

  async function expectNoAutomaticLoad(requests: string[]) {
    triggerSentinelIntersection()
    // Give a wrongly sent request time to reach the mock server.
    await act(() => new Promise((resolve) => setTimeout(resolve, 50)))
    expect(requests).toHaveLength(2)
    expect(screen.getByText("Couldn't load results")).toBeInTheDocument()
  }

  it('loads no more by itself after a failed refresh', async () => {
    const requests = await failRefresh()

    await expectNoAutomaticLoad(requests)
  })

  it('keeps a failed refresh reported while live updates arrive', async () => {
    const requests = await failRefresh()

    await sendLive(1)

    expect(screen.getByRole('article')).toHaveTextContent('$80.00 MXN')
    await expectNoAutomaticLoad(requests)
  })

  /** Leaves and returns to the window, then drops and regains the connection. */
  async function returnToPage(signal: 'focus' | 'reconnect') {
    const manager =
      signal === 'focus'
        ? (value: boolean) => focusManager.setFocused(value)
        : (value: boolean) => onlineManager.setOnline(value)
    act(() => {
      manager(false)
      manager(true)
    })
    // Give a refetch time to reach the mock server.
    await act(() => new Promise((resolve) => setTimeout(resolve, 50)))
  }

  describe('returning to the page', () => {
    afterEach(() => {
      focusManager.setFocused(undefined)
      onlineManager.setOnline(true)
    })

    it.each(['focus', 'reconnect'] as const)('refetches the recent order on %s', async (signal) => {
      const requests = mockResults(() => onePage(1))
      renderJobAt(JOB_PATH)
      await screen.findByText('Article 1')

      await returnToPage(signal)

      expect(requests).toHaveLength(2)
    })

    it.each([
      ['drop', 'focus'],
      ['drop', 'reconnect'],
      ['price_asc', 'focus'],
      ['price_desc', 'focus'],
    ] as const)('keeps the %s order still on %s', async (sort, signal) => {
      const requests = mockResults(() => onePage(1))
      renderJobAt(`${JOB_PATH}?sort=${sort}`)
      await screen.findByText('Article 1')
      await sendLive(9)

      await returnToPage(signal)

      expect(requests).toHaveLength(1)
      expect(screen.getByRole('button', { name: '1 update, refresh' })).toBeInTheDocument()
    })
  })

  it('loads the next page when live removals empty the loaded ones', async () => {
    const requests = mockResults((params) =>
      params.get('cursor') === null ? { items: [makeArticle(1)], next_cursor: 'c1' } : onePage(2),
    )
    renderJobAt(JOB_PATH)
    await screen.findByText('Article 1')

    await sendLive(1, { status: 'finished' })

    expect(screen.queryByRole('article')).not.toBeInTheDocument()
    expect(screen.queryByText('No available products')).not.toBeInTheDocument()
    expect(screen.queryByText("You've reached the end")).not.toBeInTheDocument()
    triggerSentinelIntersection()
    await screen.findByText('Article 2')
    expect(requests).toHaveLength(2)

    await sendLive(2, { status: 'finished' })
    expect(screen.getByText('No available products')).toBeInTheDocument()
  })

  it('reports a failed refresh, without loading more, when removals empty the list', async () => {
    const requests = await failRefresh()

    await sendLive(1, { status: 'finished' })

    expect(screen.queryByRole('article')).not.toBeInTheDocument()
    expect(screen.queryByText('No available products')).not.toBeInTheDocument()
    expect(screen.getByText("Couldn't load results")).toBeInTheDocument()
    // Without a sentinel there is nothing for scrolling to trigger.
    triggerSentinelIntersection()
    await act(() => new Promise((resolve) => setTimeout(resolve, 50)))
    expect(requests).toHaveLength(2)
  })

  it('drops unannounced arrivals when the view changes', async () => {
    mockResults(() => onePage(1))
    renderJobAt(JOB_PATH)
    await screen.findByText('Article 1')
    await sendLive(9)

    fireEvent.change(sortSelect(), { target: { value: 'drop' } })
    // Past the batching window.
    await act(() => new Promise((resolve) => setTimeout(resolve, 1000)))

    expect(announcement()).toBeEmptyDOMElement()
  })
})
