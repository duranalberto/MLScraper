import { useParams, Link } from 'react-router'
import { useQuery } from '@tanstack/react-query'
import { getArticle } from '../api/articles'
import type { ArticleAppearsInOut, ArticleHistoryEntryOut } from '../api/types'
import { EmptyState } from '../components/EmptyState'
import { LoadingSkeleton } from '../components/LoadingSkeleton'
import { StatusIndicator } from '../components/StatusIndicator'
import { PreviewImage } from '../components/PreviewImage'
import { useDocumentTitle } from '../hooks/useDocumentTitle'

/**
 * Article detail page.
 *
 * ## `appears_in[].provider` vs. store key
 *
 * `ArticleAppearsInOut.provider` (and `ArticleDetailOut.provider`) are the
 * *same* canonical short store key used everywhere else in this app
 * (`KNOWN_STORES[].storeKey`, the `:storeKey` route param): confirmed by
 * reading `utils/db/schema.py`, where the backing `provider` columns on both the
 * `articles` and `searches` tables are explicitly commented
 * `"Store key: az, lv, ml, ph"`, and `scraper/api/routers/articles.py`
 * passes `row["provider"]` straight through with no translation. So
 * `appears_in` entries link to their job page as
 * `/stores/${provider}/jobs/${job_id}` directly, with no store-key lookup
 * needed.
 *
 * ## `appears_in[].search_status` vocabulary
 *
 * This is the per-search article *lifecycle* status (`active` | `on_hold` |
 * `finished`), not job health: the backing `search_articles.status` column
 * (`utils/db/schema.py`) is commented `"Per-search status: active | on_hold |
 * finished"`, and `ArticleSummaryOut.search_status` (the same field name,
 * same join) is already rendered by `FeedCard.tsx` with
 * `StatusIndicator kind="article"`. So each row below also uses
 * `kind="article"`, matching `FeedCard`.
 */

const CURRENCY_FORMATTER = new Intl.NumberFormat('en-US', {
  style: 'currency',
  currency: 'USD',
})

function formatPrice(value: number): string {
  return CURRENCY_FORMATTER.format(value)
}

function formatDate(value: string): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString()
}

function articleQueryKey(articleId: number | null) {
  return ['article', articleId] as const
}

function HistoryRow({ entry }: { entry: ArticleHistoryEntryOut }) {
  const hasTitle = entry.title != null
  const hasPrice = entry.price != null

  return (
    <li className="flex flex-col gap-0.5 border-b border-border px-4 py-3 text-sm last:border-b-0">
      <span className="text-xs text-muted">{formatDate(entry.recorded_at)}</span>
      {hasPrice ? (
        <span className="text-fg">Price: {formatPrice(entry.price as number)}</span>
      ) : null}
      {hasTitle ? <span className="text-fg">Title: {entry.title}</span> : null}
      {!hasPrice && !hasTitle ? <span className="text-faint">No change recorded</span> : null}
    </li>
  )
}

function AppearsInRow({ entry }: { entry: ArticleAppearsInOut }) {
  return (
    <li className="flex items-center justify-between gap-4 border-b border-border px-4 py-3 text-sm last:border-b-0">
      <Link
        to={`/stores/${encodeURIComponent(entry.provider)}/jobs/${encodeURIComponent(entry.job_id)}`}
        className="truncate text-fg hover:underline"
      >
        {entry.provider} &middot; {entry.query_text ?? entry.job_id}
      </Link>
      <StatusIndicator kind="article" status={entry.search_status} />
    </li>
  )
}

