import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useParams } from 'react-router'
import {
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
  type InfiniteData,
} from '@tanstack/react-query'
import clsx from 'clsx'
import { apiErrorDetail } from '../api/client'
import { getJob, getJobResults, listJobsForStore, updateJobSettings } from '../api/jobs'
import type { ArticlesPageOut, SettingsIn } from '../api/types'
import { StatusIndicator } from '../components/StatusIndicator'
import { LoadingSkeleton } from '../components/LoadingSkeleton'
import { EmptyState } from '../components/EmptyState'
import { FeedCard } from '../components/FeedCard'
import { LiveRegion } from '../components/LiveRegion'
import SettingsPanel from '../components/SettingsPanel'
import { useToast } from '../components/Toast'
import { useJobStream, type JobStreamState } from '../hooks/useJobStream'
import { useDocumentTitle } from '../hooks/useDocumentTitle'
import { normalizeWsMessage } from '../lib/normalizeWsMessage'
import { formatCheckTimes } from '../lib/formatCheckTimes'
import { formatScheduleInterval } from '../lib/formatScheduleInterval'

/**
 * Job detail page.
 *
 * ## Route param vs. API path param (job_id vs. search_id)
 *
 * The route is `/stores/:storeKey/jobs/:jobId` (see `src/routes.tsx`), and
 * `:jobId` is the provider-local string `JobOut.job_id` (confirmed by
 * reading `scraper/api/routers/jobs.py` and `Breadcrumb.test.tsx`, which
 * renders `Job job-9` straight from the route param). However every job API
 * — `getJob`, `updateJobSettings`, `getJobResults` — takes the *numeric*
 * `search_id` as its path parameter (see `scraper/api/routers/jobs.py`:
 * `get_job(search_id: int)`, etc.). There is no `GET /api/jobs/by-job-id/...`
 * lookup, so this page resolves `job_id` -> `search_id` itself by fetching
 * `listJobsForStore(storeKey)` (`GET /api/stores/{store_key}/jobs`, which
 * returns `JobOut[]` with both fields) and matching on `job_id`. Every
 * subsequent job query is gated on that resolved numeric id.
 *
 * ## TanStack Query key structure
 *
 * - `['storeJobs', storeKey]` — the `job_id` -> `search_id` resolution list.
 * - `['job', searchId]` — `JobDetailOut` (header, settings-panel `initial`).
 * - `['jobResults', searchId]` — the `useInfiniteQuery` over
 *   `ArticlesPageOut` pages, keyed ONLY by `searchId` (no cursor/limit in the
 *   key — TanStack Query's infinite-query cache stores all fetched pages
 *   under this one key as `{ pages, pageParams }`). The live feed splices
 *   WebSocket updates into the first page's `items` through
 *   `queryClient.setQueryData`.
 */

const RESULTS_PAGE_LIMIT = 50

// Batches live-arrival announcements into a single aria-live message rather
// than announcing every WebSocket message individually.
const ANNOUNCEMENT_BATCH_WINDOW_MS = 750

const CONNECTION_META: Record<JobStreamState, { label: string; dotClassName: string }> = {
  open: { label: 'Live', dotClassName: 'bg-ok' },
  connecting: { label: 'Connecting…', dotClassName: 'bg-faint' },
  reconnecting: { label: 'Reconnecting…', dotClassName: 'bg-warn' },
  closed: { label: 'Offline', dotClassName: 'bg-faint' },
}

// Owns the `useJobStream` connection. Kept as its own component (rather than
// called unconditionally in `Job`) so it only mounts/connects once `searchId`
// has resolved — `useJobStream` has no built-in `enabled` flag and opens its
// socket as soon as it's called.
function JobLiveFeed({
  searchId,
  onMessage,
}: {
  searchId: number
  onMessage: (raw: unknown) => void
}) {
  const { state } = useJobStream(searchId, { onMessage })
  const meta = CONNECTION_META[state]
  return (
    <span className="inline-flex items-center gap-1.5 text-xs text-muted" title={`Live feed: ${meta.label}`}>
      <span
        aria-hidden="true"
        className={clsx('inline-block h-1.5 w-1.5 shrink-0 rounded-full', meta.dotClassName)}
      />
      {meta.label}
    </span>
  )
}

