import type {
  AnalysisPart,
  ArtifactPayload,
  FactRow,
  RuntimeStreamEvent,
  SourceRow,
  UsageSummary,
  VerifiedClaim,
} from '@/shared/api/streaming'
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
      verifiedClaims: VerifiedClaim[]
    }
  | { type: 'run_failed'; errorMessage: string }

export interface RuntimeEventProjectionOptions {
  timestamp?: number
  elapsedMs?: number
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

export const projectRuntimeEvent = (
  event: RuntimeStreamEvent,
  state: RuntimeEventProjectionState,
  options: RuntimeEventProjectionOptions = {}
): RuntimeEventProjection => {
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

  return { state: nextState, effects, terminal, startedThinking }
}
