import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router'
import { listStores } from '../api/stores'
import type { StoreOut } from '../api/types'
import { EmptyState } from '../components/EmptyState'
import { LoadingSkeleton } from '../components/LoadingSkeleton'
import { StatusIndicator } from '../components/StatusIndicator'
import { useDocumentTitle } from '../hooks/useDocumentTitle'

/**
 * Formats a schedule interval given in seconds into a short, human-readable
 * cadence string, e.g. `300` -> `"every 5 min"`, `3600` -> `"every 1 hr"`,
 * `45` -> `"every 45 sec"`. Falls back to the finest unit that divides the
 * value evenly so the output never shows a fraction.
 */
function formatInterval(seconds: number): string {
  if (seconds > 0 && seconds % 3600 === 0) {
    const hours = seconds / 3600
    return `every ${hours} hr${hours === 1 ? '' : 's'}`
  }
  if (seconds > 0 && seconds % 60 === 0) {
    const minutes = seconds / 60
    return `every ${minutes} min`
  }
  return `every ${seconds} sec`
}

/**
 * `StatusIndicator` only speaks the `job` (`ok`/`incomplete`/`blocked`) and
 * `article` (`none`/`active`/`on_hold`/`finished`) vocabularies, neither of
 * which maps 1:1 onto a store's boolean `is_enabled`. As a graceful
 * fallback, this treats a store the way it treats an article's lifecycle:
 * enabled reads as `"active"`, disabled as `"on_hold"` (rather than
 * `"finished"`, since a disabled store can be re-enabled, it isn't done).
 */
function storeStatus(isEnabled: boolean): 'active' | 'on_hold' {
  return isEnabled ? 'active' : 'on_hold'
}

function StoreCard({ store }: { store: StoreOut }) {
  return (
    <Link
      to={`/stores/${encodeURIComponent(store.store_key)}`}
      className="flex flex-col gap-3 rounded-lg border border-border bg-surface p-4 transition hover:border-border-strong hover:bg-surface-2"
    >
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-base font-medium text-fg">{store.display_name}</h2>
        <StatusIndicator kind="article" status={storeStatus(store.is_enabled)} />
      </div>
      <dl className="flex items-center gap-4 text-sm text-muted">
        <div className="flex items-center gap-1.5">
          <dt className="text-faint">Jobs</dt>
          <dd className="text-fg">{store.job_count}</dd>
        </div>
        <div className="flex items-center gap-1.5">
          <dt className="text-faint">Schedule</dt>
          <dd className="text-fg">
            {formatInterval(store.resolved_schedule_interval_seconds)}
          </dd>
        </div>
      </dl>
    </Link>
  )
}

export default function Home() {
  // "Home · MLScraper" reads more informatively in a tab strip than a bare
  // "MLScraper" would (which is indistinguishable from any other page that
  // happened to not set a title), so we call the hook here too rather than
  // leaving index.html's static title in place.
  useDocumentTitle('Home')

  const {
    data: stores,
    isPending,
    isError,
  } = useQuery({
    queryKey: ['stores'],
    queryFn: listStores,
  })

  return (
    <div>
      <h1 className="text-xl font-semibold text-fg">Home</h1>

      <div className="mt-4">
        {isPending ? (
          <LoadingSkeleton variant="card" count={4} className="h-28" />
        ) : isError ? (
          <EmptyState
            title="Couldn't load stores"
            description="Something went wrong while fetching the store list. Try reloading the page."
          />
        ) : stores.length === 0 ? (
          <EmptyState
            title="No stores configured"
            description="Add a store to config/jobs.yaml to see it here."
          />
        ) : (
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {stores.map((store) => (
              <StoreCard key={store.store_key} store={store} />
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
