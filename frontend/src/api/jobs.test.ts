import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'
import { server } from '../test/server'
import { ApiError } from './client'
import { getJob, getJobResults, listJobsForStore, updateJobSettings } from './jobs'
import type { ArticlesPageOut, JobDetailOut, JobOut } from './types'

const JOB: JobOut = {
  search_id: 1,
  provider: 'mercado_libre',
  job_id: 'xbox-series-x',
  query_text: 'xbox series x',
  last_status: 'ok',
  article_count: 5,
  resolved_schedule_interval_seconds: 300,
}

const JOB_DETAIL: JobDetailOut = {
  ...JOB,
  schedule_interval_seconds_override: null,
  is_first_run: false,
  last_synced_at: '2026-11-18T12:00:00Z',
  notification_rules: [],
}

const ARTICLES_PAGE: ArticlesPageOut = {
  items: [
    {
      article_id: 10,
      identifier: 'MLA123',
      title: 'Xbox Series X',
      price: 999.99,
      url: 'https://example.com/xbox',
      search_status: 'active',
      first_seen_at: '2026-11-01T00:00:00Z',
      last_seen_at: '2026-11-18T00:00:00Z',
      previous_price: null,
      percent_change: null,
      price_trend: [999.99],
    },
  ],
  next_cursor: 'abc123',
}

describe('listJobsForStore', () => {
  it('returns the parsed list on 200', async () => {
    server.use(
      http.get('http://localhost/api/stores/mercado_libre/jobs', () =>
        HttpResponse.json([JOB]),
      ),
    )
    await expect(listJobsForStore('mercado_libre')).resolves.toEqual([JOB])
  })

  it('throws ApiError with status 404', async () => {
    server.use(
      http.get('http://localhost/api/stores/unknown/jobs', () =>
        HttpResponse.json({ detail: 'not found' }, { status: 404 }),
      ),
    )
    await expect(listJobsForStore('unknown')).rejects.toMatchObject({ status: 404 })
  })

  it('throws ApiError with status 503 when no persistence backend is configured', async () => {
    server.use(
      http.get('http://localhost/api/stores/mercado_libre/jobs', () =>
        HttpResponse.json({ detail: 'no backend' }, { status: 503 }),
      ),
    )
    await expect(listJobsForStore('mercado_libre')).rejects.toMatchObject({ status: 503 })
  })
})

describe('getJob', () => {
  it('returns the parsed detail on 200', async () => {
    server.use(
      http.get('http://localhost/api/jobs/1', () => HttpResponse.json(JOB_DETAIL)),
    )
    await expect(getJob(1)).resolves.toEqual(JOB_DETAIL)
  })

  it('throws ApiError with status 404', async () => {
    server.use(
      http.get('http://localhost/api/jobs/999', () =>
        HttpResponse.json({ detail: 'No job with id 999.' }, { status: 404 }),
      ),
    )
    await expect(getJob(999)).rejects.toMatchObject({ status: 404 })
  })

  it('throws ApiError with status 503 when no persistence backend is configured', async () => {
    server.use(
      http.get('http://localhost/api/jobs/1', () =>
        HttpResponse.json({ detail: 'no backend' }, { status: 503 }),
      ),
    )
    await expect(getJob(1)).rejects.toMatchObject({ status: 503 })
  })
})

describe('updateJobSettings', () => {
  it('sends a PATCH with JSON content-type and returns the parsed detail on 200', async () => {
    let receivedContentType: string | null = null
    let receivedBody: unknown
    server.use(
      http.patch('http://localhost/api/jobs/1/settings', async ({ request }) => {
        receivedContentType = request.headers.get('content-type')
        receivedBody = await request.json()
        return HttpResponse.json(JOB_DETAIL)
      }),
    )
    const payload = { schedule_interval_seconds: 60 }
    await expect(updateJobSettings(1, payload)).resolves.toEqual(JOB_DETAIL)
    expect(receivedContentType).toContain('application/json')
    expect(receivedBody).toEqual(payload)
  })

  it('throws ApiError with status 404', async () => {
    server.use(
      http.patch('http://localhost/api/jobs/999/settings', () =>
        HttpResponse.json({ detail: 'No job with id 999.' }, { status: 404 }),
      ),
    )
    await expect(updateJobSettings(999, {})).rejects.toMatchObject({ status: 404 })
  })

  it('throws ApiError with status 503 when no persistence backend is configured', async () => {
    server.use(
      http.patch('http://localhost/api/jobs/1/settings', () =>
        HttpResponse.json({ detail: 'no backend' }, { status: 503 }),
      ),
    )
    await expect(updateJobSettings(1, {})).rejects.toMatchObject({ status: 503 })
  })
})

describe('getJobResults', () => {
  it('returns the parsed page on 200, including cursor/limit query params', async () => {
    let receivedUrl: URL | undefined
    server.use(
      http.get('http://localhost/api/jobs/1/results', ({ request }) => {
        receivedUrl = new URL(request.url)
        return HttpResponse.json(ARTICLES_PAGE)
      }),
    )
    await expect(getJobResults(1, { cursor: 'xyz', limit: 10 })).resolves.toEqual(
      ARTICLES_PAGE,
    )
    expect(receivedUrl?.searchParams.get('cursor')).toBe('xyz')
    expect(receivedUrl?.searchParams.get('limit')).toBe('10')
  })

  it('sends the sort and availability query params', async () => {
    let receivedUrl: URL | undefined
    server.use(
      http.get('http://localhost/api/jobs/1/results', ({ request }) => {
        receivedUrl = new URL(request.url)
        return HttpResponse.json(ARTICLES_PAGE)
      }),
    )
    await getJobResults(1, { sort: 'price_asc', availability: 'all' })
    expect(receivedUrl?.search).toBe('?sort=price_asc&availability=all')
  })

  it('throws ApiError with status 404', async () => {
    server.use(
      http.get('http://localhost/api/jobs/999/results', () =>
        HttpResponse.json({ detail: 'No job with id 999.' }, { status: 404 }),
      ),
    )
    await expect(getJobResults(999)).rejects.toMatchObject({ status: 404 })
  })

  it('throws ApiError with status 503 when no persistence backend is configured', async () => {
    server.use(
      http.get('http://localhost/api/jobs/1/results', () =>
        HttpResponse.json({ detail: 'no backend' }, { status: 503 }),
      ),
    )
    const error = await getJobResults(1).catch((e) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect((error as ApiError).status).toBe(503)
  })
})
