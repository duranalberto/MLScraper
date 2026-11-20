import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { useState } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { axe } from 'vitest-axe'
import SettingsPanel from './SettingsPanel'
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
    {
      event_type: 'new_item',
      mode: 'off',
      threshold_percent: null,
      channel_kind: 'telegram',
      channel_config: null,
    },
    {
      event_type: 'price_drop',
      mode: 'off',
      threshold_percent: null,
      channel_kind: 'telegram',
      channel_config: null,
    },
  ],
}

describe('SettingsPanel', () => {
  it('renders nothing when closed, and the dialog content when open', () => {
    const { rerender } = render(
      <SettingsPanel
        open={false}
        onOpenChange={vi.fn()}
        scope="job"
        initial={BASE_JOB}
        onSubmit={vi.fn()}
      />,
    )
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(screen.queryByText('Job settings')).not.toBeInTheDocument()

    rerender(
      <SettingsPanel
        open
        onOpenChange={vi.fn()}
        scope="job"
        initial={BASE_JOB}
        onSubmit={vi.fn()}
      />,
    )
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    expect(screen.getByText('Job settings')).toBeInTheDocument()
  })

  it('shows the scope-derived title for the store scope', () => {
    render(
      <SettingsPanel
        open
        onOpenChange={vi.fn()}
        scope="store"
        initial={{ ...BASE_JOB }}
        onSubmit={vi.fn()}
      />,
    )
    expect(screen.getByText('Store settings')).toBeInTheDocument()
  })

  it('calls onOpenChange(false) on Escape', () => {
    const onOpenChange = vi.fn()
    render(
      <SettingsPanel
        open
        onOpenChange={onOpenChange}
        scope="job"
        initial={BASE_JOB}
        onSubmit={vi.fn()}
      />,
    )
    fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape', code: 'Escape' })
    expect(onOpenChange).toHaveBeenCalledWith(false)
  })

  it('calls onOpenChange(false) on overlay click', async () => {
    const onOpenChange = vi.fn()
    render(
      <SettingsPanel
        open
        onOpenChange={onOpenChange}
        scope="job"
        initial={BASE_JOB}
        onSubmit={vi.fn()}
      />,
    )
    // Radix renders the overlay as a sibling of Content inside the Portal,
    // which (with no `container` prop) attaches to `document.body` — query
    // the full document, not this test's render `container`.
    const overlay = document.body.querySelector('div.fixed.inset-0.z-40')
    expect(overlay).not.toBeNull()
    // Radix's dismissable layer attaches its outside-pointerdown listener
    // asynchronously (a setTimeout(0) after mount, to avoid reacting to the
    // same click that opened the dialog), so a real tick must pass first.
    await new Promise((resolve) => setTimeout(resolve, 0))
    fireEvent.pointerDown(overlay as Element)
    fireEvent.click(overlay as Element)
    expect(onOpenChange).toHaveBeenCalledWith(false)
  })

  it('returns focus to the trigger element after the dialog closes', async () => {
    function Harness() {
      const [open, setOpen] = useState(false)
      return (
        <SettingsPanel
          open={open}
          onOpenChange={setOpen}
          scope="job"
          initial={BASE_JOB}
          onSubmit={vi.fn()}
          trigger={<button>Open settings</button>}
        />
      )
    }
    render(<Harness />)

    const trigger = screen.getByRole('button', { name: 'Open settings' })
    fireEvent.click(trigger)
    expect(await screen.findByRole('dialog')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Close' }))

    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    })
    await waitFor(() => {
      expect(document.activeElement).toBe(trigger)
    })
  })

  // jsdom does not run real CSS layout, so a viewport resize can't be
  // meaningfully asserted here. Instead we assert that the same Content
  // element carries both the mobile-default utility classes and their `md:`
  // prefixed desktop counterparts simultaneously — proof that this is one
  // implementation switching presentation purely via the breakpoint, not two
  // separate code paths (same pattern used by other components in this
  // build, e.g. Shell's responsive nav).
  it('carries both mobile full-screen and desktop md: slide-over utility classes on the same Content element', () => {
    render(
      <SettingsPanel
        open
        onOpenChange={vi.fn()}
        scope="job"
        initial={BASE_JOB}
        onSubmit={vi.fn()}
      />,
    )
    const content = screen.getByRole('dialog')
    const className = content.className

    // Mobile-default: full-screen sheet.
    expect(className).toContain('inset-0')

    // Desktop: right-side slide-over panel.
    expect(className).toContain('md:inset-y-0')
    expect(className).toContain('md:right-0')
    expect(className).toContain('md:w-[420px]')
  })

  it('respects prefers-reduced-motion via motion-reduce:transition-none', () => {
    render(
      <SettingsPanel
        open
        onOpenChange={vi.fn()}
        scope="job"
        initial={BASE_JOB}
        onSubmit={vi.fn()}
      />,
    )
    expect(screen.getByRole('dialog').className).toContain('motion-reduce:transition-none')
  })

  it('submits through the dialog wrapper end-to-end', async () => {
    const onSubmit = vi.fn()
    render(
      <SettingsPanel
        open
        onOpenChange={vi.fn()}
        scope="job"
        initial={BASE_JOB}
        onSubmit={onSubmit}
      />,
    )

    // Radix renders Dialog.Portal content into `document.body`, outside the
    // RTL render `container`, so axe must scan the whole document to see it.
    const results = await axe(document.body)
    expect(results).toHaveNoViolations()

    fireEvent.click(screen.getByRole('button', { name: 'Save settings' }))

    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1))
    const expected: SettingsIn = {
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
          mode: 'off',
          threshold_percent: null,
          channel_kind: 'telegram',
          channel_config: null,
          is_enabled: true,
        },
      ],
    }
    expect(onSubmit).toHaveBeenCalledWith(expected)
  })
})
