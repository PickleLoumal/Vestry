import { invalidateLedgerDerivedQueries } from '@/components/transactions/api'
import { toastIcons } from '@/components/ui/toast-icons'
import { useUserAuth } from '@/contexts/UserAuthContext'
import {
  automationKeys,
  invalidateAutomationProjection,
  invalidateAutomationState,
} from '@/features/automations/hooks'
import { CHAT_SESSION_LIST_INVALIDATED_EVENT } from '@/features/chat/sessionListLifecycle'
import { invalidateNotifications } from '@/features/notifications/hooks'
import { getApiFailureReporting } from '@/lib/apiFailureReporting'
import { getSupabaseAccessContext, supabase } from '@/lib/supabaseClient'
import { captureTelemetryError } from '@/lib/telemetry'
import { isLocalAppMode } from '@/shared/api/runtime'
import { VESTRY_WS_SUBPROTOCOL, apiWebSocketUrl } from '@/shared/api/websocket'
import { type QueryClient, isCancelledError, useQueryClient } from '@tanstack/react-query'
import { useEffect } from 'react'
import { toast } from 'sonner'
import { z } from 'zod'

const AutomationProjectionChangedSchema = z.object({
  schema_version: z.literal(1),
  event: z.literal('automation_projection_changed'),
  automation_id: z.string().uuid(),
  updated_at: z.string().datetime({ offset: true }),
})

const AppUpdatesReadySchema = z.object({
  schema_version: z.literal(1),
  event: z.literal('app_updates_ready'),
})

const AppUpdatesHeartbeatSchema = z.object({
  schema_version: z.literal(1),
  event: z.literal('app_updates_heartbeat'),
})

const AppUpdatesMessageSchema = z.discriminatedUnion('event', [
  AutomationProjectionChangedSchema,
  z.object({ schema_version: z.literal(1), event: z.literal('notification_projection_changed') }),
  z.object({
    schema_version: z.literal(1),
    event: z.literal('ledger_projection_changed'),
    ledger_id: z.string().uuid(),
    recurring_changed: z.boolean(),
  }),
  AppUpdatesReadySchema,
  AppUpdatesHeartbeatSchema,
])

const APP_UPDATES_DEADLINE_MS = 55_000

export type AppUpdatesMessage = z.infer<typeof AppUpdatesMessageSchema>

function parseAppUpdatesMessage(value: unknown): AppUpdatesMessage {
  if (typeof value !== 'string') throw new TypeError('Expected a text frame from /updates/ws')
  let data: unknown
  try {
    data = JSON.parse(value)
  } catch {
    // Browser JSON errors can quote private payload contents.
    throw new SyntaxError('Invalid JSON from /updates/ws')
  }
  return AppUpdatesMessageSchema.parse(data)
}

export function applyAppUpdatesMessage(
  queryClient: QueryClient,
  message: AppUpdatesMessage,
  userId: string
) {
  if (message.event === 'app_updates_heartbeat') return Promise.resolve()
  if (message.event === 'notification_projection_changed') {
    return invalidateNotifications(queryClient, userId, { throwOnError: true })
  }
  if (message.event === 'ledger_projection_changed') {
    return invalidateLedgerDerivedQueries(queryClient)
  }
  if (message.event === 'app_updates_ready') {
    return Promise.all([
      invalidateAutomationState(queryClient),
      invalidateLedgerDerivedQueries(queryClient),
      invalidateNotifications(queryClient, userId, { throwOnError: true }),
    ])
  }
  return invalidateAutomationProjection(queryClient, message.automation_id)
}

