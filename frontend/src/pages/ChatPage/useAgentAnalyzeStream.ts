import { useChatStream } from '@/components/chat/ChatStreamProvider'
import { runAutomationNow } from '@/features/automations/api'
import { invalidateChatSessionList } from '@/features/chat/sessionListLifecycle'
import { type Dispatch, type SetStateAction, useCallback } from 'react'
import { toast } from 'sonner'
import { chatModelReasoningEffort, getModelById } from './chatModelSelection'
import { chatPageActions } from './chatPageReducer'
import type { ChatMention } from './mentions/types'
import type { ChatMessage, ToolPermissionState } from './types'

interface UseAgentAnalyzeStreamOptions {
  input: string
  setInput: Dispatch<SetStateAction<string>>
  mentions: ChatMention[]
  setMentions: (mentions: ChatMention[]) => void
  sessionId: string
  currentRoute?: string | null
  modelPreference: string
  onThreadForked: (threadId: string) => void
}

interface UseAgentAnalyzeStreamResult {
  /** Explicit Stop only — never used for session switches (the run is server-owned). */
  interruptActiveRun: () => Promise<void>
  handleSend: (payload?: { query: string; mentions: ChatMention[] }) => Promise<void>
  handleEditMessage: (messageId: number, newContent: string) => Promise<void>
  handleRegenerate: (messageId: number) => Promise<void>
  handleToolPermissionDecision: (
    messageId: number,
    permission: ToolPermissionState,
    approved: boolean
  ) => Promise<void>
  handleAskUserQuestionSubmit: (
    messageId: number,
    permission: ToolPermissionState,
    answers: Record<string, string>
  ) => Promise<void>
}

const resolvedToolPermissionState = (
  permission: ToolPermissionState,
  approved: boolean
): ToolPermissionState => {
  if (approved) {
    return {
      ...permission,
      decision: 'allow',
      status: 'allowed',
      reason: permission.reason ?? 'User approved the action.',
      matchedRule: permission.matchedRule ?? 'user-decision',
    }
  }

  return {
    ...permission,
    decision: 'deny',
    status: 'denied',
    reason: 'User denied the action.',
    matchedRule: permission.matchedRule ?? 'user-decision',
  }
}

const mentionsStillPresent = (query: string, mentions: ChatMention[] | undefined): ChatMention[] =>
  (mentions ?? []).filter((mention) => query.includes(`@${mention.label_snapshot}`))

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
    toast.success('Automation run queued')
  } catch (error) {
    toast.error('Could not queue this Automation run', {
      description: error instanceof Error ? error.message : 'Try again in a moment.',
    })
  }
}

