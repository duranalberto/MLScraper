import { useQuery } from '@tanstack/react-query'
import { getArticlePreview } from '../api/articles'

export interface UsePreviewImageResult {
  /** The preview image URL, or `undefined` while loading or on any failure. */
  imageUrl: string | undefined
  isLoading: boolean
  isError: boolean
}

/** Our own backend endpoint already caches the preview server-side, so a short
 * staleTime is enough to avoid needless refetches on every remount within the
 * same browsing session. */
const STALE_TIME_MS = 5 * 60 * 1000

export interface UsePreviewImageOptions {
  /** Answer only from the server's stored preview, without contacting the store. */
  cachedOnly?: boolean
}

async function fetchPreviewImage(
  articleId: number,
  cachedOnly: boolean,
  signal: AbortSignal,
): Promise<string | null> {
  const { image_url } = await getArticlePreview(articleId, { cachedOnly, signal })
  return image_url
}

/**
 * Fetches a link-preview image for `articleId` via our own backend
 * (`GET /api/articles/{article_id}/preview`).
 *
 * With `cachedOnly`, the result is cached under its own query key, so a "no
 * image" answer there never hides an image fetched by the normal query.
 *
 * The request is aborted when the last component using it unmounts, so queued
 * previews never reach the server. Nothing is cached then, and the next mount
 * requests the image again.
 *
 * `isError` semantics (deliberately a single flag, not a separate
 * `hasImage`): a thrown/rejected request (network failure, 404, etc.) and a
 * successful response with `image_url: null` (no preview available) are both
 * folded into `isError`. From this hook's consumers' (`FeedCard`'s and
 * `PreviewImage`'s) point of view, every one of those cases means the same
 * thing -- "no image to show" -- so a single boolean keeps the hook's
 * surface small instead of asking callers to distinguish a degraded-but-not
 * -erroneous "no image" state from a hard failure they'd handle identically
 * anyway.
 */
export function usePreviewImage(
  articleId: number,
  options: UsePreviewImageOptions = {},
): UsePreviewImageResult {
  const cachedOnly = options.cachedOnly ?? false
  const { data, isLoading, isError } = useQuery({
    queryKey: cachedOnly
      ? ['preview-image', articleId, 'cached-only']
      : ['preview-image', articleId],
    queryFn: ({ signal }) => fetchPreviewImage(articleId, cachedOnly, signal),
    enabled: Number.isFinite(articleId),
    staleTime: STALE_TIME_MS,
  })

  return { imageUrl: data ?? undefined, isLoading, isError: isError || data === null }
}
