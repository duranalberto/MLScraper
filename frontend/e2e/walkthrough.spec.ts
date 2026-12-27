import { test, expect, type Route, type WebSocketRoute } from '@playwright/test'
import type {
  ArticleDetailOut,
  ArticleSearchOut,
  ArticlesPageOut,
  DealOut,
  JobDetailOut,
  JobOut,
  StoreDetailOut,
  StoreOut,
} from '../src/api/types'

/**
 * E2E click-through with Playwright.
 *
 * Nothing here talks to a real backend: every REST call is intercepted with
 * `page.route` and fulfilled with fixture JSON matching the real response
 * shapes in `src/api/types.ts`, and the job live-feed WebSocket
 * (`/api/jobs/:searchId/stream`, see `src/hooks/useJobStream.ts`) is
 * intercepted with `page.routeWebSocket` so a fake server can push one
 * message mid-test.
 */

const STORE_KEY = 'az'
const SEARCH_ID = 101
const JOB_ID = 'job-1'
const ARTICLE_ID = 555

const stores: StoreOut[] = [
  {
    store_key: 'az',
    display_name: 'Amazon',
    is_enabled: true,
    job_count: 1,
    resolved_schedule_interval_seconds: 300,
  },
  {
    store_key: 'ml',
    display_name: 'Mercado Libre',
    is_enabled: true,
    job_count: 0,
    resolved_schedule_interval_seconds: 600,
  },
  {
    store_key: 'lv',
    display_name: 'Liverpool',
    is_enabled: true,
    job_count: 0,
    resolved_schedule_interval_seconds: 600,
  },
  {
    store_key: 'ph',
    display_name: 'Palacio de Hierro',
    is_enabled: false,
    job_count: 0,
    resolved_schedule_interval_seconds: 600,
  },
]

function storeDetail(overrides: Partial<StoreDetailOut> = {}): StoreDetailOut {
  return {
    store_key: 'az',
    display_name: 'Amazon',
    is_enabled: true,
    job_count: 1,
    resolved_schedule_interval_seconds: 300,
    schedule_interval_seconds_override: null,
    notification_rules: [],
    ...overrides,
  }
}

const jobsForStore: JobOut[] = [
  {
    search_id: SEARCH_ID,
    provider: STORE_KEY,
    job_id: JOB_ID,
    query_text: 'Nintendo Switch',
    last_status: 'ok',
    article_count: 1,
    resolved_schedule_interval_seconds: 300,
  },
]

function jobDetail(overrides: Partial<JobDetailOut> = {}): JobDetailOut {
  return {
    search_id: SEARCH_ID,
    provider: STORE_KEY,
    job_id: JOB_ID,
    query_text: 'Nintendo Switch',
    last_status: 'ok',
    article_count: 1,
    resolved_schedule_interval_seconds: 300,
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
    ...overrides,
  }
}

const jobResultsPage: ArticlesPageOut = {
  items: [
    {
      article_id: ARTICLE_ID,
      identifier: 'B000123',
      title: 'Nintendo Switch OLED',
      price: 299.99,
      url: 'https://example.com/switch',
      search_status: 'active',
      first_seen_at: '2026-11-17T10:00:00Z',
      last_seen_at: '2026-11-18T10:00:00Z',
      previous_price: 319.99,
      percent_change: -6.25,
      price_trend: [289.99, 319.99, 299.99],
    },
  ],
  next_cursor: null,
}

const articleDetail: ArticleDetailOut = {
  article_id: ARTICLE_ID,
  provider: STORE_KEY,
  identifier: 'B000123',
  title: 'Nintendo Switch OLED',
  price: 299.99,
  initial_price: 349.99,
  lowest_price: 289.99,
  lowest_price_at: '2026-11-10T00:00:00Z',
  highest_price: 349.99,
  highest_price_at: '2026-11-01T00:00:00Z',
  url: 'https://example.com/switch',
  status: 'active',
  created_at: '2026-11-01T00:00:00Z',
  last_updated: '2026-11-18T10:00:00Z',
  history: [{ recorded_at: '2026-11-10T00:00:00Z', title: null, price: 289.99 }],
  appears_in: [
    {
      search_id: SEARCH_ID,
      provider: STORE_KEY,
      job_id: JOB_ID,
      query_text: 'Nintendo Switch',
      search_status: 'active',
      last_seen_at: '2026-11-18T10:00:00Z',
    },
  ],
}

