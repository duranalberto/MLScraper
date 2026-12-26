export interface StoreNavEntry {
  storeKey: string
  displayName: string
}

// Static list used by the navigation, command palette, and breadcrumbs. Keep it
// in step with `STORE_DISPLAY_NAMES` in `shared/stores.py`.
export const KNOWN_STORES: StoreNavEntry[] = [
  { storeKey: 'az', displayName: 'Amazon' },
  { storeKey: 'ml', displayName: 'Mercado Libre' },
  { storeKey: 'lv', displayName: 'Liverpool' },
  { storeKey: 'ph', displayName: 'Palacio de Hierro' },
]
