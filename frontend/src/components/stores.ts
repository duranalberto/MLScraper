export interface StoreNavEntry {
  storeKey: string
  displayName: string
}

// Hardcoded for now (Task B1 scope is the shell/chrome only); a later task
// will fetch the live store list from the API instead.
export const KNOWN_STORES: StoreNavEntry[] = [
  { storeKey: 'az', displayName: 'Amazon' },
  { storeKey: 'ml', displayName: 'Mercado Libre' },
  { storeKey: 'lv', displayName: 'Liverpool' },
  { storeKey: 'ph', displayName: 'Palacio de Hierro' },
]
