import type { AnswerDocument, AttributionGraphSnapshot } from '@/shared/api/attribution'
import { ProtocolViolation, parseAttributedAnswer } from '@/shared/api/attribution'
import type { ArtifactPayload, RuntimeStreamEvent, UsageSummary } from '@/shared/api/streaming'
import { normalizeToolDisplay } from '@/shared/api/streaming'
import { type ChatPageAction, chatPageActions } from './chatPageReducer'
import {
  proposalGroupFromToolOutput,
  runtimeEventToThinkingTimeline,
  safeRuntimeToolResultDisplay,
  toolPermissionFromRuntimeRequest,
  toolPermissionFromRuntimeResolved,
  upsertProposalGroups,
} from './chatStreamUtils'
import type { ProposalGroupView } from './proposals/types'
import type { RunTimelineItem, ThinkingTimelineEvent, ToolPermissionState } from './types'
import { getTimeCode } from './utils'

export interface RuntimeEventProjectionState {
  hasCommittedAnswer: boolean
  pendingDocument: AnswerDocument | null
  pendingAttribution: AttributionGraphSnapshot | null
  assistantMessageItems: Record<
    string,
    {
      text: string
      status: 'streaming' | 'completed'
    }
  >
  collectedArtifacts: ArtifactPayload[]
  collectedProposalGroups: ProposalGroupView[]
  /** Typed work activity supersedes the legacy skill-retrieval visibility row. */
  hasMatchingCapabilitiesActivity: boolean
  /** Open raw-thinking window identified by the server lifecycle protocol. */
  activeThinking: {
    windowId: string
    itemId: string
    text: string
    elapsedMs: number | null
    explicitLifecycle: boolean
  } | null
  /** Idempotency state for live-first events followed by their durable copy. */
  reasoningWindows: Record<string, { lastChunkSeq: number; completed: boolean }>
  /**
   * Highest `global_seq` already folded into this projection (VES-168). Used
   * to make projection idempotent across the replay→live boundary: a live
   * event whose cursor was already applied during replay is a no-op. Stays at
   * 0 for the SSE path, which has no `global_seq` and must not dedup.
   */
  maxSeenGlobalSeq: number
}

export type RuntimeEventProjectionEffect =
  | { type: 'thinking_chunks'; chunks: ThinkingTimelineEvent[] }
  | { type: 'tool_permission'; permission: ToolPermissionState }
  | { type: 'proposal_group'; group: ProposalGroupView }
  | { type: 'artifacts'; artifacts: ArtifactPayload[] }
  | { type: 'run_timeline_item'; item: RunTimelineItem }
  | { type: 'answer_preview_delta'; delta: string }
  | { type: 'answer_preview_retract'; chars: number }
  | { type: 'answer_preview_reset' }
  | {
      type: 'answer_document'
      document: AnswerDocument
      attribution: AttributionGraphSnapshot
    }
  | { type: 'reasoning_text'; text: string }
  | {
      type: 'assistant_done'
      interactionId: string
      document: AnswerDocument
      attribution: AttributionGraphSnapshot
      artifacts: ArtifactPayload[]
      proposalGroups: ProposalGroupView[]
      usage: UsageSummary | null
      durationMs: number | null
      providerModel: string | null
    }
  | { type: 'run_failed'; errorMessage: string }

export interface RuntimeEventProjectionOptions {
  timestamp?: number
  elapsedMs?: number
  /**
   * Session-monotonic cursor for this event (WS envelope). When provided and
   * `<= state.maxSeenGlobalSeq`, the event is treated as a duplicate and
   * projected as a no-op. Omit for the SSE path (no global cursor).
   */
  globalSeq?: number
}

export interface RuntimeEventProjection {
  state: RuntimeEventProjectionState
  effects: RuntimeEventProjectionEffect[]
  terminal: 'completed' | 'failed' | null
  startedThinking: boolean
}

