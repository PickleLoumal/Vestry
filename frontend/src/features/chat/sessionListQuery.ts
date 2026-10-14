import { customFetch } from '@/shared/api'
import type { SessionSummary, SessionTitleStatus } from '@/shared/api/generated/model'
import { getApiBaseUrl } from '@/shared/api/runtime'
import { queryOptions } from '@tanstack/react-query'

export interface SessionInfo {
  id: string
  preview?: string
  customTitle?: string
  titleStatus?: SessionTitleStatus
  messageCount?: number
  createdAt?: string
  displayAt?: string
  proposalKinds?: string[]
  needsInput?: boolean
  automationId?: string
  automationName?: string
  automationDeleted?: boolean
  isProcessing?: boolean
  isUnread?: boolean
  isPinned?: boolean
  archivedAt?: string
}

function normalizeSessionSummary(session: SessionSummary): SessionInfo {
  const title = session.title?.trim() || undefined
  const titleStatus: SessionTitleStatus = {
    title_status: session.title_status ?? 'ready',
    title_source: session.title_source ?? 'fallback',
    title_error: session.title_error ?? null,
    title_updated_at: session.title_updated_at ?? null,
  }

  return {
    id: session.session_id,
    preview: `Session ${session.session_id.slice(0, 8)}`,
    customTitle: title,
    titleStatus,
    displayAt: session.last_activity_at ?? session.title_updated_at ?? undefined,
    proposalKinds: session.proposal_kinds ?? [],
    needsInput: session.needs_input ?? false,
    automationId: session.automation_id ?? undefined,
    automationName: session.automation_name ?? undefined,
    automationDeleted: session.automation_deleted ?? false,
    isProcessing: session.is_processing ?? false,
    isUnread: session.is_unread ?? false,
    isPinned: session.is_pinned ?? false,
    archivedAt: session.archived_at ?? undefined,
  }
}

/** The server's list is actor-wide, independent of the selected chat/ledger.
 * Keep its resident result in the existing authenticated QueryClient. Refresh
 * on each mount as before; retaining data does not introduce a freshness TTL.
 */
export function sessionListQueryOptions(actorId: string | null, apiBaseUrl = getApiBaseUrl()) {
  return queryOptions({
    queryKey: ['chat-session-list', apiBaseUrl, actorId, { archived: false, limit: 2000 }] as const,
    queryFn: async ({ signal }) => {
      const rows = await customFetch<SessionSummary[]>('/agents/sessions?limit=2000', {}, signal)
      return rows.map(normalizeSessionSummary)
    },
    enabled: actorId !== null,
    staleTime: 0,
    retry: false,
    networkMode: 'always',
    refetchOnMount: 'always',
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  })
}
