import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { LoadingSkeleton } from './LoadingSkeleton'

afterEach(() => {
  cleanup()
})

describe('LoadingSkeleton', () => {
  it('renders the requested count of skeleton blocks', () => {
    const { container } = render(<LoadingSkeleton variant="row" count={3} />)
    const blocks = container.querySelectorAll('[aria-hidden="true"]')
    expect(blocks).toHaveLength(3)
  })

  it('defaults to a single block when count is omitted', () => {
    const { container } = render(<LoadingSkeleton />)
    expect(container.querySelectorAll('[aria-hidden="true"]')).toHaveLength(1)
  })

  it('exposes a single accessible loading status for screen readers', () => {
    render(<LoadingSkeleton count={4} />)
    expect(screen.getByRole('status')).toHaveTextContent('Loading')
  })
})
