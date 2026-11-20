import { useCallback, useEffect, useState } from 'react'

export type Theme = 'system' | 'light' | 'dark'
export type ResolvedTheme = 'light' | 'dark'

const STORAGE_KEY = 'mlscraper-theme'
const MEDIA_QUERY = '(prefers-color-scheme: dark)'

function readStoredTheme(): Theme {
  try {
    const stored = window.localStorage.getItem(STORAGE_KEY)
    if (stored === 'light' || stored === 'dark' || stored === 'system') {
      return stored
    }
  } catch {
    // localStorage unavailable (e.g. restrictive environment); fall back to default.
  }
  return 'system'
}

function getSystemPrefersDark(): boolean {
  try {
    return window.matchMedia(MEDIA_QUERY).matches
  } catch {
    return false
  }
}

function applyResolvedTheme(resolved: ResolvedTheme) {
  if (resolved === 'light') {
    document.documentElement.dataset.theme = 'light'
  } else {
    delete document.documentElement.dataset.theme
  }
}

export function useTheme() {
  const [theme, setThemeState] = useState<Theme>(() => readStoredTheme())
  const [systemPrefersDark, setSystemPrefersDark] = useState<boolean>(() =>
    getSystemPrefersDark(),
  )

  const resolvedTheme: ResolvedTheme =
    theme === 'system' ? (systemPrefersDark ? 'dark' : 'light') : theme

  // Keep the document in sync with the resolved theme (syncing React state to
  // the external DOM attribute that the CSS token overrides key off of).
  useEffect(() => {
    applyResolvedTheme(resolvedTheme)
  }, [resolvedTheme])

  // Listen for live system preference changes while the user's explicit
  // choice is 'system'.
  useEffect(() => {
    if (theme !== 'system') {
      return
    }

    let mediaQueryList: MediaQueryList
    try {
      mediaQueryList = window.matchMedia(MEDIA_QUERY)
    } catch {
      return
    }

    const handleChange = (event: MediaQueryListEvent) => {
      setSystemPrefersDark(event.matches)
    }

    try {
      mediaQueryList.addEventListener('change', handleChange)
      return () => mediaQueryList.removeEventListener('change', handleChange)
    } catch {
      // Older environments may not support addEventListener on MediaQueryList.
      return undefined
    }
  }, [theme])

  const setTheme = useCallback((next: Theme) => {
    setThemeState(next)
    if (next === 'system') {
      setSystemPrefersDark(getSystemPrefersDark())
    }
    try {
      window.localStorage.setItem(STORAGE_KEY, next)
    } catch {
      // Ignore persistence failures in restrictive environments.
    }
  }, [])

  return { theme, resolvedTheme, setTheme }
}
