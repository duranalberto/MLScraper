import { useEffect, useRef, useState } from 'react'
import ReconnectingWebSocket, { type Options } from 'reconnecting-websocket'

/**
 * Connection lifecycle for a job's live WebSocket stream.
 *
 * - 'connecting': initial connection attempt in flight (or a reconnection
 *   attempt that has not yet produced its first retry).
 * - 'open': the socket is connected and receiving messages.
 * - 'reconnecting': the socket dropped and `reconnecting-websocket` is
 *   retrying (i.e. at least one retry attempt has happened).
 * - 'closed': the socket was closed and will not reconnect (unmount, or the
 *   underlying `ReconnectingWebSocket` gave up / was explicitly closed).
 */
export type JobStreamState = 'connecting' | 'open' | 'reconnecting' | 'closed'

export interface UseJobStreamOptions {
  /** Called once per successfully-parsed JSON message, in addition to `lastMessage`. */
  onMessage?: (message: unknown) => void
  /** Overrides the reconnecting-websocket implementation (tests inject mock-socket's). */
  webSocketImpl?: Options['WebSocket']
}

export interface UseJobStreamResult {
  /** Current connection lifecycle state. */
  state: JobStreamState
  /**
   * The most recently received message, already parsed from JSON. This is a
   * new object reference on every message (even if two messages happen to be
   * deep-equal), so consumers can key effects off it with `useEffect(..., [lastMessage])`
   * without needing to diff an ever-growing array. `null` until the first
   * message arrives.
   */
  lastMessage: unknown
}

/**
 * Builds the `ws(s)://.../api/jobs/{searchId}/stream` URL for the live feed,
 * honoring `VITE_API_BASE_URL` the same way `src/api/client.ts` does: when
 * set to an absolute http(s) URL it is used as the origin (scheme swapped
 * for the matching ws(s) scheme); when unset (the `client.ts` same-origin
 * default of `''`), `location.origin` is used instead, since a WebSocket
 * URL — unlike `fetch()` — must always be absolute.
 */
function buildStreamUrl(searchId: number | string): string {
  const base = import.meta.env.VITE_API_BASE_URL || window.location.origin
  const wsBase = base.replace(/^https:/, 'wss:').replace(/^http:/, 'ws:')
  return `${wsBase}/api/jobs/${searchId}/stream`
}

export function useJobStream(
  searchId: number | string,
  options: UseJobStreamOptions = {},
): UseJobStreamResult {
  const [state, setState] = useState<JobStreamState>('connecting')
  const [lastMessage, setLastMessage] = useState<unknown>(null)

  // Keep the latest callback without retriggering the connection effect.
  const onMessageRef = useRef(options.onMessage)
  useEffect(() => {
    onMessageRef.current = options.onMessage
  }, [options.onMessage])

  const webSocketImpl = options.webSocketImpl

  // Reset to 'connecting' whenever we (re)connect for a different searchId,
  // following the "adjust state during render" pattern instead of calling
  // setState synchronously in the effect body below.
  const [connectedFor, setConnectedFor] = useState(searchId)
  if (connectedFor !== searchId) {
    setConnectedFor(searchId)
    setState('connecting')
  }

  useEffect(() => {
    const rws = new ReconnectingWebSocket(buildStreamUrl(searchId), [], {
      WebSocket: webSocketImpl,
    })

    // Tracks whether the socket is being closed by this effect's cleanup
    // (unmount / searchId change), as opposed to the underlying connection
    // dropping on its own, so the resulting 'close' event can be told apart
    // from a reconnect-worthy one.
    const closedByCleanup = { current: false }

    const handleOpen = () => setState('open')

    const handleClose = () => {
      setState(closedByCleanup.current ? 'closed' : 'reconnecting')
    }

    const handleMessage = (event: MessageEvent) => {
      let parsed: unknown
      try {
        parsed = JSON.parse(event.data as string)
      } catch (error) {
        console.error('useJobStream: received non-JSON message, ignoring', error, event.data)
        return
      }
      setLastMessage(parsed)
      onMessageRef.current?.(parsed)
    }

    rws.addEventListener('open', handleOpen)
    rws.addEventListener('close', handleClose)
    rws.addEventListener('message', handleMessage)

    return () => {
      closedByCleanup.current = true
      rws.removeEventListener('open', handleOpen)
      rws.removeEventListener('close', handleClose)
      rws.removeEventListener('message', handleMessage)
      rws.close()
      setState('closed')
    }
  }, [searchId, webSocketImpl])

  return { state, lastMessage }
}
