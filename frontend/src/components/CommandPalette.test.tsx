import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { describe, expect, it } from 'vitest'
import { axe } from 'vitest-axe'
import { server } from '../test/server'
import { routeObjects } from '../routes'
import type { ArticleSearchOut, JobOut } from '../api/types'

const ML_JOB: JobOut = {
  search_id: 1,
  provider: 'mercado_libre',
  job_id: 'xbox-series-x',
  query_text: 'xbox series x',
  last_status: 'ok',
  article_count: 5,
  resolved_schedule_interval_seconds: 300,
}

const LV_JOB: JobOut = {
  search_id: 2,
  provider: 'liverpool',
  job_id: 'ps5',
  query_text: 'playstation 5',
  last_status: 'ok',
  article_count: 2,
  resolved_schedule_interval_seconds: 300,
}

function mockJobsEndpoints(jobsByStore: Partial<Record<string, JobOut[]>> = {}) {
  server.use(
    http.get('http://localhost/api/stores/:storeKey/jobs', ({ params }) => {
      const storeKey = params.storeKey as string
      return HttpResponse.json(jobsByStore[storeKey] ?? [])
    }),
  )
}

function renderShellAt(path: string) {
  const router = createMemoryRouter(routeObjects, { initialEntries: [path] })
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  )
  return router
}

describe('CommandPalette', () => {
  it('opens on Ctrl+K and closes on Escape', async () => {
    mockJobsEndpoints()
    renderShellAt('/')

    expect(screen.queryByPlaceholderText('Search stores, jobs and products...')).not.toBeInTheDocument()

    fireEvent.keyDown(window, { key: 'k', ctrlKey: true })
    expect(await screen.findByPlaceholderText('Search stores, jobs and products...')).toBeInTheDocument()

    fireEvent.keyDown(document, { key: 'Escape' })
    await waitFor(() => {
      expect(screen.queryByPlaceholderText('Search stores, jobs and products...')).not.toBeInTheDocument()
    })
  })

  it('opens on Meta+K too', async () => {
    mockJobsEndpoints()
    renderShellAt('/')

    fireEvent.keyDown(window, { key: 'k', metaKey: true })
    expect(await screen.findByPlaceholderText('Search stores, jobs and products...')).toBeInTheDocument()
  })

  it('opens when the visible trigger button is clicked (not keyboard-only)', async () => {
    mockJobsEndpoints()
    renderShellAt('/')

    expect(screen.queryByPlaceholderText('Search stores, jobs and products...')).not.toBeInTheDocument()

    const triggers = screen.getAllByTestId('command-palette-trigger')
    fireEvent.click(triggers[0])

    expect(await screen.findByPlaceholderText('Search stores, jobs and products...')).toBeInTheDocument()
  })

  it('lists all 4 stores and narrows items by typed filter', async () => {
    mockJobsEndpoints({ ml: [ML_JOB], lv: [LV_JOB] })
    renderShellAt('/')

    fireEvent.click(screen.getAllByTestId('command-palette-trigger')[0])
    const input = await screen.findByPlaceholderText('Search stores, jobs and products...')

    expect(await screen.findByRole('option', { name: 'Amazon' })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: 'Mercado Libre' })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: 'Liverpool' })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: 'Palacio de Hierro' })).toBeInTheDocument()

    await waitFor(() => {
      expect(
        screen.getByRole('option', { name: 'Mercado Libre — xbox series x' }),
      ).toBeInTheDocument()
    })
    expect(screen.getByRole('option', { name: 'Liverpool — playstation 5' })).toBeInTheDocument()

    fireEvent.change(input, { target: { value: 'playstation' } })

    await waitFor(() => {
      expect(
        screen.queryByRole('option', { name: 'Mercado Libre — xbox series x' }),
      ).not.toBeInTheDocument()
    })
    expect(screen.getByRole('option', { name: 'Liverpool — playstation 5' })).toBeInTheDocument()
  })

  it('navigates to the store route when a store item is selected', async () => {
    mockJobsEndpoints()
    renderShellAt('/')

    fireEvent.click(screen.getAllByTestId('command-palette-trigger')[0])
    await screen.findByPlaceholderText('Search stores, jobs and products...')

    fireEvent.click(await screen.findByRole('option', { name: 'Liverpool' }))

    // Store.tsx's own heading renders the fetched store's display_name once
    // GET /api/stores/:storeKey resolves (server.ts's default handler).
    expect(await screen.findByRole('heading', { name: 'Liverpool' })).toBeInTheDocument()
    expect(screen.queryByPlaceholderText('Search stores, jobs and products...')).not.toBeInTheDocument()
  })

  it('navigates to the job route when a job item is selected', async () => {
    mockJobsEndpoints({ ml: [ML_JOB] })
    renderShellAt('/')

    fireEvent.click(screen.getAllByTestId('command-palette-trigger')[0])
    await screen.findByPlaceholderText('Search stores, jobs and products...')

    fireEvent.click(
      await screen.findByRole('option', { name: 'Mercado Libre — xbox series x' }),
    )

    // The breadcrumb resolves storeKey/jobId synchronously from the route
    // params themselves (not from a fetch), so it's the most robust way to
    // assert the navigation landed on the right job. Shell renders
    // Breadcrumb once for desktop and once for mobile, and jsdom doesn't
    // hide either (no real CSS layout), so this text is expected to appear
    // twice — use findAllByText rather than the ambiguity-sensitive
    // findByText.
    expect((await screen.findAllByText('Job xbox-series-x')).length).toBeGreaterThan(0)
    expect(screen.queryByPlaceholderText('Search stores, jobs and products...')).not.toBeInTheDocument()
  })
})

