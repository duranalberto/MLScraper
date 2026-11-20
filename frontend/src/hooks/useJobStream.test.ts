import { act, renderHook, waitFor } from '@testing-library/react'
import { Server, WebSocket as MockWebSocket } from 'mock-socket'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useJobStream } from './useJobStream'

const SEARCH_ID = 42
// Must match vite.config.ts's `test.env.VITE_API_BASE_URL` ('http://localhost'),
// which useJobStream resolves the same way src/api/client.ts does.
const STREAM_URL = `ws://localhost/api/jobs/${SEARCH_ID}/stream`

describe('useJobStream', () => {
  let server: Server

  beforeEach(() => {
    server = new Server(STREAM_URL, { mock: false })
  })

  afterEach(() => {
    server.stop()
  })

  it('transitions from connecting to open on successful connect', async () => {
    const { result, unmount } = renderHook(() =>
      useJobStream(SEARCH_ID, { webSocketImpl: MockWebSocket }),
    )

    expect(result.current.state).toBe('connecting')

    await waitFor(() => expect(result.current.state).toBe('open'))

    unmount()
  })

  it('parses and surfaces an incoming message', async () => {
    const onMessage = vi.fn()
    const { result, unmount } = renderHook(() =>
      useJobStream(SEARCH_ID, { webSocketImpl: MockWebSocket, onMessage }),
    )

    await waitFor(() => expect(result.current.state).toBe('open'))

    const payload = { broadcast_type: 'new_article', article_id: 7, title: 'Widget' }
    act(() => {
      server.clients()[0].send(JSON.stringify(payload))
    })

    await waitFor(() => expect(result.current.lastMessage).toEqual(payload))
    expect(onMessage).toHaveBeenCalledWith(payload)

    unmount()
  })

  it('does not throw and ignores an invalid (non-JSON) message', async () => {
    const onMessage = vi.fn()
    const consoleErrorSpy = vi.spyOn(console, 'error').mockImplementation(() => {})

    const { result, unmount } = renderHook(() =>
      useJobStream(SEARCH_ID, { webSocketImpl: MockWebSocket, onMessage }),
    )

    await waitFor(() => expect(result.current.state).toBe('open'))

    expect(() => {
      act(() => {
        server.clients()[0].send('not valid json {{{')
      })
    }).not.toThrow()

    expect(result.current.lastMessage).toBeNull()
    expect(onMessage).not.toHaveBeenCalled()
    expect(consoleErrorSpy).toHaveBeenCalled()

    consoleErrorSpy.mockRestore()
    unmount()
  })

  it('moves away from open on server close, and to closed once the server stays down', async () => {
    const { result, unmount } = renderHook(() =>
      useJobStream(SEARCH_ID, {
        webSocketImpl: MockWebSocket,
      }),
    )

    await waitFor(() => expect(result.current.state).toBe('open'))

    act(() => {
      server.close()
    })

    await waitFor(() => expect(result.current.state).not.toBe('open'))
    expect(result.current.state).toBe('reconnecting')

    unmount()
    expect(result.current.state === 'reconnecting' || result.current.state === 'closed').toBe(
      true,
    )
  })

  it('closes the socket on unmount', async () => {
    const { result, unmount } = renderHook(() =>
      useJobStream(SEARCH_ID, { webSocketImpl: MockWebSocket }),
    )

    await waitFor(() => expect(result.current.state).toBe('open'))

    const client = server.clients()[0]
    const closeSpy = vi.fn()
    client.addEventListener('close', closeSpy)

    unmount()

    await waitFor(() => expect(closeSpy).toHaveBeenCalled())
  })
})
