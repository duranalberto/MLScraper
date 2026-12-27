import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderHook, waitFor } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import type { ReactNode } from 'react'
import { describe, expect, it } from 'vitest'
import { server } from '../test/server'
import { usePreviewImage } from './usePreviewImage'

function createWrapper() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  return function Wrapper({ children }: { children: ReactNode }) {
    return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  }
}

describe('usePreviewImage', () => {
  it('returns the image URL on a successful response with an image', async () => {
    server.use(
      http.get('http://localhost/api/articles/:articleId/preview', () =>
        HttpResponse.json({ image_url: 'https://example.com/preview.jpg' }),
      ),
    )

    const { result } = renderHook(() => usePreviewImage(42), {
      wrapper: createWrapper(),
    })

    expect(result.current.isLoading).toBe(true)

    await waitFor(() => expect(result.current.isLoading).toBe(false))

    expect(result.current.imageUrl).toBe('https://example.com/preview.jpg')
    expect(result.current.isError).toBe(false)
  })

  it('reports isError when the response succeeds but image_url is null', async () => {
    server.use(
      http.get('http://localhost/api/articles/:articleId/preview', () =>
        HttpResponse.json({ image_url: null }),
      ),
    )

    const { result } = renderHook(() => usePreviewImage(43), {
      wrapper: createWrapper(),
    })

    await waitFor(() => expect(result.current.isLoading).toBe(false))

    expect(result.current.imageUrl).toBeUndefined()
    expect(result.current.isError).toBe(true)
  })

  it('reports isError when the backend responds with 404', async () => {
    server.use(
      http.get('http://localhost/api/articles/:articleId/preview', () =>
        HttpResponse.json({ detail: 'No article with id 44.' }, { status: 404 }),
      ),
    )

    const { result } = renderHook(() => usePreviewImage(44), {
      wrapper: createWrapper(),
    })

    await waitFor(() => expect(result.current.isLoading).toBe(false))

    expect(result.current.imageUrl).toBeUndefined()
    expect(result.current.isError).toBe(true)
  })

  it('reports isError when the request itself throws (network failure)', async () => {
    server.use(
      http.get('http://localhost/api/articles/:articleId/preview', () => {
        throw new Error('network down')
      }),
    )

    const { result } = renderHook(() => usePreviewImage(45), {
      wrapper: createWrapper(),
    })

    await waitFor(() => expect(result.current.isLoading).toBe(false))

    expect(result.current.imageUrl).toBeUndefined()
    expect(result.current.isError).toBe(true)
  })

  it('keeps cached-only results apart from the normal query', async () => {
    server.use(
      http.get('http://localhost/api/articles/:articleId/preview', ({ request }) => {
        const cachedOnly = new URL(request.url).searchParams.get('cached_only') === 'true'
        return HttpResponse.json({
          image_url: cachedOnly ? 'https://example.com/cached.jpg' : null,
        })
      }),
    )

    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    })
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    )

    const normal = renderHook(() => usePreviewImage(46), { wrapper })
    await waitFor(() => expect(normal.result.current.isLoading).toBe(false))
    expect(normal.result.current.imageUrl).toBeUndefined()

    const cachedOnly = renderHook(() => usePreviewImage(46, { cachedOnly: true }), { wrapper })
    await waitFor(() => expect(cachedOnly.result.current.isLoading).toBe(false))
    expect(cachedOnly.result.current.imageUrl).toBe('https://example.com/cached.jpg')
    expect(cachedOnly.result.current.isError).toBe(false)
  })
})
