import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useTheme } from './useTheme'

const STORAGE_KEY = 'mlscraper-theme'

// This jsdom/Node combination does not reliably provide `window.localStorage`
// (it can come back `undefined`), so provide a minimal in-memory mock rather
// than depend on the environment's own implementation.
function createLocalStorageMock(): Storage {
  let store = new Map<string, string>()
  return {
    getItem: (key: string) => (store.has(key) ? store.get(key)! : null),
    setItem: (key: string, value: string) => {
      store.set(key, value)
    },
    removeItem: (key: string) => {
      store.delete(key)
    },
    clear: () => {
      store = new Map()
    },
    key: (index: number) => Array.from(store.keys())[index] ?? null,
    get length() {
      return store.size
    },
  } as Storage
}

function createMatchMediaMock(initialMatches: boolean) {
  let matches = initialMatches
  const listeners = new Set<(event: MediaQueryListEvent) => void>()

  const mql = {
    get matches() {
      return matches
    },
    media: '(prefers-color-scheme: dark)',
    addEventListener: (_event: string, listener: (event: MediaQueryListEvent) => void) => {
      listeners.add(listener)
    },
    removeEventListener: (_event: string, listener: (event: MediaQueryListEvent) => void) => {
      listeners.delete(listener)
    },
  } as unknown as MediaQueryList

  const fire = (next: boolean) => {
    matches = next
    for (const listener of listeners) {
      listener({ matches: next } as MediaQueryListEvent)
    }
  }

  return { mql, fire }
}

describe('useTheme', () => {
  beforeEach(() => {
    vi.stubGlobal('localStorage', createLocalStorageMock())
    delete document.documentElement.dataset.theme
  })

  afterEach(() => {
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
    delete document.documentElement.dataset.theme
  })

  it('defaults to the system preference when nothing is stored (system prefers dark)', () => {
    const { mql } = createMatchMediaMock(true)
    vi.stubGlobal('matchMedia', vi.fn().mockReturnValue(mql))

    const { result } = renderHook(() => useTheme())

    expect(result.current.theme).toBe('system')
    expect(result.current.resolvedTheme).toBe('dark')
  })

  it('defaults to the system preference when nothing is stored (system prefers light)', () => {
    const { mql } = createMatchMediaMock(false)
    vi.stubGlobal('matchMedia', vi.fn().mockReturnValue(mql))

    const { result } = renderHook(() => useTheme())

    expect(result.current.theme).toBe('system')
    expect(result.current.resolvedTheme).toBe('light')
  })

  it('persists an explicit setTheme choice and reads it back on a fresh mount', () => {
    const { mql } = createMatchMediaMock(false)
    vi.stubGlobal('matchMedia', vi.fn().mockReturnValue(mql))

    const { result } = renderHook(() => useTheme())

    act(() => {
      result.current.setTheme('light')
    })

    expect(result.current.theme).toBe('light')
    expect(result.current.resolvedTheme).toBe('light')
    expect(window.localStorage.getItem(STORAGE_KEY)).toBe('light')

    const { result: secondResult } = renderHook(() => useTheme())
    expect(secondResult.current.theme).toBe('light')
    expect(secondResult.current.resolvedTheme).toBe('light')
  })

  it('updates resolvedTheme live when the system preference changes while theme is system', () => {
    const { mql, fire } = createMatchMediaMock(false)
    vi.stubGlobal('matchMedia', vi.fn().mockReturnValue(mql))

    const { result } = renderHook(() => useTheme())

    expect(result.current.resolvedTheme).toBe('light')

    act(() => {
      fire(true)
    })

    expect(result.current.resolvedTheme).toBe('dark')
  })
})
