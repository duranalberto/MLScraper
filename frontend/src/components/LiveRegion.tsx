/**
 * A visually-hidden `aria-live="polite"` announcer. Shared by `Job.tsx`
 * (new-result arrival count) and `SettingsForm.tsx` (threshold field
 * show/hide) instead of each hand-rolling the same inline-styled sr-only
 * `<div>`.
 */
export interface LiveRegionProps {
  id?: string
  message: string
}

export function LiveRegion({ id, message }: LiveRegionProps) {
  return (
    <div
      id={id}
      role="status"
      aria-live="polite"
      className="sr-only"
      style={{
        position: 'absolute',
        width: '1px',
        height: '1px',
        overflow: 'hidden',
        clip: 'rect(0 0 0 0)',
      }}
    >
      {message}
    </div>
  )
}