const deals: DealOut[] = [
  {
    article_id: ARTICLE_ID,
    provider: STORE_KEY,
    title: 'Nintendo Switch OLED',
    price: 299.99,
    old_price: 579.99,
    percent_below: 48.3,
    last_seen_at: '2026-11-18 10:00:00',
  },
]

const foundProducts: ArticleSearchOut[] = [
  {
    article_id: ARTICLE_ID,
    provider: STORE_KEY,
    title: 'Nintendo Switch OLED',
    price: 299.99,
    is_current: true,
    last_seen_at: '2026-11-18 10:00:00',
  },
]

async function fulfillJson(route: Route, body: unknown, status = 200) {
  await route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) })
}

/** Registers the common read-only fixtures shared by the walkthrough flow. */
async function mockReadRoutes(page: import('@playwright/test').Page) {
  await page.route('**/api/stores', (route) => fulfillJson(route, stores))
  // Matched by path: a glob would also catch Vite's `/src/api/deals.ts` module.
  await page.route(
    (url) => url.pathname === '/api/deals',
    (route) => fulfillJson(route, deals),
  )
  await page.route('**/api/stores/az', (route) => fulfillJson(route, storeDetail()))
  await page.route('**/api/stores/az/jobs', (route) => fulfillJson(route, jobsForStore))
  await page.route(`**/api/jobs/${SEARCH_ID}`, (route) => fulfillJson(route, jobDetail()))
  await page.route(`**/api/jobs/${SEARCH_ID}/results**`, (route) =>
    fulfillJson(route, jobResultsPage),
  )
  await page.route(`**/api/articles/${ARTICLE_ID}`, (route) => fulfillJson(route, articleDetail))
  await page.route('**/api/articles/*/preview**', (route) => fulfillJson(route, { image_url: null }))
}

test.describe('Home -> Store -> Job -> Article walkthrough', () => {
  test('clicks through the real pages and renders fixture data at each stop', async ({
    page,
  }) => {
    await mockReadRoutes(page)

    await page.goto('/')
    await expect(page.getByRole('heading', { name: 'Home' })).toBeVisible()

    // One deal, then the other view asks the server for it.
    const deal = page.getByRole('link', { name: /Nintendo Switch OLED/ })
    await expect(deal).toHaveAttribute('href', `/articles/${ARTICLE_ID}`)
    await expect(deal).toContainText('48.3% off')
    const lowestRequest = page.waitForRequest(
      (request) => new URL(request.url()).searchParams.get('kind') === 'lowest',
    )
    await page.getByRole('button', { name: 'Lowest prices' }).click()
    expect(new URL((await lowestRequest).url()).pathname).toBe('/api/deals')
    await expect(deal).toContainText('48.3% below its highest')

    // Home -> Store (NavRail also has an "Amazon" link, so scope to the
    // StoreCard grid by its heading-bearing link).
    await page.getByRole('heading', { name: 'Amazon' }).click()
    await expect(page.getByRole('heading', { name: 'Amazon' })).toBeVisible()
    await expect(page.getByTestId('store-resolved-schedule')).toHaveText('300s')

    // Store -> Job
    await page.getByRole('button', { name: 'Nintendo Switch' }).click()
    await expect(page).toHaveURL(`/stores/${STORE_KEY}/jobs/${JOB_ID}`)
    await expect(page.getByRole('heading', { name: 'Nintendo Switch', exact: true })).toBeVisible()

    // Job results render from the fixture page.
    await expect(page.getByText('Nintendo Switch OLED')).toBeVisible()
    await expect(page.getByText('$299.99 MXN')).toBeVisible()
    await expect(
      page.getByRole('img', { name: 'Price trend: $289.99 MXN to $299.99 MXN, 3 prices' }),
    ).toBeVisible()

    // Choosing "Biggest drop" re-queries the results with sort=drop.
    const dropRequest = page.waitForRequest(
      (request) =>
        request.url().includes(`/api/jobs/${SEARCH_ID}/results`) &&
        new URL(request.url()).searchParams.get('sort') === 'drop',
    )
    await page.getByLabel('Sort by').selectOption('drop')
    await expect(page).toHaveURL(/[?&]sort=drop(&|$)/)
    expect(new URL((await dropRequest).url()).searchParams.get('sort')).toBe('drop')
    await expect(page.getByText('Nintendo Switch OLED')).toBeVisible()
    await expect(
      page.getByRole('img', { name: 'Price trend: $289.99 MXN to $299.99 MXN, 3 prices' }),
    ).toBeVisible()

    // The Job/FeedCard row only links out to the article's external `url`
    // (see `ArticleRow` in `src/pages/Job.tsx`) — there's no in-app link to
    // the article detail page yet, so navigate there directly instead.
    await page.goto(`/articles/${ARTICLE_ID}`)
    await expect(page.getByRole('heading', { name: 'Nintendo Switch OLED' })).toBeVisible()
    await expect(page.getByText('$299.99 MXN', { exact: true })).toBeVisible()
    await expect(page.getByRole('heading', { name: 'Price history', exact: true })).toBeVisible()
    await expect(page.getByRole('slider', { name: 'Price history' })).toBeVisible()
    await expect(page.getByRole('heading', { name: 'History', exact: true })).toBeVisible()
    await expect(page.getByText('Tracked by')).toBeVisible()
    await expect(page.getByText(/az.*Nintendo Switch/)).toBeVisible()

    // Command palette -> product search -> Article
    // Matched by path, like `/api/deals` above.
    await page.route(
      (url) => url.pathname === '/api/articles/search',
      (route) => fulfillJson(route, foundProducts),
    )
    await page.goto('/')
    await page.getByTestId('command-palette-trigger').filter({ visible: true }).click()
    const searchRequest = page.waitForRequest(
      (request) => new URL(request.url()).pathname === '/api/articles/search',
    )
    await page.getByPlaceholder('Search stores, jobs and products...').fill('switch oled')
    expect(new URL((await searchRequest).url()).searchParams.get('q')).toBe('switch oled')
    await page.getByRole('option', { name: /Nintendo Switch OLED/ }).click()
    await expect(page).toHaveURL(`/articles/${ARTICLE_ID}`)
    await expect(page.getByRole('heading', { name: 'Nintendo Switch OLED' })).toBeVisible()
    await expect(page.getByRole('dialog')).not.toBeVisible()
  })
})