export const createRuntimeEventProjectionState = (): RuntimeEventProjectionState => ({
  hasCommittedAnswer: false,
  pendingDocument: null,
  pendingAttribution: null,
  assistantMessageItems: {},
  collectedArtifacts: [],
  collectedProposalGroups: [],
  hasMatchingCapabilitiesActivity: false,
  activeThinking: null,
  reasoningWindows: {},
  maxSeenGlobalSeq: 0,
})

const NOOP_PROJECTION = (state: RuntimeEventProjectionState): RuntimeEventProjection => ({
  state,
  effects: [],
  terminal: null,
  startedThinking: false,
})

const jsonObject = (value: unknown): Record<string, unknown> | null =>
  value !== null && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null

const stringMap = (value: unknown): Record<string, string> => {
  const record = jsonObject(value)
  if (!record) return {}
  return Object.fromEntries(
    Object.entries(record).flatMap(([key, answer]) =>
      key.trim() && typeof answer === 'string' ? [[key, answer]] : []
    )
  )
}

const upsertArtifacts = (
  artifacts: ArtifactPayload[],
  artifact: ArtifactPayload
): ArtifactPayload[] => {
  const nextIndex = artifacts.findIndex((existing) => existing.artifact_id === artifact.artifact_id)
  if (nextIndex < 0) {
    return [...artifacts, artifact]
  }
  return artifacts.map((existing, index) => (index === nextIndex ? artifact : existing))
}

const withArtifacts = (
  state: RuntimeEventProjectionState,
  artifacts: ArtifactPayload[],
  effects: RuntimeEventProjectionEffect[]
): RuntimeEventProjectionState => {
  if (artifacts.length === 0) {
    return state
  }
  let collectedArtifacts = state.collectedArtifacts
  for (const artifact of artifacts) {
    collectedArtifacts = upsertArtifacts(collectedArtifacts, artifact)
  }
  effects.push({ type: 'artifacts', artifacts })
  return { ...state, collectedArtifacts }
}

/**
 * Deterministic answer ref derived from the interaction (run) id. Replaces the
 * old `REC-${random}` so a replayed/rebuilt turn and its live counterpart
 * produce the same ref (idempotent across the replay→live boundary).
 */
export const refForInteraction = (interactionId: string): string =>
  `REC-${(interactionId || '0000').replace(/-/g, '').slice(0, 4).toUpperCase()}`

export interface ApplyProjectionEffectsContext {
  dispatch: (action: ChatPageAction) => void
  /** Message id of the strategist (answer) row this turn streams into. */
  loadingMessageId: number
  /** Optional user row to backfill with the interaction id on completion. */
  userMessageId?: number
  /**
   * Thinking-chunk sink. The live path supplies a throttled batcher; the replay
   * rebuild omits it so chunks are flushed straight into the reducer.
   */
  addThinkingChunk?: (chunk: ThinkingTimelineEvent) => void
  /** Flush any buffered thinking chunks (live throttle) before a commit. */
  flushThinking?: () => void
  /**
   * Run-timeline sink. Reasoning and assistant-message deltas each emit one
   * timeline item per token, so the live path supplies a coalescing batcher;
   * the replay rebuild omits it and merges straight into the reducer.
   */
  addRunTimelineItem?: (item: RunTimelineItem) => void
  /** Flush any buffered run-timeline items (live throttle) before a commit. */
  flushRunTimeline?: () => void
  /** Override the committed answer ref (defaults to {@link refForInteraction}). */
  makeRef?: (interactionId: string) => string
  /** Timestamp stamped on the committed answer (defaults to {@link getTimeCode}). */
  timestamp?: string
  /** When the run failed, commit the error onto the loading row (default true). */
  commitErrorToMessage?: boolean
}

/**
 * Map projector effects onto reducer actions (VES-168 b-projector-decouple).
 * Decoupled from the hook's per-turn closure so the resident store can apply
 * the very same effects for both live ingest and replay rebuild. Throws on a
 * `run_failed` effect only when {@link ApplyProjectionEffectsContext.commitErrorToMessage}
 * is false, letting the caller decide how to surface the failure.
 */