export function AppUpdatesBridge() {
  const { me, status } = useUserAuth()
  const queryClient = useQueryClient()
  const userId = me?.id

  useEffect(() => {
    if (status !== 'authed' || !userId) return
    const refreshReadState = () => {
      void queryClient.invalidateQueries({ queryKey: automationKeys.runLists() })
    }
    window.addEventListener(CHAT_SESSION_LIST_INVALIDATED_EVENT, refreshReadState)
    return () => window.removeEventListener(CHAT_SESSION_LIST_INVALIDATED_EVENT, refreshReadState)
  }, [queryClient, status, userId])

  useEffect(() => {
    if (status !== 'authed' || !userId) return

    const ownerId = userId
    const local = isLocalAppMode()
    let connecting = false
    let rejectedToken: string | null | undefined
    let refreshedToken: string | undefined
    let disposed = false
    let socket: WebSocket | null = null
    let reconnectTimer: ReturnType<typeof setTimeout> | null = null
    let heartbeatDeadline: ReturnType<typeof setTimeout> | null = null
    let reconnectAttempt = 0

    function clearHeartbeatDeadline() {
      if (!heartbeatDeadline) return
      clearTimeout(heartbeatDeadline)
      heartbeatDeadline = null
    }

    function armHeartbeatDeadline(current: WebSocket) {
      clearHeartbeatDeadline()
      heartbeatDeadline = setTimeout(() => {
        heartbeatDeadline = null
        if (!disposed && socket === current) current.close()
      }, APP_UPDATES_DEADLINE_MS)
    }

    function scheduleReconnect() {
      if (disposed || reconnectTimer) return
      reconnectAttempt += 1
      const delay = Math.min(1_000 * 2 ** (reconnectAttempt - 1), 15_000)
      reconnectTimer = setTimeout(() => {
        reconnectTimer = null
        void connect()
      }, delay)
    }

    async function connect() {
      if (connecting || socket || disposed) return
      connecting = true
      refreshedToken = undefined
      try {
        const credentials = local ? null : await getSupabaseAccessContext()
        if (disposed || (credentials?.userId && credentials.userId !== ownerId)) return
        const accessToken = credentials?.accessToken ?? null
        if (accessToken === rejectedToken) return
        rejectedToken = undefined

        const current = new WebSocket(apiWebSocketUrl('/updates/ws'), [VESTRY_WS_SUBPROTOCOL])
        socket = current
        current.onopen = () => {
          if (socket !== current) return
          armHeartbeatDeadline(current)
          current.send(
            JSON.stringify({
              schema_version: 1,
              type: 'app_updates_subscribe',
              online: navigator.onLine,
              ...(accessToken ? { access_token: accessToken } : {}),
            })
          )
        }
        current.onmessage = (event) => {
          if (socket !== current) return
          let message: AppUpdatesMessage
          try {
            message = parseAppUpdatesMessage(event.data)
          } catch (cause) {
            current.onmessage = null
            captureTelemetryError(cause, 'app_updates_protocol_invalid', { api_route: '/updates/ws' })
            current.close()
            return
          }
          armHeartbeatDeadline(current)
          void applyAppUpdatesMessage(queryClient, message, ownerId).then(
            () => {
              // Opening the socket is insufficient: reconnect is complete only
              // after the authoritative inbox snapshot has been read.
              if (!disposed && socket === current && message.event === 'app_updates_ready') {
                reconnectAttempt = 0
              }
            },
            (cause) => {
              if (disposed || socket !== current || isCancelledError(cause)) return
              if (!getApiFailureReporting(cause)) {
                captureTelemetryError(cause, 'app_updates_refresh_failed', {
                  api_route: '/updates/ws',
                  event: message.event,
                })
              }
              // LISTEN/NOTIFY hints are transient. A failed REST read has not
              // applied this hint; reconnect reuses the full-snapshot boundary.
              current.close(4001, 'Projection refresh failed')
            }
          )
        }
        current.onclose = (event) => {
          if (disposed || socket !== current) return
          clearHeartbeatDeadline()
          socket = null
          if (!local && event.code === 4401) {
            rejectedToken = accessToken
            // The rotation can precede the server's rejection of the old token.
            if (refreshedToken && refreshedToken !== rejectedToken) scheduleReconnect()
            return
          }
          if ([1008, 4400, 4401, 4403, 4500].includes(event.code)) {
            if (event.code === 4400) {
              captureTelemetryError(new Error('Malformed update subscription'), 'app_updates_protocol_invalid', { api_route: '/updates/ws' })
            }
            return
          }
          scheduleReconnect()
        }
      } catch (cause) {
        if (!disposed && !getApiFailureReporting(cause)) {
          captureTelemetryError(cause, 'app_updates_connect_failed', { api_route: '/updates/ws' })
        }
        scheduleReconnect()
      } finally {
        connecting = false
      }
    }

    const authChanges = !local && supabase?.auth.onAuthStateChange((event, session) => {
      if (disposed || event !== 'TOKEN_REFRESHED' || session?.user.id !== ownerId) return
      refreshedToken = session.access_token
      if (rejectedToken !== undefined && refreshedToken !== rejectedToken) scheduleReconnect()
    })

    function updateActivity() {
      if (socket?.readyState === WebSocket.OPEN) {
        socket.send(JSON.stringify({ type: 'background_work_activity', online: navigator.onLine }))
      }
      if (navigator.onLine) {
        toast.dismiss('background-work-offline')
        if (!socket && !reconnectTimer) void connect()
      } else {
        toast.info('Background tasks are waiting for a connection', {
          icon: toastIcons.queue,
          id: 'background-work-offline',
          description: 'Automations and memory will continue when Vestry is open and online.',
        })
      }
    }
    window.addEventListener('online', updateActivity)
    window.addEventListener('offline', updateActivity)
    void connect()
    return () => {
      disposed = true
      if (authChanges) authChanges.data.subscription.unsubscribe()
      window.removeEventListener('online', updateActivity)
      window.removeEventListener('offline', updateActivity)
      toast.dismiss('background-work-offline')
      if (reconnectTimer) clearTimeout(reconnectTimer)
      clearHeartbeatDeadline()
      socket?.close()
    }
  }, [queryClient, status, userId])

  return null
}
