import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, describe, expect, it } from 'vitest'
import { cleanup } from '@testing-library/react'
import { axe } from 'vitest-axe'
import Home from './Home'
import type { StoreOut } from '../api/types'
import { server } from '../test/server'

afterEach(() => {
  cleanup()
})

const STORES: StoreOut[] = [
  {
    store_key: 'az',
    display_name: 'Amazon',
    is_enabled: true,
    job_count: 3,
    resolved_schedule_interval_seconds: 300,
  },
  {
    store_key: 'ml',
    display_name: 'Mercado Libre',
    is_enabled: true,
    job_count: 5,
    resolved_schedule_interval_seconds: 3600,
  },
  {
    store_key: 'lv',
    display_name: 'Liverpool',
    is_enabled: false,
    job_count: 0,
    resolved_schedule_interval_seconds: 45,
  },
  {
    store_key: 'ph',
    display_name: 'Palacio de Hierro',
    is_enabled: true,
    job_count: 2,
    resolved_schedule_interval_seconds: 7200,
  },
]

function renderHome() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={['/']}>
        <Routes>
          <Route path="/" element={<Home />} />
          <Route path="/stores/:storeKey" element={<div>Store page for stub</div>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('Home', () => {
  it('shows a loading skeleton, then renders a card per store', async () => {
    server.use(
      http.get('http://localhost/api/stores', () => HttpResponse.json(STORES)),
    )

    const { container } = renderHome()

    expect(screen.getByRole('status')).toBeInTheDocument()

    await waitFor(() => {
      expect(screen.queryByRole('status')).not.toBeInTheDocument()
    })

    for (const store of STORES) {
      expect(screen.getByRole('heading', { name: store.display_name })).toBeInTheDocument()
    }

    const amazonHeading = screen.getByRole('heading', { name: 'Amazon' })
    const amazonCard = amazonHeading.closest('a')
    expect(amazonCard).not.toBeNull()
    expect(within(amazonCard as HTMLElement).getByText('every 5 min')).toBeInTheDocument()
    expect(within(amazonCard as HTMLElement).getByText('3')).toBeInTheDocument()

    const results = await axe(container)
    expect(results).toHaveNoViolations()
  })

  it('links each card to its store detail route', async () => {
    server.use(http.get('http://localhost/api/stores', () => HttpResponse.json(STORES)))

    renderHome()

    const liverpoolHeading = await screen.findByRole('heading', { name: 'Liverpool' })
    const liverpoolCard = liverpoolHeading.closest('a') as HTMLAnchorElement
    expect(liverpoolCard).not.toBeNull()
    expect(liverpoolCard.getAttribute('href')).toBe('/stores/lv')
  })

  it('shows an empty state when there are no stores', async () => {
    server.use(http.get('http://localhost/api/stores', () => HttpResponse.json([])))

    renderHome()

    expect(await screen.findByText('No stores configured')).toBeInTheDocument()
  })

  it('shows check times instead of an interval when the store has them', async () => {
    const ph = { ...STORES[3], check_times: ['10:30', '20:30'], check_timezone: 'America/Mexico_City' }
    server.use(http.get('http://localhost/api/stores', () => HttpResponse.json([ph])))

    renderHome()

    expect(await screen.findByText('at 10:30, 20:30 (Mexico City time)')).toBeInTheDocument()
    expect(screen.queryByText(/^every /)).not.toBeInTheDocument()
  })

  it('shows an error empty state when the request fails', async () => {
    server.use(
      http.get('http://localhost/api/stores', () =>
        HttpResponse.json({ detail: 'boom' }, { status: 500 }),
      ),
    )

    renderHome()

    expect(await screen.findByText("Couldn't load stores")).toBeInTheDocument()
  })
})
