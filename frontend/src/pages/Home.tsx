import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router'
import { listStores } from '../api/stores'
import type { StoreOut } from '../api/types'
import { DealsPanel } from '../components/DealsPanel'
import { EmptyState } from '../components/EmptyState'
import { LoadingSkeleton } from '../components/LoadingSkeleton'
import { StatusIndicator } from '../components/StatusIndicator'
import { StoreHealth } from '../components/StoreHealth'
import { useDocumentTitle } from '../hooks/useDocumentTitle'
import { formatCheckTimes } from '../lib/formatCheckTimes'
import { formatScheduleInterval } from '../lib/formatScheduleInterval'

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
        <h2 className="min-w-0 text-base font-medium text-fg">{store.display_name}</h2>
        <span className="shrink-0">
          <StatusIndicator kind="article" status={storeStatus(store.is_enabled)} />
        </span>
      </div>
      <dl className="flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-muted">
        <div className="flex items-center gap-1.5">
          <dt className="text-faint">Jobs</dt>
          <dd className="text-fg">{store.job_count}</dd>
        </div>
        <div className="flex items-center gap-1.5">
          <dt className="text-faint">Schedule</dt>
          <dd className="text-fg">
            {store.check_times
              ? formatCheckTimes(store.check_times, store.check_timezone)
              : `every ${formatScheduleInterval(store.resolved_schedule_interval_seconds)}`}
          </dd>
        </div>
      </dl>
      <StoreHealth store={store} />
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
    refetch,
  } = useQuery({
    queryKey: ['stores'],
    queryFn: listStores,
  })

  return (
    <div>
      <h1 className="text-xl font-semibold text-fg">Home</h1>

      <div className="mt-4">
        {isPending ? (
          <LoadingSkeleton
            variant="card"
            count={4}
            className="h-28"
            wrapperClassName="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3"
          />
        ) : isError ? (
          <EmptyState
            title="Couldn't load stores"
            description="Something went wrong while fetching the store list."
            action={
              <button
                type="button"
                onClick={() => void refetch()}
                className="rounded border border-border-strong px-3 py-1.5 text-sm text-fg hover:bg-surface-2"
              >
                Retry
              </button>
            }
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

      <div className="mt-8">
        <DealsPanel />
      </div>
    </div>
  )
}
