import { useState } from 'react'
import clsx from 'clsx'
import { usePreviewImage } from '../hooks/usePreviewImage'

export interface PreviewImageProps {
  articleId: number
  alt: string
  /** Aspect-ratio/sizing class applied to both the image and its fallback/loading
   * states, e.g. `aspect-video` (FeedCard-sized) or a taller hero ratio. */
  aspectClassName?: string
}

/** A simple "photo" glyph with a diagonal slash through it, used by the no-preview
 * fallback. Purely decorative (the adjacent "No preview" text is the accessible label).
 * Mirrors `FeedCard.tsx`'s `SlashedPhotoIcon` so both surfaces share one visual
 * treatment for "no preview available". */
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

/**
 * Shared "preview image" block: a loading skeleton, a distinct "no preview
 * available" fallback (dashed-border box, slashed-photo icon, visible text
 * label), or the loaded image. Factored out of `FeedCard.tsx` so the larger
 * `Article` page hero image can reuse the exact same visual treatment at a
 * different size (via `aspectClassName`) without editing `FeedCard.tsx`.
 */
export function PreviewImage({ articleId, alt, aspectClassName = 'aspect-video' }: PreviewImageProps) {
  const { imageUrl, isLoading, isError } = usePreviewImage(articleId)
  const [imgFailed, setImgFailed] = useState(false)

  const showFallback = isError || !imageUrl || imgFailed

  if (isLoading) {
    return (
      <div
        role="status"
        aria-label="Loading preview"
        className={clsx('w-full animate-pulse motion-reduce:animate-none bg-surface-2', aspectClassName)}
      />
    )
  }

  if (showFallback) {
    return (
      <div
        className={clsx(
          'flex w-full flex-col items-center justify-center gap-1.5 rounded-md',
          'border-2 border-dashed border-border-strong bg-surface-2 text-faint',
          aspectClassName,
        )}
      >
        <SlashedPhotoIcon />
        <span className="text-xs font-medium">No preview</span>
      </div>
    )
  }

  return (
    <img
      src={imageUrl}
      alt={alt}
      className={clsx('w-full rounded-md object-cover', aspectClassName)}
      onError={() => setImgFailed(true)}
    />
  )
}