test.describe('Settings save round-trip', () => {
  test('editing the schedule override on the Store page updates the resolved value', async ({
    page,
  }) => {
    let override: number | null = null

    await page.route('**/api/stores', (route) => fulfillJson(route, stores))
    await page.route('**/api/stores/az/jobs', (route) => fulfillJson(route, jobsForStore))
    await page.route('**/api/stores/az/settings', async (route) => {
      expect(route.request().method()).toBe('PATCH')
      const body = route.request().postDataJSON() as { schedule_interval_seconds?: number | null }
      override = body.schedule_interval_seconds ?? null
      await fulfillJson(
        route,
        storeDetail({
          schedule_interval_seconds_override: override,
          resolved_schedule_interval_seconds: override ?? 300,
        }),
      )
    })
    // GET is re-fetched after the PATCH invalidates the store query, so it
    // must reflect whatever the PATCH mock just "saved".
    await page.route('**/api/stores/az', (route) =>
      fulfillJson(
        route,
        storeDetail({
          schedule_interval_seconds_override: override,
          resolved_schedule_interval_seconds: override ?? 300,
        }),
      ),
    )

    await page.goto(`/stores/${STORE_KEY}`)
    await expect(page.getByTestId('store-resolved-schedule')).toHaveText('300s')

    await page.getByRole('button', { name: 'Store settings' }).click()
    const dialog = page.getByRole('dialog')
    await expect(dialog).toBeVisible()

    await dialog.getByRole('button', { name: 'Override' }).click()
    const scheduleInput = dialog.getByLabel(/Seconds between scraper runs/)
    await scheduleInput.fill('900')

    await dialog.getByRole('button', { name: 'Save settings' }).click()

    // Panel closes on a successful save (Store.tsx's settingsMutation.onSuccess).
    await expect(dialog).not.toBeVisible()
    // The displayed resolved value now reflects the PATCH response/refetch.
    await expect(page.getByTestId('store-resolved-schedule')).toHaveText('900s')
  })
})