function product(id: number, overrides: Partial<ArticleSearchOut> = {}): ArticleSearchOut {
  return {
    article_id: id,
    provider: 'az',
    title: `Nintendo Switch ${id}`,
    price: 100 + id,
    is_current: true,
    last_seen_at: '2026-05-24 10:00:00',
    ...overrides,
  }
}

/** Answers searches by their `q`; returns the texts asked for. */
function mockSearch(answer: (q: string) => ArticleSearchOut[] | Promise<ArticleSearchOut[]>) {
  const asked: string[] = []
  server.use(
    http.get('http://localhost/api/articles/search', async ({ request }) => {
      const q = new URL(request.url).searchParams.get('q') ?? ''
      asked.push(q)
      return HttpResponse.json(await answer(q))
    }),
  )
  return asked
}

/** A search whose answer waits for `release()`. */
function holdSearch(products: ArticleSearchOut[]) {
  let release = () => {}
  const gate = new Promise<void>((resolve) => {
    release = resolve
  })
  const asked = mockSearch(() => gate.then(() => products))
  return { asked, release: () => release() }
}

async function openPalette() {
  fireEvent.click(screen.getAllByTestId('command-palette-trigger')[0])
  return screen.findByPlaceholderText('Search stores, jobs and products...')
}

function type(input: HTMLElement, value: string) {
  fireEvent.change(input, { target: { value } })
}

function productRows() {
  const group = screen.getByRole('group', { name: 'Products' })
  return within(group)
    .getAllByRole('option')
    .map((option) => option.textContent)
}

function selectedOption() {
  return screen.getByRole('option', { selected: true }).textContent
}

