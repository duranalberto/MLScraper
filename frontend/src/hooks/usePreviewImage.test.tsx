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
})
