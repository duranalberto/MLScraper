import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderHook, waitFor } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import type { ReactNode } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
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

/** Holds every preview request until released; records the fetch signal of each. */
function holdPreviewRequests(imageUrl: string) {
  let release = () => {}
  const gate = new Promise<void>((resolve) => {
    release = resolve
  })
  server.use(
    http.get('http://localhost/api/articles/:articleId/preview', async () => {
      await gate
      return HttpResponse.json({ image_url: imageUrl })
    }),
  )
  const fetchSpy = vi.spyOn(globalThis, 'fetch')
  return {
    signals: () => fetchSpy.mock.calls.map(([, init]) => init?.signal),
    release: () => release(),
  }
}

describe('usePreviewImage', () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('aborts its request on unmount and requests the image again on the next mount', async () => {
    const requests = holdPreviewRequests('https://example.com/preview.jpg')
    const wrapper = createWrapper()

    const first = renderHook(() => usePreviewImage(47), { wrapper })
    await waitFor(() => expect(requests.signals()).toHaveLength(1))
    first.unmount()
    expect(requests.signals()[0]?.aborted).toBe(true)

    const second = renderHook(() => usePreviewImage(47), { wrapper })
    expect(second.result.current.isError).toBe(false)
    await waitFor(() => expect(requests.signals()).toHaveLength(2))
    requests.release()
    await waitFor(() =>
      expect(second.result.current.imageUrl).toBe('https://example.com/preview.jpg'),
    )
    expect(second.result.current.isError).toBe(false)
  })

  it('keeps a request alive while another user of the same image is mounted', async () => {
    const requests = holdPreviewRequests('https://example.com/preview.jpg')
    const wrapper = createWrapper()

    const first = renderHook(() => usePreviewImage(48), { wrapper })
    const second = renderHook(() => usePreviewImage(48), { wrapper })
    await waitFor(() => expect(requests.signals()).toHaveLength(1))
    first.unmount()
    expect(requests.signals()[0]?.aborted).toBe(false)

    requests.release()
    await waitFor(() =>
      expect(second.result.current.imageUrl).toBe('https://example.com/preview.jpg'),
    )
    expect(requests.signals()).toHaveLength(1)
  })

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

  it('does not let a cached-only "no image" answer hide the image on the normal view', async () => {
    server.use(
      http.get('http://localhost/api/articles/:articleId/preview', ({ request }) => {
        const cachedOnly = new URL(request.url).searchParams.get('cached_only') === 'true'
        return HttpResponse.json({
          image_url: cachedOnly ? null : 'https://example.com/normal.jpg',
        })
      }),
    )
    const wrapper = createWrapper()

    const cachedOnly = renderHook(() => usePreviewImage(49, { cachedOnly: true }), { wrapper })
    await waitFor(() => expect(cachedOnly.result.current.isError).toBe(true))

    const normal = renderHook(() => usePreviewImage(49), { wrapper })
    await waitFor(() =>
      expect(normal.result.current.imageUrl).toBe('https://example.com/normal.jpg'),
    )
    expect(normal.result.current.isError).toBe(false)
  })
})
