import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { FeedCard } from './FeedCard'
import type { ArticleSummaryOut } from '../api/types'
import { usePreviewImage } from '../hooks/usePreviewImage'
import { axe } from 'vitest-axe'

vi.mock('../hooks/usePreviewImage', () => ({
  usePreviewImage: vi.fn(),
}))

const mockedUsePreviewImage = vi.mocked(usePreviewImage)

afterEach(() => {
  cleanup()
  vi.resetAllMocks()
})

function renderCard(article: ArticleSummaryOut) {
  return render(
    <MemoryRouter>
      <FeedCard article={article} />
    </MemoryRouter>,
  )
}

const ARTICLE: ArticleSummaryOut = {
  article_id: 10,
  identifier: 'MLA123',
  title: 'Xbox Series X',
  price: 999.99,
  url: 'https://example.com/xbox',
  search_status: 'active',
  first_seen_at: '2026-11-01T00:00:00Z',
  last_seen_at: '2026-11-18T00:00:00Z',
  previous_price: null,
  percent_change: null,
  price_trend: [999.99],
}

describe('FeedCard', () => {
  it('renders the image when the preview hook reports a successful image', () => {
    mockedUsePreviewImage.mockReturnValue({
      imageUrl: 'https://example.com/preview.jpg',
      isLoading: false,
      isError: false,
    })

    renderCard(ARTICLE)

    // The preview image is decorative (alt="") since it's wrapped in a Link
    // whose aria-label already conveys the destination, so it resolves to
    // role "presentation" rather than "img".
    const img = screen.getByRole('presentation')
    expect(img).toHaveAttribute('src', 'https://example.com/preview.jpg')
    expect(screen.queryByText('No preview')).not.toBeInTheDocument()
  })

  it('gives a new image URL a fresh try after the previous image failed to load', () => {
    const preview = (imageUrl: string) => ({ imageUrl, isLoading: false, isError: false })
    mockedUsePreviewImage.mockReturnValue(preview('https://example.com/broken.jpg'))
    const card = (
      <MemoryRouter>
        <FeedCard article={ARTICLE} />
      </MemoryRouter>
    )
    const { rerender } = render(card)
    fireEvent.error(screen.getByRole('presentation'))
    expect(screen.getByText('No preview')).toBeInTheDocument()

    mockedUsePreviewImage.mockReturnValue(preview('https://example.com/good.jpg'))
    rerender(
      <MemoryRouter>
        <FeedCard article={{ ...ARTICLE }} />
      </MemoryRouter>,
    )

    expect(screen.getByRole('presentation')).toHaveAttribute('src', 'https://example.com/good.jpg')
    expect(screen.queryByText('No preview')).not.toBeInTheDocument()
  })

  it('renders a distinct "No preview" fallback (not the loading skeleton) when the hook reports an error', () => {
    mockedUsePreviewImage.mockReturnValue({
      imageUrl: undefined,
      isLoading: false,
      isError: true,
    })

    renderCard(ARTICLE)

    expect(screen.getByText('No preview')).toBeInTheDocument()
    expect(screen.queryByRole('presentation')).not.toBeInTheDocument()
    // The fallback is not the loading-skeleton markup: no "Loading preview" status region.
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
  })

  it('falls back when the <img> itself fails to load, even though the hook reported success', () => {
    mockedUsePreviewImage.mockReturnValue({
      imageUrl: 'https://example.com/broken.jpg',
      isLoading: false,
      isError: false,
    })

    renderCard(ARTICLE)

    const img = screen.getByRole('presentation')
    fireEvent.error(img)

    expect(screen.getByText('No preview')).toBeInTheDocument()
    expect(screen.queryByRole('presentation')).not.toBeInTheDocument()
  })

  it('shows the mini price graph beside the price when the trend has two or more prices', () => {
    mockedUsePreviewImage.mockReturnValue({
      imageUrl: 'https://example.com/preview.jpg',
      isLoading: false,
      isError: false,
    })

    renderCard({ ...ARTICLE, price: 90, price_trend: [120, 100, 90] })

    expect(
      screen.getByRole('img', { name: 'Price trend: $120.00 MXN to $90.00 MXN, 3 prices' }),
    ).toBeInTheDocument()
    expect(screen.getByText('$90.00 MXN')).toBeInTheDocument()
  })

  it('shows no mini price graph when the trend has a single price', () => {
    mockedUsePreviewImage.mockReturnValue({
      imageUrl: 'https://example.com/preview.jpg',
      isLoading: false,
      isError: false,
    })

    renderCard(ARTICLE)

    expect(screen.queryByRole('img')).not.toBeInTheDocument()
  })

  it('has no accessibility violations with the mini price graph', async () => {
    mockedUsePreviewImage.mockReturnValue({
      imageUrl: 'https://example.com/preview.jpg',
      isLoading: false,
      isError: false,
    })

    const { container } = renderCard({ ...ARTICLE, price: 90, price_trend: [120, 100, 90] })

    const results = await axe(container)
    expect(results).toHaveNoViolations()
  })

  it('shows the plain current price with no decoration when previous_price/percent_change are absent', () => {
    mockedUsePreviewImage.mockReturnValue({
      imageUrl: 'https://example.com/preview.jpg',
      isLoading: false,
      isError: false,
    })

    renderCard(ARTICLE)

    expect(screen.getByText('$999.99 MXN')).toBeInTheDocument()
    expect(screen.queryByText('%')).not.toBeInTheDocument()
  })

  it('shows the strikethrough old price, bold new price, and percent change when both are present', () => {
    mockedUsePreviewImage.mockReturnValue({
      imageUrl: 'https://example.com/preview.jpg',
      isLoading: false,
      isError: false,
    })

    renderCard({ ...ARTICLE, price: 850, previous_price: 1000, percent_change: -15 })

    expect(screen.getByText('$1,000.00 MXN')).toBeInTheDocument()
    expect(screen.getByText('$850.00 MXN')).toBeInTheDocument()
    expect(screen.getByText('-15%')).toHaveClass('text-ok')
  })

  it('treats a price drop as ok/green even when percent_change is unsigned positive', () => {
    mockedUsePreviewImage.mockReturnValue({
      imageUrl: 'https://example.com/preview.jpg',
      isLoading: false,
      isError: false,
    })

    renderCard({ ...ARTICLE, price: 850, previous_price: 1000, percent_change: 15 })

    expect(screen.getByText('-15%')).toHaveClass('text-ok')
  })

  it('shows danger/red with + prefix when price increases', () => {
    mockedUsePreviewImage.mockReturnValue({
      imageUrl: 'https://example.com/preview.jpg',
      isLoading: false,
      isError: false,
    })

    renderCard({ ...ARTICLE, price: 1150, previous_price: 1000, percent_change: 15 })

    expect(screen.getByText('+15%')).toHaveClass('text-danger')
  })

  it('shows muted/neutral styling when price is unchanged (0%)', () => {
    mockedUsePreviewImage.mockReturnValue({
      imageUrl: 'https://example.com/preview.jpg',
      isLoading: false,
      isError: false,
    })

    renderCard({ ...ARTICLE, price: 1000, previous_price: 1000, percent_change: 0 })

    expect(screen.getByText('0%')).toHaveClass('text-muted')
  })

  it('does not apply the price decoration when only one of previous_price/percent_change is present', () => {
    mockedUsePreviewImage.mockReturnValue({
      imageUrl: 'https://example.com/preview.jpg',
      isLoading: false,
      isError: false,
    })

    renderCard({ ...ARTICLE, previous_price: 1000, percent_change: null })

    expect(screen.queryByText('$1,000.00 MXN')).not.toBeInTheDocument()
    expect(screen.getByText('$999.99 MXN')).toBeInTheDocument()
  })

  it('links the image and the title to the internal article detail page', () => {
    mockedUsePreviewImage.mockReturnValue({
      imageUrl: 'https://example.com/preview.jpg',
      isLoading: false,
      isError: false,
    })

    renderCard(ARTICLE)

    const imageLink = screen.getByRole('link', { name: 'View details for Xbox Series X' })
    expect(imageLink).toHaveAttribute('href', '/articles/10')

    const titleLink = screen.getByRole('link', { name: 'Xbox Series X' })
    expect(titleLink).toHaveAttribute('href', '/articles/10')
  })

  it('has a separate external link to the real product page', () => {
    mockedUsePreviewImage.mockReturnValue({
      imageUrl: 'https://example.com/preview.jpg',
      isLoading: false,
      isError: false,
    })

    renderCard(ARTICLE)

    const externalLink = screen.getByRole('link', { name: /Open product/ })
    expect(externalLink).toHaveAttribute('href', 'https://example.com/xbox')
    expect(externalLink).toHaveAttribute('target', '_blank')
    expect(externalLink).toHaveAttribute('rel', 'noreferrer')
  })

  it('does not ask for cached-only previews by default', () => {
    mockedUsePreviewImage.mockReturnValue({
      imageUrl: 'https://example.com/preview.jpg',
      isLoading: false,
      isError: false,
    })

    renderCard(ARTICLE)

    expect(mockedUsePreviewImage).toHaveBeenCalledWith(10, { cachedOnly: false })
  })

  it('passes cachedPreviewOnly through to the preview hook', () => {
    mockedUsePreviewImage.mockReturnValue({
      imageUrl: undefined,
      isLoading: false,
      isError: true,
    })

    render(
      <MemoryRouter>
        <FeedCard article={ARTICLE} cachedPreviewOnly />
      </MemoryRouter>,
    )

    expect(mockedUsePreviewImage).toHaveBeenCalledWith(10, { cachedOnly: true })
  })
})
