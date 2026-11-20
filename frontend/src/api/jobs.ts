import { apiGet, apiPatch } from './client'
import type { ArticlesPageOut, JobDetailOut, JobOut, SettingsIn } from './types'

/** GET /api/stores/{store_key}/jobs */
export function listJobsForStore(storeKey: string): Promise<JobOut[]> {
  return apiGet<JobOut[]>(`/api/stores/${encodeURIComponent(storeKey)}/jobs`)
}

/** GET /api/jobs/{search_id} */
export function getJob(searchId: number): Promise<JobDetailOut> {
  return apiGet<JobDetailOut>(`/api/jobs/${searchId}`)
}

/** PATCH /api/jobs/{search_id}/settings */
export function updateJobSettings(
  searchId: number,
  payload: SettingsIn,
): Promise<JobDetailOut> {
  return apiPatch<JobDetailOut>(`/api/jobs/${searchId}/settings`, payload)
}

export interface GetJobResultsOptions {
  cursor?: string | null
  limit?: number
}

/** GET /api/jobs/{search_id}/results */
export function getJobResults(
  searchId: number,
  options: GetJobResultsOptions = {},
): Promise<ArticlesPageOut> {
  return apiGet<ArticlesPageOut>(`/api/jobs/${searchId}/results`, {
    cursor: options.cursor,
    limit: options.limit,
  })
}

// NOTE: /api/jobs/{search_id}/stream is a WebSocket endpoint, not a request/response
// REST route, so it has no fetch-based client function here (see A3 report).