describe('CommandPalette products', () => {
  it('lists products below stores and jobs, in the API order, after every search', async () => {
    mockJobsEndpoints({ az: [{ ...ML_JOB, provider: 'amazon', query_text: 'switch games' }] })
    mockSearch((q) =>
      q === 'amazon' ? [product(1), product(2)] : [product(3), product(2), product(1)],
    )
    renderShellAt('/')
    const input = await openPalette()
    await screen.findByRole('option', { name: 'Amazon — switch games' })

    type(input, 'amazon')
    await screen.findByRole('group', { name: 'Products' })
    expect(productRows()).toEqual([
      'Nintendo Switch 1 Amazon $101.00 MXN',
      'Nintendo Switch 2 Amazon $102.00 MXN',
    ])
    expect(screen.getAllByRole('option').map((o) => o.textContent)).toEqual([
      'Amazon',
      'Amazon — switch games',
      'Nintendo Switch 1 Amazon $101.00 MXN',
      'Nintendo Switch 2 Amazon $102.00 MXN',
    ])

    type(input, 'amazo')
    await waitFor(() =>
      expect(productRows()).toEqual([
        'Nintendo Switch 3 Amazon $103.00 MXN',
        'Nintendo Switch 2 Amazon $102.00 MXN',
        'Nintendo Switch 1 Amazon $101.00 MXN',
      ]),
    )
  })

  it('dates products that are no longer current and names unknown stores by key', async () => {
    mockJobsEndpoints()
    mockSearch(() => [
      product(1, { is_current: false }),
      product(2, { is_current: false, last_seen_at: null }),
      product(3, { is_current: false, last_seen_at: 'garbage', provider: 'zz' }),
    ])
    renderShellAt('/')
    type(await openPalette(), 'switch')
    await screen.findByRole('group', { name: 'Products' })

    expect(productRows()).toEqual([
      'Nintendo Switch 1 Amazon Last seen May 24, 2026 $101.00 MXN',
      'Nintendo Switch 2 Amazon No longer tracked $102.00 MXN',
      'Nintendo Switch 3 zz No longer tracked $103.00 MXN',
    ])
  })

  it('lists a title that the palette filter would not match', async () => {
    mockJobsEndpoints()
    mockSearch(() => [product(1, { title: 'Zelda Edición Especial' })])
    renderShellAt('/')
    type(await openPalette(), 'edicion')

    expect(
      await screen.findByRole('option', { name: /Zelda Edición Especial/ }),
    ).toBeInTheDocument()
  })

  it('opens the product page on click and closes', async () => {
    mockJobsEndpoints()
    mockSearch(() => [product(7)])
    const router = renderShellAt('/')
    type(await openPalette(), 'switch')

    fireEvent.click(await screen.findByRole('option', { name: /Nintendo Switch 7/ }))

    await waitFor(() => expect(router.state.location.pathname).toBe('/articles/7'))
    expect(
      screen.queryByPlaceholderText('Search stores, jobs and products...'),
    ).not.toBeInTheDocument()
  })

  it('highlights the first product when nothing else matches, and opens by keyboard', async () => {
    mockJobsEndpoints()
    mockSearch(() => [product(7), product(8)])
    const router = renderShellAt('/')
    const input = await openPalette()
    type(input, 'switch')
    await screen.findByRole('group', { name: 'Products' })
    await waitFor(() => expect(selectedOption()).toContain('Nintendo Switch 7'))

    fireEvent.keyDown(input, { key: 'ArrowDown' })
    await waitFor(() => expect(selectedOption()).toContain('Nintendo Switch 8'))
    fireEvent.keyDown(input, { key: 'Enter' })

    await waitFor(() => expect(router.state.location.pathname).toBe('/articles/8'))
    expect(
      screen.queryByPlaceholderText('Search stores, jobs and products...'),
    ).not.toBeInTheDocument()
  })

  it('keeps the highlighted item when products arrive', async () => {
    mockJobsEndpoints()
    const search = holdSearch([product(1)])
    renderShellAt('/')
    const input = await openPalette()
    type(input, 'er')
    fireEvent.keyDown(input, { key: 'ArrowDown' })
    await waitFor(() => expect(selectedOption()).toBe('Liverpool'))
    await waitFor(() => expect(search.asked).toEqual(['er']))

    search.release()

    await screen.findByRole('group', { name: 'Products' })
    expect(selectedOption()).toBe('Liverpool')
  })

  it('says it is searching, and only then that nothing was found', async () => {
    mockJobsEndpoints()
    const search = holdSearch([])
    renderShellAt('/')
    type(await openPalette(), 'qqqq')

    expect(screen.getByText('Searching products…')).toBeInTheDocument()
    expect(screen.queryByText('No results found.')).not.toBeInTheDocument()
    await waitFor(() => expect(search.asked).toEqual(['qqqq']))
    expect(screen.queryByText('No results found.')).not.toBeInTheDocument()

    search.release()

    expect(await screen.findByText('No results found.')).toBeInTheDocument()
    expect(screen.queryByText('Searching products…')).not.toBeInTheDocument()
    expect(screen.queryByRole('group', { name: 'Products' })).not.toBeInTheDocument()
  })

  it('reports a failed search and keeps stores and jobs working', async () => {
    mockJobsEndpoints({ ml: [ML_JOB] })
    server.use(
      http.get('http://localhost/api/articles/search', () =>
        HttpResponse.json({ detail: 'down' }, { status: 503 }),
      ),
    )
    const router = renderShellAt('/')
    const input = await openPalette()
    await screen.findByRole('option', { name: 'Mercado Libre — xbox series x' })

    type(input, 'qqqq')
    expect(await screen.findByRole('alert')).toHaveTextContent("Couldn't search products.")
    expect(screen.queryByText('No results found.')).not.toBeInTheDocument()
    expect(screen.queryByText('Searching products…')).not.toBeInTheDocument()

    type(input, 'xbox')
    fireEvent.click(
      await screen.findByRole('option', { name: 'Mercado Libre — xbox series x' }),
    )
    await waitFor(() =>
      expect(router.state.location.pathname).toBe('/stores/ml/jobs/xbox-series-x'),
    )
  })

  it('starts empty again after closing and reopening', async () => {
    mockJobsEndpoints()
    mockSearch(() => [product(1)])
    renderShellAt('/')
    type(await openPalette(), 'switch')
    await screen.findByRole('group', { name: 'Products' })

    fireEvent.keyDown(document, { key: 'Escape' })
    await waitFor(() =>
      expect(
        screen.queryByPlaceholderText('Search stores, jobs and products...'),
      ).not.toBeInTheDocument(),
    )
    const input = await openPalette()

    expect(input).toHaveValue('')
    expect(screen.queryByRole('group', { name: 'Products' })).not.toBeInTheDocument()
  })

  it('limits the box to the 100 characters the API accepts', async () => {
    mockJobsEndpoints()
    renderShellAt('/')

    expect(await openPalette()).toHaveAttribute('maxlength', '100')
  })

  it('requests no preview image and has no accessibility violations', async () => {
    mockJobsEndpoints()
    mockSearch(() => [product(1), product(2, { is_current: false })])
    let previews = 0
    server.use(
      http.get('http://localhost/api/articles/:articleId/preview', () => {
        previews += 1
        return HttpResponse.json({ image_url: null })
      }),
    )
    renderShellAt('/')
    type(await openPalette(), 'switch')
    await screen.findByRole('group', { name: 'Products' })

    expect(await axe(screen.getByRole('dialog'))).toHaveNoViolations()
    expect(previews).toBe(0)
  })
})

