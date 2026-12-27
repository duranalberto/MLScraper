import { apiGet } from './client'
import type { DealOut } from './types'

export type DealKind = 'drops' | 'lowest'

/** GET /api/deals, with the server's default window, threshold and limit. */
export function listDeals(kind: DealKind): Promise<DealOut[]> {
  return apiGet<DealOut[]>(`/api/deals?kind=${kind}`)
}
