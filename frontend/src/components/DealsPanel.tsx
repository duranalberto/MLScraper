import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router'
import { listDeals, type DealKind } from '../api/deals'
import type { DealOut } from '../api/types'
import { formatDate } from '../lib/formatDate'
import { formatPrice } from '../lib/formatPrice'
import { validDate } from '../lib/priceSeries'
import { EmptyState } from './EmptyState'
import { LoadingSkeleton } from './LoadingSkeleton'
import { KNOWN_STORES } from './stores'

const VIEWS: Record<
  DealKind,
  { label: string; summary: string; empty: string; percentText: string }
> = {
  drops: {
    label: 'Biggest drops',
    summary: 'Price drops in the last 7 days',
    empty: 'No price drops of 5% or more in the last 7 days',
    percentText: 'off',
  },
  lowest: {
    label: 'Lowest prices',
    summary: 'Products at their lowest recorded price',
    empty: 'No products at their lowest price',
    percentText: 'below its highest',
  },
}

/** A product unseen for longer than this is dated on its row. */
const STALE_AFTER_MS = 2 * 86_400_000

/** One deal; `now` (epoch ms) decides whether its last sighting is old. */
function DealRow({
  deal,
  percentText,
  now,
}: {
  deal: DealOut
  percentText: string
  now: number
}) {
  const storeName =
    KNOWN_STORES.find((store) => store.storeKey === deal.provider)?.displayName ?? deal.provider
  const seenAt = validDate(deal.last_seen_at)
  const staleAt = seenAt !== null && now - seenAt > STALE_AFTER_MS ? seenAt : null

  return (
    <li>
      {/* The `{' '}`s keep the words apart in the link's accessible name. */}
      <Link
        to={`/articles/${deal.article_id}`}
        className="flex flex-col gap-2 px-4 py-3 hover:bg-surface-2 sm:flex-row sm:items-center sm:justify-between sm:gap-4"
      >
        <span className="min-w-0">
          <span className="line-clamp-2 break-words text-sm font-medium text-fg">{deal.title}</span>{' '}
          <span className="block text-sm text-muted">
            {storeName}
            {staleAt !== null ? (
              <>
                {' '}
                <span className="ml-2">Last seen {formatDate(staleAt)}</span>
              </>
            ) : null}
          </span>
        </span>{' '}
        <span className="flex shrink-0 flex-wrap items-baseline gap-x-3 text-sm">
          <span className="text-faint line-through">
            <span className="sr-only">was</span> {formatPrice(deal.old_price)}
          </span>{' '}
          <span className="font-medium text-fg">{formatPrice(deal.price)}</span>{' '}
          <span className="text-muted">
            {deal.percent_below.toFixed(1)}% {percentText}
          </span>
        </span>
      </Link>
    </li>
  )
}

/** Home page list of price drops or lowest prices. */
export function DealsPanel() {
  const [kind, setKind] = useState<DealKind>('drops')
  const {
    data: deals,
    dataUpdatedAt,
    isPending,
    isError,
    refetch,
  } = useQuery({
    queryKey: ['deals', kind],
    queryFn: () => listDeals(kind),
  })
  const view = VIEWS[kind]

  return (
    <section aria-labelledby="deals-heading">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id="deals-heading" className="text-lg font-semibold text-fg">
          Deals
        </h2>
        <div role="group" aria-label="Deals to show" className="flex gap-2">
          {(Object.keys(VIEWS) as DealKind[]).map((value) => (
            <button
              key={value}
              type="button"
              aria-pressed={kind === value}
              onClick={() => setKind(value)}
              className={`min-h-11 rounded-md border px-3 py-1 text-sm sm:min-h-8 ${
                kind === value ? 'border-accent text-fg' : 'border-border text-muted'
              }`}
            >
              {VIEWS[value].label}
            </button>
          ))}
        </div>
      </div>
      <p className="mt-2 text-sm text-muted">{view.summary}</p>

      <div className="mt-3">
        {isPending ? (
          <LoadingSkeleton variant="row" count={3} className="h-16" />
        ) : isError && !deals?.length ? (
          <EmptyState
            title="Couldn't load deals"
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
        ) : deals.length === 0 ? (
          <EmptyState title={view.empty} />
        ) : (
          <ul className="divide-y divide-border overflow-hidden rounded-lg border border-border bg-surface">
            {deals.map((deal) => (
              <DealRow
                key={deal.article_id}
                deal={deal}
                percentText={view.percentText}
                now={dataUpdatedAt}
              />
            ))}
          </ul>
        )}
      </div>
    </section>
  )
}
