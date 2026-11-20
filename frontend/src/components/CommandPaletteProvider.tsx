import { useCallback, useEffect, useState, type ReactNode } from 'react'
import { CommandPaletteContext } from './commandPaletteContext'

/**
 * Lifts the command palette's open/closed state above the two
 * `CommandPaletteButton` instances in `Shell.tsx` (desktop header + mobile
 * footer) so either one can open the same palette instance.
 */
export default function CommandPaletteProvider({ children }: { children: ReactNode }) {
  const [isOpen, setIsOpen] = useState(false)

  const open = useCallback(() => setIsOpen(true), [])
  const close = useCallback(() => setIsOpen(false), [])

  // Global ⌘K / Ctrl+K toggle. This is an addition on top of the visible
  // trigger buttons, never a replacement for them.
  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent) {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault()
        setIsOpen((previous) => !previous)
      }
    }

    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [])

  return (
    <CommandPaletteContext.Provider value={{ isOpen, open, close, setOpen: setIsOpen }}>
      {children}
    </CommandPaletteContext.Provider>
  )
}
