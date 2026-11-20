import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { EmptyState } from './EmptyState'

afterEach(() => {
  cleanup()
})

describe('EmptyState', () => {
  it('renders title, description, icon, and action when all are given', () => {
    render(
      <EmptyState
        icon={<svg data-testid="icon" />}
        title="No jobs yet"
        description="Add a job to start tracking articles."
        action={<button type="button">Add job</button>}
      />,
    )

    expect(screen.getByText('No jobs yet')).toBeInTheDocument()
    expect(screen.getByText('Add a job to start tracking articles.')).toBeInTheDocument()
    expect(screen.getByTestId('icon')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Add job' })).toBeInTheDocument()
  })

  it('renders gracefully with just a title', () => {
    render(<EmptyState title="Nothing here" />)
    expect(screen.getByText('Nothing here')).toBeInTheDocument()
  })
})
