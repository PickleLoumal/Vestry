import { ArtifactPayloadSchema, parseRuntimeStreamEvent } from '@/shared/api/streaming'
import { setActiveProfileTimezone } from '@/shared/profileTimezone'
import { attributedAnswerFixture } from '@/test/attributedAnswerFixture'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  MAX_THINKING_STEPS,
  SESSION_STORAGE_KEY,
  appendThinkingSteps,
  buildChatHistoryFromHistory,
  buildLoadingMessage,
  buildUserMessage,
  createBatchedThrottle,
  getStorageItem,
  isAbortError,
  isToolPermissionHistoryRow,
  mergeRunTimelineItems,
  normalizeStoredProposalGroups,
  normalizeStoredToolPermissions,
  normalizeThinkingTimeline,
  presentToolActivityStep,
  proposalGroupFromToolOutput,
  resolveTimelineToolPermission,
  retrievalSidecarToActivitySteps,
  runtimeEventToRunTimelineItems,
  scopedChatStorageKey,
  setStorageItem,
  finishTimelineTools,
  toolActivityStatus,
  toolPermissionFromRuntimeRequest,
  toolPermissionFromRuntimeResolved,
  upsertProposalGroups,
  upsertToolPermissions,
} from '../chatStreamUtils'
import type { ProposalGroupView, RunTimelineItem, ToolPermissionState } from '../types'

const HASH = 'a'.repeat(64)

const display = {
  schema_version: 2 as const,
  user_facing_name: 'Ledger Read',
  group: 'ledger',
  collapse_kind: 'read' as const,
  result_kind: 'text' as const,
  transparent_wrapper: false,
  render_grouped: false,
  hidden: false,
  state: 'running' as const,
  label: 'Reading ledger',
  tag: null,
  artifact_ref: null,
  capability_kind: 'read' as const,
  interaction_kind: 'none' as const,
  activity_surface: 'work' as const,
  result_surface: 'work' as const,
}

const proposalPayload = (overrides: Record<string, unknown> = {}) => ({
  group_id: 'pg-1',
  kind: 'transaction_batch',
  status: 'proposed',
  title: 'Categorize transaction',
  summary: 'One transaction is ready.',
  version: 1,
  items: [
    {
      item_id: 'item-1',
      display_order: 0,
      action_type: 'create_transaction',
      status: 'proposed',
      execution_result: null,
      current_revision: {
        revision_id: 'rev-1',
        summary: 'Coffee — Dining',
        details: {},
        impact_snapshot: {},
        payload: {},
        status: 'proposed',
      },
    },
  ],
  ...overrides,
})

const permission = (overrides: Partial<ToolPermissionState> = {}): ToolPermissionState => ({
  callId: 'call-1',
  toolName: 'propose_transaction',
  arguments: { amount: 42 },
  decision: 'ask',
  status: 'pending',
  reason: 'Approval required.',
  matchedRule: 'requires-user-interaction',
  ...overrides,
})

beforeEach(() => setActiveProfileTimezone('Asia/Hong_Kong'))

afterEach(() => {
  setActiveProfileTimezone(null)
  vi.useRealTimers()
})

