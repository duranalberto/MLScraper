import { useEffect, useRef, useState } from 'react'
import { Outlet } from 'react-router'
import Breadcrumb from './Breadcrumb'
import CommandPalette from './CommandPalette'
import CommandPaletteProvider from './CommandPaletteProvider'
import { useCommandPalette } from './commandPaletteContext'
import Logo from './Logo'
import NavRail from './NavRail'
import { ToastProvider } from './Toast'

/**
 * Root app layout: a left nav rail that is always visible at desktop widths
 * (`md:` and up) and collapses into a mobile drawer below that breakpoint,
 * plus a header bar (breadcrumb + command palette trigger) and the active
 * route's content.
 */
export default function Shell() {
  const [drawerOpen, setDrawerOpen] = useState(false)
  const menuButtonRef = useRef<HTMLButtonElement>(null)
  const closeButtonRef = useRef<HTMLButtonElement>(null)

  const closeDrawer = () => {
    setDrawerOpen(false)
    // Return focus to the trigger that opened the drawer.
    menuButtonRef.current?.focus()
  }

  // Move focus into the drawer when it opens and close it on Escape.
  useEffect(() => {
    if (!drawerOpen) return

    closeButtonRef.current?.focus()

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        closeDrawer()
      }
    }

    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [drawerOpen])

  return (
    <ToastProvider>
      <CommandPaletteProvider>
        <div className="min-h-dvh bg-bg">
          {/* Mobile header bar: hidden at desktop widths where the rail is
              always visible instead. Made inert while the drawer is open. */}
          <header
            inert={drawerOpen || undefined}
            className="sticky top-0 z-30 flex items-center justify-between border-b border-border bg-bg px-4 py-3 md:hidden"
          >
            <Logo />
            <div className="flex items-center gap-2">
              <CommandPaletteButton />
              <button
                ref={menuButtonRef}
                type="button"
                aria-expanded={drawerOpen}
                aria-controls="mobile-nav-drawer"
                onClick={() => setDrawerOpen(true)}
                className="rounded-md border border-border p-2 text-fg hover:bg-surface-2"
              >
                <span className="sr-only">Open navigation menu</span>
                {/* Simple hamburger icon */}
                <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true">
                  <path
                    d="M4 6h16M4 12h16M4 18h16"
                    stroke="currentColor"
                    strokeWidth="2"
                    strokeLinecap="round"
                  />
                </svg>
              </button>
            </div>
          </header>

          <div className="flex">
            {/* Desktop rail: always visible at md+ widths. */}
            <aside className="hidden w-64 shrink-0 border-r border-border p-4 md:sticky md:top-0 md:block md:h-dvh md:overflow-y-auto">
              <div className="mb-6 hidden md:block">
                <Logo />
              </div>
              <NavRail />
            </aside>

            {/* Background content, made inert while the mobile drawer is open
                so keyboard/screen-reader users can't interact with it. */}
            <div className="flex min-w-0 flex-1 flex-col" inert={drawerOpen || undefined}>
              <header className="hidden items-center justify-between border-b border-border px-6 py-3 md:flex">
                <Breadcrumb />
                <CommandPaletteButton />
              </header>
              <div className="border-b border-border px-4 py-2 md:hidden">
                <Breadcrumb />
              </div>
              <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 md:px-6">
                <Outlet />
              </main>
            </div>
          </div>

          {/* Mobile drawer overlay */}
          {drawerOpen && (
            <div className="fixed inset-0 z-50 md:hidden">
              {/* Scrim/backdrop */}
              <div
                aria-hidden="true"
                className="absolute inset-0 bg-black/50"
                onClick={closeDrawer}
              />
              <div
                id="mobile-nav-drawer"
                role="dialog"
                aria-modal="true"
                aria-label="Navigation"
                className="absolute inset-y-0 left-0 w-72 max-w-[85vw] overflow-y-auto bg-surface p-4 shadow-lg"
              >
                <div className="mb-6 flex items-center justify-between">
                  <Logo />
                  <button
                    ref={closeButtonRef}
                    type="button"
                    onClick={closeDrawer}
                    className="rounded-md border border-border p-2 text-fg hover:bg-surface-2"
                  >
                    <span className="sr-only">Close navigation menu</span>
                    <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">
                      <path
                        d="M6 6l12 12M18 6L6 18"
                        stroke="currentColor"
                        strokeWidth="2"
                        strokeLinecap="round"
                      />
                    </svg>
                  </button>
                </div>
                <NavRail onNavigate={closeDrawer} />
              </div>
            </div>
          )}
        </div>

        <CommandPalette />
      </CommandPaletteProvider>
    </ToastProvider>
  )
}

function CommandPaletteButton() {
  const { open } = useCommandPalette()

  return (
    <button
      type="button"
      data-testid="command-palette-trigger"
      onClick={open}
      className="flex items-center gap-2 rounded-md border border-border px-3 py-1.5 text-sm text-muted hover:bg-surface-2 hover:text-fg"
      aria-label="Open command palette"
    >
      Search
      <kbd className="hidden rounded border border-border-strong bg-surface-2 px-1.5 py-0.5 text-xs text-faint sm:inline">
        ⌘K
      </kbd>
    </button>
  )
}
