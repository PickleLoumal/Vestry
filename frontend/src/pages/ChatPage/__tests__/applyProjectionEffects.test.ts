import type {
  ArtifactPayload,
  FactRow,
  SourceRow,
  UsageSummary,
  VerifiedClaim,
} from '@/shared/api/streaming'
import { describe, expect, it, vi } from 'vitest'
import { type ChatPageAction, chatPageActions } from '../chatPageReducer'
import type { ProposalGroupView } from '../proposals/types'
import {
  type ApplyProjectionEffectsContext,
  type RuntimeEventProjectionEffect,
  applyProjectionEffects,
  refForInteraction,
} from '../runtimeEventProjector'
import type { ThinkingTimelineEvent, ToolPermissionState } from '../types'

const LOADING_ID = 42
const USER_ID = 7
const TIMESTAMP = '12:00:00'

/** Collect dispatched reducer actions so we can assert against the creators. */
const collector = () => {
  const actions: ChatPageAction[] = []
  return { actions, dispatch: (action: ChatPageAction) => actions.push(action) }
}

const baseCtx = (
  overrides: Partial<ApplyProjectionEffectsContext> = {}
): ApplyProjectionEffectsContext => ({
  dispatch: () => {},
  loadingMessageId: LOADING_ID,
  timestamp: TIMESTAMP,
  ...overrides,
})

const thinkingChunk: ThinkingTimelineEvent = {
  type: 'log',
  agent: 'quant',
  action: 'Querying ledger',
}

const sourceRow: SourceRow = {
  url: 'https://example.com/runway',
  title: 'Runway source',
  source_type: 'web',
}

const factRow: FactRow = {
  id: 'q_tool',
  source: 'quant',
  kind: 'metric',
  label: 'Runway',
  display_value: '8 months',
  query_timestamp: '2026-05-26T00:00:00Z',
  fact_scope: 'user_financial',
}

const artifact: ArtifactPayload = {
  artifact_id: 'artifact-1',
  kind: 'table',
  title: 'Budget table',
  mime_type: 'application/json',
  data: { rows: [] },
  provenance_ids: ['prov-1'],
  metadata: {},
}

const proposalGroup: ProposalGroupView = {
  group_id: 'proposal-group-1',
  kind: 'transaction_batch',
  status: 'pending',
  title: 'Transaction proposal',
  summary: 'One transaction.',
  version: 1,
  items: [],
}

const toolPermission: ToolPermissionState = {
  callId: 'call-1',
  toolName: 'remember',
  arguments: { note: 'Save this.' },
  decision: 'ask',
  status: 'pending',
}

const usage: UsageSummary = {
  input_tokens: 10,
  output_tokens: 20,
  reasoning_tokens: 128,
}

const verifiedClaim: VerifiedClaim = {
  fact_id: 'q_tool',
  label: 'Runway',
  source: 'quant',
  display_value: '8 months',
  numeric_value: 8,
  unit: 'months',
  match_type: 'exact',
  confidence: 1,
  tooltip: 'Matched exactly.',
}

const assistantDoneEffect = (
  interactionId = 'run-projector-1'
): Extract<RuntimeEventProjectionEffect, { type: 'assistant_done' }> => ({
  type: 'assistant_done',
  interactionId,
  parts: [{ type: 'text', text: 'Runway is stable.' }],
  facts: [factRow],
  sources: [sourceRow],
  artifacts: [artifact],
  proposalGroups: [proposalGroup],
  usage,
  durationMs: 90,
  verifiedClaims: [verifiedClaim],
})

describe('refForInteraction', () => {
  it('strips hyphens, takes the first 4 chars, and uppercases', () => {
    // 'run-projector-1' → 'runprojector1' → 'runp' → 'RUNP'
    expect(refForInteraction('run-projector-1')).toBe('REC-RUNP')
    expect(refForInteraction('abcdef')).toBe('REC-ABCD')
  })

  it('falls back to 0000 for an empty interactionId and is deterministic', () => {
    expect(refForInteraction('')).toBe('REC-0000')
    expect(refForInteraction('run-1')).toBe(refForInteraction('run-1'))
  })
})

