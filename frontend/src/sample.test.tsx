import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import App from './App'

describe('App', () => {
  it('renders the MLScraper shell with the Home page at the default route', () => {
    render(<App />)
    // The wordmark appears in both the desktop rail and the mobile header
    // (CSS hides one depending on viewport; jsdom renders both), so assert
    // on "some" match rather than a single unique one.
    expect(screen.getAllByText('MLScraper').length).toBeGreaterThan(0)
    expect(screen.getByRole('heading', { name: 'Home' })).toBeInTheDocument()
  })
})
