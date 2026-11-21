import clsx from 'clsx'

export type LoadingSkeletonVariant = 'text' | 'card' | 'row'

export interface LoadingSkeletonProps {
  variant?: LoadingSkeletonVariant
  count?: number
  className?: string
  /** Overrides the default `flex flex-col gap-2` wrapper, e.g. to match a
   * grid layout the real content will render into (avoids a layout jump
   * from a stacked skeleton to a multi-column grid once data arrives). */
  wrapperClassName?: string
}

const VARIANT_CLASSES: Record<LoadingSkeletonVariant, string> = {
  text: 'h-4 w-full rounded',
  card: 'h-32 w-full rounded-lg',
  row: 'h-10 w-full rounded-md',
}

/**
 * Accessibility pattern: the wrapper is a single `role="status"` live region
 * with a visually-hidden "Loading…" label, so screen readers announce the
 * loading state once. The individual pulsing blocks are decorative and
 * marked `aria-hidden`, so they aren't read out one by one as `count`
 * separate, meaningless elements.
 */
export function LoadingSkeleton({
  variant = 'text',
  count = 1,
  className,
  wrapperClassName,
}: LoadingSkeletonProps) {
  const blocks = Array.from({ length: Math.max(1, count) }, (_, index) => index)

  return (
    <div role="status" className={wrapperClassName ?? 'flex flex-col gap-2'}>
      <span className="sr-only">Loading…</span>
      {blocks.map((index) => (
        <div
          key={index}
          aria-hidden="true"
          className={clsx(
            'animate-pulse motion-reduce:animate-none bg-surface-2',
            VARIANT_CLASSES[variant],
            className,
          )}
        />
      ))}
    </div>
  )
}
