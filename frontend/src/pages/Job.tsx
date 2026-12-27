import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useParams, useSearchParams } from 'react-router'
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
import type { ArticleSummaryOut, ArticlesPageOut, SettingsIn } from '../api/types'
import { StatusIndicator } from '../components/StatusIndicator'
import { LoadingSkeleton } from '../components/LoadingSkeleton'
import { EmptyState } from '../components/EmptyState'
import { FeedCard } from '../components/FeedCard'
import { LiveRegion } from '../components/LiveRegion'
import { ResultsControls } from '../components/ResultsControls'
import SettingsPanel from '../components/SettingsPanel'
import { useToast } from '../components/Toast'
import { useJobStream, type JobStreamState } from '../hooks/useJobStream'
import { useDocumentTitle } from '../hooks/useDocumentTitle'
import { normalizeWsMessage } from '../lib/normalizeWsMessage'
import { formatCheckTimes } from '../lib/formatCheckTimes'
import { formatScheduleInterval } from '../lib/formatScheduleInterval'
import { retryResults } from '../lib/retryResults'
import { parseResultsView, withResultsView, type ResultsView } from '../lib/resultsView'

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
 * - `['jobResults', searchId, sort, availability]` — the `useInfiniteQuery`
 *   over `ArticlesPageOut` pages, one cache entry per view (no cursor/limit in
 *   the key — TanStack Query's infinite-query cache stores all fetched pages
 *   under this one key as `{ pages, pageParams }`). The view comes from the
 *   `sort` and `availability` URL parameters. In the `recent` order the live
 *   feed splices WebSocket updates into the loaded pages' `items` (new arrivals
 *   go on the first page). Other orders leave the cards where they are, count
 *   the changed products and offer a refresh. They don't refetch on window focus
 *   or reconnect, and their cache is dropped on leaving, so returning to one
 *   loads it afresh. In the `available` view every order removes
 *   the card of a product that became unavailable.
 */

const RESULTS_PAGE_LIMIT = 50