describe('runtime timeline projection', () => {
  it('parses the typed work activity transport contract', () => {
    expect(
      parseRuntimeStreamEvent({
        event: 'work_activity',
        run_id: 'run-1',
        sequence: 2,
        item_id: 'work:run-1:reviewing-context',
        activity_key: 'reviewing_context',
        status: 'completed',
        duration_ms: 120,
        metadata: { item_count: 12 },
        source: 'orchestrator',
      })
    ).toMatchObject({
      event: 'work_activity',
      activity_key: 'reviewing_context',
      status: 'completed',
      metadata: { item_count: 12 },
    })
  })

  it('parses a failed context checkpoint as a terminal work activity', () => {
    expect(
      parseRuntimeStreamEvent({
        event: 'work_activity',
        run_id: 'run-1',
        sequence: 3,
        item_id: 'work:run-1:context-compaction:cw_1',
        activity_key: 'context_compaction',
        status: 'failed',
        duration_ms: null,
        metadata: { window_id: 'cw_1' },
        source: 'orchestrator',
      })
    ).toMatchObject({
      activity_key: 'context_compaction',
      status: 'failed',
      metadata: { window_id: 'cw_1' },
    })
  })

  it('does not merge different work activity IDs by their shared phase', () => {
    const merged = mergeRunTimelineItems(
      [
        {
          kind: 'work_activity',
          itemId: 'work:run-1:preparing',
          activityKey: 'preparing',
          status: 'started',
          durationMs: null,
          metadata: {},
        },
        {
          kind: 'commentary',
          itemId: 'message-1',
          phase: 'commentary',
          text: 'Still working.',
          completedAtMs: null,
        },
      ],
      [
        {
          kind: 'work_activity',
          itemId: 'work:run-1:initial:preparing',
          activityKey: 'preparing',
          status: 'completed',
          durationMs: 120,
          metadata: { item_count: 12 },
        },
      ]
    )

    expect(merged).toMatchObject([
      { kind: 'work_activity', itemId: 'work:run-1:preparing', status: 'started' },
      { kind: 'commentary', itemId: 'message-1' },
      { kind: 'work_activity', itemId: 'work:run-1:initial:preparing', status: 'completed' },
    ])
  })

  it('keeps repeated activities from separate intent frontiers distinct', () => {
    const merged = mergeRunTimelineItems(
      [
        {
          kind: 'work_activity',
          itemId: 'work:run-1:initial-a1:reviewing-context',
          activityKey: 'reviewing_context',
          status: 'completed',
          durationMs: 80,
          metadata: {},
        },
      ],
      [
        {
          kind: 'work_activity',
          itemId: 'work:run-1:frontier-2-b2:reviewing-context',
          activityKey: 'reviewing_context',
          status: 'started',
          durationMs: null,
          metadata: {},
        },
      ]
    )

    expect(merged).toHaveLength(2)
    expect(merged.map((item) => ('itemId' in item ? item.itemId : null))).toEqual([
      'work:run-1:initial-a1:reviewing-context',
      'work:run-1:frontier-2-b2:reviewing-context',
    ])
  })

  it('keeps parallel web searches distinct when their item ids differ', () => {
    const merged = mergeRunTimelineItems(
      [
        {
          kind: 'work_activity',
          itemId: 'search:run-1:search-a',
          activityKey: 'web_search',
          status: 'started',
          durationMs: null,
          metadata: {},
          details: {
            action: 'search',
            queries: ['first query'],
            sources: [],
          },
        },
      ],
      [
        {
          kind: 'work_activity',
          itemId: 'search:run-1:search-b',
          activityKey: 'web_search',
          status: 'completed',
          durationMs: 120,
          metadata: {},
          details: {
            action: 'search',
            queries: ['second query'],
            sources: [],
          },
        },
      ]
    )

    expect(merged).toHaveLength(2)
    expect(merged.map((item) => ('itemId' in item ? item.itemId : null))).toEqual([
      'search:run-1:search-a',
      'search:run-1:search-b',
    ])
  })

  it('keeps a completed tool in its first-seen slot and preserves call arguments', () => {
    const existing: RunTimelineItem[] = [
      {
        kind: 'commentary',
        itemId: 'message-1',
        phase: 'commentary',
        text: 'Checking the ledger.',
        completedAtMs: null,
      },
      {
        kind: 'tool',
        callId: 'call-1',
        toolName: 'ledger_read',
        executionGroup: {
          id: 'parallel-1',
          mode: 'parallel',
          index: 0,
          size: 2,
        },
        step: {
          type: 'log',
          agent: 'orchestrator',
          action: 'Calling Ledger Read',
          metadata: { arguments: { account_id: 'cash' } },
        },
      },
    ]
    const continuation: RunTimelineItem[] = [
      {
        kind: 'tool',
        callId: 'call-1',
        toolName: 'ledger_read',
        step: {
          type: 'log',
          agent: 'orchestrator',
          action: 'Finished Ledger Read',
          metadata: { status: 'success', summary: 'Ledger loaded.' },
        },
      },
      {
        kind: 'verification',
        itemId: 'verification-1',
        verifier: 'guardian',
        status: 'passed',
        summary: 'Verified.',
        step: { type: 'log', agent: 'guardian', action: 'Verification passed' },
      },
    ]

    expect(mergeRunTimelineItems(existing, continuation)).toMatchObject([
      { kind: 'commentary', itemId: 'message-1' },
      {
        kind: 'tool',
        callId: 'call-1',
        executionGroup: {
          id: 'parallel-1',
          mode: 'parallel',
          index: 0,
          size: 2,
        },
        step: {
          action: 'Finished Ledger Read',
          metadata: {
            arguments: { account_id: 'cash' },
            status: 'success',
            summary: 'Ledger loaded.',
          },
        },
      },
      { kind: 'verification', itemId: 'verification-1' },
    ])
  })

  it('does not reopen a completed tool when a delayed call event is replayed', () => {
    const completed: RunTimelineItem = {
      kind: 'tool',
      callId: 'call-late',
      toolName: 'ledger_read',
      display: { ...display, state: 'success', label: 'Ledger loaded' },
      step: {
        type: 'log',
        agent: 'orchestrator',
        action: 'Completed ledger_read',
        metadata: {
          tool: 'ledger_read',
          call_id: 'call-late',
          status: 'success',
          display: { ...display, state: 'success', label: 'Ledger loaded' },
        },
      },
    }
    const delayedCall: RunTimelineItem = {
      kind: 'tool',
      callId: 'call-late',
      toolName: 'ledger_read',
      display,
      executionGroup: {
        id: 'parallel-late',
        mode: 'parallel',
        index: 0,
        size: 2,
      },
      step: {
        type: 'log',
        agent: 'orchestrator',
        action: 'Calling ledger_read',
        metadata: {
          tool: 'ledger_read',
          call_id: 'call-late',
          arguments: { months: 3 },
          display,
        },
      },
    }

    expect(mergeRunTimelineItems([completed], [delayedCall])).toMatchObject([
      {
        kind: 'tool',
        callId: 'call-late',
        executionGroup: { id: 'parallel-late' },
        display: { state: 'success', label: 'Ledger loaded' },
        step: {
          action: 'Completed ledger_read',
          metadata: {
            status: 'success',
            arguments: { months: 3 },
            display: { state: 'success', label: 'Ledger loaded' },
          },
        },
      },
    ])
  })

  it('projects the verification product sidecar', () => {
    const verification = parseRuntimeStreamEvent({
      event: 'verification',
      run_id: 'run-1',
      sequence: 2,
      verifier: 'guardian',
      status: 'passed',
      summary: 'All claims supported.',
      graph_hash: HASH,
      issues: [],
      checked_claim_count: 1,
      checked_mention_count: 1,
      checked_formula_count: 0,
    })
    if (verification.event !== 'verification') throw new Error('Expected verification')
    expect(runtimeEventToRunTimelineItems(verification)[0]).toMatchObject({
      kind: 'work_activity',
      activityKey: 'checking_evidence',
      status: 'completed',
      metadata: {
        graph_hash: HASH,
        checked_claim_count: 1,
        checked_mention_count: 1,
        checked_formula_count: 0,
      },
    })
  })

  it.each([0, 2])('keeps zero checked references independent of citation-group counts (%s)', (citations) => {
    const verification = parseRuntimeStreamEvent({
      event: 'verification',
      run_id: 'run-empty',
      sequence: 1,
      verifier: 'guardian',
      status: 'passed',
      summary: 'Completed checks.',
      graph_hash: HASH,
      issues: [],
      checked_claim_count: 0,
      checked_mention_count: 0,
      checked_formula_count: 0,
      checked_citation_group_count: citations,
    })
    if (verification.event !== 'verification') throw new Error('Expected verification')
    expect(runtimeEventToRunTimelineItems(verification)[0]).toMatchObject({
      metadata: { checked_mention_count: 0, checked_citation_group_count: citations },
    })
  })

  it('shows matched skills and suppresses non-skill retrieval', () => {
    const skill = parseRuntimeStreamEvent({
      event: 'retrieval',
      run_id: 'run-1',
      sequence: 1,
      source: 'skill',
      query: 'financial planning',
      items: [
        {
          provenance: {
            provenance_id: 'skill-1',
            source_kind: 'system',
            title: 'financial-modeling',
          },
          score: 0.9,
        },
        {
          provenance: {
            provenance_id: 'skill-hidden',
            source_kind: 'system',
            title: 'fact-citation',
          },
          score: 0.8,
        },
      ],
    })
    const memory = parseRuntimeStreamEvent({
      event: 'retrieval',
      run_id: 'run-1',
      sequence: 2,
      source: 'memory',
      query: 'preferences',
      items: [],
    })

    if (skill.event !== 'retrieval' || memory.event !== 'retrieval') {
      throw new Error('Expected retrieval sidecars')
    }
    expect(retrievalSidecarToActivitySteps(skill)).toMatchObject([
      {
        action: 'Matched 1 skill',
        metadata: { source: 'skill', skills: ['financial-modeling'] },
      },
    ])
    expect(retrievalSidecarToActivitySteps(memory)).toEqual([])
  })

  it('suppresses structural work activities while preserving persisted log rows', () => {
    const workActivity = {
      event: 'work_activity',
      run_id: 'run-1',
      sequence: 1,
      item_id: 'run-1:reviewing-context',
      activity_key: 'reviewing_context',
      status: 'completed',
      duration_ms: 5,
      metadata: {},
      source: 'orchestrator',
      timestamp: 10,
      elapsed_ms: 5,
    }
    const storedLog = {
      type: 'log',
      agent: 'orchestrator',
      action: 'Stored activity',
      timestamp: 20,
    }

    expect(normalizeThinkingTimeline([workActivity, storedLog, { type: 'unknown' }])).toEqual([
      storedLog,
    ])
    expect(normalizeThinkingTimeline(null)).toEqual([])
  })

  it('marks only unfinished tools as errors when a run stops', () => {
    const running: RunTimelineItem = {
      kind: 'tool',
      callId: 'call-running',
      toolName: 'ledger_read',
      step: { type: 'log', agent: 'orchestrator', action: 'Calling ledger' },
    }
    const complete: RunTimelineItem = {
      kind: 'tool',
      callId: 'call-complete',
      toolName: 'market_read',
      step: {
        type: 'log',
        agent: 'orchestrator',
        action: 'Completed market read',
        metadata: { status: 'success' },
      },
    }

    expect(finishTimelineTools([running, complete], { errorSummary: 'Stopped' })).toMatchObject([
      {
        callId: 'call-running',
        step: {
          action: 'Stopped',
          metadata: { status: 'error' },
        },
      },
      complete,
    ])
  })
})

