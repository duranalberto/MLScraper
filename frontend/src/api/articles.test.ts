import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'
import { server } from '../test/server'
import { ApiError } from './client'
import { getArticle, getArticlePreview, searchArticles } from './articles'
import type { ArticleDetailOut } from './types'

const ARTICLE: ArticleDetailOut = {
  article_id: 42,
  provider: 'mercado_libre',
  identifier: 'MLA123',
  title: 'Xbox Series X',
  price: 899.99,
  initial_price: 999.99,
  lowest_price: 849.99,
  lowest_price_at: '2026-11-10T00:00:00Z',
  highest_price: 999.99,
  highest_price_at: '2026-11-01T00:00:00Z',
  url: 'https://example.com/xbox',
  status: 'active',
  created_at: '2026-11-01T00:00:00Z',
  last_updated: '2026-11-18T00:00:00Z',
  history: [{ recorded_at: '2026-11-18T00:00:00Z', title: 'Xbox Series X', price: 899.99 }],
  appears_in: [
    {
      search_id: 1,
      provider: 'mercado_libre',
      job_id: 'xbox-series-x',
      query_text: 'xbox series x',
      search_status: 'active',
      last_seen_at: '2026-11-18T10:00:00Z',
    },
  ],
}

describe('getArticle', () => {
  it('returns the parsed detail on 200', async () => {
    server.use(
      http.get('http://localhost/api/articles/42', () => HttpResponse.json(ARTICLE)),
    )
    await expect(getArticle(42)).resolves.toEqual(ARTICLE)
  })

  it('throws ApiError with status 404', async () => {
    server.use(
      http.get('http://localhost/api/articles/999', () =>
        HttpResponse.json({ detail: 'No article with id 999.' }, { status: 404 }),
      ),
    )
    await expect(getArticle(999)).rejects.toMatchObject({ status: 404 })
  })

  it('throws ApiError with status 503 when no persistence backend is configured', async () => {
    server.use(
      http.get('http://localhost/api/articles/42', () =>
        HttpResponse.json(
          { detail: 'A database persistence backend is required for this endpoint.' },
          { status: 503 },
        ),
      ),
    )
    const error = await getArticle(42).catch((e) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect((error as ApiError).status).toBe(503)
  })
})

describe('getArticlePreview', () => {
  it('sends no query parameter unless cachedOnly is requested', async () => {
    const requestedUrls: string[] = []
    server.use(
      http.get('http://localhost/api/articles/42/preview', ({ request }) => {
        requestedUrls.push(request.url)
        return HttpResponse.json({ image_url: null })
      }),
    )
    await getArticlePreview(42)
    await getArticlePreview(42, { cachedOnly: false })
    expect(requestedUrls).toEqual([
      'http://localhost/api/articles/42/preview',
      'http://localhost/api/articles/42/preview',
    ])
  })

  it('sends cached_only=true when cachedOnly is true', async () => {
    let requestedUrl = ''
    server.use(
      http.get('http://localhost/api/articles/42/preview', ({ request }) => {
        requestedUrl = request.url
        return HttpResponse.json({ image_url: 'https://example.com/preview.jpg' })
      }),
    )
    await expect(getArticlePreview(42, { cachedOnly: true })).resolves.toEqual({
      image_url: 'https://example.com/preview.jpg',
    })
    expect(new URL(requestedUrl).searchParams.get('cached_only')).toBe('true')
  })
})

describe('searchArticles', () => {
  it('sends the encoded text and asks for 10 results', async () => {
    let requestedUrl = ''
    server.use(
      http.get('http://localhost/api/articles/search', ({ request }) => {
        requestedUrl = request.url
        return HttpResponse.json([])
      }),
    )
    await expect(searchArticles('100% & edición')).resolves.toEqual([])
    const params = new URL(requestedUrl).searchParams
    expect(params.get('q')).toBe('100% & edición')
    expect(params.get('limit')).toBe('10')
  })

  it('passes the abort signal to the request', async () => {
    const controller = new AbortController()
    controller.abort()
    await expect(searchArticles('switch', controller.signal)).rejects.toMatchObject({
      name: 'AbortError',
    })
  })
})