describe('CommandPalette store and job matching', () => {
  const CATALOGUE_JOB: JobOut = {
    ...ML_JOB,
    provider: 'amazon',
    job_id: 'ugreen',
    query_text: 'UGREEN GROUP LIMITED catalogue',
  }

  async function openWithJobs(jobs: JobOut[]) {
    mockJobsEndpoints({ az: jobs })
    renderShellAt('/')
    const input = await openPalette()
    await screen.findByRole('option', { name: `Amazon — ${jobs[0].query_text}` })
    return input
  }

  function optionNames() {
    return screen.queryAllByRole('option').map((option) => option.textContent)
  }

  it('ignores letters scattered across a name, and highlights the product', async () => {
    mockSearch(() => [product(1, { title: 'Zelda' })])
    type(await openWithJobs([CATALOGUE_JOB]), 'zelda')
    await screen.findByRole('group', { name: 'Products' })

    expect(optionNames()).toEqual(['Zelda Amazon $101.00 MXN'])
    await waitFor(() => expect(selectedOption()).toBe('Zelda Amazon $101.00 MXN'))
  })

  it('ignores accents in a job name', async () => {
    const input = await openWithJobs([{ ...CATALOGUE_JOB, query_text: 'catálogo de juegos' }])
    type(input, 'CATALOGO')

    await waitFor(() => expect(optionNames()).toEqual(['Amazon — catálogo de juegos']))
  })

  it('finds a job by its words in any order', async () => {
    const input = await openWithJobs([CATALOGUE_JOB])
    type(input, 'catalogue  ugreen')

    await waitFor(() =>
      expect(optionNames()).toEqual(['Amazon — UGREEN GROUP LIMITED catalogue']),
    )
  })

  it.each(['mercadolibre', 'mercado-libre'])('finds Mercado Libre by %s', async (typed) => {
    const input = await openWithJobs([CATALOGUE_JOB])
    type(input, typed)

    await waitFor(() => expect(optionNames()).toEqual(['Mercado Libre']))
  })

  it.each(['nintendo-switch', 'amazon - nintendo'])('finds a job by %s', async (typed) => {
    const input = await openWithJobs([{ ...CATALOGUE_JOB, query_text: 'nintendo switch' }])
    type(input, typed)

    await waitFor(() => expect(optionNames()).toEqual(['Amazon — nintendo switch']))
  })

  it('treats text that is only dashes as blank', async () => {
    const input = await openWithJobs([CATALOGUE_JOB])
    const all = optionNames()
    type(input, '- –')

    await waitFor(() => expect(optionNames()).toEqual(all))
  })

  it('highlights the store when a space follows its name', async () => {
    const input = await openWithJobs([{ ...CATALOGUE_JOB, query_text: 'nintendo switch' }])
    type(input, 'amazon ')

    await waitFor(() => expect(optionNames()).toHaveLength(2))
    await waitFor(() => expect(selectedOption()).toBe('Amazon'))
  })

  it('ranks names the same with or without a space after the text', async () => {
    const input = await openWithJobs([
      { ...CATALOGUE_JOB, query_text: 'nintendo switch' },
      { ...CATALOGUE_JOB, search_id: 3, job_id: 'nintendo', query_text: 'nintendo' },
    ])
    type(input, 'nintendo ')

    await waitFor(() =>
      expect(optionNames()).toEqual(['Amazon — nintendo', 'Amazon — nintendo switch']),
    )
  })

  it('finds a store by part of its name, and keeps everything for blank text', async () => {
    const input = await openWithJobs([CATALOGUE_JOB])
    const all = optionNames()
    type(input, '   ')
    await waitFor(() => expect(optionNames()).toEqual(all))

    type(input, 'amaz')
    await waitFor(() =>
      expect(optionNames()).toEqual(['Amazon', 'Amazon — UGREEN GROUP LIMITED catalogue']),
    )
  })
})

