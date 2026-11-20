import { apiGet, apiPatch } from './client'
import type { SettingsIn, StoreDetailOut, StoreOut } from './types'

/** GET /api/stores */
export function listStores(): Promise<StoreOut[]> {
  return apiGet<StoreOut[]>('/api/stores')
}

/** GET /api/stores/{store_key} */
export function getStore(storeKey: string): Promise<StoreDetailOut> {
  return apiGet<StoreDetailOut>(`/api/stores/${encodeURIComponent(storeKey)}`)
}

/** PATCH /api/stores/{store_key}/settings */
export function updateStoreSettings(
  storeKey: string,
  payload: SettingsIn,
): Promise<StoreDetailOut> {
  return apiPatch<StoreDetailOut>(
    `/api/stores/${encodeURIComponent(storeKey)}/settings`,
    payload,
  )
}
