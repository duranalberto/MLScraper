/**
 * SettingsPanel — Radix Dialog wrapper around `<SettingsForm/>` (Task C1).
 *
 * One implementation, two presentations: the same `Dialog.Content` element
 * carries both the mobile (full-screen) and desktop (`md:` right-side
 * slide-over) utility classes at once. Tailwind's `md:` breakpoint decides
 * which set wins at render time — there is no conditional branching between
 * two different JSX trees.
 */
import * as Dialog from '@radix-ui/react-dialog'
import type { ReactNode } from 'react'
import SettingsForm from './SettingsForm'
import type { JobDetailOut, SettingsIn, StoreDetailOut } from '../api/types'

export interface SettingsPanelProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  scope: 'store' | 'job'
  initial: StoreDetailOut | JobDetailOut
  onSubmit: (data: SettingsIn) => void | Promise<void>
  trigger?: ReactNode
}

const SCOPE_TITLES: Record<'store' | 'job', string> = {
  store: 'Store settings',
  job: 'Job settings',
}

export default function SettingsPanel({
  open,
  onOpenChange,
  scope,
  initial,
  onSubmit,
  trigger,
}: SettingsPanelProps) {
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      {trigger ? <Dialog.Trigger asChild>{trigger}</Dialog.Trigger> : null}
      <Dialog.Portal>
        <Dialog.Overlay
          className={
            'fixed inset-0 z-40 bg-black/50 transition-opacity duration-200 motion-reduce:transition-none ' +
            'data-[state=open]:opacity-100 data-[state=closed]:opacity-0'
          }
        />
        <Dialog.Content
          className={
            // Mobile (default): full-screen sheet, no partial overlay visible.
            'fixed inset-0 z-50 flex flex-col gap-4 overflow-y-auto bg-surface p-6 shadow-xl ' +
            'outline-none transition-transform duration-200 ease-out motion-reduce:transition-none ' +
            'data-[state=closed]:translate-y-full data-[state=open]:translate-y-0 ' +
            // Desktop (md and up): right-side slide-over, partial width.
            'md:inset-y-0 md:right-0 md:left-auto md:h-full md:w-[420px] ' +
            'md:data-[state=closed]:translate-x-full md:data-[state=closed]:translate-y-0 ' +
            'md:data-[state=open]:translate-x-0'
          }
        >
          <div className="flex items-center justify-between gap-4">
            <Dialog.Title className="text-lg font-semibold text-fg">
              {SCOPE_TITLES[scope]}
            </Dialog.Title>
            <Dialog.Close
              aria-label="Close"
              className="rounded border border-border-strong px-3 py-2 text-sm text-muted hover:text-fg"
            >
              Close
            </Dialog.Close>
          </div>
          <SettingsForm scope={scope} initial={initial} onSubmit={onSubmit} />
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}
