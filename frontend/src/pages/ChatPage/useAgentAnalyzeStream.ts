import {
  type ChatStreamContextValue,
  isDefiniteStartRejection,
  useChatStream,
} from '@/components/chat/ChatStreamProvider'
import type { ChatTurnSendPayload, ChatTurnSubmission } from '@/components/chat/chatTurnQueue'
import { toastIcons } from '@/components/ui/toast-icons'
import { runAutomationNow } from '@/features/automations/api'
import { invalidateChatSessionList } from '@/features/chat/sessionListLifecycle'
import { useCallback } from 'react'
import { toast } from 'sonner'
import type { SuggestedAction } from './AnswerFollowUps'
import { chatModelReasoningEffort, getModelById } from './chatModelSelection'
import type { ChatMention } from './mentions/types'
import type { ChatMessage, ToolPermissionState } from './types'

interface UseAgentAnalyzeStreamOptions {
  input: string
  mentions: ChatMention[]
  sessionId: string
  currentRoute?: string | null
  modelPreference: string
}

export interface ForkSubmissionReceipt {
  threadId: string
  accepted: boolean
}
type ForkTurnSubmission = Omit<ChatTurnSubmission, 'clientUserMessageId'>

interface UseAgentAnalyzeStreamResult {
  /** Explicit Stop only — never used for session switches (the run is server-owned). */
  interruptActiveRun: () => Promise<void>
  handleFollowUp: (action: SuggestedAction) => Promise<void>
  handleSend: (
    payload?: ChatTurnSendPayload
  ) => Promise<Awaited<ReturnType<ChatStreamContextValue['submitTurn']>> | null>
  handleEditMessage: (
    turnId: string,
    payload: ChatTurnSendPayload
  ) => Promise<ForkSubmissionReceipt | null>
  handleRegenerate: (messageId: number) => Promise<ForkSubmissionReceipt | null>
  forkAndSubmitTurn: (
    submission: ForkTurnSubmission,
    beforeTurnId?: string
  ) => Promise<ForkSubmissionReceipt>
  handleToolPermissionDecision: (
    messageId: number,
    permission: ToolPermissionState,
    approved: boolean,
    answers?: Record<string, string>
  ) => Promise<void>
  handleAskUserQuestionSubmit: (
    messageId: number,
    permission: ToolPermissionState,
    answers: Record<string, string>
  ) => Promise<void>
}

const codexEffort = (modelPreference: string): string => {
  const effort = chatModelReasoningEffort(modelPreference)
  return effort === 'off' ? 'none' : effort
}

const AUTOMATION_ATTEMPT_SESSION_PATTERN =
  /^automation:([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}):run:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}:attempt:[1-9][0-9]*$/i

const automationIdFromAttemptSession = (sessionId: string): string | null =>
  AUTOMATION_ATTEMPT_SESSION_PATTERN.exec(sessionId)?.[1] ?? null

const queueAutomationRerun = async (automationId: string): Promise<void> => {
  try {
    await runAutomationNow(automationId)
    invalidateChatSessionList()
    toast.success('Automation run queued', { icon: toastIcons.queue })
  } catch (error) {
    toast.error('Could not queue this Automation run', {
      description: error instanceof Error ? error.message : 'Try again in a moment.',
    })
  }
}

