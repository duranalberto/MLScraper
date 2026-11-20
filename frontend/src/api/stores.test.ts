import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'
import { server } from '../test/server'
import { ApiError } from './client'
import { getStore, listStores, updateStoreSettings } from './stores'
import type { StoreDetailOut, StoreOut } from './types'

const STORE: StoreOut = {
  store_key: 'mercado_libre',
  display_name: 'Mercado Libre',
  is_enabled: true,
  job_count: 2,
  resolved_schedule_interval_seconds: 300,
}

const STORE_DETAIL: StoreDetailOut = {
  ...STORE,
  schedule_interval_seconds_override: null,
  notification_rules: [
    {
      event_type: 'new_item',
      mode: 'always',
      threshold_percent: null,
      channel_kind: 'telegram',
      channel_config: null,
    },
  ],
}

describe('listStores', () => {
  it('returns the parsed list on 200', async () => {
    server.use(
      http.get('http://localhost/api/stores', () => HttpResponse.json([STORE])),
    )
    await expect(listStores()).resolves.toEqual([STORE])
  })

  it('throws ApiError with status 404', async () => {
    server.use(
      http.get('http://localhost/api/stores', () =>
        HttpResponse.json({ detail: 'not found' }, { status: 404 }),
      ),
    )
    await expect(listStores()).rejects.toMatchObject({ status: 404 })
  })

  it('throws ApiError with status 503 when no persistence backend is configured', async () => {
    server.use(
      http.get('http://localhost/api/stores', () =>
        HttpResponse.json(
          { detail: 'A database persistence backend is required for this endpoint.' },
          { status: 503 },
        ),
      ),
    )
    const error = await listStores().catch((e) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect((error as ApiError).status).toBe(503)
  })
})

describe('getStore', () => {
  it('returns the parsed detail on 200', async () => {
    server.use(
      http.get('http://localhost/api/stores/mercado_libre', () =>
        HttpResponse.json(STORE_DETAIL),
      ),
    )
    await expect(getStore('mercado_libre')).resolves.toEqual(STORE_DETAIL)
  })

  it('throws ApiError with status 404', async () => {
    server.use(
      http.get('http://localhost/api/stores/unknown', () =>
        HttpResponse.json({ detail: 'not found' }, { status: 404 }),
      ),
    )
    await expect(getStore('unknown')).rejects.toMatchObject({ status: 404 })
  })

  it('throws ApiError with status 503 when no persistence backend is configured', async () => {
    server.use(
      http.get('http://localhost/api/stores/mercado_libre', () =>
        HttpResponse.json({ detail: 'no backend' }, { status: 503 }),
      ),
    )
    await expect(getStore('mercado_libre')).rejects.toMatchObject({ status: 503 })
  })
})

describe('updateStoreSettings', () => {
  it('sends a PATCH with JSON content-type and returns the parsed detail on 200', async () => {
    let receivedContentType: string | null = null
    let receivedBody: unknown
    server.use(
      http.patch('http://localhost/api/stores/mercado_libre/settings', async ({ request }) => {
        receivedContentType = request.headers.get('content-type')
        receivedBody = await request.json()
        return HttpResponse.json(STORE_DETAIL)
      }),
    )
    const payload = { schedule_interval_seconds: 120 }
    await expect(updateStoreSettings('mercado_libre', payload)).resolves.toEqual(STORE_DETAIL)
    expect(receivedContentType).toContain('application/json')
    expect(receivedBody).toEqual(payload)
  })

  it('throws ApiError with status 404', async () => {
    server.use(
      http.patch('http://localhost/api/stores/unknown/settings', () =>
        HttpResponse.json({ detail: 'not found' }, { status: 404 }),
      ),
    )
    await expect(updateStoreSettings('unknown', {})).rejects.toMatchObject({ status: 404 })
  })

  it('throws ApiError with status 503 when no persistence backend is configured', async () => {
    server.use(
      http.patch('http://localhost/api/stores/mercado_libre/settings', () =>
        HttpResponse.json({ detail: 'no backend' }, { status: 503 }),
      ),
    )
    await expect(updateStoreSettings('mercado_libre', {})).rejects.toMatchObject({ status: 503 })
  })
})
