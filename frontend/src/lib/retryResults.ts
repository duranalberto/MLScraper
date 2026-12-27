import type { DefaultOptions } from '@tanstack/react-query'
import { ApiError } from '../api/client'

type Retry = NonNullable<DefaultOptions['queries']>['retry']

/**
 * The results query's retry rule. A 4xx answer, such as an expired page cursor,
 * can't succeed on a second try; every other failure follows the client's rule.
 *
 * @param clientRetry The query client's default, TanStack's three retries if unset.
 */
export function retryResults(clientRetry: Retry = 3) {
  return (failureCount: number, error: Error): boolean => {
    if (error instanceof ApiError && error.status >= 400 && error.status < 500) return false
    if (typeof clientRetry === 'function') return clientRetry(failureCount, error)
    return clientRetry === true || failureCount < Number(clientRetry)
  }
}
