import { useEffect, useState } from 'react'
import { Command, defaultFilter } from 'cmdk'
import { useNavigate } from 'react-router'
import { useCommandPalette } from './commandPaletteContext'
import { KNOWN_STORES } from './stores'
import { useArticleSearch } from '../hooks/useArticleSearch'
import { formatDate } from '../lib/formatDate'
import { formatPrice } from '../lib/formatPrice'
import { validDate } from '../lib/priceSeries'
import { listJobsForStore } from '../api/jobs'
import type { ArticleSearchOut, JobOut } from '../api/types'

interface JobEntry extends JobOut {
  storeKey: string
  storeDisplayName: string
}

/** Combined label for a job row: "<store> — <query text or job id>". */
function jobLabel(job: JobEntry): string {
  return `${job.storeDisplayName} — ${job.query_text ?? job.job_id}`
}

const PRODUCT_VALUE_PREFIX = 'product:'

/** The score of a match that cmdk would miss; still above any product. */
const WORD_MATCH_SCORE = 1e-9

/** Lower case without accents, so "catalogo" finds "Catálogo". */
function fold(text: string): string {
  return text.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase()
}

/** Drops spaces and dashes, so "mercado-libre" finds "Mercado Libre". */
function squash(text: string): string {
  return text.replace(/[\s\p{Pd}]/gu, '')
}

/**
 * Decides what the palette shows and how it ranks it.
 *
 * Products always match: the server already matched them. Their score is the
 * smallest positive one, so they never outrank a store or a job. A store or a
 * job matches when its name holds every typed word, in any order, ignoring
 * spaces and dashes; cmdk's own filter alone would also match letters scattered
 * across a name. Text with no words (blank, or only dashes) keeps them all.
 */
function paletteFilter(value: string, search: string): number {
  if (value.startsWith(PRODUCT_VALUE_PREFIX)) return Number.MIN_VALUE
  const words = fold(search).split(/\s+/).map(squash).filter(Boolean)
  // Equal scores keep the items in their own order.
  if (words.length === 0) return 1
  const name = squash(fold(value))
  if (!words.every((word) => name.includes(word))) return 0
  // A space typed after a word would otherwise lower the rank of the best match.
  return defaultFilter(value, search.trim()) || WORD_MATCH_SCORE
}

/** One product row; a product that is no longer current shows its age. */
function ProductRow({ product }: { product: ArticleSearchOut }) {
  const storeName =
    KNOWN_STORES.find((store) => store.storeKey === product.provider)?.displayName ??
    product.provider
  const seenAt = validDate(product.last_seen_at)

  return (
    // The `{' '}`s keep the words apart in the option's accessible name.
    <span className="flex items-start justify-between gap-3">
      <span className="min-w-0">
        <span className="line-clamp-2 break-words">{product.title}</span>{' '}
        {/* A wrapping row: a note moved to its own line lines up with the store. */}
        <span className="flex flex-wrap gap-x-2 text-xs text-muted">
          <span>{storeName}</span>
          {product.is_current ? null : (
            <>
              {' '}
              <span className="whitespace-nowrap">
                {seenAt === null ? 'No longer tracked' : `Last seen ${formatDate(seenAt)}`}
              </span>
            </>
          )}
        </span>
      </span>{' '}
      <span className="shrink-0">{formatPrice(product.price)}</span>
    </span>
  )
}

/**
 * The command palette itself. Mounted once (see `Shell.tsx`); its open state
 * comes from `CommandPaletteProvider` so both trigger buttons and the
 * ⌘K/Ctrl+K shortcut control the same instance.
 *
 * Indexes the 4 known stores (static) plus every job across them, fetched
 * lazily (in parallel) the first time the palette is opened. Saved products
 * are searched on the server as the user types.
 */