// The statuses the `available` view shows.
const AVAILABLE_STATUSES = ['active', 'on_hold']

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
  // State, not a ref: the sentinel can mount after the results have arrived.
  const [sentinel, setSentinel] = useState<HTMLDivElement | null>(null)
  const controlsRef = useRef<HTMLDivElement>(null)
  const [searchParams, setSearchParams] = useSearchParams()
  const { sort, availability } = parseResultsView(searchParams)

  function changeView(view: ResultsView) {
    setSearchParams(withResultsView(searchParams, view), {
      replace: true,
      preventScrollReset: true,
    })
  }

  // For buttons that disappear once used: keeps focus off the page body.
  function focusControl(selector: string) {
    controlsRef.current?.querySelector<HTMLElement>(selector)?.focus()
  }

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

  const resultsKey = ['jobResults', searchId, sort, availability] as const

  const resultsQuery = useInfiniteQuery({
    queryKey: resultsKey,
    queryFn: ({ pageParam }) =>
      getJobResults(searchId as number, {
        cursor: pageParam,
        limit: RESULTS_PAGE_LIMIT,
        sort,
        availability,
      }),
    initialPageParam: null as string | null,
    getNextPageParam: (lastPage) => lastPage.next_cursor,
    enabled: searchId != null,
    retry: retryResults(queryClient.getDefaultOptions().queries?.retry),
    // Live messages don't move these orders' cards, and only the refresh button
    // should: no refetch on return to the page, and no cached copy to go stale.
    ...(sort !== 'recent' && {
      gcTime: 0,
      refetchOnWindowFocus: false,
      refetchOnReconnect: false,
    }),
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

  // A product can move between pages while they load; its earlier card wins.
  const articles = useMemo(() => {
    const seen = new Set<number>()
    return (resultsQuery.data?.pages.flatMap((page) => page.items) ?? []).filter((article) => {
      if (seen.has(article.article_id)) return false
      seen.add(article.article_id)
      return true
    })
  }, [resultsQuery.data])

  // --- Live feed -------------------------------------------------------------
  const [announcement, setAnnouncement] = useState('')
  const pendingArrivalsRef = useRef(0)
  const updateCountRef = useRef(0)
  const announcementTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)

  // Products changed since this view loaded, for the orders that don't apply changes.
  const viewId = `${searchId}/${sort}/${availability}`
  const [updates, setUpdates] = useState({ viewId, ids: new Set<number>() })
  const updateCount = updates.viewId === viewId ? updates.ids.size : 0

  function clearUpdates() {
    setUpdates({ viewId, ids: new Set() })
    setAnnouncement('')
  }

  if (updates.viewId !== viewId) clearUpdates()

  const flushAnnouncement = useCallback(() => {
    const arrivals = pendingArrivalsRef.current
    const changed = updateCountRef.current
    pendingArrivalsRef.current = 0
    announcementTimerRef.current = null
    if (changed > 0) {
      setAnnouncement(changed === 1 ? '1 update available' : `${changed} updates available`)
    } else if (arrivals > 0) {
      setAnnouncement(arrivals === 1 ? '1 new result' : `${arrivals} new results`)
    }
  }, [])

  const scheduleAnnouncement = useCallback(() => {
    if (announcementTimerRef.current == null) {
      announcementTimerRef.current = setTimeout(flushAnnouncement, ANNOUNCEMENT_BATCH_WINDOW_MS)
    }
  }, [flushAnnouncement])

  // Arrivals still waiting to be announced belong to the view they arrived in.
  useEffect(() => {
    pendingArrivalsRef.current = 0
  }, [viewId])

  useEffect(() => {
    updateCountRef.current = updateCount
    if (updateCount > 0) scheduleAnnouncement()
  }, [updateCount, scheduleAnnouncement])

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
      const message = normalizeWsMessage(raw, searchId)
      if (!message) return

      const key = ['jobResults', searchId, sort, availability]
      const query = queryClient
        .getQueryCache()
        .find<InfiniteData<ArticlesPageOut>>({ queryKey: key })
      const data = query?.state.data
      const isSame = (item: ArticleSummaryOut) => item.article_id === message.article_id
      const isListed = data?.pages.some((page) => page.items.some(isSame)) ?? false
      const isGone =
        availability === 'available' && !AVAILABLE_STATUSES.includes(message.search_status)
      if (isGone && !isListed) return

      if (sort !== 'recent') {
        setUpdates((old) =>
          old.viewId !== viewId || old.ids.has(message.article_id)
            ? old
            : { viewId, ids: new Set(old.ids).add(message.article_id) },
        )
        if (!isGone) return
      }
      if (!query || !data) return

      let pages: ArticlesPageOut[]
      if (isGone) {
        pages = data.pages.map((page) => ({
          ...page,
          items: page.items.filter((item) => !isSame(item)),
        }))
      } else if (isListed) {
        pages = data.pages.map((page) => ({
          ...page,
          // Keep the existing entry's first_seen_at: a live message only
          // carries one timestamp, which is only correct as a "first seen"
          // moment for a genuinely new row (see normalizeWsMessage's doc
          // comment).
          items: page.items.map((item) =>
            isSame(item) ? { ...item, ...message, first_seen_at: item.first_seen_at } : item,
          ),
        }))
      } else {
        const [firstPage, ...restPages] = data.pages
        const newFirstPage: ArticlesPageOut = firstPage
          ? { ...firstPage, items: [message, ...firstPage.items] }
          : { items: [message], next_cursor: null }
        pages = [newFirstPage, ...restPages]
        pendingArrivalsRef.current += 1
        scheduleAnnouncement()
      }

      // `setQueryData` marks the query as successful, which would forget a
      // failed request and let scrolling load more again.
      if (query.state.status === 'error') query.setState({ data: { ...data, pages } })
      else queryClient.setQueryData(key, { ...data, pages })
    },
    [searchId, sort, availability, viewId, queryClient, scheduleAnnouncement],
  )

  // Starts this view again from its first page.
  function reload() {
    focusControl('select')
    clearUpdates()
    pendingArrivalsRef.current = 0
    void queryClient.resetQueries({ queryKey: resultsKey })
  }

  // --- Scroll-triggered pagination -----------------------------------------
  const hasNextPage = resultsQuery.hasNextPage
  const isFetchingNextPage = resultsQuery.isFetchingNextPage
  const { fetchNextPage, isFetching, isError, isFetchNextPageError } = resultsQuery

  useEffect(() => {
    if (!sentinel) return

    const observer = new IntersectionObserver((entries) => {
      // After a failed request, scrolling waits for Retry or a successful refetch.
      // Loading more during a refetch would cancel it.
      const canLoad = hasNextPage && !isFetching && !isError
      if (entries.some((entry) => entry.isIntersecting) && canLoad) {
        void fetchNextPage()
      }
    })

    observer.observe(sentinel)
    return () => observer.disconnect()
  }, [sentinel, hasNextPage, isFetching, isError, fetchNextPage])

  const isInitialLoading = storeJobsQuery.isLoading || jobQuery.isLoading || resultsQuery.isLoading
  const job = jobQuery.data

  useDocumentTitle(job?.query_text ?? job?.job_id ?? 'Job')

  // Hidden while fetching: a refetch forgets which request failed, so the error
  // would move from below the cards to above them.
  const resultsError = resultsQuery.isError && !isFetching ? (
    <EmptyState
      title="Couldn't load results"
      description="Something went wrong fetching the results."
      action={
        <button
          type="button"
          onClick={reload}
          className="rounded border border-border-strong px-3 py-1.5 text-sm text-fg hover:bg-surface-2"
        >
          Retry
        </button>
      }
    />
  ) : null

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
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div ref={controlsRef}>
            <ResultsControls view={{ sort, availability }} onChange={changeView} />
          </div>
          {searchId != null ? (
            <JobLiveFeed searchId={searchId} onMessage={handleStreamMessage} />
          ) : null}
        </div>
        {updateCount > 0 ? (
          <button
            type="button"
            onClick={reload}
            className="min-h-11 self-center rounded border border-border-strong px-3 py-1.5 text-sm text-fg hover:bg-surface-2 sm:min-h-8"
          >
            {updateCount === 1 ? '1 update' : `${updateCount} updates`}, refresh
          </button>
        ) : null}
        {/* A failed refresh is reported above the cards it left out of date. */}
        {!isFetchNextPageError && articles.length > 0 ? resultsError : null}
        {isInitialLoading ? (
          <LoadingSkeleton
            variant="card"
            count={8}
            className="h-64"
            wrapperClassName="grid grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4"
          />
        ) : articles.length === 0 && (resultsError || !hasNextPage) ? (
          // Live removals can empty the loaded pages while more remain; the
          // branch below keeps the sentinel so that they load.
          (resultsError ??
          (availability === 'available' && searchId != null ? (
            <EmptyState
              title="No available products"
              action={
                <button
                  type="button"
                  onClick={() => {
                    focusControl('[aria-pressed="false"]')
                    changeView({ sort, availability: 'all' })
                  }}
                  className="rounded border border-border-strong px-3 py-1.5 text-sm text-fg hover:bg-surface-2"
                >
                  Show all
                </button>
              }
            />
          ) : (
            <EmptyState title="No results yet" description="This job hasn't found any articles yet." />
          )))
        ) : (
          <>
            <div className="grid grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
              {articles.map((article) => (
                <FeedCard
                  key={article.article_id}
                  article={article}
                  // Other orders surface old products, whose store pages aren't worth fetching.
                  cachedPreviewOnly={sort !== 'recent'}
                />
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
            {isFetchNextPageError ? resultsError : null}
            <div ref={setSentinel} aria-hidden="true" />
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
