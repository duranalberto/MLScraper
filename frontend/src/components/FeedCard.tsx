import { useState } from 'react'
import { Link } from 'react-router'
import clsx from 'clsx'
import { usePreviewImage } from '../hooks/usePreviewImage'
import { formatPrice } from '../lib/formatPrice'
import { Sparkline } from './Sparkline'
import { StatusIndicator } from './StatusIndicator'
import type { ArticleSummaryOut } from '../api/types'

export interface FeedCardProps {
  article: ArticleSummaryOut
  /** Show only previews already stored on the server; never makes the server contact a store. */
  cachedPreviewOnly?: boolean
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

export function FeedCard({ article, cachedPreviewOnly = false }: FeedCardProps) {
  const { imageUrl, isLoading, isError } = usePreviewImage(article.article_id, {
    cachedOnly: cachedPreviewOnly,
  })
  // Remembers which URL failed, so a different one gets its own try.
  const [failedUrl, setFailedUrl] = useState<string>()

  const showFallback = isError || !imageUrl || imageUrl === failedUrl

  const hasPriceChange =
    article.previous_price != null && article.percent_change != null
  // Derive direction from actual prices so an unsigned positive `percent_change`
  // from an upstream payload still renders as a drop when price < previous_price.
  // A price *increase* is bad for the shopper (danger/red); a decrease is
  // good (ok/green); zero change is neutral (muted). The textual "+"/"-" prefix
  // carries this non-color-only per WCAG 1.4.1.
  const isPriceIncrease = hasPriceChange && article.price > (article.previous_price as number)
  const isPriceDecrease = hasPriceChange && article.price < (article.previous_price as number)
  const absPercentChange = hasPriceChange ? Math.abs(article.percent_change as number) : 0
  const percentChangeClassName = isPriceIncrease
    ? 'text-danger'
    : isPriceDecrease
      ? 'text-ok'
      : 'text-muted'
  const percentChangePrefix = isPriceIncrease ? '+' : isPriceDecrease ? '-' : ''

  const articlePath = `/articles/${article.article_id}`

  return (
    <article className="flex flex-col overflow-hidden rounded-lg border border-border bg-surface">
      <Link
        to={articlePath}
        aria-label={`View details for ${article.title}`}
        className="block transition-opacity hover:opacity-90"
      >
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
            onError={() => setFailedUrl(imageUrl)}
          />
        )}
      </Link>

      <div className="flex flex-1 flex-col gap-2 p-4">
        <h3 className="line-clamp-2 text-base font-medium text-fg">
          <Link to={articlePath} className="hover:underline">
            {article.title}
          </Link>
        </h3>

        <div className="flex flex-wrap items-end justify-between gap-x-3 gap-y-2">
          {hasPriceChange ? (
            <p className="flex flex-wrap items-baseline gap-x-2 gap-y-1 text-base">
              <span className="text-faint line-through">{formatPrice(article.previous_price as number)}</span>
              <span className="font-semibold text-fg">{formatPrice(article.price)}</span>
              <span className={percentChangeClassName}>
                {percentChangePrefix}
                {absPercentChange}%
              </span>
            </p>
          ) : (
            <p className="text-base font-semibold text-fg">{formatPrice(article.price)}</p>
          )}
          <Sparkline prices={article.price_trend} />
        </div>

        <StatusIndicator kind="article" status={article.search_status} />

        <a
          href={article.url}
          target="_blank"
          rel="noreferrer"
          className="mt-auto inline-flex items-center gap-1 self-start rounded-md border border-border-strong px-3 py-1.5 text-xs font-medium text-fg hover:bg-surface-2"
        >
          Open product
          <ExternalLinkIcon />
        </a>
      </div>
    </article>
  )
}