export const applyProjectionEffects = (
  effects: RuntimeEventProjectionEffect[],
  ctx: ApplyProjectionEffectsContext
): void => {
  const {
    dispatch,
    loadingMessageId,
    userMessageId,
    addThinkingChunk,
    flushThinking,
    addRunTimelineItem,
    flushRunTimeline,
    makeRef = refForInteraction,
    timestamp,
    commitErrorToMessage = true,
  } = ctx

  for (const effect of effects) {
    switch (effect.type) {
      case 'thinking_chunks':
        if (addThinkingChunk) {
          for (const chunk of effect.chunks) {
            addThinkingChunk(chunk)
          }
        } else {
          dispatch(chatPageActions.appendThinkingChunks(loadingMessageId, effect.chunks))
        }
        break

      case 'artifacts':
        for (const artifact of effect.artifacts) {
          dispatch(chatPageActions.upsertArtifact(loadingMessageId, artifact))
        }
        break

      case 'run_timeline_item':
        if (addRunTimelineItem) {
          addRunTimelineItem(effect.item)
        } else {
          dispatch(chatPageActions.upsertRunTimelineItem(loadingMessageId, effect.item))
        }
        break

      case 'proposal_group':
        dispatch(chatPageActions.upsertProposalGroup(loadingMessageId, effect.group))
        break

      case 'tool_permission':
        dispatch(chatPageActions.upsertToolPermission(loadingMessageId, effect.permission))
        break

      case 'answer_document':
        dispatch(
          chatPageActions.setAttributedAnswer(loadingMessageId, effect.document, effect.attribution)
        )
        break

      case 'answer_preview_delta':
        dispatch(chatPageActions.appendAnswerPreview(loadingMessageId, effect.delta))
        break

      case 'answer_preview_retract':
        dispatch(chatPageActions.retractAnswerPreview(loadingMessageId, effect.chars))
        break

      case 'answer_preview_reset':
        dispatch(chatPageActions.resetAnswerPreview(loadingMessageId))
        break

      case 'reasoning_text':
        if (effect.text) {
          dispatch(chatPageActions.appendReasoningText(loadingMessageId, effect.text))
        }
        break

      case 'assistant_done':
        flushThinking?.()
        flushRunTimeline?.()
        dispatch(
          chatPageActions.commitAssistantDone({
            messageId: loadingMessageId,
            document: effect.document,
            attribution: effect.attribution,
            artifacts: effect.artifacts,
            proposalGroups: effect.proposalGroups,
            usage: effect.usage,
            durationMs: effect.durationMs,
            providerModel: effect.providerModel,
            interactionId: effect.interactionId,
            timestamp: timestamp ?? getTimeCode(),
            ref: makeRef(effect.interactionId),
          })
        )
        if (userMessageId !== undefined) {
          dispatch(chatPageActions.setMessageInteractionId(userMessageId, effect.interactionId))
        }
        break

      case 'run_failed':
        flushThinking?.()
        flushRunTimeline?.()
        if (commitErrorToMessage) {
          dispatch(chatPageActions.commitAssistantError(loadingMessageId, effect.errorMessage))
        } else {
          throw new Error(effect.errorMessage)
        }
        break
    }
  }
}