describe('tool permission contracts', () => {
  it('maps permission request and resolution without losing call identity', () => {
    const request = parseRuntimeStreamEvent({
      event: 'tool_permission_request',
      run_id: 'run-1',
      sequence: 1,
      call_id: 'call-1',
      tool_name: 'propose_transaction',
      item_id: 'item-1',
      output_index: 2,
      provider_turn: 3,
      arguments: { amount: 42 },
      reason: 'Approval required.',
      matched_rule: 'requires-user-interaction',
    })
    const resolved = parseRuntimeStreamEvent({
      event: 'tool_permission_resolved',
      run_id: 'run-1',
      sequence: 2,
      call_id: 'call-1',
      tool_name: 'propose_transaction',
      item_id: 'item-1',
      output_index: 2,
      provider_turn: 3,
      decision: 'allow',
      answers: { q1: 'yes', q2: '__vestry_skipped__' },
      reason: 'User approved.',
    })
    if (request.event !== 'tool_permission_request') throw new Error('Expected request')
    if (resolved.event !== 'tool_permission_resolved') throw new Error('Expected resolution')

    expect(toolPermissionFromRuntimeRequest(request)).toMatchObject({
      callId: 'call-1',
      arguments: { amount: 42 },
      status: 'pending',
      itemId: 'item-1',
      outputIndex: 2,
      providerTurn: 3,
    })
    expect(toolPermissionFromRuntimeResolved(resolved)).toMatchObject({
      callId: 'call-1',
      decision: 'allow',
      status: 'allowed',
      itemId: 'item-1',
      arguments: { answers: { q1: 'yes', q2: '__vestry_skipped__' } },
    })
  })

  it('preserves request arguments and never reopens a terminal permission', () => {
    const allowed = permission({ decision: 'allow', status: 'allowed' })
    const latePending = permission({
      arguments: {},
      decision: 'ask',
      status: 'pending',
    })

    expect(upsertToolPermissions([permission()], allowed)).toEqual([
      expect.objectContaining({
        arguments: { amount: 42 },
        decision: 'allow',
        status: 'allowed',
      }),
    ])
    expect(upsertToolPermissions([allowed], latePending)).toEqual([
      expect.objectContaining({ decision: 'allow', status: 'allowed' }),
    ])
    expect(resolveTimelineToolPermission(latePending, allowed)).toMatchObject({
      decision: 'allow',
      status: 'allowed',
    })
  })

  it('normalizes persisted permission snapshots and drops malformed entries', () => {
    expect(
      normalizeStoredToolPermissions([
        {
          call_id: 'call-1',
          tool_name: 'propose_transaction',
          arguments: { amount: 42 },
          decision: 'deny',
          matched_rule: 'requires-user-interaction',
        },
        { call_id: '', tool_name: 'bad', decision: 'allow' },
      ])
    ).toEqual([
      expect.objectContaining({
        callId: 'call-1',
        toolName: 'propose_transaction',
        arguments: { amount: 42 },
        decision: 'deny',
        status: 'denied',
      }),
    ])
  })
})