test.describe('Live WebSocket message mid-session', () => {
  test('a pushed new_element broadcast splices into the results list without a refetch', async ({
    page,
  }) => {
    await mockReadRoutes(page)

    let capturedWs: WebSocketRoute | null = null
    await page.routeWebSocket(`**/api/jobs/${SEARCH_ID}/stream`, (ws) => {
      capturedWs = ws
    })

    await page.goto(`/stores/${STORE_KEY}/jobs/${JOB_ID}`)
    await expect(page.getByText('Nintendo Switch OLED')).toBeVisible()
    await expect(page.getByText('Live', { exact: true })).toBeVisible()

    await expect.poll(() => capturedWs).not.toBeNull()

    // Real raw broadcast payload shape, per `src/lib/normalizeWsMessage.ts`'s
    // doc comment (mirrors `Scrapper._broadcast` / `Motor._article_payload`).
    const broadcast = {
      broadcast_type: 'new_element',
      identifier: 'B000999',
      title: 'Nintendo Switch Joy-Con Pair',
      price: 59.99,
      url: 'https://example.com/joycon',
      datetime: '2026-11-19T08:00:00Z',
      status: 'active',
      job_id: JOB_ID,
      provider: STORE_KEY,
      article_id: 777,
      search_id: SEARCH_ID,
      is_initial_scrape: false,
    }

    capturedWs!.send(JSON.stringify(broadcast))

    // New row appears with no page reload/refetch.
    await expect(page.getByText('Nintendo Switch Joy-Con Pair')).toBeVisible()
    await expect(page.getByText('$59.99 MXN')).toBeVisible()
    // The original row is still there too (splice-in, not a replace).
    await expect(page.getByText('Nintendo Switch OLED')).toBeVisible()

    // Batched live-region announcement (Job.tsx's ANNOUNCEMENT_BATCH_WINDOW_MS).
    // Preview placeholders are also statuses, so pick the announcement by its text.
    const announcement = page.getByRole('status').filter({ hasText: /new result/ })
    await expect(announcement).toHaveText('1 new result')
  })
})

test.describe('Command palette on a small screen', () => {
  test('shows no empty box, fits the screen and keeps the date in one piece', async ({
    page,
  }) => {
    await page.setViewportSize({ width: 375, height: 667 })
    await mockReadRoutes(page)
    let release = () => {}
    const gate = new Promise<void>((resolve) => {
      release = resolve
    })
    await page.route(
      (url) => url.pathname === '/api/articles/search',
      async (route) => {
        await gate
        await fulfillJson(route, [
          {
            ...foundProducts[0],
            provider: 'ph',
            price: 123456,
            is_current: false,
            last_seen_at: '2026-04-25 10:00:00',
          },
          {
            ...foundProducts[0],
            article_id: 556,
            provider: 'az',
            is_current: false,
            last_seen_at: '2026-05-02 10:00:00',
          },
        ])
      },
    )

    await page.goto('/')
    await page.getByTestId('command-palette-trigger').filter({ visible: true }).click()
    await page.getByPlaceholder('Search stores, jobs and products...').fill('qqqq')
    await expect(page.getByText('Searching products…')).toBeVisible()
    const list = page.getByRole('listbox')
    await expect.poll(async () => (await list.boundingBox())?.height).toBe(0)

    release()
    const note = page.getByText('Last seen Apr 25, 2026')
    await expect(note).toBeVisible()
    const lineCount = await note.evaluate((element) => {
      // The note is a flex item, so only its text shows how many lines it takes.
      const range = document.createRange()
      range.selectNodeContents(element)
      return range.getClientRects().length
    })
    expect(lineCount).toBe(1)

    // "Palacio de Hierro" leaves no room for the note, which moves to its own
    // line, flush with the store name. After "Amazon" it stays beside it.
    const placeOfNote = (element: Element) => {
      const row = element.parentElement!
      const range = document.createRange()
      range.selectNode(row.firstChild!)
      const store = range.getBoundingClientRect()
      const own = element.getBoundingClientRect()
      return {
        indent: own.left - row.getBoundingClientRect().left,
        gap: own.left - store.right,
        below: own.top >= store.bottom - 1,
      }
    }
    expect(await note.evaluate(placeOfNote)).toMatchObject({ indent: 0, below: true })
    const beside = await page.getByText('Last seen May 2, 2026').evaluate(placeOfNote)
    expect(beside.below).toBe(false)
    expect(beside.gap).toBeGreaterThanOrEqual(8)
    await expect(
      page.getByRole('option', { name: /Palacio de Hierro Last seen Apr 25, 2026/ }),
    ).toBeVisible()

    // A short screen with a status line and a full list: the list shrinks
    // instead of being cut off at the bottom of the palette.
    await page.route(
      (url) => url.pathname === '/api/articles/search',
      (route) => fulfillJson(route, { detail: 'down' }, 503),
    )
    await page.setViewportSize({ width: 375, height: 260 })
    await page.getByPlaceholder('Search stores, jobs and products...').fill('er')
    await expect(page.getByRole('alert')).toBeVisible()
    const palette = (await page.locator('[cmdk-root]').boundingBox())!
    const shortList = (await list.boundingBox())!
    expect(palette.y + palette.height).toBeLessThanOrEqual(260)
    expect(shortList.y + shortList.height).toBeLessThanOrEqual(palette.y + palette.height)
  })
})
