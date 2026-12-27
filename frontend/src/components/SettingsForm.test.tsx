import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { axe } from 'vitest-axe'
import SettingsForm from './SettingsForm'
import { ApiError } from '../api/client'
import type { JobDetailOut, SettingsIn } from '../api/types'

afterEach(() => {
  cleanup()
})

const BASE_JOB: JobDetailOut = {
  search_id: 1,
  provider: 'mercado_libre',
  job_id: 'xbox-series-x',
  query_text: 'xbox series x',
  last_status: 'ok',
  article_count: 5,
  resolved_schedule_interval_seconds: 300,
  schedule_interval_seconds_override: null,
  is_first_run: false,
  last_synced_at: '2026-11-18T12:00:00Z',
  notification_rules: [
    { event_type: 'new_item', mode: 'off', threshold_percent: null, channel_kind: 'telegram', channel_config: null },
    { event_type: 'price_drop', mode: 'off', threshold_percent: null, channel_kind: 'telegram', channel_config: null },
  ],
}

describe('SettingsForm', () => {
  it('reveals the threshold field and announces it via the live region when price_drop mode becomes threshold', async () => {
    const { container } = render(<SettingsForm scope="job" initial={BASE_JOB} onSubmit={vi.fn()} />)

    expect(screen.queryByLabelText(/threshold percent/i)).not.toBeInTheDocument()

    const priceDropSelect = screen.getByLabelText('Price drop')
    fireEvent.change(priceDropSelect, { target: { value: 'threshold' } })

    expect(screen.getByLabelText(/threshold percent/i)).toBeInTheDocument()
    await waitFor(() => {
      expect(screen.getByRole('status')).toHaveTextContent('Threshold percentage field shown')
    })

    const results = await axe(container)
    expect(results).toHaveNoViolations()

    fireEvent.change(priceDropSelect, { target: { value: 'off' } })
    expect(screen.queryByLabelText(/threshold percent/i)).not.toBeInTheDocument()
    await waitFor(() => {
      expect(screen.getByRole('status')).toHaveTextContent('Threshold percentage field hidden')
    })
  })

  it('submits the exact SettingsIn shape, including an override the user set', async () => {
    const onSubmit = vi.fn()
    render(<SettingsForm scope="job" initial={BASE_JOB} onSubmit={onSubmit} />)

    fireEvent.click(screen.getByRole('button', { name: 'Override' }))
    const scheduleInput = screen.getByLabelText(/seconds between scraper runs/i)
    fireEvent.change(scheduleInput, { target: { value: '120' } })

    const priceDropSelect = screen.getByLabelText('Price drop')
    fireEvent.change(priceDropSelect, { target: { value: 'threshold' } })
    const thresholdInput = screen.getByLabelText(/threshold percent/i)
    fireEvent.change(thresholdInput, { target: { value: '15' } })

    fireEvent.click(screen.getByRole('button', { name: 'Save settings' }))

    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1))
    const expected: SettingsIn = {
      schedule_interval_seconds: 120,
      notification_rules: [
        {
          event_type: 'new_item',
          mode: 'off',
          threshold_percent: null,
          channel_kind: 'telegram',
          channel_config: null,
          is_enabled: true,
        },
        {
          event_type: 'price_drop',
          mode: 'threshold',
          threshold_percent: 15,
          channel_kind: 'telegram',
          channel_config: null,
          is_enabled: true,
        },
      ],
    }
    expect(onSubmit).toHaveBeenCalledWith(expected)
  })

  it('reverts an overridden schedule field to the inherited/ghost display on Reset to default, and clears the override on submit', async () => {
    const onSubmit = vi.fn()
    const overriddenJob: JobDetailOut = {
      ...BASE_JOB,
      schedule_interval_seconds_override: 600,
    }
    render(<SettingsForm scope="job" initial={overriddenJob} onSubmit={onSubmit} />)

    // Starts overridden: solid field, "Reset to default" button present.
    expect(screen.getByRole('button', { name: 'Reset to default' })).toBeInTheDocument()
    expect(screen.queryByTestId('schedule-inherited-label')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Reset to default' }))

    // Reverts to ghost/inherited display.
    expect(screen.getByTestId('schedule-inherited-label')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Override' })).toBeInTheDocument()
    const scheduleInput = screen.getByLabelText(/seconds between scraper runs/i) as HTMLInputElement
    expect(scheduleInput).toBeDisabled()
    expect(scheduleInput.value).toBe('300')

    fireEvent.click(screen.getByRole('button', { name: 'Save settings' }))

    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1))
    const payload = onSubmit.mock.calls[0][0] as SettingsIn
    expect(payload.schedule_interval_seconds).toBeNull()
  })

  it('shows the inherited check times and that an override replaces them', () => {
    const checked: JobDetailOut = {
      ...BASE_JOB,
      resolved_schedule_interval_seconds: 43200,
      check_times: ['10:30', '20:30'],
      check_timezone: 'America/Mexico_City',
    }
    render(<SettingsForm scope="job" initial={checked} onSubmit={vi.fn()} />)

    expect(screen.getByText(/Minimum 15 seconds/)).toHaveTextContent(
      'Currently inherited: checks at 10:30, 20:30 (Mexico City time). An override replaces them with a fixed interval.',
    )
  })

  it("shows the server's refusal under the interval field", async () => {
    const detail = 'This job cannot run more often than its store.'
    const onSubmit = vi.fn().mockRejectedValue(new ApiError(400, 'Bad Request', { detail }))
    render(<SettingsForm scope="job" initial={BASE_JOB} onSubmit={onSubmit} />)

    fireEvent.click(screen.getByRole('button', { name: 'Override' }))
    fireEvent.click(screen.getByRole('button', { name: 'Save settings' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(detail)
    fireEvent.click(screen.getByRole('button', { name: 'Reset to default' }))
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('clears a refusal on the next accepted save', async () => {
    const onSubmit = vi
      .fn()
      .mockRejectedValueOnce(new ApiError(400, 'Bad Request', { detail: 'Too fast.' }))
      .mockResolvedValue(undefined)
    render(<SettingsForm scope="job" initial={BASE_JOB} onSubmit={onSubmit} />)

    fireEvent.click(screen.getByRole('button', { name: 'Override' }))
    fireEvent.click(screen.getByRole('button', { name: 'Save settings' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Too fast.')
    fireEvent.click(screen.getByRole('button', { name: 'Save settings' }))

    await waitFor(() => expect(screen.queryByRole('alert')).not.toBeInTheDocument())
    expect(onSubmit).toHaveBeenCalledTimes(2)
  })

  it('shows nothing under the interval when the server fails for another reason', async () => {
    const detail = 'Database unavailable.'
    const onSubmit = vi.fn().mockRejectedValue(new ApiError(503, 'Unavailable', { detail }))
    render(<SettingsForm scope="job" initial={BASE_JOB} onSubmit={onSubmit} />)

    fireEvent.click(screen.getByRole('button', { name: 'Override' }))
    fireEvent.click(screen.getByRole('button', { name: 'Save settings' }))

    await waitFor(() => expect(onSubmit).toHaveBeenCalled())
    await expect(screen.findByRole('alert', undefined, { timeout: 200 })).rejects.toThrow()
  })

  it('shows nothing under the interval for a refusal without a text message', async () => {
    const detail = [{ msg: 'field required' }]
    const onSubmit = vi.fn().mockRejectedValue(new ApiError(422, 'Unprocessable', { detail }))
    render(<SettingsForm scope="job" initial={BASE_JOB} onSubmit={onSubmit} />)

    fireEvent.click(screen.getByRole('button', { name: 'Override' }))
    fireEvent.click(screen.getByRole('button', { name: 'Save settings' }))

    await waitFor(() => expect(onSubmit).toHaveBeenCalled())
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('rounds the prefilled interval up so it is never under the floor', () => {
    const job: JobDetailOut = { ...BASE_JOB, resolved_schedule_interval_seconds: 6646.15 }
    render(<SettingsForm scope="job" initial={job} onSubmit={vi.fn()} />)

    fireEvent.click(screen.getByRole('button', { name: 'Override' }))

    const input = screen.getByLabelText(/seconds between scraper runs/i) as HTMLInputElement
    expect(input.value).toBe('6647')
  })
})
