import { renderHook } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { useDocumentTitle } from './useDocumentTitle'

describe('useDocumentTitle', () => {
  it('sets document.title to "<title> · MLScraper"', () => {
    const { unmount } = renderHook(() => useDocumentTitle('Home'))

    expect(document.title).toBe('Home · MLScraper')

    unmount()
  })

  it('restores the previous title on unmount', () => {
    document.title = 'Something Else'

    const { unmount } = renderHook(() => useDocumentTitle('Store'))

    expect(document.title).toBe('Store · MLScraper')

    unmount()

    expect(document.title).toBe('Something Else')
  })
})
