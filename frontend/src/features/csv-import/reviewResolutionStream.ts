import { getSupabaseAccessToken } from '@/lib/supabaseClient'
import { getApiBaseUrl, isLocalAppMode } from '@/shared/api/runtime'
import type { CsvReviewResolutionRowEvent, CsvReviewResolutionRun } from './types'

const WS_MARKER_SUBPROTOCOL = 'vestry.v1'
const MAX_RECONNECT_DELAY_MS = 8_000

interface CsvReviewResolutionStreamHandlers {
  onSnapshot: (run: CsvReviewResolutionRun) => void
  onRow: (event: CsvReviewResolutionRowEvent) => void
  onProtocolError?: (error: Error) => void
}

function websocketUrl(sessionId: string, runId: string): string {
  const apiBase = getApiBaseUrl()
  const absoluteBase = apiBase.startsWith('http') ? apiBase : `${window.location.origin}${apiBase}`
  return `${absoluteBase.replace(/^http/, 'ws')}/imports/${encodeURIComponent(sessionId)}/review-resolution-runs/${encodeURIComponent(runId)}/ws`
}

function isRun(value: unknown): value is CsvReviewResolutionRun {
  if (!value || typeof value !== 'object') return false
  const run = value as Partial<CsvReviewResolutionRun>
  return (
    typeof run.id === 'string' &&
    typeof run.session_id === 'string' &&
    typeof run.status === 'string' &&
    Array.isArray(run.items) &&
    Boolean(run.row_statuses && typeof run.row_statuses === 'object')
  )
}

function isRowEvent(value: unknown): value is CsvReviewResolutionRowEvent {
  if (!value || typeof value !== 'object') return false
  const event = value as Partial<CsvReviewResolutionRowEvent>
  return (
    event.event === 'row_resolved' &&
    typeof event.run_id === 'string' &&
    typeof event.session_id === 'string' &&
    typeof event.row_id === 'string' &&
    typeof event.row_status === 'string' &&
    Array.isArray(event.items)
  )
}

export function subscribeCsvReviewResolution(
  sessionId: string,
  runId: string,
  handlers: CsvReviewResolutionStreamHandlers
): () => void {
  let socket: WebSocket | null = null
  let reconnectTimer: number | undefined
  let reconnectAttempt = 0
  let closed = false
  let terminal = false

  const reportProtocolError = (message: string) => {
    handlers.onProtocolError?.(new Error(message))
  }

  const scheduleReconnect = () => {
    if (closed || terminal || reconnectTimer !== undefined) return
    const delay = Math.min(500 * 2 ** reconnectAttempt, MAX_RECONNECT_DELAY_MS)
    reconnectAttempt += 1
    reconnectTimer = window.setTimeout(() => {
      reconnectTimer = undefined
      void connect()
    }, delay)
  }

  const connect = async () => {
    const token = isLocalAppMode() ? '' : ((await getSupabaseAccessToken()) ?? '')
    if (closed) return
    const current = new WebSocket(websocketUrl(sessionId, runId), [WS_MARKER_SUBPROTOCOL])
    socket = current
    current.onopen = () => {
      if (socket !== current) return
      reconnectAttempt = 0
      current.send(
        JSON.stringify({
          op: 'subscribe',
          ...(token ? { access_token: token } : {}),
        })
      )
    }
    current.onmessage = ({ data }) => {
      if (socket !== current || typeof data !== 'string') return
      let message: Record<string, unknown>
      try {
        message = JSON.parse(data) as Record<string, unknown>
      } catch {
        reportProtocolError('CSV resolution stream returned invalid JSON')
        return
      }
      if (message.type === 'heartbeat') return
      if (message.type === 'snapshot') {
        if (!isRun(message.run)) {
          reportProtocolError('CSV resolution stream returned an invalid snapshot')
          return
        }
        terminal = ['ready', 'failed'].includes(message.run.status)
        handlers.onSnapshot(message.run)
        return
      }
      if (message.type === 'event') {
        if (!isRowEvent(message.data)) {
          reportProtocolError('CSV resolution stream returned an invalid row event')
          return
        }
        handlers.onRow(message.data)
        return
      }
      if (message.type === 'error') {
        reportProtocolError(String(message.detail || 'CSV resolution stream failed'))
      }
    }
    current.onerror = () => {
      // The close event owns reconnection so one network failure has one retry.
    }
    current.onclose = () => {
      if (socket !== current) return
      socket = null
      scheduleReconnect()
    }
  }

  void connect()
  return () => {
    closed = true
    if (reconnectTimer !== undefined) window.clearTimeout(reconnectTimer)
    socket?.close(1000)
    socket = null
  }
}
