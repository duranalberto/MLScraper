import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { searchArticles } from '../api/articles'
import type { ArticleSearchOut } from '../api/types'
import { useArticleSearch } from './useArticleSearch'

vi.mock('../api/articles', () => ({ searchArticles: vi.fn() }))

interface Request {
  q: string
  signal: AbortSignal | undefined
  answer: (products: ArticleSearchOut[]) => void
  fail: () => void
}

let requests: Request[] = []

function product(id: number): ArticleSearchOut {
  return {
    article_id: id,
    provider: 'az',
    title: `Product ${id}`,
    price: 1,
    is_current: true,
    last_seen_at: null,
  }
}

function renderSearch(initial: string) {
  // The app's client retries by default; the hook itself must turn that off.
  const queryClient = new QueryClient()
  const view = renderHook(({ text }) => useArticleSearch(text), {
    initialProps: { text: initial },
    wrapper: ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    ),
  })
  return { ...view, queryClient }
}

function wait(ms: number) {
  return act(async () => {
    await vi.advanceTimersByTimeAsync(ms)
  })
}

async function settle(change: () => void) {
  await act(async () => {
    change()
    await vi.advanceTimersByTimeAsync(1)
  })
}

describe('useArticleSearch', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    requests = []
    vi.mocked(searchArticles).mockImplementation(
      (q, signal) =>
        new Promise((resolve, reject) => {
          requests.push({ q, signal, answer: resolve, fail: () => reject(new Error('down')) })
        }),
    )
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.resetAllMocks()
  })

  it('does nothing below 2 characters after trimming', async () => {
    const { result } = renderSearch('  n ')
    await wait(1000)

    expect(requests).toHaveLength(0)
    expect(result.current).toEqual({ products: [], isSearching: false, isError: false })
  })

  it('counts a single emoji as one character, like the API', async () => {
    const { result } = renderSearch('\u{1F600}')
    await wait(1000)

    expect(requests).toHaveLength(0)
    expect(result.current).toEqual({ products: [], isSearching: false, isError: false })
  })

  it('sends one request, 250 ms after the last key', async () => {
    const { result, rerender } = renderSearch('n')
    rerender({ text: 'ni' })
    expect(result.current.isSearching).toBe(true)
    await wait(100)
    rerender({ text: 'nin' })
    await wait(249)
    expect(requests).toHaveLength(0)
    await wait(1)

    expect(requests.map((request) => request.q)).toEqual(['nin'])
    expect(result.current.isSearching).toBe(true)
    await settle(() => requests[0].answer([product(1)]))
    expect(result.current).toEqual({
      products: [product(1)],
      isSearching: false,
      isError: false,
    })
  })

  it('ignores surrounding spaces', async () => {
    const { result, rerender } = renderSearch(' nin')
    await wait(250)
    await settle(() => requests[0].answer([product(1)]))

    rerender({ text: 'nin ' })
    expect(result.current.products).toEqual([product(1)])
    expect(result.current.isSearching).toBe(false)
    await wait(1000)
    expect(requests.map((request) => request.q)).toEqual(['nin'])
  })

  it('drops products and cancels the request as soon as the text changes', async () => {
    const { result, rerender } = renderSearch('nin')
    await wait(250)
    expect(requests[0].signal?.aborted).toBe(false)

    rerender({ text: 'nint' })
    expect(requests[0].signal?.aborted).toBe(true)
    await wait(250)
    // A late answer for the older text.
    await settle(() => requests[0].answer([product(1)]))
    expect(result.current.products).toEqual([])
    expect(result.current.isSearching).toBe(true)

    await settle(() => requests[1].answer([product(2)]))
    expect(result.current.products).toEqual([product(2)])
    rerender({ text: 'ninte' })
    expect(result.current.products).toEqual([])
  })

  it('keeps its products, without an error, when a later refetch fails', async () => {
    const { result, queryClient } = renderSearch('nin')
    await wait(250)
    await settle(() => requests[0].answer([product(1)]))

    await settle(() => void queryClient.refetchQueries())
    await settle(() => requests[1].fail())

    expect(queryClient.getQueryState(['articleSearch', 'nin'])?.status).toBe('error')
    expect(result.current).toEqual({
      products: [product(1)],
      isSearching: false,
      isError: false,
    })
  })

  it('reports a failure without retrying, until the text changes', async () => {
    const { result, rerender } = renderSearch('nin')
    await wait(250)
    await settle(() => requests[0].fail())

    expect(result.current).toEqual({ products: [], isSearching: false, isError: true })
    await wait(60_000)
    expect(requests).toHaveLength(1)

    rerender({ text: 'nint' })
    expect(result.current.isError).toBe(false)
    expect(result.current.isSearching).toBe(true)
  })
})