describe('proposal groups', () => {
  it('accepts typed proposal output independently of tool naming', () => {
    const group = proposalGroupFromToolOutput({
      proposal_group: proposalPayload(),
    })

    expect(group).toMatchObject({
      group_id: 'pg-1',
      version: 1,
      items: [{ item_id: 'item-1' }],
    })
    expect(proposalGroupFromToolOutput({ malformed: true })).toBeNull()
  })

  it('upserts groups by stable group id', () => {
    const first = proposalGroupFromToolOutput({
      proposal_group: proposalPayload(),
    }) as ProposalGroupView
    const updated = proposalGroupFromToolOutput({
      proposal_group: proposalPayload({ version: 2, status: 'approved' }),
    }) as ProposalGroupView

    expect(upsertProposalGroups([first], updated)).toEqual([updated])
    expect(upsertProposalGroups([], first)).toEqual([first])
  })

  it('normalizes stored groups and rejects invalid snapshots', () => {
    expect(normalizeStoredProposalGroups([proposalPayload(), { bad: true }])).toMatchObject([
      { group_id: 'pg-1', items: [{ item_id: 'item-1' }] },
    ])
    expect(normalizeStoredProposalGroups(null)).toEqual([])
  })
})

describe('history reconstruction', () => {
  it('rebuilds successful turns from the typed document and attribution graph', () => {
    const answer = attributedAnswerFixture('Runway is 11 months.', {
      runId: 'run-history',
      sessionId: 'session-history',
    })
    const messages = buildChatHistoryFromHistory(
      [
        {
          id: 'hist-1',
          query: 'How is my runway?',
          created_at: '2026-03-28T02:00:00Z',
          success: true,
          document: answer.document,
          attribution: answer.attribution,
          feedback_vote: 1,
          usage: {
            input_tokens: 10,
            cached_input_tokens: 2,
            output_tokens: 20,
            reasoning_tokens: 30,
          },
          duration_ms: 450,
        },
      ],
      100
    )

    expect(messages).toHaveLength(2)
    expect(messages[0]).toMatchObject({
      id: 100,
      role: 'user',
      content: 'How is my runway?',
      interactionId: 'hist-1',
      timestamp: '2026-03-28T02:00:00Z',
    })
    expect(messages[1]).toMatchObject({
      id: 101,
      role: 'strategist',
      answerItemId: 'hist-1:persisted-answer',
      answerRevealOrigin: 'immediate',
      content: 'Runway is 11 months.',
      interactionId: 'hist-1',
      timestamp: '2026-03-28T02:00:00Z',
      document: answer.document,
      attribution: answer.attribution,
      feedback: 'up',
      durationMs: 450,
    })
  })

  it('hydrates a persisted post-hoc verification with the history turn', () => {
    const answer = attributedAnswerFixture('Runway is 11 months.', {
      runId: 'run-history',
      sessionId: 'session-history',
    })
    const verification = {
      result: {
        schema_version: 2,
        verification_id: 'verification-history',
        interaction_id: 'hist-1',
        graph_id: answer.attribution.graph_id,
        graph_hash: answer.attribution.graph_hash,
        run_id: answer.attribution.run_id,
        session_id: answer.attribution.session_id,
        document_id: answer.document.document_id,
        document_revision: answer.document.revision,
        algorithm_version: 'snapshot-source-v4',
        input_digest: 'digest-history',
        status: 'passed',
        generated_confidence: 0.8,
        verified_confidence: 1,
        checked_citation_count: 1,
        checked_numeric_evidence_count: 1,
        citations: [],
        evidence: [],
      },
      verified_at: '2026-07-22T00:00:00Z',
    }

    const messages = buildChatHistoryFromHistory([
      {
        id: 'hist-1',
        query: 'How is my runway?',
        created_at: '2026-07-22T00:00:00Z',
        success: true,
        document: answer.document,
        attribution: answer.attribution,
        posthoc_verification: verification,
      },
    ])

    expect(messages[1]?.postHocVerification).toMatchObject({
      result: {
        verificationId: 'verification-history',
        graphHash: answer.attribution.graph_hash,
        status: 'passed',
      },
      verifiedAt: '2026-07-22T00:00:00Z',
    })
  })

  it('fails closed when a successful row lacks the typed attribution contract', () => {
    expect(() =>
      buildChatHistoryFromHistory([
        {
          id: 'hist-invalid',
          query: 'Question',
          created_at: '2026-03-28T02:00:00Z',
          success: true,
          markdown: 'Untyped answer',
        },
      ])
    ).toThrow()
  })

  it('restores only v2 artifact payloads from history', () => {
    const answer = attributedAnswerFixture('The chart is attached.', {
      runId: 'run-history',
      sessionId: 'session-history',
    })
    const base = {
      id: 'hist-artifact',
      query: 'Show the chart.',
      created_at: '2026-08-28T00:00:00Z',
      success: true,
      document: answer.document,
      attribution: answer.attribution,
    }
    const artifact = {
      schema_version: 2 as const,
      artifact_id: 'artifact-history',
      kind: 'image' as const,
      name: 'chart.png',
      mime: 'image/png',
      sha256: 'a'.repeat(64),
      byte_length: 128,
      content: {
        kind: 'stored' as const,
        href: '/agents/sessions/session-history/analysis-artifacts/workspace-1/cell-1/artifact-history',
      },
      source_ids: [],
      evidence_ids: [],
      derivation_ids: [],
    }

    const messages = buildChatHistoryFromHistory([{ ...base, artifacts: [artifact] }])
    expect(messages[1]?.artifacts).toEqual([artifact])

    expect(() =>
      buildChatHistoryFromHistory([
        {
          ...base,
          artifacts: [{ ...artifact, source_ids: ['source-missing'] }],
        },
      ])
    ).toThrow()

    expect(() =>
      buildChatHistoryFromHistory([
        {
          ...base,
          document: {
            ...answer.document,
            blocks: [
              ...answer.document.blocks,
              {
                type: 'artifact_ref' as const,
                block_id: 'block-missing-artifact',
                artifact_id: 'artifact-missing',
              },
            ],
          },
          artifacts: [artifact],
        },
      ])
    ).toThrow()

    expect(() =>
      buildChatHistoryFromHistory([
        {
          ...base,
          artifacts: [
            {
              artifact_id: 'legacy-artifact',
              kind: 'text',
              title: 'Legacy artifact',
              mime_type: 'text/plain',
              data: 'legacy',
              source_ids: [],
              metadata: {},
            } as never,
          ],
        },
      ])
    ).toThrow()
  })

  it('validates inline artifact manifests with cross-runtime canonical JSON', () => {
    const astralKey = '𐀀'
    const artifact = {
      schema_version: 2 as const,
      artifact_id: 'artifact-canonical-json',
      kind: 'json' as const,
      name: 'canonical.json',
      mime: 'application/json',
      sha256: 'baac67e708e9a170d239fe3143e02ca3d270ca481f7f2c81444d3e348b3cbf24',
      byte_length: 100,
      content: {
        kind: 'inline' as const,
        data: {
          float: 1.0,
          negative_zero: -0.0,
          small: 1e-7,
          large: 1e20,
          [astralKey]: 'astral',
          '': 'bmp',
        },
      },
      source_ids: [],
      evidence_ids: [],
      derivation_ids: [],
    }

    expect(ArtifactPayloadSchema.parse(artifact)).toEqual(artifact)
    expect(() => ArtifactPayloadSchema.parse({ ...artifact, sha256: 'a'.repeat(64) })).toThrow()
  })

  it('restores failed turns as system errors without an answer document', () => {
    const messages = buildChatHistoryFromHistory(
      [
        {
          id: 'hist-failed',
          query: 'Question',
          created_at: '2026-03-28T02:00:00Z',
          success: false,
          response_summary: 'Provider is unavailable.',
        },
      ],
      1
    )

    expect(messages[1]).toMatchObject({
      role: 'system',
      content: 'Error: Provider is unavailable.',
      document: null,
      attribution: null,
    })
  })

  it('recognizes persisted permission decision rows by explicit interaction metadata', () => {
    expect(
      isToolPermissionHistoryRow({
        id: 'decision-1',
        query: '',
        created_at: '2026-03-28T02:00:00Z',
        interaction_kind: 'tool_permission_decision',
      })
    ).toBe(true)
    expect(
      isToolPermissionHistoryRow({
        id: 'ordinary-1',
        query: 'Question',
        created_at: '2026-03-28T02:00:00Z',
      })
    ).toBe(false)
  })
})

