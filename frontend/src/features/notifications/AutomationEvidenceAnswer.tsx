import { useQuery } from '@tanstack/react-query'
import { useNavigate } from 'react-router'
import { Button } from '@/components/ui/Button'
import { useUserAuth } from '@/contexts/UserAuthContext'
import type { AutomationAttempt, AutomationRunResult } from '@/features/automations/types'
import { StructuredStrategistRow } from '@/pages/ChatPage/StructuredStrategistRow'
import {
  buildChatHistoryFromHistory,
  type SessionHistoryItem,
} from '@/pages/ChatPage/chatStreamUtils'
import { customFetch } from '@/shared/api'

/** Use the Chat replay boundary, never reconstruct evidence from display text. */
export function automationAnswerFromHistory(
  history: SessionHistoryItem[],
  attempt: Pick<AutomationAttempt, 'chat_run_id' | 'session_id'>,
  result: AutomationRunResult | null
) {
  const matches = history.filter((row) =>
    result
      ? row.document?.document_id === result.document_id
      : row.attribution?.run_id === attempt.chat_run_id
  )
  if (matches.length !== 1) throw new Error('The saved answer is unavailable')
  const row = matches[0]
  if (
    row.success === false ||
    !row.document ||
    !row.attribution ||
    row.attribution.session_id !== attempt.session_id ||
    row.attribution.run_id !== attempt.chat_run_id ||
    (result && row.document.digest !== result.document_digest)
  ) {
    throw new Error('The saved answer does not match this run')
  }
  const message = buildChatHistoryFromHistory([row], 0).find(
    (candidate) => candidate.document?.document_id === row.document!.document_id
  )
  if (!message) throw new Error('The saved answer is unavailable')
  return message
}

export function AutomationEvidenceAnswer({
  attempt,
  result,
}: {
  attempt: AutomationAttempt
  result: AutomationRunResult | null
}) {
  const { me } = useUserAuth()
  const navigate = useNavigate()
  const answer = useQuery({
    queryKey: [
      'automations',
      me?.id,
      'evidence-answer',
      attempt.session_id,
      attempt.chat_run_id,
      result?.document_digest,
    ],
    queryFn: async ({ signal }) => {
      const params = new URLSearchParams()
      if (result) params.set('document_id', result.document_id)
      const history = await customFetch<SessionHistoryItem[]>(
        `/agents/sessions/${encodeURIComponent(attempt.session_id)}/history?${params}`,
        {},
        signal
      )
      return automationAnswerFromHistory(history, attempt, result)
    },
    enabled: Boolean(me?.authenticated && attempt.session_id),
    staleTime: 30_000,
  })
  if (answer.isPending)
    return (
      <span hidden data-notification-detail-loading />
    )
  if (answer.isError)
    return (
      <div role="alert" className="flex items-center gap-3 text-sm text-muted-foreground">
        Could not load the saved answer
        <Button size="xs" variant="ghost" onClick={() => void answer.refetch()}>
          Retry
        </Button>
      </div>
    )
  return (
    <StructuredStrategistRow
      key={answer.data.interactionId}
      msg={answer.data}
      onToolPermissionDecision={() =>
        navigate(`/chat?session=${encodeURIComponent(attempt.session_id)}`)
      }
    />
  )
}
