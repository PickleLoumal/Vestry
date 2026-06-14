import type {
  AnalysisPart,
  ArtifactPayload,
  FactRow,
  RuntimeStreamEvent,
  SourceRow,
  UsageSummary,
  VerifiedClaim,
} from '@/shared/api/streaming'
import { type ChatPageAction, chatPageActions } from './chatPageReducer'
import {
  EMPTY_PARTS,
  analysisPartsFromMarkdown,
  factRowsFromRuntimeEvidence,
  factRowsFromRuntimeRecords,
  formatReasoningTokenSummary,
  proposalGroupFromToolOutput,
  reasoningTokensFromEvent,
  runtimeEventToThinkingTimeline,
  sourceRowsFromRuntimeProvenance,
  toolPermissionFromRuntimeRequest,
  toolPermissionFromRuntimeResolved,
  upsertFactRows,
  upsertProposalGroups,
  upsertSourceRows,
} from './chatStreamUtils'
import type { ProposalGroupView } from './proposals/types'
import type { ThinkingTimelineEvent, ToolPermissionState } from './types'
import { getTimeCode } from './utils'

export interface RuntimeEventProjectionState {
  hasCommittedParts: boolean
  streamedMarkdown: string
  collectedFacts: FactRow[]
  collectedVerifiedClaims: VerifiedClaim[]
  collectedSources: SourceRow[]
  collectedArtifacts: ArtifactPayload[]
  collectedProposalGroups: ProposalGroupView[]
  turnHasReasoningDelta: boolean
  turnHasReasoningFallback: boolean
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
  collectedFacts: [],
  collectedVerifiedClaims: [],
  collectedSources: [],
  collectedArtifacts: [],
  collectedProposalGroups: [],
  turnHasReasoningDelta: false,
  turnHasReasoningFallback: false,
  maxSeenGlobalSeq: 0,
})

const NOOP_PROJECTION = (state: RuntimeEventProjectionState): RuntimeEventProjection => ({
  state,
  effects: [],
  terminal: null,
  startedThinking: false,
})

const isProposalTool = (toolName: string): boolean => toolName.startsWith('propose_')

const buildCanonicalAssistantParts = (
  event: Extract<RuntimeStreamEvent, { event: 'run_completed' }>,
  streamedMarkdown: string
): AnalysisPart[] | null => {
  if (event.output.answer.visibility === 'transient') {
    return null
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
  if (thinkingChunks.length > 0) {
    effects.push({ type: 'thinking_chunks', chunks: thinkingChunks })
  }

  switch (event.event) {
    case 'retrieval':
      nextState = withSources(
        nextState,
        sourceRowsFromRuntimeProvenance(event.items.map((item) => item.provenance)),
        effects
      )
      break

    case 'tool_permission_request':
      if (!isProposalTool(event.tool_name)) {
        effects.push({
          type: 'tool_permission',
          permission: toolPermissionFromRuntimeRequest(event),
        })
      }
      break

    case 'tool_permission_resolved':
      if (!isProposalTool(event.tool_name)) {
        effects.push({
          type: 'tool_permission',
          permission: toolPermissionFromRuntimeResolved(event),
        })
      }
      break

    case 'tool_result': {
      const proposalGroup = proposalGroupFromToolOutput(event.tool_name, event.output)
      if (proposalGroup) {
        nextState = {
          ...nextState,
          collectedProposalGroups: upsertProposalGroups(
            nextState.collectedProposalGroups,
            proposalGroup
          ),
        }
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
      nextState = {
        ...nextState,
        turnHasReasoningDelta: false,
        turnHasReasoningFallback: false,
      }
      break
    }

    case 'verification':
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
      nextState = { ...nextState, turnHasReasoningDelta: true }
      effects.push({ type: 'reasoning_text', text: event.delta })
      break

    case 'reasoning': {
      const tokens = reasoningTokensFromEvent(event)
      if (tokens > 0 && !nextState.turnHasReasoningDelta && !nextState.turnHasReasoningFallback) {
        nextState = { ...nextState, turnHasReasoningFallback: true }
        effects.push({
          type: 'reasoning_text',
          text:
            formatReasoningTokenSummary({
              input_tokens: 0,
              output_tokens: 0,
              reasoning_tokens: tokens,
            }) ?? '',
        })
      }
      break
    }

    case 'artifact':
      nextState = withArtifacts(nextState, [event.artifact], effects)
      nextState = withSources(nextState, sourceRowsFromRuntimeProvenance(event.provenance), effects)
      break

    case 'answer_delta':
      if (event.visibility !== 'transient') {
        nextState = {
          ...nextState,
          streamedMarkdown: nextState.streamedMarkdown + event.delta,
        }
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
      const nextCommittedState = {
        ...nextState,
        hasCommittedParts: true,
      }
      effects.push({
        type: 'assistant_done',
        interactionId: event.run_id,
        parts: buildCanonicalAssistantParts(event, nextState.streamedMarkdown),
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
      effects.push({ type: 'run_failed', errorMessage: event.error.message || 'Unknown error' })
      break
  }

  const startedThinking =
    thinkingChunks.length > 0 ||
    event.event === 'answer_delta' ||
    event.event === 'run_completed' ||
    event.event === 'run_failed'

  if (options.globalSeq !== undefined && options.globalSeq > nextState.maxSeenGlobalSeq) {
    nextState = { ...nextState, maxSeenGlobalSeq: options.globalSeq }
  }

  return { state: nextState, effects, terminal, startedThinking }
}