export function useAgentAnalyzeStream({
  input,
  setInput,
  mentions,
  setMentions,
  sessionId,
  currentRoute,
  modelPreference,
  onThreadForked,
}: UseAgentAnalyzeStreamOptions): UseAgentAnalyzeStreamResult {
  // Session binding (connect / replay) is owned by the controller — it knows
  // fresh-vs-restore and `?new=1`. The hook only sends ops + drives the store.
  const { store, submitTurn, forkThread, interruptTurn, sendToolPermission } = useChatStream()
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

  const handleSend = useCallback(
    async (payload?: { query: string; mentions: ChatMention[] }) => {
      const query = payload?.query ?? input
      const queryMentions = payload?.mentions ?? mentions
      if (!query.trim()) {
        return
      }

      const requestId = crypto.randomUUID()
      setInput('')
      setMentions([])

      const selectedModel = getModelById(modelPreference)
      await submitTurn(sessionId, {
        clientUserMessageId: requestId,
        query,
        mentions: queryMentions,
        model: selectedModel.providerModel,
        effort: codexEffort(modelPreference),
        currentRoute,
      })
    },
    [input, mentions, currentRoute, modelPreference, submitTurn, sessionId, setInput, setMentions]
  )

  const handleEditMessage = useCallback(
    async (messageId: number, newContent: string) => {
      const chatHistory = readMessages()
      const targetIndex = chatHistory.findIndex(
        (message) => message.id === messageId && message.role === 'user'
      )
      const target = targetIndex >= 0 ? chatHistory[targetIndex] : undefined
      const query = newContent.trim()
      if (!target?.interactionId || !query) {
        return
      }

      const selectedModel = getModelById(modelPreference)
      const editedUserMessage: ChatMessage = {
        ...target,
        content: query,
        mentions: mentionsStillPresent(query, target.mentions),
      }
      setInput('')
      setMentions([])

      const requestId = crypto.randomUUID()
      const forkedThreadId = await forkThread(sessionId, target.interactionId)
      onThreadForked(forkedThreadId)
      await submitTurn(forkedThreadId, {
        clientUserMessageId: requestId,
        query,
        mentions: editedUserMessage.mentions ?? [],
        model: selectedModel.providerModel,
        effort: codexEffort(modelPreference),
        currentRoute,
      })
    },
    [
      currentRoute,
      modelPreference,
      forkThread,
      onThreadForked,
      readMessages,
      submitTurn,
      sessionId,
      setInput,
      setMentions,
    ]
  )

  const handleRegenerate = useCallback(
    async (messageId: number) => {
      const chatHistory = readMessages()
      const targetIndex = chatHistory.findIndex(
        (message) => message.id === messageId && message.role === 'strategist'
      )
      const target = targetIndex >= 0 ? chatHistory[targetIndex] : undefined
      if (!target?.interactionId) {
        return
      }

      const sourceAutomationId = automationIdFromAttemptSession(sessionId)
      if (sourceAutomationId) {
        await queueAutomationRerun(sourceAutomationId)
        return
      }

      let userIndex = targetIndex - 1
      while (userIndex >= 0 && chatHistory[userIndex]?.role !== 'user') {
        userIndex -= 1
      }
      const userMessage = userIndex >= 0 ? chatHistory[userIndex] : undefined
      if (!userMessage) {
        return
      }

      const selectedModel = getModelById(modelPreference)
      const requestId = crypto.randomUUID()
      const forkedThreadId = await forkThread(sessionId, target.interactionId)
      onThreadForked(forkedThreadId)
      await submitTurn(forkedThreadId, {
        clientUserMessageId: requestId,
        query: userMessage.content,
        mentions: userMessage.mentions ?? [],
        model: selectedModel.providerModel,
        effort: codexEffort(modelPreference),
        currentRoute,
      })
    },
    [currentRoute, forkThread, modelPreference, onThreadForked, readMessages, sessionId, submitTurn]
  )

  // VES-168 B4: the run is long-lived, so the in-process permission waiter is
  // always present. Resolving is one correlated request — the same live
  // turn resumes and keeps streaming into the resident ingest; no re-run.
  const handleToolPermissionDecision = useCallback(
    async (messageId: number, permission: ToolPermissionState, approved: boolean) => {
      store.dispatch(
        sessionId,
        chatPageActions.upsertToolPermission(
          messageId,
          resolvedToolPermissionState(permission, approved)
        )
      )
      await sendToolPermission({
        callId: permission.callId,
        approved,
      })
    },
    [sendToolPermission, sessionId, store]
  )

  const handleAskUserQuestionSubmit = useCallback(
    async (messageId: number, permission: ToolPermissionState, answers: Record<string, string>) => {
      const merged: ToolPermissionState = {
        ...permission,
        arguments: { ...permission.arguments, answers },
      }
      store.dispatch(
        sessionId,
        chatPageActions.upsertToolPermission(messageId, resolvedToolPermissionState(merged, true))
      )
      await sendToolPermission({
        callId: permission.callId,
        approved: true,
        answers,
      })
    },
    [sendToolPermission, sessionId, store]
  )

  return {
    interruptActiveRun,
    handleSend,
    handleEditMessage,
    handleRegenerate,
    handleToolPermissionDecision,
    handleAskUserQuestionSubmit,
  }
}
