import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { describe, expect, it } from 'vitest'
import { axe } from 'vitest-axe'
import { routeObjects } from '../routes'

function renderShellAt(path: string) {
  const router = createMemoryRouter(routeObjects, { initialEntries: [path] })
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  )
}

describe('Shell', () => {
  // NOTE: jsdom does not run real CSS layout, so Tailwind's `md:` responsive
  // classes never actually change visibility here regardless of any
  // emulated window size. The desktop rail and the mobile drawer trigger are
  // therefore both always present in the DOM in tests; what we *can*
  // meaningfully assert is that the hamburger trigger exists, and that
  // clicking it toggles the drawer's open state and ARIA attributes.
  it('always renders the desktop nav rail markup', async () => {
    const { container } = renderShellAt('/')
    expect(screen.getByRole('navigation', { name: 'Primary' })).toBeInTheDocument()

    // jsdom does not run real CSS layout (see NOTE above), so both the
    // mobile header/breadcrumb (`md:hidden`) and the desktop header/
    // breadcrumb (`md:flex`) are simultaneously present in the accessibility
    // tree here, producing duplicate-banner/non-unique-landmark violations
    // that a real browser would never surface (one pair is always
    // `display:none` there). Disabling just these two landmark rules for
    // just this check avoids a false positive from that test-environment
    // artifact; every other rule still runs at full strength.
    const results = await axe(container, {
      rules: {
        'landmark-no-duplicate-banner': { enabled: false },
        'landmark-unique': { enabled: false },
      },
    })
    expect(results).toHaveNoViolations()
  })

  it('toggles the mobile drawer open/closed via the hamburger trigger, with correct ARIA', () => {
    renderShellAt('/')

    const trigger = screen.getByRole('button', { name: 'Open navigation menu' })
    expect(trigger).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByRole('dialog', { name: 'Navigation' })).not.toBeInTheDocument()

    fireEvent.click(trigger)

    expect(trigger).toHaveAttribute('aria-expanded', 'true')
    const drawer = screen.getByRole('dialog', { name: 'Navigation' })
    expect(drawer).toBeInTheDocument()
    expect(drawer).toHaveAttribute('aria-modal', 'true')
    expect(trigger.closest('header')).toHaveAttribute('inert')

    const closeButton = screen.getByRole('button', { name: 'Close navigation menu' })
    expect(closeButton).toHaveFocus()
    fireEvent.click(closeButton)

    expect(trigger).toHaveAttribute('aria-expanded', 'false')
    expect(trigger.closest('header')).not.toHaveAttribute('inert')
    expect(trigger).toHaveFocus()
    expect(screen.queryByRole('dialog', { name: 'Navigation' })).not.toBeInTheDocument()
  })

  it('closes the drawer when Escape is pressed', () => {
    renderShellAt('/')
    fireEvent.click(screen.getByRole('button', { name: 'Open navigation menu' }))
    expect(screen.getByRole('dialog', { name: 'Navigation' })).toBeInTheDocument()

    fireEvent.keyDown(window, { key: 'Escape' })

    expect(screen.queryByRole('dialog', { name: 'Navigation' })).not.toBeInTheDocument()
  })

  it('renders a command palette trigger button (integration point for Task B2)', () => {
    renderShellAt('/')
    const triggers = screen.getAllByTestId('command-palette-trigger')
    expect(triggers.length).toBeGreaterThan(0)
    expect(triggers[0]).toHaveAttribute('aria-label', 'Open command palette')
  })
})