export default function Job() {
  const { storeKey = '', jobId = '' } = useParams<{ storeKey: string; jobId: string }>()
  const queryClient = useQueryClient()
  const toast = useToast()
  const [settingsOpen, setSettingsOpen] = useState(false)
  const sentinelRef = useRef<HTMLDivElement>(null)

  const storeJobsQuery = useQuery({
    queryKey: ['storeJobs', storeKey],
    queryFn: () => listJobsForStore(storeKey),
    enabled: Boolean(storeKey),
  })

  const searchId = storeJobsQuery.data?.find((job) => job.job_id === jobId)?.search_id ?? null

  const jobQuery = useQuery({
    queryKey: ['job', searchId],
    queryFn: () => getJob(searchId as number),
    enabled: searchId != null,
  })

  const resultsQuery = useInfiniteQuery({
    queryKey: ['jobResults', searchId],
    queryFn: ({ pageParam }) =>
      getJobResults(searchId as number, { cursor: pageParam, limit: RESULTS_PAGE_LIMIT }),
    initialPageParam: null as string | null,
    getNextPageParam: (lastPage) => lastPage.next_cursor,
    enabled: searchId != null,
  })

  const settingsMutation = useMutation({
    mutationFn: (data: SettingsIn) => updateJobSettings(searchId as number, data),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['job', searchId] })
      void queryClient.invalidateQueries({ queryKey: ['storeJobs', storeKey] })
      setSettingsOpen(false)
      toast({ title: 'Job settings saved', variant: 'success' })
    },
    onError: (error) => {
      toast({
        title: 'Could not save job settings',
        description: apiErrorDetail(error) ?? 'Check your connection and try again.',
        variant: 'error',
      })
    },
  })

  const articles = useMemo(
    () => resultsQuery.data?.pages.flatMap((page) => page.items) ?? [],
    [resultsQuery.data],
  )

  // --- Live feed splice-in -------------------------------------------------
  const [announcement, setAnnouncement] = useState('')
  const pendingArrivalsRef = useRef(0)
  const announcementTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)

  const flushAnnouncement = useCallback(() => {
    const count = pendingArrivalsRef.current
    pendingArrivalsRef.current = 0
    announcementTimerRef.current = null
    if (count > 0) {
      setAnnouncement(count === 1 ? '1 new result' : `${count} new results`)
    }
  }, [])

  const scheduleAnnouncement = useCallback(() => {
    pendingArrivalsRef.current += 1
    if (announcementTimerRef.current == null) {
      announcementTimerRef.current = setTimeout(flushAnnouncement, ANNOUNCEMENT_BATCH_WINDOW_MS)
    }
  }, [flushAnnouncement])

  useEffect(
    () => () => {
      if (announcementTimerRef.current != null) {
        clearTimeout(announcementTimerRef.current)
      }
    },
    [],
  )

  const handleStreamMessage = useCallback(
    (raw: unknown) => {
      if (searchId == null) return
      const normalized = normalizeWsMessage(raw, searchId)
      if (!normalized) return

      let isNewArrival = false
      queryClient.setQueryData<InfiniteData<ArticlesPageOut>>(['jobResults', searchId], (old) => {
        if (!old) return old

        let foundExisting = false
        const pages = old.pages.map((page) => {
          const index = page.items.findIndex((item) => item.article_id === normalized.article_id)
          if (index === -1) return page
          foundExisting = true
          const existing = page.items[index]
          const items = page.items.slice()
          // Keep the existing entry's first_seen_at: a live message only
          // carries one timestamp, which is only correct as a "first seen"
          // moment for a genuinely new row (see normalizeWsMessage's doc
          // comment).
          items[index] = { ...existing, ...normalized, first_seen_at: existing.first_seen_at }
          return { ...page, items }
        })

        if (foundExisting) {
          return { ...old, pages }
        }

        isNewArrival = true
        const [firstPage, ...restPages] = old.pages
        const newFirstPage: ArticlesPageOut = firstPage
          ? { ...firstPage, items: [normalized, ...firstPage.items] }
          : { items: [normalized], next_cursor: null }
        return { ...old, pages: [newFirstPage, ...restPages] }
      })

      if (isNewArrival) {
        scheduleAnnouncement()
      }
    },
    [searchId, queryClient, scheduleAnnouncement],
  )

  // --- Scroll-triggered pagination -----------------------------------------
  const hasNextPage = resultsQuery.hasNextPage
  const isFetchingNextPage = resultsQuery.isFetchingNextPage
  const { fetchNextPage } = resultsQuery

  useEffect(() => {
    const sentinel = sentinelRef.current
    if (!sentinel) return

    const observer = new IntersectionObserver((entries) => {
      if (entries.some((entry) => entry.isIntersecting) && hasNextPage && !isFetchingNextPage) {
        void fetchNextPage()
      }
    })

    observer.observe(sentinel)
    return () => observer.disconnect()
  }, [hasNextPage, isFetchingNextPage, fetchNextPage])

  const isInitialLoading = storeJobsQuery.isLoading || jobQuery.isLoading || resultsQuery.isLoading
  const job = jobQuery.data

  useDocumentTitle(job?.query_text ?? job?.job_id ?? 'Job')

  return (
    <div className="flex flex-col gap-6">
      <header className="flex flex-col gap-2">
        {job ? (
          <>
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h1 className="min-w-0 break-words text-xl font-semibold text-fg">
                {job.query_text ?? job.job_id}
              </h1>
              {job ? (
                <SettingsPanel
                  open={settingsOpen}
                  onOpenChange={setSettingsOpen}
                  scope="job"
                  initial={job}
                  onSubmit={async (data) => {
                    await settingsMutation.mutateAsync(data)
                  }}
                  trigger={
                    <button
                      type="button"
                      className="shrink-0 rounded border border-border-strong px-3 py-1.5 text-sm text-fg hover:bg-surface-2"
                    >
                      Job settings
                    </button>
                  }
                />
              ) : null}
            </div>
            <div className="flex flex-wrap items-center gap-4 text-sm text-muted">
              <StatusIndicator kind="job" status={job.last_status ?? 'unknown'} />
              <span>
                {job.check_times
                  ? `Checks ${formatCheckTimes(job.check_times, job.check_timezone)}`
                  : `Every ${formatScheduleInterval(job.resolved_schedule_interval_seconds)}`}
              </span>
              <span>{job.article_count} articles</span>
              {job.importance ? <span>Importance: {job.importance}</span> : null}
            </div>
          </>
        ) : isInitialLoading ? (
          <LoadingSkeleton variant="text" count={2} />
        ) : null}
      </header>

      <section aria-label="Job results" className="flex flex-col gap-3">
        <LiveRegion message={announcement} />
        {searchId != null ? (
          <div className="flex items-center justify-end">
            <JobLiveFeed searchId={searchId} onMessage={handleStreamMessage} />
          </div>
        ) : null}
        {isInitialLoading ? (
          <LoadingSkeleton
            variant="card"
            count={8}
            className="h-64"
            wrapperClassName="grid grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4"
          />
        ) : articles.length === 0 ? (
          <EmptyState title="No results yet" description="This job hasn't found any articles yet." />
        ) : (
          <>
            <div className="grid grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
              {articles.map((article) => (
                <FeedCard key={article.article_id} article={article} />
              ))}
              {isFetchingNextPage
                ? Array.from({ length: 4 }, (_, index) => (
                    <div
                      key={`next-page-skeleton-${index}`}
                      aria-hidden="true"
                      className="h-64 animate-pulse rounded-lg bg-surface-2 motion-reduce:animate-none"
                    />
                  ))
                : null}
            </div>
            <div ref={sentinelRef} aria-hidden="true" />
            {isFetchingNextPage ? (
              <span role="status" className="sr-only">
                Loading more results…
              </span>
            ) : !hasNextPage ? (
              <p className="self-center text-xs text-faint">You've reached the end</p>
            ) : null}
          </>
        )}
      </section>
    </div>
  )
}