export default function Article() {
  const { articleId: articleIdParam } = useParams<{ articleId: string }>()
  const articleId = articleIdParam ? Number(articleIdParam) : null
  const isValidId = articleId != null && !Number.isNaN(articleId)

  const articleQuery = useQuery({
    queryKey: articleQueryKey(articleId),
    queryFn: () => getArticle(articleId as number),
    enabled: isValidId,
  })

  useDocumentTitle(articleQuery.data?.title ?? 'Article')

  if (!isValidId) {
    return <EmptyState title="Invalid article" description="This article link isn't valid." />
  }

  if (articleQuery.isLoading) {
    return (
      <div className="flex flex-col gap-4">
        <LoadingSkeleton variant="card" count={1} className="h-64" />
        <LoadingSkeleton variant="row" count={4} />
      </div>
    )
  }

  if (articleQuery.isError || !articleQuery.data) {
    return (
      <EmptyState
        title="Couldn't load this article"
        description="Something went wrong fetching the article details."
        action={
          <button
            type="button"
            onClick={() => void articleQuery.refetch()}
            className="rounded border border-border-strong px-3 py-1.5 text-sm text-fg hover:bg-surface-2"
          >
            Retry
          </button>
        }
      />
    )
  }

  const article = articleQuery.data

  return (
    <div className="flex flex-col gap-6">
      <div className="max-w-md">
        <PreviewImage articleId={article.article_id} alt={article.title} aspectClassName="aspect-[4/3]" />
      </div>

      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0 flex-1">
          <h1 className="text-xl font-semibold text-fg">{article.title}</h1>
          <a
            href={article.url}
            target="_blank"
            rel="noreferrer"
            className="break-all text-sm text-muted hover:underline"
          >
            {article.url}
          </a>
        </div>
        <span className="shrink-0">
          <StatusIndicator kind="article" status={article.status} />
        </span>
      </div>

      <dl className="grid grid-cols-2 gap-4 rounded-md border border-border p-4 sm:grid-cols-4">
        <div className="flex flex-col gap-1">
          <dt className="text-xs text-faint">Current price</dt>
          <dd className="text-sm font-semibold text-fg">{formatPrice(article.price)}</dd>
        </div>
        <div className="flex flex-col gap-1">
          <dt className="text-xs text-faint">Initial price</dt>
          <dd className="text-sm font-semibold text-fg">{formatPrice(article.initial_price)}</dd>
        </div>
        <div className="flex flex-col gap-1">
          <dt className="text-xs text-faint">Lowest price</dt>
          <dd className="text-sm font-semibold text-fg">
            {formatPrice(article.lowest_price)}
            {article.lowest_price_at ? (
              <span className="mt-0.5 block text-xs font-normal text-muted">
                ({formatDate(article.lowest_price_at)})
              </span>
            ) : null}
          </dd>
        </div>
        <div className="flex flex-col gap-1">
          <dt className="text-xs text-faint">Highest price</dt>
          <dd className="text-sm font-semibold text-fg">
            {formatPrice(article.highest_price)}
            {article.highest_price_at ? (
              <span className="mt-0.5 block text-xs font-normal text-muted">
                ({formatDate(article.highest_price_at)})
              </span>
            ) : null}
          </dd>
        </div>
      </dl>

      <section className="flex flex-col gap-2">
        <h2 className="text-base font-medium text-fg">History</h2>
        {article.history.length === 0 ? (
          <EmptyState
            title="No history yet"
            description="No price or title changes have been recorded for this article."
          />
        ) : (
          <ul className="flex flex-col rounded-md border border-border">
            {article.history.map((entry, index) => (
              <HistoryRow key={`${entry.recorded_at}-${index}`} entry={entry} />
            ))}
          </ul>
        )}
      </section>

      <section className="flex flex-col gap-2">
        <h2 className="text-base font-medium text-fg">Tracked by</h2>
        {article.appears_in.length === 0 ? (
          <EmptyState
            title="Not tracked by any job"
            description="This article doesn't appear in any active scraper job."
          />
        ) : (
          <ul className="flex flex-col rounded-md border border-border">
            {article.appears_in.map((entry) => (
              <AppearsInRow key={entry.search_id} entry={entry} />
            ))}
          </ul>
        )}
      </section>
    </div>
  )
}