describe('streaming utilities', () => {
  it('recognizes abort errors', () => {
    expect(isAbortError(new DOMException('aborted', 'AbortError'))).toBe(true)
    const error = new Error('aborted')
    error.name = 'AbortError'
    expect(isAbortError(error)).toBe(true)
    expect(isAbortError(new Error('failed'))).toBe(false)
  })

  it('scopes persisted chat keys by authenticated user', () => {
    expect(scopedChatStorageKey(SESSION_STORAGE_KEY, 'user-1')).toBe(
      `${SESSION_STORAGE_KEY}:user-1`
    )
    expect(scopedChatStorageKey(SESSION_STORAGE_KEY, null)).toBe(SESSION_STORAGE_KEY)
  })

  it('round-trips guarded local storage helpers', () => {
    const values = new Map<string, string>()
    vi.stubGlobal('localStorage', {
      getItem: (key: string) => values.get(key) ?? null,
      setItem: (key: string, value: string) => values.set(key, value),
    })
    setStorageItem('chat-test-key', 'value')
    expect(getStorageItem('chat-test-key')).toBe('value')
    expect(getStorageItem('chat-test-missing')).toBeNull()
    vi.unstubAllGlobals()
  })

  it('batches calls inside the throttle interval', () => {
    vi.useFakeTimers()
    vi.setSystemTime(1000)
    const batches: number[][] = []
    const throttle = createBatchedThrottle<number>((items) => batches.push(items), 50)

    throttle.add(1)
    vi.setSystemTime(1010)
    throttle.add(2)
    vi.advanceTimersByTime(40)

    expect(batches).toEqual([[1], [2]])
  })

  it('retains only the latest pending snapshot without coalescing across causal boundaries', () => {
    vi.useFakeTimers()
    vi.setSystemTime(1000)
    type Update = { key: string; text: string }
    const batches: Update[][] = []
    const throttle = createBatchedThrottle<Update>(
      (items) => batches.push(items),
      32,
      (previous, next) => previous.key === next.key
    )
    throttle.add({ key: 'reason', text: 'first' })
    for (let index = 1; index <= 1_000; index++) {
      throttle.add({ key: 'reason', text: 'x'.repeat(index) })
    }
    throttle.add({ key: 'tool', text: 'started' })
    throttle.add({ key: 'reason', text: 'after tool' })
    throttle.flush()
    vi.runAllTimers()
    expect(batches).toEqual([
      [{ key: 'reason', text: 'first' }],
      [
        { key: 'reason', text: 'x'.repeat(1_000) },
        { key: 'tool', text: 'started' },
        { key: 'reason', text: 'after tool' },
      ],
    ])
  })

  it('retains the first thinking step and the newest tail', () => {
    const steps = Array.from({ length: MAX_THINKING_STEPS + 2 }, (_, index) => ({
      type: 'log' as const,
      agent: 'orchestrator' as const,
      action: `step-${index}`,
    }))
    const retained = appendThinkingSteps([], steps)

    expect(retained).toHaveLength(MAX_THINKING_STEPS)
    expect(retained[0]).toMatchObject({ action: 'step-0' })
    expect(retained.at(-1)).toMatchObject({
      action: `step-${MAX_THINKING_STEPS + 1}`,
    })
  })

  it('builds optimistic user and loading rows with typed-answer placeholders', () => {
    expect(buildUserMessage(1, 'Question')).toMatchObject({
      id: 1,
      role: 'user',
      content: 'Question',
    })
    expect(buildLoadingMessage(2, 123)).toMatchObject({
      id: 2,
      role: 'strategist',
      isLoading: true,
      document: null,
      attribution: null,
      artifacts: [],
      proposalGroups: [],
      toolPermissions: [],
      usage: null,
      durationMs: null,
    })
  })
})