describe('applyProjectionEffects (canonical, callback-style)', () => {
  it('dispatches appendThinkingChunks when no throttle sink is supplied', () => {
    const { actions, dispatch } = collector()
    applyProjectionEffects([{ type: 'thinking_chunks', chunks: [thinkingChunk] }], baseCtx({ dispatch }))
    expect(actions).toEqual([chatPageActions.appendThinkingChunks(LOADING_ID, [thinkingChunk])])
  })

  it('routes thinking chunks to the throttle sink (no dispatch) when addThinkingChunk is supplied', () => {
    const { actions, dispatch } = collector()
    const addThinkingChunk = vi.fn()
    const second: ThinkingTimelineEvent = { ...thinkingChunk, action: 'Computing burn' }
    applyProjectionEffects(
      [{ type: 'thinking_chunks', chunks: [thinkingChunk, second] }],
      baseCtx({ dispatch, addThinkingChunk })
    )
    expect(addThinkingChunk).toHaveBeenCalledTimes(2)
    expect(addThinkingChunk).toHaveBeenNthCalledWith(1, thinkingChunk)
    expect(addThinkingChunk).toHaveBeenNthCalledWith(2, second)
    expect(actions).toEqual([])
  })

  it('dispatches one upsert per source / fact / artifact', () => {
    const { actions, dispatch } = collector()
    const source2: SourceRow = { ...sourceRow, url: 'https://example.com/two' }
    const fact2: FactRow = { ...factRow, id: 'q_final' }
    const artifact2: ArtifactPayload = { ...artifact, artifact_id: 'artifact-2' }
    applyProjectionEffects(
      [
        { type: 'sources', sources: [sourceRow, source2] },
        { type: 'facts', facts: [factRow, fact2] },
        { type: 'artifacts', artifacts: [artifact, artifact2] },
      ],
      baseCtx({ dispatch })
    )
    expect(actions).toEqual([
      chatPageActions.upsertSource(LOADING_ID, sourceRow),
      chatPageActions.upsertSource(LOADING_ID, source2),
      chatPageActions.upsertFact(LOADING_ID, factRow),
      chatPageActions.upsertFact(LOADING_ID, fact2),
      chatPageActions.upsertArtifact(LOADING_ID, artifact),
      chatPageActions.upsertArtifact(LOADING_ID, artifact2),
    ])
  })

  it('maps proposal_group / tool_permission / answer_delta to their upsert+append actions', () => {
    const { actions, dispatch } = collector()
    applyProjectionEffects(
      [
        { type: 'proposal_group', group: proposalGroup },
        { type: 'tool_permission', permission: toolPermission },
        { type: 'answer_delta', delta: 'Runway is stable.' },
      ],
      baseCtx({ dispatch })
    )
    expect(actions).toEqual([
      chatPageActions.upsertProposalGroup(LOADING_ID, proposalGroup),
      chatPageActions.upsertToolPermission(LOADING_ID, toolPermission),
      chatPageActions.appendTextPart(LOADING_ID, 'Runway is stable.'),
    ])
  })

  it('appends non-empty reasoning_text and drops empty reasoning_text', () => {
    const { actions, dispatch } = collector()
    applyProjectionEffects(
      [
        { type: 'reasoning_text', text: 'Checking the final answer.' },
        { type: 'reasoning_text', text: '' },
      ],
      baseCtx({ dispatch })
    )
    expect(actions).toEqual([
      chatPageActions.appendReasoningText(LOADING_ID, 'Checking the final answer.'),
    ])
  })

  it('flushes thinking then commits assistant_done with timestamp + derived ref, and backfills the user interactionId', () => {
    const { actions, dispatch } = collector()
    const flushThinking = vi.fn()
    const effect = assistantDoneEffect()
    applyProjectionEffects([effect], baseCtx({ dispatch, flushThinking, userMessageId: USER_ID }))
    expect(flushThinking).toHaveBeenCalledTimes(1)
    expect(actions).toEqual([
      chatPageActions.commitAssistantDone({
        messageId: LOADING_ID,
        parts: effect.parts,
        facts: effect.facts,
        sources: effect.sources,
        artifacts: effect.artifacts,
        proposalGroups: effect.proposalGroups,
        usage: effect.usage,
        durationMs: effect.durationMs,
        verifiedClaims: effect.verifiedClaims,
        formulas: {},
        formulaFactIds: {},
        interactionId: 'run-projector-1',
        timestamp: TIMESTAMP,
        ref: 'REC-RUNP',
      }),
      chatPageActions.setMessageInteractionId(USER_ID, 'run-projector-1'),
    ])
  })

  it('omits setMessageInteractionId on assistant_done when no userMessageId is supplied', () => {
    const { actions, dispatch } = collector()
    applyProjectionEffects([assistantDoneEffect()], baseCtx({ dispatch }))
    expect(actions).toHaveLength(1)
    expect(actions[0]).toMatchObject({ type: 'commit_assistant_done' })
  })

  it('honors a makeRef override for the committed answer ref', () => {
    const { actions, dispatch } = collector()
    applyProjectionEffects(
      [assistantDoneEffect()],
      baseCtx({ dispatch, makeRef: () => 'REC-CUSTOM' })
    )
    expect(actions[0]).toMatchObject({ type: 'commit_assistant_done', payload: { ref: 'REC-CUSTOM' } })
  })

  it('commits the error onto the loading row on run_failed by default', () => {
    const { actions, dispatch } = collector()
    const flushThinking = vi.fn()
    applyProjectionEffects(
      [{ type: 'run_failed', errorMessage: 'boom' }],
      baseCtx({ dispatch, flushThinking })
    )
    expect(flushThinking).toHaveBeenCalledTimes(1)
    expect(actions).toEqual([chatPageActions.commitAssistantError(LOADING_ID, 'boom')])
  })

  it('throws (no dispatch) on run_failed when commitErrorToMessage is false', () => {
    const { actions, dispatch } = collector()
    expect(() =>
      applyProjectionEffects(
        [{ type: 'run_failed', errorMessage: 'boom' }],
        baseCtx({ dispatch, commitErrorToMessage: false })
      )
    ).toThrow('boom')
    expect(actions).toEqual([])
  })

  it('dispatches actions in effect order across a mixed batch', () => {
    const { actions, dispatch } = collector()
    applyProjectionEffects(
      [
        { type: 'thinking_chunks', chunks: [thinkingChunk] },
        { type: 'reasoning_text', text: 'thinking' },
        { type: 'answer_delta', delta: 'Hi' },
      ],
      baseCtx({ dispatch })
    )
    expect(actions.map((action) => action.type)).toEqual([
      'append_thinking_chunks',
      'append_reasoning_text',
      'append_text_part',
    ])
  })
})
