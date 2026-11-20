import { useEffect } from 'react'

/**
 * Sets `document.title` to `"${title} · MLScraper"` for as long as the
 * calling component is mounted, restoring whatever title was previously set
 * (e.g. by a sibling route) on cleanup/unmount.
 */
export function useDocumentTitle(title: string): void {
  useEffect(() => {
    const previousTitle = document.title
    document.title = `${title} · MLScraper`
    return () => {
      document.title = previousTitle
    }
  }, [title])
}