export const projectRuntimeEvent = (
  event: RuntimeStreamEvent,
  state: RuntimeEventProjectionState,
  options: RuntimeEventProjectionOptions = {}
): RuntimeEventProjection => {
  // Idempotent across replay→live: a WS event whose cursor was already folded
  // in is a no-op. Guarded on `globalSeq` presence so the SSE path (no cursor)
  // is unaffected.
  if (options.globalSeq !== undefined && options.globalSeq <= state.maxSeenGlobalSeq) {
    return NOOP_PROJECTION(state)
  }

  const reasoningWindowId =
    event.event === 'reasoning_window_started' ||
    event.event === 'reasoning_delta' ||
    event.event === 'reasoning_window_completed'
      ? event.window_id
      : null
  const reasoningProgress = reasoningWindowId
    ? state.reasoningWindows[reasoningWindowId]
    : undefined
  const isReasoningDuplicate =
    (event.event === 'reasoning_window_started' && reasoningProgress !== undefined) ||
    (event.event === 'reasoning_delta' &&
      reasoningProgress !== undefined &&
      event.chunk_seq <= reasoningProgress.lastChunkSeq) ||
    (event.event === 'reasoning_window_completed' && reasoningProgress?.completed === true)
  if (isReasoningDuplicate) {
    const nextState =
      options.globalSeq !== undefined && options.globalSeq > state.maxSeenGlobalSeq
        ? { ...state, maxSeenGlobalSeq: options.globalSeq }
        : state
    return NOOP_PROJECTION(nextState)
  }

  let nextState = state
  const effects: RuntimeEventProjectionEffect[] = []
  let terminal: RuntimeEventProjection['terminal'] = null

  const thinkingChunks = runtimeEventToThinkingTimeline(event, {
    timestamp: options.timestamp,
    elapsedMs: options.elapsedMs,
  })
  const isToolTimelineEvent = event.event === 'tool_call' || event.event === 'tool_result'
  const isRetrievalEvent = event.event === 'retrieval'
  const isOrderedActivityEvent =
    isRetrievalEvent && !(event.source === 'skill' && state.hasMatchingCapabilitiesActivity)
  const isDedicatedTimelineEvent =
    isRetrievalEvent ||
    event.event === 'run_started' ||
    event.event === 'work_update' ||
    event.event === 'work_activity' ||
    event.event === 'tool_permission_request' ||
    event.event === 'tool_permission_resolved' ||
    event.event === 'assistant_message_started' ||
    event.event === 'assistant_message_delta' ||
    event.event === 'assistant_message' ||
    event.event === 'answer_preview_delta' ||
    event.event === 'answer_preview_retract' ||
    event.event === 'answer_preview_reset' ||
    event.event === 'answer_document' ||
    event.event === 'verification' ||
    event.event === 'artifact' ||
    event.event === 'run_completed' ||
    event.event === 'run_failed'
  if (thinkingChunks.length > 0 && !isToolTimelineEvent && !isDedicatedTimelineEvent) {
    effects.push({ type: 'thinking_chunks', chunks: thinkingChunks })
  }

  // Explicit lifecycle events own window boundaries. Terminal events retain
  // only a fallback seal for interrupted/non-conforming providers.
  const sealsThinkingWindow = event.event === 'run_completed' || event.event === 'run_failed'
  if (nextState.activeThinking && sealsThinkingWindow) {
    effects.push({
      type: 'run_timeline_item',
      item: {
        kind: 'thinking',
        itemId: nextState.activeThinking.itemId,
        text: nextState.activeThinking.text,
        status: 'completed',
        durationMs: nextState.activeThinking.elapsedMs,
      },
    })
    nextState = { ...nextState, activeThinking: null }
  }

  if (isOrderedActivityEvent) {
    thinkingChunks.forEach((chunk, index) => {
      if (chunk.type !== 'log') {
        return
      }
      effects.push({
        type: 'run_timeline_item',
        item: {
          kind: 'activity',
          itemId: `${event.run_id}:${event.sequence}:${index}`,
          step: chunk,
        },
      })
    })
  }

  const toolTimelineItem = (): RunTimelineItem | null => {
    if (event.event !== 'tool_call' && event.event !== 'tool_result') {
      return null
    }
    const display =
      event.event === 'tool_result'
        ? safeRuntimeToolResultDisplay(event)
        : normalizeToolDisplay(event.display)
    if (display?.interaction_kind === 'question' || display?.hidden === true) {
      return null
    }
    const step = thinkingChunks.find(
      (chunk): chunk is Extract<ThinkingTimelineEvent, { type: 'log' }> => chunk.type === 'log'
    )
    if (!step) {
      return null
    }
    return {
      kind: 'tool',
      callId: event.call_id,
      toolName: event.tool_name,
      ...(event.item_id != null ? { itemId: event.item_id } : {}),
      ...(event.output_index != null ? { outputIndex: event.output_index } : {}),
      ...(event.provider_turn != null ? { providerTurn: event.provider_turn } : {}),
      step,
      display,
      ...(event.execution_group
        ? {
            executionGroup: {
              id: event.execution_group.id,
              mode: event.execution_group.mode,
              index: event.execution_group.index,
              size: event.execution_group.size,
            },
          }
        : {}),
    }
  }

  switch (event.event) {
    case 'run_started':
      effects.push({
        type: 'run_timeline_item',
        item: {
          kind: 'work_activity',
          itemId: `work:${event.run_id}:preparing`,
          activityKey: 'preparing',
          status: 'started',
          durationMs: null,
          metadata: {},
        },
      })
      break

    case 'work_activity':
      if (event.activity_key === 'matching_capabilities') {
        nextState = { ...nextState, hasMatchingCapabilitiesActivity: true }
      }
      effects.push({
        type: 'run_timeline_item',
        item: {
          kind: 'work_activity',
          itemId: event.item_id,
          activityKey: event.activity_key,
          status: event.status,
          durationMs: event.duration_ms,
          metadata: { ...event.metadata },
        },
      })
      break

    case 'reasoning_window_started': {
      nextState = {
        ...nextState,
        reasoningWindows: {
          ...nextState.reasoningWindows,
          [event.window_id]: { lastChunkSeq: -1, completed: false },
        },
        activeThinking: {
          windowId: event.window_id,
          itemId: event.window_id,
          text: '',
          elapsedMs: null,
          explicitLifecycle: true,
        },
      }
      effects.push({
        type: 'run_timeline_item',
        item: {
          kind: 'thinking',
          itemId: event.window_id,
          text: '',
          status: 'streaming',
          durationMs: null,
        },
      })
      break
    }

    case 'answer_preview_delta':
      effects.push({ type: 'answer_preview_delta', delta: event.delta })
      break

    case 'answer_preview_retract':
      effects.push({ type: 'answer_preview_retract', chars: event.chars })
      break

    case 'answer_preview_reset':
      effects.push({ type: 'answer_preview_reset' })
      break

    case 'work_update':
      effects.push({
        type: 'run_timeline_item',
        item: {
          kind: 'work_update',
          itemId: event.item_id,
          providerTurn: event.provider_turn,
          state: event.state,
          labelKey: event.label_key,
          relatedCallIds: [...event.related_call_ids],
        },
      })
      break

    case 'retrieval':
      break

    case 'tool_permission_request':
      {
        const display = normalizeToolDisplay(event.display)
        const permission = toolPermissionFromRuntimeRequest(event)
        effects.push({
          type: 'run_timeline_item',
          item: {
            kind: display?.interaction_kind === 'question' ? 'ask_question' : 'permission',
            callId: event.call_id,
            permission,
          },
        })
        effects.push({ type: 'tool_permission', permission })
      }
      break

    case 'tool_permission_resolved':
      {
        const display = normalizeToolDisplay(event.display)
        const permission = toolPermissionFromRuntimeResolved(event)
        effects.push({
          type: 'run_timeline_item',
          item: {
            kind: display?.interaction_kind === 'question' ? 'ask_question' : 'permission',
            callId: event.call_id,
            permission,
          },
        })
        effects.push({ type: 'tool_permission', permission })
      }
      break

    case 'assistant_message_started':
    case 'assistant_message_delta':
    case 'assistant_message': {
      const previous = nextState.assistantMessageItems[event.item_id]
      if (previous?.status === 'completed' && event.event !== 'assistant_message') {
        break
      }
      const projectedItem =
        event.event === 'assistant_message'
          ? { text: event.text, status: 'completed' as const }
          : event.event === 'assistant_message_delta'
            ? { text: `${previous?.text ?? ''}${event.delta}`, status: 'streaming' as const }
            : { text: previous?.text ?? '', status: 'streaming' as const }
      nextState = {
        ...nextState,
        assistantMessageItems: {
          ...nextState.assistantMessageItems,
          [event.item_id]: projectedItem,
        },
      }
      effects.push({
        type: 'run_timeline_item',
        item: {
          kind: 'commentary',
          itemId: event.item_id,
          phase: event.phase,
          text: projectedItem.text,
          status: projectedItem.status,
        },
      })
      break
    }

    case 'tool_call': {
      const item = toolTimelineItem()
      if (item) {
        effects.push({ type: 'run_timeline_item', item })
      }
      break
    }

    case 'tool_result': {
      const item = toolTimelineItem()
      if (item) {
        effects.push({ type: 'run_timeline_item', item })
      }
      if (
        normalizeToolDisplay(event.display)?.interaction_kind === 'question' &&
        event.status === 'success'
      ) {
        const output = jsonObject(event.output)
        const answersById = stringMap(output?.answers_by_id)
        const answers =
          Object.keys(answersById).length > 0 ? answersById : stringMap(output?.answers)
        if (Object.keys(answers).length > 0) {
          const argumentsFromResult: Record<string, unknown> = {
            answers,
            ...(Array.isArray(output?.questions) ? { questions: output.questions } : {}),
            ...(typeof output?.request_id === 'string' ? { request_id: output.request_id } : {}),
          }
          const permission: ToolPermissionState = {
            callId: event.call_id,
            toolName: event.tool_name,
            arguments: argumentsFromResult,
            decision: 'allow',
            status: 'allowed',
            reason: null,
            matchedRule: null,
          }
          effects.push({
            type: 'run_timeline_item',
            item: {
              kind: 'ask_question',
              callId: event.call_id,
              permission,
            },
          })
          effects.push({ type: 'tool_permission', permission })
        }
      }
      const proposalGroup = proposalGroupFromToolOutput(event.tool_name, event.output)
      if (proposalGroup) {
        nextState = {
          ...nextState,
          collectedProposalGroups: upsertProposalGroups(
            nextState.collectedProposalGroups,
            proposalGroup
          ),
        }
        effects.push({
          type: 'run_timeline_item',
          item: {
            kind: 'proposal',
            groupId: proposalGroup.group_id,
            proposalGroup,
          },
        })
        effects.push({ type: 'proposal_group', group: proposalGroup })
      }
      nextState = withArtifacts(nextState, event.artifacts, effects)
      break
    }

    case 'verification':
      {
        const step = thinkingChunks.find(
          (chunk): chunk is Extract<ThinkingTimelineEvent, { type: 'log' }> => chunk.type === 'log'
        )
        if (step) {
          effects.push({
            type: 'run_timeline_item',
            item: {
              kind: 'verification',
              itemId: `${event.run_id}:${event.sequence}`,
              verifier: event.verifier ?? 'verification',
              status: event.status,
              summary: event.summary,
              step,
            },
          })
        }
      }
      break

    case 'reasoning_delta': {
      if (!event.delta) {
        break
      }
      const active = nextState.activeThinking ?? {
        windowId: event.window_id,
        itemId: event.window_id,
        text: '',
        elapsedMs: null,
        explicitLifecycle: true,
      }
      const opened = {
        ...active,
        text: `${active.text}${event.delta}`,
        elapsedMs: typeof event.elapsed_ms === 'number' ? event.elapsed_ms : active.elapsedMs,
      }
      nextState = {
        ...nextState,
        activeThinking: opened,
        reasoningWindows: {
          ...nextState.reasoningWindows,
          [event.window_id]: { lastChunkSeq: event.chunk_seq, completed: false },
        },
      }
      effects.push({
        type: 'run_timeline_item',
        item: {
          kind: 'thinking',
          itemId: opened.itemId,
          text: opened.text,
          status: 'streaming',
          durationMs: opened.elapsedMs,
        },
      })
      break
    }

    case 'reasoning_window_completed': {
      const active = nextState.activeThinking
      if (active?.windowId === event.window_id) {
        effects.push({
          type: 'run_timeline_item',
          item: {
            kind: 'thinking',
            itemId: active.itemId,
            text: active.text,
            status: event.status,
            durationMs: event.duration_ms,
            finishReason: event.finish_reason,
            reasoningTokens: event.reasoning_tokens,
          },
        })
      }
      nextState = {
        ...nextState,
        activeThinking: active?.windowId === event.window_id ? null : active,
        reasoningWindows: {
          ...nextState.reasoningWindows,
          [event.window_id]: {
            lastChunkSeq: nextState.reasoningWindows[event.window_id]?.lastChunkSeq ?? -1,
            completed: true,
          },
        },
      }
      break
    }

    case 'artifact':
      nextState = withArtifacts(nextState, [event.artifact], effects)
      break

    case 'answer_document': {
      const answer = parseAttributedAnswer({
        document: event.document,
        attribution: event.attribution,
      })
      nextState = {
        ...nextState,
        pendingDocument: answer.document,
        pendingAttribution: answer.attribution,
      }
      effects.push({
        type: 'answer_document',
        document: answer.document,
        attribution: answer.attribution,
      })
      if (answer.document.visibility === 'user') {
        effects.push({
          type: 'run_timeline_item',
          item: {
            kind: 'final_answer',
            itemId: `answer:${event.run_id}`,
            text: answer.document.plain_text,
            status: 'completed',
          },
        })
      }
      break
    }

    case 'run_completed': {
      terminal = 'completed'
      if (nextState.hasCommittedAnswer) {
        break
      }
      const answer = parseAttributedAnswer({
        document: event.output.document,
        attribution: event.output.attribution,
      })
      if (
        nextState.pendingDocument &&
        (nextState.pendingDocument.digest !== answer.document.digest ||
          nextState.pendingAttribution?.graph_hash !== answer.attribution.graph_hash)
      ) {
        throw new ProtocolViolation('answer_document and run_completed payloads differ')
      }
      const committedArtifacts = event.output.artifacts
      if (answer.document.visibility === 'user' && nextState.pendingDocument === null) {
        effects.push({
          type: 'run_timeline_item',
          item: {
            kind: 'final_answer',
            itemId: `answer:${event.run_id}`,
            text: answer.document.plain_text,
            status: 'completed',
          },
        })
      }
      const nextCommittedState = {
        ...nextState,
        hasCommittedAnswer: true,
        pendingDocument: answer.document,
        pendingAttribution: answer.attribution,
      }
      effects.push({
        type: 'assistant_done',
        interactionId: event.run_id,
        document: answer.document,
        attribution: answer.attribution,
        artifacts: committedArtifacts,
        proposalGroups: [...nextState.collectedProposalGroups],
        usage: event.output.usage ?? null,
        durationMs: event.output.duration_ms ?? null,
        providerModel: event.output.provider_model ?? null,
      })
      nextState = nextCommittedState
      break
    }

    case 'run_failed':
      terminal = 'failed'
      effects.push({
        type: 'run_timeline_item',
        item: {
          kind: 'error',
          itemId: `error:${event.run_id}`,
          message: event.error.message || 'Unknown error',
          code: event.error.code ?? null,
          retryable: event.error.retryable,
        },
      })
      effects.push({ type: 'run_failed', errorMessage: event.error.message || 'Unknown error' })
      break
  }

  const startedThinking =
    thinkingChunks.length > 0 ||
    event.event === 'run_started' ||
    event.event === 'work_update' ||
    event.event === 'work_activity' ||
    event.event === 'reasoning_window_started' ||
    event.event === 'reasoning_delta' ||
    event.event === 'reasoning_window_completed' ||
    event.event === 'assistant_message_started' ||
    event.event === 'assistant_message_delta' ||
    event.event === 'assistant_message' ||
    event.event === 'answer_preview_delta' ||
    event.event === 'answer_document' ||
    event.event === 'run_completed' ||
    event.event === 'run_failed'

  if (options.globalSeq !== undefined && options.globalSeq > nextState.maxSeenGlobalSeq) {
    nextState = { ...nextState, maxSeenGlobalSeq: options.globalSeq }
  }

  return { state: nextState, effects, terminal, startedThinking }
}
