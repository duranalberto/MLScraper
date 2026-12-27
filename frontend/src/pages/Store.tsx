import { useState } from 'react'
import { useNavigate, useParams } from 'react-router'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { getStore, updateStoreSettings } from '../api/stores'
import { listJobsForStore } from '../api/jobs'
import { EmptyState } from '../components/EmptyState'
import { LoadingSkeleton } from '../components/LoadingSkeleton'
import { useDocumentTitle } from '../hooks/useDocumentTitle'
import { formatCheckTimes } from '../lib/formatCheckTimes'
import SettingsPanel from '../components/SettingsPanel'
import { StatusIndicator } from '../components/StatusIndicator'
import { useToast } from '../components/Toast'
import type { JobOut, SettingsIn } from '../api/types'

/** Query key for a single store's detail, shared by the fetch and the
 * invalidation triggered after a successful settings PATCH. */
function storeQueryKey(storeKey: string | undefined) {
  return ['store', storeKey] as const
}

function jobsQueryKey(storeKey: string | undefined) {
  return ['store', storeKey, 'jobs'] as const
}

export default function Store() {
  const { storeKey } = useParams<{ storeKey: string }>()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const toast = useToast()
  const [settingsOpen, setSettingsOpen] = useState(false)

  const storeQuery = useQuery({
    queryKey: storeQueryKey(storeKey),
    queryFn: () => getStore(storeKey as string),
    enabled: Boolean(storeKey),
  })

  const jobsQuery = useQuery({
    queryKey: jobsQueryKey(storeKey),
    queryFn: () => listJobsForStore(storeKey as string),
    enabled: Boolean(storeKey),
  })

  const settingsMutation = useMutation({
    mutationFn: (data: SettingsIn) => updateStoreSettings(storeKey as string, data),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: storeQueryKey(storeKey) })
      setSettingsOpen(false)
      toast({ title: 'Store settings saved', variant: 'success' })
    },
    onError: () => {
      toast({
        title: 'Could not save store settings',
        description: 'Check your connection and try again.',
        variant: 'error',
      })
    },
  })

  useDocumentTitle(storeQuery.data?.display_name ?? 'Store')

  if (storeQuery.isLoading || jobsQuery.isLoading) {
    return (
      <div className="flex flex-col gap-4">
        <LoadingSkeleton variant="card" count={1} />
        <LoadingSkeleton variant="row" count={4} />
      </div>
    )
  }

  if (storeQuery.isError || !storeQuery.data) {
    return (
      <EmptyState
        title="Couldn't load this store"
        description="Something went wrong fetching the store details."
        action={
          <button
            type="button"
            onClick={() => void storeQuery.refetch()}
            className="rounded border border-border-strong px-3 py-1.5 text-sm text-fg hover:bg-surface-2"
          >
            Retry
          </button>
        }
      />
    )
  }

  const store = storeQuery.data
  const jobs: JobOut[] = jobsQuery.data ?? []

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0 flex-1">
          <h1 className="text-xl font-semibold text-fg">{store.display_name}</h1>
          <p className="mt-1 text-sm text-muted">
            Resolved schedule:{' '}
            <span className="font-mono text-fg" data-testid="store-resolved-schedule">
              {store.check_times
                ? formatCheckTimes(store.check_times, store.check_timezone)
                : `${store.resolved_schedule_interval_seconds}s`}
            </span>
          </p>
        </div>
        <SettingsPanel
          open={settingsOpen}
          onOpenChange={setSettingsOpen}
          scope="store"
          initial={store}
          onSubmit={async (data) => {
            await settingsMutation.mutateAsync(data)
          }}
          trigger={
            <button
              type="button"
              className="shrink-0 rounded border border-border-strong px-3 py-1.5 text-sm text-fg hover:bg-surface-2"
            >
              Store settings
            </button>
          }
        />
      </div>

      {jobs.length === 0 ? (
        <EmptyState
          title="No jobs yet"
          description="This store doesn't have any scraper jobs configured."
        />
      ) : (
        <ul className="flex flex-col divide-y divide-border rounded-md border border-border">
          {jobs.map((job) => (
            <li key={job.search_id}>
              <button
                type="button"
                onClick={() => navigate(`/stores/${storeKey}/jobs/${job.job_id}`)}
                className="flex w-full cursor-pointer items-center justify-between gap-4 px-4 py-3 text-left hover:bg-surface-2"
              >
                <div className="flex min-w-0 flex-1 flex-col">
                  <span className="break-words text-sm font-medium text-fg">
                    {job.query_text ?? job.job_id}
                  </span>
                  <span className="text-xs text-muted">
                    {job.article_count} article{job.article_count === 1 ? '' : 's'} ·{' '}
                    {job.check_times
                      ? formatCheckTimes(job.check_times, job.check_timezone)
                      : `${job.resolved_schedule_interval_seconds}s`}
                    {job.importance ? ` · importance: ${job.importance}` : ''}
                  </span>
                </div>
                <span className="shrink-0">
                  <StatusIndicator kind="job" status={job.last_status ?? 'unknown'} />
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
