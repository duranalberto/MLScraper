import { http, HttpResponse } from 'msw'
import { setupServer } from 'msw/node'
import { KNOWN_STORES } from '../components/stores'
import type { JobDetailOut, StoreDetailOut, StoreOut } from '../api/types'

/**
 * Default handlers for the store/job/results/deals endpoints, derived from the
 * same hardcoded store list the nav rail uses. These exist so that tests
 * unrelated to a specific page (e.g. routing/Shell/Breadcrumb/CommandPalette
 * tests, which render the full route tree and may navigate into a Store or
 * Job page incidentally) don't have to mock every endpoint those pages fetch
 * themselves. Tests that care about the actual response shape/content
 * override these with `server.use(...)`.
 */
const DEFAULT_STORES: StoreOut[] = KNOWN_STORES.map((store) => ({
  store_key: store.storeKey,
  display_name: store.displayName,
  is_enabled: true,
  job_count: 0,
  resolved_schedule_interval_seconds: 300,
}))

function defaultStoreDetail(storeKey: string): StoreDetailOut {
  const known = KNOWN_STORES.find((store) => store.storeKey === storeKey)
  return {
    store_key: storeKey,
    display_name: known?.displayName ?? storeKey,
    is_enabled: true,
    job_count: 0,
    resolved_schedule_interval_seconds: 300,
    schedule_interval_seconds_override: null,
    notification_rules: [],
  }
}

function defaultJobDetail(searchId: number): JobDetailOut {
  return {
    search_id: searchId,
    provider: 'unknown',
    job_id: `job-${searchId}`,
    query_text: null,
    last_status: null,
    article_count: 0,
    resolved_schedule_interval_seconds: 300,
    schedule_interval_seconds_override: null,
    is_first_run: false,
    last_synced_at: null,
    notification_rules: [],
  }
}

const defaultHandlers = [
  http.get('http://localhost/api/deals', () => HttpResponse.json([])),
  http.get('http://localhost/api/articles/search', () => HttpResponse.json([])),
  http.get('http://localhost/api/stores', () => HttpResponse.json(DEFAULT_STORES)),
  http.get('http://localhost/api/stores/:storeKey', ({ params }) =>
    HttpResponse.json(defaultStoreDetail(params.storeKey as string)),
  ),
  http.get('http://localhost/api/stores/:storeKey/jobs', () => HttpResponse.json([])),
  http.get('http://localhost/api/jobs/:searchId', ({ params }) =>
    HttpResponse.json(defaultJobDetail(Number(params.searchId))),
  ),
  http.get('http://localhost/api/jobs/:searchId/results', () =>
    HttpResponse.json({ items: [], next_cursor: null }),
  ),
  http.get('http://localhost/api/articles/:articleId/preview', () =>
    HttpResponse.json({ image_url: null }),
  ),
]

/** Shared MSW server for tests. Register per-test handlers with `server.use(...)`. */
export const server = setupServer(...defaultHandlers)