describe('CommandPalette status messages', () => {
  async function expectAccessible() {
    expect(await axe(screen.getByRole('dialog'))).toHaveNoViolations()
  }

  it('is accessible while jobs load, outside the list of options', async () => {
    let release = () => {}
    const gate = new Promise<void>((resolve) => {
      release = resolve
    })
    server.use(
      http.get('http://localhost/api/stores/:storeKey/jobs', async () => {
        await gate
        return HttpResponse.json([])
      }),
    )
    renderShellAt('/')
    await openPalette()

    await expectAccessible()
    expect(screen.getByRole('progressbar')).toHaveAccessibleName('Loading jobs')
    expect(screen.getByRole('listbox')).not.toContainElement(screen.getByText('Loading jobs…'))
    release()
    await waitFor(() => expect(screen.queryByText('Loading jobs…')).not.toBeInTheDocument())
  })

  it('is accessible when some jobs fail to load', async () => {
    server.use(
      http.get('http://localhost/api/stores/:storeKey/jobs', () =>
        HttpResponse.json({ detail: 'down' }, { status: 503 }),
      ),
    )
    renderShellAt('/')
    await openPalette()

    const message = await screen.findByText('Some jobs could not be loaded.')
    await expectAccessible()
    expect(screen.getByRole('listbox')).not.toContainElement(message)
  })

  it('is accessible while searching and when nothing is found', async () => {
    mockJobsEndpoints()
    const search = holdSearch([])
    renderShellAt('/')
    type(await openPalette(), 'qqqq')
    await waitFor(() => expect(search.asked).toEqual(['qqqq']))
    expect(
      await screen.findByRole('progressbar', { name: 'Searching products' }),
    ).toBeInTheDocument()

    await expectAccessible()
    expect(screen.getByRole('listbox')).not.toContainElement(
      screen.getByText('Searching products…'),
    )

    search.release()
    await screen.findByText('No results found.')
    await expectAccessible()
  })

  it('is accessible after a failed search', async () => {
    mockJobsEndpoints()
    server.use(
      http.get('http://localhost/api/articles/search', () =>
        HttpResponse.json({ detail: 'down' }, { status: 503 }),
      ),
    )
    renderShellAt('/')
    type(await openPalette(), 'qqqq')

    const alert = await screen.findByRole('alert')
    await expectAccessible()
    expect(screen.getByRole('listbox')).not.toContainElement(alert)
  })
})
