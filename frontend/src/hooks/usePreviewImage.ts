import { useQuery } from '@tanstack/react-query'
import { getArticlePreview } from '../api/articles'

export interface UsePreviewImageResult {
  /** The preview image URL, or `undefined` while loading or on any failure. */
  imageUrl: string | undefined
  isLoading: boolean
  isError: boolean
}

/** Our own backend endpoint already caches the preview server-side, so there's no
 * need for the aggressive client-side staleTime the old Microlink-backed hook used
 * to avoid hammering a rate-limited third-party API. A short staleTime still avoids
 * needless refetches on every remount within the same browsing session. */
const STALE_TIME_MS = 5 * 60 * 1000

async function fetchPreviewImage(articleId: number): Promise<string | null> {
  const { image_url } = await getArticlePreview(articleId)
  return image_url
}

/**
 * Fetches a link-preview image for `articleId` via our own backend
 * (`GET /api/articles/{article_id}/preview`).
 *
 * `isError` semantics (deliberately a single flag, not a separate
 * `hasImage`): a thrown/rejected request (network failure, 404, etc.) and a
 * successful response with `image_url: null` (no preview available) are both
 * folded into `isError`. From this hook's consumers' (`FeedCard`'s and
 * `PreviewImage`'s) point of view, every one of those cases means the same
 * thing -- "no image to show" -- so a single boolean keeps the hook's
 * surface small instead of asking callers to distinguish a degraded-but-not
 * -erroneous "no image" state from a hard failure they'd handle identically
 * anyway. This mirrors the semantics the old Microlink-based hook used.
 */
export function usePreviewImage(articleId: number): UsePreviewImageResult {
  const { data, isLoading, isError } = useQuery({
    queryKey: ['preview-image', articleId],
    queryFn: () => fetchPreviewImage(articleId),
    enabled: Number.isFinite(articleId),
    staleTime: STALE_TIME_MS,
  })

  return { imageUrl: data ?? undefined, isLoading, isError: isError || data === null }
}
