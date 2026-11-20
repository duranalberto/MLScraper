import { cleanup, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { ToastProvider, useToast } from './Toast'

afterEach(() => {
  cleanup()
})

function Trigger({ duration }: { duration?: number }) {
  const toast = useToast()
  return (
    <button
      type="button"
      onClick={() =>
        toast({
          title: 'Job updated',
          description: 'Schedule interval changed.',
          variant: 'success',
          duration,
        })
      }
    >
      Fire toast
    </button>
  )
}

describe('Toast', () => {
  it('renders toast content in the DOM after toast() is called', async () => {
    render(
      <ToastProvider>
        <Trigger />
      </ToastProvider>,
    )

    screen.getByRole('button', { name: 'Fire toast' }).click()

    expect(await screen.findByText(/Success: Job updated/)).toBeInTheDocument()
    expect(screen.getByText('Schedule interval changed.')).toBeInTheDocument()
  })

  it('announces toasts politely rather than assertively', async () => {
    render(
      <ToastProvider>
        <Trigger />
      </ToastProvider>,
    )

    screen.getByRole('button', { name: 'Fire toast' }).click()
    await screen.findByText(/Success: Job updated/)

    const announcer = document.querySelector('[aria-live]')
    expect(announcer).toHaveAttribute('aria-live', 'polite')
  })

  it('auto-dismisses after the given duration', async () => {
    render(
      <ToastProvider>
        <Trigger duration={30} />
      </ToastProvider>,
    )

    screen.getByRole('button', { name: 'Fire toast' }).click()
    await screen.findByText(/Success: Job updated/)

    await waitFor(() => {
      expect(screen.queryByText(/Success: Job updated/)).not.toBeInTheDocument()
    })
  })
})
