import { useState } from 'react'
import { Link } from 'react-router'
import clsx from 'clsx'
import { usePreviewImage } from '../hooks/usePreviewImage'
import { StatusIndicator } from './StatusIndicator'
import type { ArticleSummaryOut } from '../api/types'

export interface FeedCardProps {
  article: ArticleSummaryOut
}

const CURRENCY_FORMATTER = new Intl.NumberFormat('en-US', {
  style: 'currency',
  currency: 'USD',
})

function formatPrice(value: number): string {
  return CURRENCY_FORMATTER.format(value)
}

/** A simple "photo" glyph with a diagonal slash through it, used by the no-preview
 * fallback. Purely decorative (the adjacent "No preview" text is the accessible label). */
function SlashedPhotoIcon() {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 24 24"
      width="28"
      height="28"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <rect x="3" y="5" width="18" height="14" rx="2" />
      <circle cx="9" cy="10.5" r="1.75" />
      <path d="M3 16.5l5-5 4 4 3-3 6 6" />
      <line x1="3" y1="21" x2="21" y2="3" />
    </svg>
  )
}

/** A simple arrow pointing up-right, used to mark the small external "Open
 * product" link. Purely decorative (the adjacent "Open product" text is the
 * accessible label), in the same minimal stroke style as `SlashedPhotoIcon`. */
function ExternalLinkIcon() {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 24 24"
      width="14"
      height="14"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d="M7 17L17 7" />
      <path d="M8 7h9v9" />
    </svg>
  )
}

/** Distinct "no preview available" placeholder: a dashed-border inset box with a
 * slashed-photo icon and a visible text label, intentionally not styled like the
 * loading skeleton so the two states are never visually confused. */
function NoPreviewFallback() {
  return (
    <div
      className={clsx(
        'flex aspect-video w-full flex-col items-center justify-center gap-1.5 rounded-md',
        'border-2 border-dashed border-border-strong bg-surface-2 text-faint',
      )}
    >
      <SlashedPhotoIcon />
      <span className="text-xs font-medium">No preview</span>
    </div>
  )
}

export function FeedCard({ article }: FeedCardProps) {
  const { imageUrl, isLoading, isError } = usePreviewImage(article.article_id)
  const [imgFailed, setImgFailed] = useState(false)

  const showFallback = isError || !imageUrl || imgFailed

  const hasPriceDrop =
    article.previous_price != null && article.percent_change != null

  const articlePath = `/articles/${article.article_id}`

  return (
    <article className="flex flex-col overflow-hidden rounded-lg border border-border bg-surface transition-colors hover:border-border-strong">
      <Link to={articlePath} aria-label={`View details for ${article.title}`}>
        {isLoading ? (
          <div
            role="status"
            aria-label="Loading preview"
            className="aspect-video w-full animate-pulse motion-reduce:animate-none bg-surface-2"
          />
        ) : showFallback ? (
          <NoPreviewFallback />
        ) : (
          <img
            src={imageUrl}
            alt=""
            className="aspect-video w-full object-cover"
            onError={() => setImgFailed(true)}
          />
        )}
      </Link>

      <div className="flex flex-col gap-2 p-4">
        <h3 className="line-clamp-2 text-base font-medium text-fg">
          <Link to={articlePath}>{article.title}</Link>
        </h3>

        {hasPriceDrop ? (
          <p className="flex items-baseline gap-2 text-base">
            <span className="text-faint line-through">{formatPrice(article.previous_price as number)}</span>
            <span className="font-semibold text-fg">{formatPrice(article.price)}</span>
            <span className="text-danger">
              {(article.percent_change as number) > 0 ? '+' : ''}
              {article.percent_change}%
            </span>
          </p>
        ) : (
          <p className="text-base font-semibold text-fg">{formatPrice(article.price)}</p>
        )}

        <StatusIndicator kind="article" status={article.search_status} />

        <a
          href={article.url}
          target="_blank"
          rel="noreferrer"
          className="inline-flex items-center gap-1 self-start text-sm text-muted hover:underline"
        >
          Open product
          <ExternalLinkIcon />
        </a>
      </div>
    </article>
  )
}