it('merges execution polls once and follows process status rather than RPC success', () => {
  const make = (callId: string, toolName: string, output?: Record<string, unknown>, args: Record<string,unknown> = {}): Extract<RunTimelineItem,{kind:'tool'}> => ({
    kind:'tool', callId, toolName, step:{type:'log',agent:'orchestrator',action:toolName,metadata:{tool:toolName,status:output?'success':undefined}},
    details:{status:output?'success':'inProgress',arguments:args,...(output?{output}:{})},
  })
  const firstReceipt = { result: { items: { accounts: {} } } }
  const secondReceipt = { result: { items: { transactions: {} } } }
  const start = make('exec', 'analysis_exec', {
    status: 'running', execution_id: 'e1', session_id: 42,
    ledger_results: [firstReceipt],
    ledger_errors: [{ message: 'first issue' }],
    stdout: { text: 'first\n' },
    stderr: { text: 'warning\nraw repeated trace\n', diagnostic_text: 'warning\n' },
  }, { cmd: 'python3 report.py' })
  const pollStart = make('poll', 'analysis_write', undefined, { session_id: 42 })
  const pollEnd = make('poll', 'analysis_write', {
    status: 'succeeded', execution_id: 'e1', session_id: 42, exit_code: 0,
    ledger_results: [secondReceipt],
    ledger_errors: [{ message: 'second issue' }],
    stdout: { text: 'last\n' },
    stderr: { text: 'another complaint\n' },
  }, { session_id: 42 })
  let items = mergeRunTimelineItems([start], [pollStart])
  expect(items).toHaveLength(1)
  expect(toolActivityStatus(items[0] as Extract<RunTimelineItem,{kind:'tool'}>)).toBe('running')
  items = mergeRunTimelineItems(items, [pollEnd, pollEnd, { ...pollStart, details: { ...pollStart.details!, output: null } }])
  expect(items).toHaveLength(1)
  expect(items[0]).toMatchObject({
    callId: 'exec', toolName: 'analysis_exec',
    details: { arguments: { cmd: 'python3 report.py' }, output: {
      ledger_results: [firstReceipt, secondReceipt],
      ledger_errors: [{ message: 'first issue' }, { message: 'second issue' }],
      stdout: { text: 'first\nlast\n' },
      stderr: { text: 'warning\nraw repeated trace\nanother complaint\n', diagnostic_text: 'warning\nanother complaint\n' },
    } },
  })
  expect(toolActivityStatus(items[0] as Extract<RunTimelineItem,{kind:'tool'}>)).toBe('success')
  const stopped = finishTimelineTools([start], { errorSummary: 'Run interrupted' })
  expect(stopped?.[0]).toMatchObject({details: {output: {status: 'unknown'}}})
  expect(stopped?.[0]).toMatchObject({step: start.step})
  const receipt = { status: 'succeeded' as const, exit_code: 0, duration_ms: 520, error_code: null, error_message: null }
  const recovered = finishTimelineTools(stopped, { outcomes: { e1: receipt } })
  expect(recovered?.[0]).toMatchObject({ details: { status: 'success', output: receipt } })
  expect(finishTimelineTools(recovered, { errorSummary: 'Stopped' })?.[0]).toBe(recovered?.[0])
})

