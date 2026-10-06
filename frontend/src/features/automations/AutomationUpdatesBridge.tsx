import { toastIcons } from '@/components/ui/toast-icons'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { CHAT_SESSION_LIST_INVALIDATED_EVENT } from '@/features/chat/sessionListLifecycle'
import { getSupabaseAccessToken } from '@/lib/supabaseClient'
import { isLocalAppMode } from '@/shared/api/runtime'
import { VESTRY_WS_SUBPROTOCOL, apiWebSocketUrl } from '@/shared/api/websocket'
import { type QueryClient, useQueryClient } from '@tanstack/react-query'
import { useEffect } from 'react'
import { z } from 'zod'
import { toast } from 'sonner'
import { automationKeys, invalidateAutomationProjection, invalidateAutomationState } from './hooks'

const AutomationProjectionChangedSchema = z.object({
  schema_version: z.literal(1),
  event: z.literal('automation_projection_changed'),
  automation_id: z.string().uuid(),
  updated_at: z.string().datetime(),
})

const AutomationUpdatesReadySchema = z.object({
  schema_version: z.literal(1),
  event: z.literal('automation_updates_ready'),
})

const AutomationUpdatesHeartbeatSchema = z.object({
  schema_version: z.literal(1),
  event: z.literal('automation_updates_heartbeat'),
})

const AutomationUpdatesMessageSchema = z.discriminatedUnion('event', [
  AutomationProjectionChangedSchema,
  AutomationUpdatesReadySchema,
  AutomationUpdatesHeartbeatSchema,
])

const AUTOMATION_UPDATES_DEADLINE_MS = 55_000

export type AutomationUpdatesMessage = z.infer<typeof AutomationUpdatesMessageSchema>

function parseAutomationUpdatesMessage(value: string): AutomationUpdatesMessage | null {
  try {
    const parsed = AutomationUpdatesMessageSchema.safeParse(JSON.parse(value))
    return parsed.success ? parsed.data : null
  } catch {
    return null
  }
}

export function applyAutomationUpdatesMessage(
  queryClient: QueryClient,
  message: AutomationUpdatesMessage
) {
  if (message.event === 'automation_updates_heartbeat') return Promise.resolve()
  if (message.event === 'automation_updates_ready') {
    return invalidateAutomationState(queryClient)
  }
  return invalidateAutomationProjection(queryClient, message.automation_id)
}

export function AutomationUpdatesBridge() {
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
      }, AUTOMATION_UPDATES_DEADLINE_MS)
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
      try {
        const accessToken = isLocalAppMode() ? null : await getSupabaseAccessToken()
        if (disposed) return

        const current = new WebSocket(apiWebSocketUrl('/automations/ws'), [VESTRY_WS_SUBPROTOCOL])
        socket = current
        current.onopen = () => {
          if (socket !== current) return
          reconnectAttempt = 0
          armHeartbeatDeadline(current)
          current.send(
            JSON.stringify({
              schema_version: 1,
              type: 'automation_updates_subscribe',
              online: navigator.onLine,
              ...(accessToken ? { access_token: accessToken } : {}),
            })
          )
        }
        current.onmessage = (event) => {
          if (socket !== current) return
          if (typeof event.data !== 'string') return
          const message = parseAutomationUpdatesMessage(event.data)
          if (!message) return
          armHeartbeatDeadline(current)
          void applyAutomationUpdatesMessage(queryClient, message)
        }
        current.onerror = () => current.close()
        current.onclose = () => {
          if (disposed || socket !== current) return
          clearHeartbeatDeadline()
          socket = null
          scheduleReconnect()
        }
      } catch {
        scheduleReconnect()
      }
    }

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
