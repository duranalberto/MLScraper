import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'
import { server } from '../test/server'
import { listDeals } from './deals'
import type { DealOut } from './types'

const DEAL: DealOut = {
  article_id: 7,
  provider: 'az',
  title: 'Nintendo Switch OLED',
  price: 518,
  old_price: 1000,
  percent_below: 48.2,
  last_seen_at: '2026-12-27 12:00:00',
}

describe('listDeals', () => {
  it.each(['drops', 'lowest'] as const)('sends only kind=%s and returns the list', async (kind) => {
    let search = ''
    server.use(
      http.get('http://localhost/api/deals', ({ request }) => {
        search = new URL(request.url).search
        return HttpResponse.json([DEAL])
      }),
    )

    await expect(listDeals(kind)).resolves.toEqual([DEAL])
    expect(search).toBe(`?kind=${kind}`)
  })

  it('throws ApiError with the response status', async () => {
    server.use(
      http.get('http://localhost/api/deals', () =>
        HttpResponse.json({ detail: 'no backend' }, { status: 503 }),
      ),
    )
    await expect(listDeals('drops')).rejects.toMatchObject({ status: 503 })
  })
})
