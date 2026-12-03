import {
  type ChatStreamContextValue,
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

interface SubmissionResult {
  threadId?: string
  accepted: boolean
}
type ForkTurnSubmission = Omit<ChatTurnSubmission, 'clientUserMessageId'>

interface UseAgentAnalyzeStreamResult {
  /** Explicit Stop only — never used for session switches (the run is server-owned). */
  interruptActiveRun: () => Promise<void>
  handleFollowUp: (action: SuggestedAction) => Promise<void>
  handleSend: (
    payload?: ChatTurnSendPayload, clientUserMessageId?: string
  ) => Promise<Awaited<ReturnType<ChatStreamContextValue['submitTurn']>> | null>
  handleRegenerate: (messageId: number) => Promise<SubmissionResult | null>
  forkAndSubmitTurn: (
    submission: ForkTurnSubmission,
  ) => Promise<SubmissionResult>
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
  const { store, submitTurn, forkThread, revertThread, interruptTurn, sendToolPermission } =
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
    async (payload?: ChatTurnSendPayload, clientUserMessageId: string = crypto.randomUUID()) => {
      const query = payload?.query ?? input
      const queryMentions = payload?.mentions ?? mentions
      const images = payload?.images ?? []
      const files = payload?.files ?? []
      if (!query.trim() && images.length === 0 && files.length === 0) {
        return null
      }

      const selectedModel = getModelById(modelPreference)
      return submitTurn(sessionId, {
        clientUserMessageId,
        ...(payload?.queue ? { queue: true } : {}),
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

  // A suggestion is a new intent, independent of any in-progress composer edit.
  const handleFollowUp = useCallback(
    async (action: SuggestedAction) => {
      await sendTurn({ query: action.label, mentions: [], images: [], files: [] })
    },
    [sendTurn]
  )

  const forkAndSubmitTurn = useCallback(
    async (input: ForkTurnSubmission): Promise<SubmissionResult> => {
      const threadId = await forkThread(sessionId,
        [...(input.images ?? []), ...(input.files ?? [])].map((file) => file.sourceId))
      // Once created, the side conversation owns the input and any retry.
      const outcome = await submitTurn(threadId, { ...input, clientUserMessageId: crypto.randomUUID() })
      return { threadId, accepted: outcome !== 'failed' }
    },
    [forkThread, sessionId, submitTurn]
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

      const userMessage = chatHistory.find(message =>
        message.role === 'user' && message.interactionId === target.interactionId)
      if (!userMessage) {
        return null
      }

      await revertThread(sessionId, target.interactionId)
      const result = await sendTurn({
        query: userMessage.content, mentions: userMessage.mentions ?? [],
        images: userMessage.images, files: userMessage.files,
      })
      return { accepted: result !== null && result !== 'failed' }
    },
    [revertThread, sendTurn, readMessages, sessionId]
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
    handleSend: sendTurn,
    handleRegenerate,
    forkAndSubmitTurn,
    handleToolPermissionDecision,
    handleAskUserQuestionSubmit,
  }
}
