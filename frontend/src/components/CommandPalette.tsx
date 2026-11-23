import { useEffect, useState } from 'react'
import { Command } from 'cmdk'
import { useNavigate } from 'react-router'
import { useCommandPalette } from './commandPaletteContext'
import { KNOWN_STORES } from './stores'
import { listJobsForStore } from '../api/jobs'
import type { JobOut } from '../api/types'

interface JobEntry extends JobOut {
  storeKey: string
  storeDisplayName: string
}

/** Combined label for a job row: "<store> — <query text or job id>". */
function jobLabel(job: JobEntry): string {
  return `${job.storeDisplayName} — ${job.query_text ?? job.job_id}`
}

/**
 * The command palette itself. Mounted once (see `Shell.tsx`); its open state
 * comes from `CommandPaletteProvider` so both trigger buttons and the
 * ⌘K/Ctrl+K shortcut control the same instance.
 *
 * Indexes the 4 known stores (static) plus every job across them, fetched
 * lazily (in parallel) the first time the palette is opened. Article search
 * is out of scope: there is no backend search endpoint for articles yet.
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
  const [wasOpen, setWasOpen] = useState(isOpen)
  if (wasOpen !== isOpen) {
    setWasOpen(isOpen)
    if (!isOpen) {
      setLoadedForOpen(false)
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

  return (
    <Command.Dialog
      open={isOpen}
      onOpenChange={setOpen}
      label="Command palette"
      className="fixed left-1/2 top-12 z-50 flex max-h-[calc(100dvh-6rem)] w-[calc(100%-2rem)] max-w-lg -translate-x-1/2 flex-col overflow-hidden rounded-lg border border-border bg-surface shadow-xl sm:top-24"
      overlayClassName="fixed inset-0 z-50 bg-black/50"
    >
      <Command.Input
        placeholder="Search stores and jobs..."
        className="w-full border-b border-border bg-transparent px-4 py-3 text-sm text-fg outline-none placeholder:text-muted"
      />
      <Command.List className="max-h-[min(20rem,calc(100dvh-10rem))] overflow-y-auto p-2">
        <Command.Empty className="px-2 py-4 text-center text-sm text-muted">
          No results found.
        </Command.Empty>

        {isLoading && (
          <Command.Loading className="px-2 py-1 text-xs text-muted">
            Loading jobs…
          </Command.Loading>
        )}
        {error && <div className="px-2 py-1 text-xs text-danger">{error}</div>}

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
      </Command.List>
    </Command.Dialog>
  )
}