it('does not conflate separate executions or show discovery in replay', () => {
  const tool = (callId:string, execution_id:string): RunTimelineItem => ({kind:'tool',callId,toolName:'analysis_exec',step:{type:'log',agent:'orchestrator',action:'Run'},details:{status:'success',output:{execution_id,status:'running'}}})
  expect(mergeRunTimelineItems([tool('a','one')],[tool('b','two')])).toHaveLength(2)
  const discovery: RunTimelineItem = {kind:'tool',callId:'search',toolName:'tool_search',step:{type:'log',agent:'orchestrator',action:'Search'}}
  expect(mergeRunTimelineItems([discovery],[discovery])).toEqual([])
})

it.each([
  'Complete Tool_search', 'Completed Tool Search', 'Completed functions.tool_search', 'Running tool_result_fetch',
  'Completed vql_describe', 'Completed citation_check', 'Tool execution complete',
  'Streaming synthesis complete', 'Completed', '',
])('omits historical housekeeping from both activity surfaces: %s', (action) => {
  const step = { type: 'log' as const, agent: 'orchestrator', action }
  expect(presentToolActivityStep(step)).toBeNull()
  const row: RunTimelineItem = { kind: 'activity', itemId: 'maintenance', step }
  expect(mergeRunTimelineItems([row], [row])).toEqual([])
})
it('keeps historical draft-tool discovery outside the answer verification timeline', () => {
  const step = { type:'log' as const, agent:'orchestrator', action:'Failed citation_check',
    metadata:{tool:'citation_check', status:'error', outcome:{response_action:'discover'},
      summary:"Discover 'citation_check' with tool_search before calling it."} }
  expect(presentToolActivityStep(step)).toBeNull()
})