export function useAgentAnalyzeStream({
  input,
  mentions,
  sessionId,
  currentRoute,
  modelPreference,
}: UseAgentAnalyzeStreamOptions): UseAgentAnalyzeStreamResult {
  // Session binding (connect / replay) is owned by the controller — it knows
  // fresh-vs-restore and `?new=1`. The hook only sends ops + drives the store.
  const { store, submitTurn, forkThread, removeQueuedTurn, interruptTurn, sendToolPermission } =
    useChatStream()
  // Read the transcript at call time rather than closing over it: a streaming
  // delta replaces the message array many times per turn, and any handler that
  // depends on it hands every memoized transcript row a new prop identity.
  const readMessages = useCallback(
    (): ChatMessage[] => store.getSnapshot(sessionId).messages,
    [sessionId, store]
  )

  // Explicit Stop waits for the server-owned interrupted terminal. The local
  // transcript is never cleared speculatively, so reasoning already delivered
  // remains visible and replayable.
  const interruptActiveRun = useCallback(async () => {
    await interruptTurn(sessionId)
  }, [interruptTurn, sessionId])

  const sendTurn = useCallback(
    async (payload?: ChatTurnSendPayload) => {
      const query = payload?.query ?? input
      const queryMentions = payload?.mentions ?? mentions
      const images = payload?.images ?? []
      const files = payload?.files ?? []
      if (!query.trim() && images.length === 0 && files.length === 0) {
        return null
      }

      const requestId = crypto.randomUUID()

      const selectedModel = getModelById(modelPreference)
      return submitTurn(sessionId, {
        clientUserMessageId: requestId,
        query,
        mentions: queryMentions,
        images,
        files,
        model: selectedModel.providerModel,
        effort: codexEffort(modelPreference),
        currentRoute,
        ...(payload?.financialMissionIntent
          ? { financialMissionIntent: payload.financialMissionIntent }
          : {}),
      })
    },
    [input, mentions, currentRoute, modelPreference, submitTurn, sessionId]
  )

  const handleSend = useCallback((payload?: ChatTurnSendPayload) => sendTurn(payload), [sendTurn])
  // A suggestion is a new intent, independent of any in-progress composer edit.
  const handleFollowUp = useCallback(
    async (action: SuggestedAction) => {
      await sendTurn({ query: action.label, mentions: [], images: [], files: [] })
    },
    [sendTurn]
  )

  const forkAndSubmitTurn = useCallback(
    async (input: ForkTurnSubmission, beforeTurnId?: string): Promise<ForkSubmissionReceipt> => {
      const submission: ChatTurnSubmission = { ...input, clientUserMessageId: crypto.randomUUID() }
      const forkedThreadId = await forkThread(
        sessionId,
        beforeTurnId,
        [...(submission.images ?? []), ...(submission.files ?? [])].map((file) => file.sourceId)
      )
      let rejected = false
      try {
        const outcome = await submitTurn(forkedThreadId, submission)
        if (outcome === 'failed') {
          rejected = true
          throw new Error(`Could not submit the message to conversation ${forkedThreadId}.`)
        }
        // Accepted and uncertain receipts both belong to this fork's durable queue.
        // Canonical replay reconciles the original client id; do not resubmit the source.
        return { threadId: forkedThreadId, accepted: true }
      } catch (error) {
        if (rejected || isDefiniteStartRejection(error)) {
          try {
            await removeQueuedTurn(forkedThreadId, submission.clientUserMessageId)
          } catch (cleanupError) {
            // The target still owns this retry. Returning it to the source as
            // well would create two actionable copies of the same input.
            toast.error(`The message remains in conversation ${forkedThreadId}`, {
              description:
                cleanupError instanceof Error
                  ? cleanupError.message
                  : 'Could not return this message to its source.',
            })
            return { threadId: forkedThreadId, accepted: false }
          }
        }
        // The remote fork is intentionally retained. A general DELETE cannot
        // distinguish a provisional branch from an admitted/completed turn.
        throw error
      }
    },
    [forkThread, removeQueuedTurn, sessionId, submitTurn]
  )

  const handleEditMessage = useCallback(
    async (turnId: string, payload: ChatTurnSendPayload) => {
      const query = payload.query.trim()
      if (
        !readMessages().some(
          (message) => message.role === 'user' && message.interactionId === turnId
        )
      )
        return null
      if (!query && !payload.images?.length && !payload.files?.length) return null

      const selectedModel = getModelById(modelPreference)
      return forkAndSubmitTurn(
        {
          query,
          mentions: payload.mentions,
          images: payload.images,
          files: payload.files,
          ...(payload.financialMissionIntent
            ? { financialMissionIntent: payload.financialMissionIntent }
            : {}),
          model: selectedModel.providerModel,
          effort: codexEffort(modelPreference),
          currentRoute,
        },
        turnId
      )
    },
    [currentRoute, modelPreference, forkAndSubmitTurn, readMessages]
  )

  const handleRegenerate = useCallback(
    async (messageId: number) => {
      const chatHistory = readMessages()
      const targetIndex = chatHistory.findIndex(
        (message) => message.id === messageId && message.role === 'strategist'
      )
      const target = targetIndex >= 0 ? chatHistory[targetIndex] : undefined
      if (!target?.interactionId) {
        return null
      }

      const sourceAutomationId = automationIdFromAttemptSession(sessionId)
      if (sourceAutomationId) {
        await queueAutomationRerun(sourceAutomationId)
        return null
      }

      let userIndex = targetIndex - 1
      while (userIndex >= 0 && chatHistory[userIndex]?.role !== 'user') {
        userIndex -= 1
      }
      const userMessage = userIndex >= 0 ? chatHistory[userIndex] : undefined
      if (!userMessage) {
        return null
      }

      const selectedModel = getModelById(modelPreference)
      return forkAndSubmitTurn(
        {
          query: userMessage.content,
          mentions: userMessage.mentions ?? [],
          images: userMessage.images,
          files: userMessage.files,
          model: selectedModel.providerModel,
          effort: codexEffort(modelPreference),
          currentRoute,
        },
        target.interactionId
      )
    },
    [currentRoute, forkAndSubmitTurn, modelPreference, readMessages, sessionId]
  )

  // VES-168 B4: the run is long-lived, so the in-process permission waiter is
  // always present. Resolving is one correlated request — the same live
  // turn resumes and keeps streaming into the resident ingest; no re-run.
  const handleToolPermissionDecision = useCallback(
    async (
      _messageId: number,
      permission: ToolPermissionState,
      approved: boolean,
      answers?: Record<string, string>
    ) => {
      await sendToolPermission({
        callId: permission.callId,
        approved,
        ...(answers ? { answers } : {}),
      })
    },
    [sendToolPermission]
  )

  const handleAskUserQuestionSubmit = useCallback(
    async (
      _messageId: number,
      permission: ToolPermissionState,
      answers: Record<string, string>
    ) => {
      await sendToolPermission({
        callId: permission.callId,
        approved: true,
        answers,
      })
    },
    [sendToolPermission]
  )

  return {
    interruptActiveRun,
    handleFollowUp,
    handleSend,
    handleEditMessage,
    handleRegenerate,
    forkAndSubmitTurn,
    handleToolPermissionDecision,
    handleAskUserQuestionSubmit,
  }
}
