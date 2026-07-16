import type {
  AnalysisPart,
  ArtifactPayload,
  FactRow,
  RuntimeStreamEvent,
  SourceRow,
  UsageSummary,
  VerifiedClaim,
} from '@/shared/api/streaming'
import { normalizeToolDisplay } from '@/shared/api/streaming'
import { type ChatPageAction, chatPageActions } from './chatPageReducer'
import {
  EMPTY_PARTS,
  analysisPartsFromMarkdown,
  factRowsFromRuntimeEvidence,
  factRowsFromRuntimeRecords,
  proposalGroupFromToolOutput,
  runtimeEventToThinkingTimeline,
  sourceRowsFromRuntimeProvenance,
  toolPermissionFromRuntimeRequest,
  toolPermissionFromRuntimeResolved,
  upsertFactRows,
  upsertProposalGroups,
  upsertSourceRows,
} from './chatStreamUtils'
import type { ProposalGroupView } from './proposals/types'
import type { RunTimelineItem, ThinkingTimelineEvent, ToolPermissionState } from './types'
import { getTimeCode } from './utils'

export interface RuntimeEventProjectionState {
  hasCommittedParts: boolean
  streamedMarkdown: string
  assistantMessageItems: Record<
    string,
    {
      text: string
      status: 'streaming' | 'completed'
    }
  >
  collectedFacts: FactRow[]
  collectedVerifiedClaims: VerifiedClaim[]
  collectedSources: SourceRow[]
  collectedArtifacts: ArtifactPayload[]
  collectedProposalGroups: ProposalGroupView[]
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
  | { type: 'sources'; sources: SourceRow[] }
  | { type: 'facts'; facts: FactRow[] }
  | { type: 'artifacts'; artifacts: ArtifactPayload[] }
  | { type: 'run_timeline_item'; item: RunTimelineItem }
  | { type: 'answer_delta'; delta: string }
  | { type: 'reasoning_text'; text: string }
  | {
      type: 'assistant_done'
      interactionId: string
      parts: AnalysisPart[] | null
      facts: FactRow[]
      sources: SourceRow[]
      artifacts: ArtifactPayload[]
      proposalGroups: ProposalGroupView[]
      usage: UsageSummary | null
      durationMs: number | null
      providerModel: string | null
      verifiedClaims: VerifiedClaim[]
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
  hasCommittedParts: false,
  streamedMarkdown: '',
  assistantMessageItems: {},
  collectedFacts: [],
  collectedVerifiedClaims: [],
  collectedSources: [],
  collectedArtifacts: [],
  collectedProposalGroups: [],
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

const buildCanonicalAssistantParts = (
  event: Extract<RuntimeStreamEvent, { event: 'run_completed' }>,
  streamedMarkdown: string
): AnalysisPart[] | null => {
  if (event.output.answer.visibility === 'transient') {
    return null
  }

  if (event.output.parts?.length > 0) {
    return event.output.parts.map((part) => ({ ...part }))
  }

  const answerText = event.output.answer.text.trim()
  if (answerText.length > 0) {
    return analysisPartsFromMarkdown(event.output.answer.text)
  }

  if (streamedMarkdown.trim().length > 0) {
    return analysisPartsFromMarkdown(streamedMarkdown)
  }

  return [...EMPTY_PARTS]
}

const mergeVerifiedClaims = (
  existingClaims: VerifiedClaim[],
  claims: VerifiedClaim[] | null | undefined
): VerifiedClaim[] => {
  if (!Array.isArray(claims) || claims.length === 0) {
    return existingClaims
  }

  let nextClaims = existingClaims
  for (const claim of claims) {
    const nextIndex = nextClaims.findIndex((existing) => existing.fact_id === claim.fact_id)
    if (nextIndex < 0) {
      nextClaims = [...nextClaims, claim]
      continue
    }
    nextClaims = nextClaims.map((existing, index) => (index === nextIndex ? claim : existing))
  }
  return nextClaims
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

const withSources = (
  state: RuntimeEventProjectionState,
  sources: SourceRow[],
  effects: RuntimeEventProjectionEffect[]
): RuntimeEventProjectionState => {
  if (sources.length === 0) {
    return state
  }
  let collectedSources = state.collectedSources
  for (const source of sources) {
    collectedSources = upsertSourceRows(collectedSources, source)
  }
  effects.push({ type: 'sources', sources })
  return { ...state, collectedSources }
}

const withFacts = (
  state: RuntimeEventProjectionState,
  facts: FactRow[],
  effects: RuntimeEventProjectionEffect[]
): RuntimeEventProjectionState => {
  if (facts.length === 0) {
    return state
  }
  let collectedFacts = state.collectedFacts
  for (const fact of facts) {
    collectedFacts = upsertFactRows(collectedFacts, fact)
  }
  effects.push({ type: 'facts', facts })
  return { ...state, collectedFacts }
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

      case 'sources':
        for (const source of effect.sources) {
          dispatch(chatPageActions.upsertSource(loadingMessageId, source))
        }
        break

      case 'facts':
        for (const fact of effect.facts) {
          dispatch(chatPageActions.upsertFact(loadingMessageId, fact))
        }
        break

      case 'artifacts':
        for (const artifact of effect.artifacts) {
          dispatch(chatPageActions.upsertArtifact(loadingMessageId, artifact))
        }
        break

      case 'run_timeline_item':
        dispatch(chatPageActions.upsertRunTimelineItem(loadingMessageId, effect.item))
        break

      case 'proposal_group':
        dispatch(chatPageActions.upsertProposalGroup(loadingMessageId, effect.group))
        break

      case 'tool_permission':
        dispatch(chatPageActions.upsertToolPermission(loadingMessageId, effect.permission))
        break

      case 'answer_delta':
        dispatch(chatPageActions.appendTextPart(loadingMessageId, effect.delta))
        break

      case 'reasoning_text':
        if (effect.text) {
          dispatch(chatPageActions.appendReasoningText(loadingMessageId, effect.text))
        }
        break

      case 'assistant_done':
        flushThinking?.()
        dispatch(
          chatPageActions.commitAssistantDone({
            messageId: loadingMessageId,
            parts: effect.parts,
            facts: effect.facts,
            sources: effect.sources,
            artifacts: effect.artifacts,
            proposalGroups: effect.proposalGroups,
            usage: effect.usage,
            durationMs: effect.durationMs,
            providerModel: effect.providerModel,
            verifiedClaims: effect.verifiedClaims,
            formulas: {},
            formulaFactIds: {},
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

  let nextState = state
  const effects: RuntimeEventProjectionEffect[] = []
  let terminal: RuntimeEventProjection['terminal'] = null

  const thinkingChunks = runtimeEventToThinkingTimeline(event, {
    timestamp: options.timestamp,
    elapsedMs: options.elapsedMs,
  })
  const isToolTimelineEvent = event.event === 'tool_call' || event.event === 'tool_result'
  const isOrderedActivityEvent = event.event === 'retrieval'
  const isDedicatedTimelineEvent =
    isOrderedActivityEvent ||
    event.event === 'work_update' ||
    event.event === 'tool_permission_request' ||
    event.event === 'tool_permission_resolved' ||
    event.event === 'assistant_message_started' ||
    event.event === 'assistant_message_delta' ||
    event.event === 'assistant_message' ||
    event.event === 'verification' ||
    event.event === 'artifact' ||
    event.event === 'run_completed' ||
    event.event === 'run_failed'
  if (thinkingChunks.length > 0 && !isToolTimelineEvent && !isDedicatedTimelineEvent) {
    effects.push({ type: 'thinking_chunks', chunks: thinkingChunks })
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
    const display = normalizeToolDisplay(event.display)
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
      nextState = withSources(
        nextState,
        sourceRowsFromRuntimeProvenance(event.items.map((item) => item.provenance)),
        effects
      )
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
      nextState = withSources(nextState, sourceRowsFromRuntimeProvenance(event.provenance), effects)
      nextState = withFacts(
        nextState,
        factRowsFromRuntimeRecords(event.evidence, event.provenance, {
          toolName: event.tool_name,
          toolOutput: event.output,
        }),
        effects
      )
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
      nextState = withSources(nextState, sourceRowsFromRuntimeProvenance(event.provenance), effects)
      nextState = withFacts(
        nextState,
        factRowsFromRuntimeRecords(event.evidence, event.provenance),
        effects
      )
      nextState = {
        ...nextState,
        collectedVerifiedClaims: mergeVerifiedClaims(
          nextState.collectedVerifiedClaims,
          event.claims
        ),
      }
      break

    case 'reasoning_delta':
      break

    case 'reasoning':
      break

    case 'artifact':
      nextState = withArtifacts(nextState, [event.artifact], effects)
      nextState = withSources(nextState, sourceRowsFromRuntimeProvenance(event.provenance), effects)
      break

    case 'answer_delta':
      if (event.visibility !== 'transient') {
        const text = nextState.streamedMarkdown + event.delta
        nextState = {
          ...nextState,
          streamedMarkdown: text,
        }
        effects.push({
          type: 'run_timeline_item',
          item: {
            kind: 'final_answer',
            itemId: `answer:${event.run_id}`,
            text,
            status: 'streaming',
          },
        })
        effects.push({ type: 'answer_delta', delta: event.delta })
      }
      break

    case 'run_completed': {
      terminal = 'completed'
      if (nextState.hasCommittedParts) {
        break
      }
      nextState = withSources(
        nextState,
        sourceRowsFromRuntimeProvenance(event.output.evidence.provenance),
        effects
      )
      nextState = withFacts(nextState, factRowsFromRuntimeEvidence(event.output.evidence), effects)
      const committedArtifacts = event.output.artifacts?.length
        ? event.output.artifacts
        : [...nextState.collectedArtifacts]
      const canonicalParts = buildCanonicalAssistantParts(event, nextState.streamedMarkdown)
      if (canonicalParts !== null) {
        effects.push({
          type: 'run_timeline_item',
          item: {
            kind: 'final_answer',
            itemId: `answer:${event.run_id}`,
            text: event.output.answer.text || nextState.streamedMarkdown,
            status: 'completed',
          },
        })
      }
      const nextCommittedState = {
        ...nextState,
        hasCommittedParts: true,
      }
      effects.push({
        type: 'assistant_done',
        interactionId: event.run_id,
        parts: canonicalParts,
        facts: nextState.collectedFacts,
        sources: nextState.collectedSources,
        artifacts: committedArtifacts,
        proposalGroups: [...nextState.collectedProposalGroups],
        usage: event.output.usage ?? null,
        durationMs: event.output.duration_ms ?? null,
        providerModel: event.output.provider_model ?? null,
        verifiedClaims: nextState.collectedVerifiedClaims,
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
    event.event === 'work_update' ||
    event.event === 'assistant_message_started' ||
    event.event === 'assistant_message_delta' ||
    event.event === 'assistant_message' ||
    event.event === 'answer_delta' ||
    event.event === 'run_completed' ||
    event.event === 'run_failed'

  if (options.globalSeq !== undefined && options.globalSeq > nextState.maxSeenGlobalSeq) {
    nextState = { ...nextState, maxSeenGlobalSeq: options.globalSeq }
  }

  return { state: nextState, effects, terminal, startedThinking }
}
