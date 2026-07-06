import type {
  ToolPermissionRequestEvent,
  ToolPermissionResolvedEvent,
} from '@/shared/api/streaming'

export type ToolPermissionStatus = 'pending' | 'allowed' | 'denied' | 'passthrough'

export type ToolPermissionState = {
  callId: string
  toolName: string
  arguments: Record<string, unknown>
  decision: ToolPermissionResolvedEvent['decision'] | 'ask'
  status: ToolPermissionStatus
  reason?: string | null
  matchedRule?: string | null
}

export type ToolPermissionRuntimeEvent = ToolPermissionRequestEvent | ToolPermissionResolvedEvent