export default function CommandPalette() {
  const { isOpen, close, setOpen } = useCommandPalette()
  const navigate = useNavigate()
  const [jobs, setJobs] = useState<JobEntry[]>([])
  const [error, setError] = useState<string | null>(null)
  // Whether a fetch has completed for the current "open" session. Reset via
  // the "adjust state during render" pattern below rather than calling
  // setState synchronously inside an effect.
  const [loadedForOpen, setLoadedForOpen] = useState(false)
  const [text, setText] = useState('')
  const { products, isSearching, isError: isSearchError } = useArticleSearch(text)
  const [wasOpen, setWasOpen] = useState(isOpen)
  if (wasOpen !== isOpen) {
    setWasOpen(isOpen)
    if (!isOpen) {
      setLoadedForOpen(false)
      setText('')
    }
  }
  const isLoading = isOpen && !loadedForOpen

  useEffect(() => {
    if (!isOpen || loadedForOpen) return
    let cancelled = false

    Promise.allSettled(
      KNOWN_STORES.map((store) =>
        listJobsForStore(store.storeKey).then((storeJobs) =>
          storeJobs.map((job): JobEntry => ({
            ...job,
            storeKey: store.storeKey,
            storeDisplayName: store.displayName,
          })),
        ),
      ),
    ).then((results) => {
      if (cancelled) return
      const succeeded: JobEntry[] = []
      let anyFailed = false
      for (const result of results) {
        if (result.status === 'fulfilled') {
          succeeded.push(...result.value)
        } else {
          anyFailed = true
        }
      }
      setJobs(succeeded)
      setError(anyFailed ? 'Some jobs could not be loaded.' : null)
      setLoadedForOpen(true)
    })

    return () => {
      cancelled = true
    }
  }, [isOpen, loadedForOpen])

  function handleSelectStore(storeKey: string) {
    close()
    navigate(`/stores/${storeKey}`)
  }

  function handleSelectJob(job: JobEntry) {
    close()
    navigate(`/stores/${job.storeKey}/jobs/${job.job_id}`)
  }

  function handleSelectProduct(articleId: number) {
    close()
    navigate(`/articles/${articleId}`)
  }

  return (
    <Command.Dialog
      open={isOpen}
      onOpenChange={setOpen}
      label="Command palette"
      filter={paletteFilter}
      className="fixed left-1/2 top-12 z-50 flex max-h-[calc(100dvh-6rem)] w-[calc(100%-2rem)] max-w-lg -translate-x-1/2 flex-col overflow-hidden rounded-lg border border-border bg-surface shadow-xl sm:top-24"
      overlayClassName="fixed inset-0 z-50 bg-black/50"
    >
      <Command.Input
        value={text}
        onValueChange={setText}
        maxLength={100}
        placeholder="Search stores, jobs and products..."
        className="w-full border-b border-border bg-transparent px-4 py-3 text-sm text-fg outline-none placeholder:text-muted"
      />
      {/* Status lines stay outside the list: a listbox may hold only options and groups. */}
      {/* An unfinished or failed search can't say that nothing matches. */}
      {!isSearching && !isSearchError && (
        <Command.Empty className="px-4 py-6 text-center text-sm text-muted">
          No results found.
        </Command.Empty>
      )}
      {isLoading && (
        <Command.Loading label="Loading jobs" className="px-4 py-2 text-xs text-muted">
          Loading jobs…
        </Command.Loading>
      )}
      {error && <div className="px-4 py-2 text-xs text-danger">{error}</div>}
      {isSearching && (
        <Command.Loading label="Searching products" className="px-4 py-2 text-xs text-muted">
          Searching products…
        </Command.Loading>
      )}
      {isSearchError && (
        <div role="alert" className="px-4 py-2 text-xs text-danger">
          Couldn't search products.
        </div>
      )}
      {/* With nothing to show, the list drops its padding so no empty box is left. */}
      <Command.List className="max-h-[min(20rem,calc(100dvh-10rem))] overflow-y-auto p-2 [&:not(:has([cmdk-item]))]:p-0">
        <Command.Group heading="Stores">
          {KNOWN_STORES.map((store) => (
            <Command.Item
              key={store.storeKey}
              value={store.displayName}
              onSelect={() => handleSelectStore(store.storeKey)}
              className="cursor-pointer rounded-md px-2 py-1.5 text-sm text-fg data-[selected=true]:bg-surface-2"
            >
              {store.displayName}
            </Command.Item>
          ))}
        </Command.Group>

        <Command.Group heading="Jobs">
          {jobs.map((job) => (
            <Command.Item
              key={`${job.storeKey}-${job.search_id}`}
              value={jobLabel(job)}
              onSelect={() => handleSelectJob(job)}
              className="cursor-pointer rounded-md px-2 py-1.5 text-sm text-fg data-[selected=true]:bg-surface-2"
            >
              {jobLabel(job)}
            </Command.Item>
          ))}
        </Command.Group>

        {products.length > 0 && (
          <Command.Group heading="Products">
            {products.map((product) => (
              <Command.Item
                key={product.article_id}
                value={`${PRODUCT_VALUE_PREFIX}${product.article_id}`}
                onSelect={() => handleSelectProduct(product.article_id)}
                className="cursor-pointer rounded-md px-2 py-1.5 text-sm text-fg data-[selected=true]:bg-surface-2"
              >
                <ProductRow product={product} />
              </Command.Item>
            ))}
          </Command.Group>
        )}
      </Command.List>
    </Command.Dialog>
  )
}
