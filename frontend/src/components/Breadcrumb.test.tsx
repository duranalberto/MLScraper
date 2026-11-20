import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { describe, expect, it } from 'vitest'
import { routeObjects } from '../routes'

function renderAt(path: string) {
  const router = createMemoryRouter(routeObjects, { initialEntries: [path] })
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  )
}

// NOTE: the Shell renders a Breadcrumb both in the desktop header and the
// mobile header bar (CSS picks which is visible at a given viewport; jsdom
// doesn't run real layout, so both are present in the DOM). Read the first
// match's text content, since they're always identical.
function breadcrumbText() {
  return screen.getAllByRole('navigation', { name: 'Breadcrumb' })[0].textContent
}

describe('Breadcrumb', () => {
  it('shows just "Home" on the home route', () => {
    renderAt('/')
    expect(breadcrumbText()).toBe('Home')
  })

  it('shows "Home / {Store}" on a store route', () => {
    renderAt('/stores/lv')
    expect(breadcrumbText()).toBe('Home/Liverpool')
  })

  it('shows "Home / {Store} / Job {jobId}" on a job route', () => {
    renderAt('/stores/ph/jobs/job-9')
    expect(breadcrumbText()).toBe('Home/Palacio de Hierro/Job job-9')
  })

  it('shows "Home / Article" on an article route', () => {
    renderAt('/articles/42')
    expect(breadcrumbText()).toBe('Home/Article')
  })
})