it('keeps a failed lookup and its permission through a late start without exposing the internal name', () => {
  const start: Extract<RunTimelineItem, { kind: 'tool' }> = {
    kind: 'tool', callId: 'fetch', toolName: 'tool_result_fetch',
    step: { type: 'log', agent: 'orchestrator', action: 'Running tool_result_fetch' },
    details: { status: 'inProgress' },
  }
  const failed = {
    ...start,
    step: { ...start.step, action: 'Failed tool_result_fetch', metadata: {
      display: { ...display, hidden: true, state: 'error' },
    } },
    details: { status: 'error' as const, summary: 'The saved result expired.' },
  }
  const granted: RunTimelineItem = {
    kind: 'permission', callId: 'fetch', permission: permission({ callId: 'fetch', toolName: start.toolName }),
  }
  expect(mergeRunTimelineItems([], [start, granted, failed, start])).toEqual([granted, failed])
  const failure = presentToolActivityStep(failed.step, failed.details, failed.toolName)
  expect(failure).toMatchObject({ action: 'Could not read an earlier result', metadata: {
    display: { hidden: false, state: 'error', label: 'Could not read an earlier result' },
  } })
  expect(presentToolActivityStep({ ...start.step, action: 'Failed tool_result_fetch' })).toMatchObject({
    action: 'Could not read an earlier result',
  })
  expect(presentToolActivityStep({ ...start.step, action: 'Running report_search' })).not.toBeNull()
})

it('preserves user-facing skills while keeping answer-source housekeeping out of the transcript', () => {
  const step = { type: 'log' as const, agent: 'orchestrator', action: 'Completed Skill' }
  expect(presentToolActivityStep(step, { status: 'success', output: { skill_id: 'citation' } })).toBeNull()
  expect(presentToolActivityStep(step, { status: 'success', output: { skill_id: 'budget-reallocation' } })).toBe(step)
})

it.each([['completed', 'success'], ['failed', 'error']] as const)(
  'keeps a recorded %s tool terminal after its delayed start',
  (storedStatus, expected) => {
    const result: Extract<RunTimelineItem, { kind: 'tool' }> = {
      kind: 'tool', toolName: 'ledger_read', callId: 'read',
      step: { type: 'log', agent: 'orchestrator', action: 'Read the ledger', metadata: { status: storedStatus } },
    }
    const start = { ...result, step: { ...result.step, action: 'Running ledger_read', metadata: { status: 'inProgress' } } }
    expect(mergeRunTimelineItems([result], [start])).toEqual([expect.objectContaining({ step: result.step })])
    expect(toolActivityStatus(result)).toBe(expected)
  }
)

it('keeps terminal failures and completed steps carrying a substantive result', () => {
  const complete = { type: 'log' as const, agent: 'orchestrator', action: 'Analysis complete',
    metadata: { summary: 'Two charges need review.' } }
  expect(presentToolActivityStep(complete)).toBe(complete)
  const step = { ...complete, action: 'Failed vql_query', metadata: {
    status: 'error', result: { response_action: 'continue_without_result', summary: 'Invalid VQL plan: period unavailable' },
  } }
  expect(presentToolActivityStep(step)).toBe(step)
  expect(presentToolActivityStep(step, { status: 'error', output: { response_action: 'repair_call' } })).toBeNull()
})


it('updates one evidence checking row through progress and the final flagged result', () => {
  let timeline: RunTimelineItem[] = []
  for (const [sequence, checked] of [[1, 0], [2, 3], [3, 5]]) {
    timeline = mergeRunTimelineItems(timeline, runtimeEventToRunTimelineItems(parseRuntimeStreamEvent({
      event: 'work_activity', run_id: 'checking-run', sequence,
      item_id: 'work:checking-run:initial:checking-evidence',
      activity_key: 'checking_evidence', status: 'started',
      metadata: { checked_mention_count: checked, total_mention_count: 40 },
    })))
    expect(timeline).toHaveLength(1)
    expect(timeline[0]).toMatchObject({ metadata: { checked_mention_count: checked } })
  }
  const itemId = (timeline[0] as { itemId: string }).itemId
  timeline = mergeRunTimelineItems(timeline, runtimeEventToRunTimelineItems(parseRuntimeStreamEvent({
    event: 'work_activity', run_id: 'checking-run', sequence: 4,
    item_id: 'work:checking-run:initial:checking-evidence',
    activity_key: 'checking_evidence', status: 'completed', metadata: {},
  })))
  timeline = mergeRunTimelineItems(timeline, runtimeEventToRunTimelineItems(parseRuntimeStreamEvent({
    event: 'verification', run_id: 'checking-run', sequence: 5,
    verifier: 'guardian', status: 'flagged', summary: 'Some references flagged.',
    graph_hash: HASH, issues: [], checked_claim_count: 10,
    checked_mention_count: 40, checked_formula_count: 0,
  })))
  expect(timeline).toHaveLength(1)
  expect(timeline[0]).toMatchObject({
    kind: 'work_activity', itemId, status: 'completed',
    metadata: { verification_status: 'flagged', checked_mention_count: 40 },
  })
})
