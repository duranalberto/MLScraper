import { apiGet } from './client'
import type { ArticleDetailOut, ArticlePreviewOut } from './types'

/** GET /api/articles/{article_id} */
export function getArticle(articleId: number): Promise<ArticleDetailOut> {
  return apiGet<ArticleDetailOut>(`/api/articles/${articleId}`)
}

/** GET /api/articles/{article_id}/preview */
export function getArticlePreview(articleId: number): Promise<ArticlePreviewOut> {
  return apiGet<ArticlePreviewOut>(`/api/articles/${articleId}/preview`)
}
