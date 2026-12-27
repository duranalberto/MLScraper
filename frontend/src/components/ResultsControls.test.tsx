import { fireEvent, render, screen, within } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { axe } from 'vitest-axe'
import { ResultsControls } from './ResultsControls'

const VIEW = { sort: 'recent', availability: 'available' } as const

describe('ResultsControls', () => {
  it('offers the four orders under "Sort by" and reports the chosen one', () => {
    const onChange = vi.fn()
    render(<ResultsControls view={VIEW} onChange={onChange} />)

    const select = screen.getByRole('combobox', { name: 'Sort by' })
    expect(select).toHaveValue('recent')
    expect(
      within(select)
        .getAllByRole('option')
        .map((option) => [option.textContent, option.getAttribute('value')]),
    ).toEqual([
      ['Most recent', 'recent'],
      ['Biggest drop', 'drop'],
      ['Price: low to high', 'price_asc'],
      ['Price: high to low', 'price_desc'],
    ])

    fireEvent.change(select, { target: { value: 'price_desc' } })
    expect(onChange).toHaveBeenCalledWith({ sort: 'price_desc', availability: 'available' })
  })

  it('marks the current availability with aria-pressed and reports the chosen one', () => {
    const onChange = vi.fn()
    render(<ResultsControls view={{ ...VIEW, sort: 'drop' }} onChange={onChange} />)

    const group = screen.getByRole('group', { name: 'Availability' })
    expect(within(group).getByRole('button', { name: 'Available' })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
    const all = within(group).getByRole('button', { name: 'All' })
    expect(all).toHaveAttribute('aria-pressed', 'false')

    fireEvent.click(all)
    expect(onChange).toHaveBeenCalledWith({ sort: 'drop', availability: 'all' })
  })

  it('has no accessibility violations', async () => {
    const { container } = render(<ResultsControls view={VIEW} onChange={() => {}} />)
    expect(await axe(container)).toHaveNoViolations()
  })
})
