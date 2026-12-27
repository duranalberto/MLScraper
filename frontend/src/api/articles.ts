import { apiGet } from './client'
import type { ArticleDetailOut, ArticlePreviewOut } from './types'

/** GET /api/articles/{article_id} */
export function getArticle(articleId: number): Promise<ArticleDetailOut> {
  return apiGet<ArticleDetailOut>(`/api/articles/${articleId}`)
}

/**
 * GET /api/articles/{article_id}/preview
 *
 * With `cachedOnly`, the server answers from its stored preview only and never
 * contacts the store (`cached_only=true`). Aborting `signal` cancels the request.
 */
export function getArticlePreview(
  articleId: number,
  options: { cachedOnly?: boolean; signal?: AbortSignal } = {},
): Promise<ArticlePreviewOut> {
  return apiGet<ArticlePreviewOut>(
    `/api/articles/${articleId}/preview`,
    options.cachedOnly ? { cached_only: true } : undefined,
    options.signal,
  )
}
