/**
 * Shared fetch wrapper for the typed API client.
 *
 * Base URL comes from `VITE_API_BASE_URL`, defaulting to `''` (same-origin),
 * matching how `app.py` serves the built SPA.
 */

const BASE_URL = (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? ''

/** Thrown for any non-2xx response. Carries the HTTP status and parsed body (if any). */
export class ApiError extends Error {
  readonly status: number
  readonly body: unknown

  constructor(status: number, statusText: string, body: unknown) {
    super(`API request failed with status ${status} ${statusText}`)
    this.name = 'ApiError'
    this.status = status
    this.body = body
  }
}

/** The server's own message for a refused request, when it sent one. */
export function apiErrorDetail(error: unknown): string | undefined {
  if (!(error instanceof ApiError)) return undefined
  const detail = (error.body as { detail?: unknown } | null | undefined)?.detail
  return typeof detail === 'string' ? detail : undefined
}

export type QueryParams = Record<string, string | number | boolean | null | undefined>

function buildUrl(path: string, query?: QueryParams): string {
  const url = new URL(`${BASE_URL}${path}`, 'http://placeholder.local')
  if (query) {
    for (const [key, value] of Object.entries(query)) {
      if (value !== null && value !== undefined) {
        url.searchParams.set(key, String(value))
      }
    }
  }
  // Strip the placeholder origin back out when BASE_URL is relative, so same-origin
  // requests stay relative (needed for same-origin deployment behind a path prefix).
  const absoluteBase = /^https?:\/\//.test(BASE_URL)
  const result = `${url.pathname}${url.search}`
  return absoluteBase ? `${new URL(BASE_URL).origin}${result}` : result
}

async function parseBody(response: Response): Promise<unknown> {
  const text = await response.text()
  if (!text) return undefined
  try {
    return JSON.parse(text)
  } catch {
    return text
  }
}

async function request<T>(
  path: string,
  init?: RequestInit,
  query?: QueryParams,
): Promise<T> {
  const response = await fetch(buildUrl(path, query), init)
  const body = await parseBody(response)
  if (!response.ok) {
    throw new ApiError(response.status, response.statusText, body)
  }
  return body as T
}

/** Aborting `signal` cancels the request; the promise rejects with an `AbortError`. */
export function apiGet<T>(path: string, query?: QueryParams, signal?: AbortSignal): Promise<T> {
  return request<T>(path, { method: 'GET', signal }, query)
}

export function apiPatch<T>(path: string, body: unknown): Promise<T> {
  return request<T>(path, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
}
