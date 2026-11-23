/* eslint-disable react-refresh/only-export-components -- this module
 * intentionally co-locates the ToastProvider component with its
 * useToast() hook and context, like Radix/shadcn-style toast wrappers do;
 * fast-refresh for this file just falls back to a full reload. */
import * as RadixToast from '@radix-ui/react-toast'
import clsx from 'clsx'
import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from 'react'

export type ToastVariant = 'default' | 'success' | 'error'

export interface ToastInput {
  title: string
  description?: string
  variant?: ToastVariant
  duration?: number
}

interface ToastRecord extends ToastInput {
  id: number
}

type ToastFn = (input: ToastInput) => void

const ToastContext = createContext<ToastFn | undefined>(undefined)

/**
 * `useToast()` returns a `toast({ title, description?, variant?, duration? })`
 * function that enqueues a toast. Radix's toast internals render a visually
 * hidden live-announcer region whose `aria-live` level is driven by each
 * `Toast.Root`'s `type` prop: `"foreground"` (Radix's default) announces as
 * `aria-live="assertive"`, `"background"` as `aria-live="polite"` (verified
 * against `@radix-ui/react-toast`'s rendered output). This component passes
 * `type="background"` on every toast so announcements stay non-intrusive.
 */
export function useToast(): ToastFn {
  const toast = useContext(ToastContext)
  if (!toast) {
    throw new Error('useToast must be used within a ToastProvider')
  }
  return toast
}

const VARIANT_CLASSES: Record<ToastVariant, string> = {
  default: 'border-border bg-surface text-fg',
  success: 'border-ok bg-surface text-fg',
  error: 'border-danger bg-surface text-fg',
}

// Color is never the only cue for success/error: the title text itself
// carries a short textual prefix so the variant reads correctly without color.
function variantPrefix(variant: ToastVariant): string {
  if (variant === 'success') return 'Success: '
  if (variant === 'error') return 'Error: '
  return ''
}

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<ToastRecord[]>([])

  const toast = useCallback<ToastFn>((input) => {
    setToasts((current) => [...current, { id: Date.now() + Math.random(), ...input }])
  }, [])

  const removeToast = useCallback((id: number) => {
    setToasts((current) => current.filter((item) => item.id !== id))
  }, [])

  const value = useMemo(() => toast, [toast])

  return (
    <ToastContext.Provider value={value}>
      <RadixToast.Provider swipeDirection="right">
        {children}
        {toasts.map(({ id, title, description, variant = 'default', duration }) => (
          <RadixToast.Root
            key={id}
            type="background"
            duration={duration}
            onOpenChange={(open) => {
              if (!open) removeToast(id)
            }}
            className={clsx(
              'rounded-md border px-4 py-3 shadow-lg data-[state=open]:animate-in data-[state=closed]:animate-out',
              VARIANT_CLASSES[variant],
            )}
          >
            <RadixToast.Title className="text-sm font-medium">
              {variantPrefix(variant)}
              {title}
            </RadixToast.Title>
            {description ? (
              <RadixToast.Description className="mt-1 text-sm text-muted">
                {description}
              </RadixToast.Description>
            ) : null}
          </RadixToast.Root>
        ))}
        <RadixToast.Viewport className="fixed inset-x-4 bottom-4 z-50 flex flex-col gap-2 outline-none sm:left-auto sm:right-4 sm:w-80" />
      </RadixToast.Provider>
    </ToastContext.Provider>
  )
}
