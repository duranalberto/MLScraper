import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { StatusIndicator } from './StatusIndicator'

afterEach(() => {
  cleanup()
})

describe('StatusIndicator', () => {
  it.each(['ok', 'incomplete', 'blocked', 'unknown'])(
    'renders visible text for job status "%s"',
    (status) => {
      render(<StatusIndicator kind="job" status={status} />)
      expect(screen.getByText(status === 'unknown' ? 'unknown' : status)).toBeInTheDocument()
    },
  )

  it.each([
    ['none', 'none'],
    ['active', 'active'],
    ['on_hold', 'on hold'],
    ['finished', 'finished'],
  ])('renders visible text for article status "%s"', (status, label) => {
    render(<StatusIndicator kind="article" status={status} />)
    expect(screen.getByText(label)).toBeInTheDocument()
  })

  it('marks the color dot as decorative while the label is real accessible text', () => {
    render(<StatusIndicator kind="job" status="ok" />)
    const dot = document.querySelector('[aria-hidden="true"]')
    expect(dot).not.toBeNull()
    expect(dot?.getAttribute('title')).toBeNull()
    expect(screen.getByText('ok')).toBeVisible()
  })

  it('falls back gracefully for an unrecognized status string', () => {
    render(<StatusIndicator kind="job" status="totally-unexpected" />)
    expect(screen.getByText('totally-unexpected')).toBeInTheDocument()
  })
})
