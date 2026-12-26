import clsx from 'clsx'

/**
 * Status vocabularies used across the app (mirrors the backend contracts):
 *
 * - `kind="job"` — a job/search run's health, from `JobOut.last_status`
 *   (`scraper/api/schemas.py`, `utils/db/schema.py`). Backend values are
 *   `"ok" | "incomplete" | "blocked"`, and the field is nullable, so an
 *   absent/unrecognized value renders as `"unknown"`.
 * - `kind="article"` — the lifecycle status shared by stores, jobs, and
 *   article-in-job records (`shared/articles/status.py: Status` enum):
 *   `"none" | "active" | "on_hold" | "finished"`.
 *
 * Per WCAG 1.4.1 (use of color), status is never color-only: the colored dot
 * is `aria-hidden` and decorative, while the text label is the real
 * accessible content.
 */
export type JobStatus = 'ok' | 'incomplete' | 'blocked' | 'unknown'
export type ArticleStatus = 'none' | 'active' | 'on_hold' | 'finished'

export type StatusIndicatorProps =
  | { kind: 'job'; status: string }
  | { kind: 'article'; status: string }

interface StatusMeta {
  label: string
  dotClassName: string
}

const JOB_STATUS_META: Record<JobStatus, StatusMeta> = {
  ok: { label: 'ok', dotClassName: 'bg-ok' },
  incomplete: { label: 'incomplete', dotClassName: 'bg-warn' },
  blocked: { label: 'blocked', dotClassName: 'bg-danger' },
  unknown: { label: 'unknown', dotClassName: 'bg-faint' },
}

const ARTICLE_STATUS_META: Record<ArticleStatus, StatusMeta> = {
  active: { label: 'active', dotClassName: 'bg-ok' },
  on_hold: { label: 'on hold', dotClassName: 'bg-warn' },
  finished: { label: 'finished', dotClassName: 'bg-faint' },
  none: { label: 'none', dotClassName: 'bg-faint' },
}

function resolveMeta(kind: StatusIndicatorProps['kind'], status: string): StatusMeta {
  if (kind === 'job') {
    return JOB_STATUS_META[status as JobStatus] ?? { label: status, dotClassName: 'bg-faint' }
  }
  return ARTICLE_STATUS_META[status as ArticleStatus] ?? { label: status, dotClassName: 'bg-faint' }
}

export function StatusIndicator({ kind, status }: StatusIndicatorProps) {
  const meta = resolveMeta(kind, status)

  return (
    <span className="inline-flex items-center gap-1.5 text-sm text-fg">
      <span
        aria-hidden="true"
        className={clsx('inline-block h-2 w-2 shrink-0 rounded-full', meta.dotClassName)}
      />
      <span>{meta.label}</span>
    </span>
  )
}
