import { useQuery } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { searchArticles } from '../api/articles'
import type { ArticleSearchOut } from '../api/types'

const DEBOUNCE_MS = 250
/** The API refuses shorter text. */
const MIN_CHARS = 2

/**
 * Searches saved products by title as the user types.
 *
 * The text is trimmed, and the request waits until it has stopped changing.
 * Changing it cancels the request in flight.
 *
 * @returns `products` for exactly this text, otherwise `[]`; `isSearching` from
 *   the first valid character until there is an answer or an error; `isError`
 *   when the search for this text failed and there is nothing to show for it.
 */
export function useArticleSearch(text: string): {
  products: ArticleSearchOut[]
  isSearching: boolean
  isError: boolean
} {
  const term = text.trim()
  const [settledTerm, setSettledTerm] = useState('')

  useEffect(() => {
    const timer = setTimeout(() => setSettledTerm(term), DEBOUNCE_MS)
    return () => clearTimeout(timer)
  }, [term])

  // Code points, as the API counts them: one emoji is one character.
  const isValid = [...term].length >= MIN_CHARS
  const isSettled = isValid && term === settledTerm
  // A changed text changes the key at once, which leaves the previous request
  // without observers, so TanStack aborts it.
  const { data, isError } = useQuery({
    queryKey: ['articleSearch', term],
    queryFn: ({ signal }) => searchArticles(term, signal),
    enabled: isSettled,
    retry: false,
  })

  return {
    products: data ?? [],
    isSearching: isValid && data === undefined && !isError,
    // A failed refetch keeps the earlier products, so it isn't reported.
    isError: isError && data === undefined,
  }
}
