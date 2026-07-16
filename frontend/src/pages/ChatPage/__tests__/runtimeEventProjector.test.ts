import type { RuntimeStreamEvent } from '@/shared/api/streaming'
import { describe, expect, it } from 'vitest'
import { mergeRunTimelineItems } from '../chatStreamUtils'
import {
  type RuntimeEventProjectionEffect,
  createRuntimeEventProjectionState,
  projectRuntimeEvent,
} from '../runtimeEventProjector'
import type { RunTimelineItem } from '../types'

const parseJson = <T>(value: string): T => JSON.parse(value) as T

const events = parseJson<RuntimeStreamEvent[]>(`
[
  {
    "event": "run_started",
    "run_id": "run-projector-1",
    "sequence": 0,
    "graph": "vestry_langgraph",
    "input": "How is runway?",
    "thread_id": "sess-1"
  },
  {
    "event": "retrieval",
    "run_id": "run-projector-1",
    "sequence": 1,
    "source": "memory",
    "query": "How is runway?",
    "items": [
      {
        "provenance": {
          "provenance_id": "prov-1",
          "source_kind": "web",
          "title": "Runway source",
          "snippet": "Runway remains healthy.",
          "locator": {
            "uri": "https://example.com/runway",
            "path": null,
            "record_key": null,
            "start_char": null,
            "end_char": null
          },
          "metadata": {}
        },
        "score": 0.9
      }
    ],
    "duration_ms": 12
  },
  {
    "event": "assistant_message",
    "run_id": "run-projector-1",
    "sequence": 2,
    "node": "synthesis",
    "item_id": "message-1",
    "phase": "commentary",
    "text": "I’ll inspect the ledger before calculating runway."
  },
  {
    "event": "tool_call",
    "run_id": "run-projector-1",
    "sequence": 2,
    "call_id": "call-1",
    "tool_name": "quant_get_balance",
    "arguments": { "include_breakdown": true }
  },
  {
    "event": "tool_permission_request",
    "run_id": "run-projector-1",
    "sequence": 3,
    "call_id": "call-permission-1",
    "tool_name": "remember",
    "arguments": { "note": "Save this." },
    "reason": "Approval required.",
    "matched_rule": "memory-write"
  },
  {
    "event": "tool_permission_resolved",
    "run_id": "run-projector-1",
    "sequence": 4,
    "call_id": "call-permission-1",
    "tool_name": "remember",
    "decision": "allow",
    "reason": "User approved the action.",
    "matched_rule": "user-decision"
  },
  {
    "event": "tool_result",
    "run_id": "run-projector-1",
    "sequence": 5,
    "call_id": "call-proposal-1",
    "tool_name": "propose_transaction",
    "status": "success",
    "summary": "Prepared proposal.",
    "output": {
      "proposal_group": {
        "group_id": "proposal-group-1",
        "kind": "transaction_batch",
        "status": "pending",
        "title": "Transaction proposal",
        "summary": "One transaction.",
        "version": 1,
        "items": [
          {
            "item_id": "item-1",
            "display_order": 1,
            "action_type": "create_transaction",
            "status": "pending",
            "current_revision": {
              "revision_id": "rev-1",
              "summary": "Create transaction",
              "details": {},
              "impact_snapshot": {},
              "payload": { "amount": 88.2 },
              "status": "pending"
            }
          }
        ]
      }
    },
    "provenance": [
      {
        "provenance_id": "prov-1",
        "source_kind": "web",
        "title": "Runway source",
        "snippet": "Runway remains healthy.",
        "locator": {
          "uri": "https://example.com/runway",
          "path": null,
          "record_key": null,
          "start_char": null,
          "end_char": null
        },
        "metadata": {}
      }
    ],
    "evidence": [
      {
        "record_id": "q_tool",
        "kind": "metric",
        "label": "Runway",
        "summary": "Runway is 8 months.",
        "value": { "months": 8 },
        "confidence": 0.94,
        "provenance_ids": ["prov-1"],
        "metadata": {
          "source": "quant",
          "kind": "metric",
          "fact_scope": "user_financial",
          "display_value": "8 months",
          "unit": "months",
          "query_timestamp": "2026-05-26T00:00:00Z"
        }
      }
    ],
    "artifacts": [
      {
        "artifact_id": "artifact-1",
        "kind": "table",
        "title": "Budget table",
        "mime_type": "application/json",
        "data": { "rows": [] },
        "provenance_ids": ["prov-1"],
        "metadata": {}
      }
    ],
    "duration_ms": 25
  },
  {
    "event": "verification",
    "run_id": "run-projector-1",
    "sequence": 6,
    "verifier": "guardian",
    "status": "passed",
    "summary": "Claims verified.",
    "provenance": [
      {
        "provenance_id": "prov-1",
        "source_kind": "web",
        "title": "Runway source",
        "snippet": "Runway remains healthy.",
        "locator": {
          "uri": "https://example.com/runway",
          "path": null,
          "record_key": null,
          "start_char": null,
          "end_char": null
        },
        "metadata": {}
      }
    ],
    "evidence": [
      {
        "record_id": "q_tool",
        "kind": "metric",
        "label": "Runway",
        "summary": "Runway is 8 months.",
        "value": { "months": 8 },
        "confidence": 0.94,
        "provenance_ids": ["prov-1"],
        "metadata": {
          "source": "quant",
          "kind": "metric",
          "fact_scope": "user_financial",
          "display_value": "8 months",
          "unit": "months",
          "query_timestamp": "2026-05-26T00:00:00Z"
        }
      }
    ],
    "claims": [
      {
        "fact_id": "q_tool",
        "label": "Runway",
        "source": "quant",
        "display_value": "8 months",
        "numeric_value": 8,
        "unit": "months",
        "match_type": "exact",
        "confidence": 1,
        "tooltip": "Matched exactly."
      }
    ],
    "issues": []
  },
  {
    "event": "reasoning_delta",
    "run_id": "run-projector-1",
    "sequence": 7,
    "node": "synthesis",
    "delta": "Checking the final answer."
  },
  {
    "event": "reasoning",
    "run_id": "run-projector-1",
    "sequence": 8,
    "node": "synthesis",
    "reasoning_tokens": 128
  },
  {
    "event": "artifact",
    "run_id": "run-projector-1",
    "sequence": 9,
    "provenance": [
      {
        "provenance_id": "prov-1",
        "source_kind": "web",
        "title": "Runway source",
        "snippet": "Runway remains healthy.",
        "locator": {
          "uri": "https://example.com/runway",
          "path": null,
          "record_key": null,
          "start_char": null,
          "end_char": null
        },
        "metadata": {}
      }
    ],
    "artifact": {
      "artifact_id": "artifact-2",
      "kind": "table",
      "title": "Final table",
      "mime_type": "application/json",
      "data": { "rows": [] },
      "provenance_ids": ["prov-1"],
      "metadata": {}
    }
  },
  {
    "event": "answer_delta",
    "run_id": "run-projector-1",
    "sequence": 10,
    "format": "markdown",
    "delta": "Runway is stable.",
    "visibility": "user"
  },
  {
    "event": "run_completed",
    "run_id": "run-projector-1",
    "sequence": 11,
    "output": {
      "answer": {
        "format": "markdown",
        "text": "Runway is stable.",
        "visibility": "user"
      },
      "parts": [
        { "type": "text", "text": "Runway is stable. " },
        { "type": "proposal_ref", "group_id": "proposal-group-1" }
      ],
      "evidence": {
        "records": [
          {
            "record_id": "q_final",
            "kind": "metric",
            "label": "Runway",
            "summary": "Runway is 8 months.",
            "value": { "months": 8 },
            "confidence": 0.94,
            "provenance_ids": ["prov-1"],
            "metadata": {
              "source": "quant",
              "kind": "metric",
              "fact_scope": "user_financial",
              "display_value": "8 months",
              "unit": "months",
              "query_timestamp": "2026-05-26T00:00:00Z"
            }
          }
        ],
        "provenance": [
          {
            "provenance_id": "prov-1",
            "source_kind": "web",
            "title": "Runway source",
            "snippet": "Runway remains healthy.",
            "locator": {
              "uri": "https://example.com/runway",
              "path": null,
              "record_key": null,
              "start_char": null,
              "end_char": null
            },
            "metadata": {}
          }
        ]
      },
      "artifacts": [],
      "usage": {
        "input_tokens": 10,
        "output_tokens": 20,
        "reasoning_tokens": 128
      },
      "duration_ms": 90
    }
  }
]
`)

describe('runtimeEventProjector', () => {
  it('keeps deterministic work updates distinct from assistant commentary', () => {
    const [event] = parseJson<RuntimeStreamEvent[]>(`
      [
        {
          "event": "work_update",
          "run_id": "run-tool-only",
          "sequence": 1,
          "node": "synthesis",
          "item_id": "run-tool-only:work:provider-turn:0",
          "provider_turn": 0,
          "state": "working",
          "label_key": "working",
          "related_call_ids": ["call-match"],
          "source": "runtime_policy"
        }
      ]
    `)

    const projection = projectRuntimeEvent(event, createRuntimeEventProjectionState())

    expect(projection.effects).toContainEqual({
      type: 'run_timeline_item',
      item: {
        kind: 'work_update',
        itemId: 'run-tool-only:work:provider-turn:0',
        providerTurn: 0,
        state: 'working',
        labelKey: 'working',
        relatedCallIds: ['call-match'],
      },
    })
    expect(projection.effects).not.toContainEqual(
      expect.objectContaining({ item: expect.objectContaining({ kind: 'commentary' }) })
    )
    expect(projection.startedThinking).toBe(true)
  })

  it('copies optional execution-group metadata onto tool timeline items', () => {
    const groupedEvents = parseJson<RuntimeStreamEvent[]>(`
      [
        {
          "event": "tool_call",
          "run_id": "run-parallel",
          "sequence": 1,
          "call_id": "call-1",
          "tool_name": "ledger_read",
          "item_id": "fc-ledger-1",
          "output_index": 2,
          "provider_turn": 3,
          "arguments": {},
          "display": {
            "schema_version": 2,
            "user_facing_name": "Ledger Read",
            "group": "ledger",
            "capability_kind": "read",
            "interaction_kind": "none",
            "activity_surface": "work",
            "result_surface": "work",
            "collapse_kind": "read",
            "result_kind": "text",
            "state": "running"
          },
          "execution_group": {
            "id": "parallel-1",
            "mode": "parallel",
            "index": 0,
            "size": 2
          }
        },
        {
          "event": "tool_result",
          "run_id": "run-parallel",
          "sequence": 2,
          "call_id": "call-1",
          "tool_name": "ledger_read",
          "item_id": "fc-ledger-1",
          "output_index": 2,
          "provider_turn": 3,
          "status": "success",
          "summary": "Ledger loaded.",
          "output": {},
          "provenance": [],
          "evidence": [],
          "artifacts": [],
          "duration_ms": 12,
          "display": {
            "schema_version": 2,
            "user_facing_name": "Ledger Read",
            "group": "ledger",
            "capability_kind": "read",
            "interaction_kind": "none",
            "activity_surface": "work",
            "result_surface": "work",
            "collapse_kind": "read",
            "result_kind": "text",
            "state": "success"
          },
          "execution_group": {
            "id": "parallel-1",
            "mode": "parallel",
            "index": 0,
            "size": 2
          }
        }
      ]
    `)
    let state = createRuntimeEventProjectionState()
    const items: RunTimelineItem[] = []

    for (const groupedEvent of groupedEvents) {
      const projection = projectRuntimeEvent(groupedEvent, state)
      state = projection.state
      items.push(
        ...projection.effects
          .filter((effect) => effect.type === 'run_timeline_item')
          .map((effect) => effect.item)
      )
    }

    expect(items).toMatchObject([
      {
        kind: 'tool',
        callId: 'call-1',
        itemId: 'fc-ledger-1',
        outputIndex: 2,
        providerTurn: 3,
        display: {
          schema_version: 2,
          capability_kind: 'read',
          interaction_kind: 'none',
          activity_surface: 'work',
          result_surface: 'work',
        },
        executionGroup: { id: 'parallel-1', mode: 'parallel', index: 0, size: 2 },
      },
      {
        kind: 'tool',
        callId: 'call-1',
        itemId: 'fc-ledger-1',
        outputIndex: 2,
        providerTurn: 3,
        display: {
          schema_version: 2,
          capability_kind: 'read',
          state: 'success',
        },
        executionGroup: { id: 'parallel-1', mode: 'parallel', index: 0, size: 2 },
      },
    ])
  })

  it('streams commentary deltas into one stable item and treats completed text as authoritative', () => {
    const lifecycleEvents = parseJson<RuntimeStreamEvent[]>(`
      [
        {
          "event": "assistant_message_started",
          "run_id": "run-commentary",
          "sequence": 1,
          "node": "synthesis",
          "item_id": "commentary-1",
          "phase": "commentary",
          "output_index": 0
        },
        {
          "event": "assistant_message_delta",
          "run_id": "run-commentary",
          "sequence": 2,
          "node": "synthesis",
          "item_id": "commentary-1",
          "phase": "commentary",
          "output_index": 0,
          "delta": "I’ll inspect"
        },
        {
          "event": "assistant_message_delta",
          "run_id": "run-commentary",
          "sequence": 3,
          "node": "synthesis",
          "item_id": "commentary-1",
          "phase": "commentary",
          "output_index": 0,
          "delta": " \\n"
        },
        {
          "event": "assistant_message_delta",
          "run_id": "run-commentary",
          "sequence": 4,
          "node": "synthesis",
          "item_id": "commentary-1",
          "phase": "commentary",
          "output_index": 0,
          "delta": "the ledger."
        },
        {
          "event": "assistant_message",
          "run_id": "run-commentary",
          "sequence": 5,
          "node": "synthesis",
          "item_id": "commentary-1",
          "phase": "commentary",
          "output_index": 0,
          "text": "I’ll inspect the ledger first."
        },
        {
          "event": "assistant_message_delta",
          "run_id": "run-commentary",
          "sequence": 6,
          "node": "synthesis",
          "item_id": "commentary-1",
          "phase": "commentary",
          "output_index": 0,
          "delta": " This late delta must not win."
        }
      ]
    `)
    let state = createRuntimeEventProjectionState()
    const projectedItems: Extract<
      RuntimeEventProjectionEffect,
      { type: 'run_timeline_item' }
    >['item'][] = []

    for (const lifecycleEvent of lifecycleEvents) {
      const projection = projectRuntimeEvent(lifecycleEvent, state)
      state = projection.state
      projectedItems.push(
        ...projection.effects
          .filter((effect) => effect.type === 'run_timeline_item')
          .map((effect) => effect.item)
      )
    }

    expect(projectedItems).toMatchObject([
      { kind: 'commentary', itemId: 'commentary-1', text: '', status: 'streaming' },
      {
        kind: 'commentary',
        itemId: 'commentary-1',
        text: 'I’ll inspect',
        status: 'streaming',
      },
      {
        kind: 'commentary',
        itemId: 'commentary-1',
        text: 'I’ll inspect \n',
        status: 'streaming',
      },
      {
        kind: 'commentary',
        itemId: 'commentary-1',
        text: 'I’ll inspect \nthe ledger.',
        status: 'streaming',
      },
      {
        kind: 'commentary',
        itemId: 'commentary-1',
        text: 'I’ll inspect the ledger first.',
        status: 'completed',
      },
    ])
    expect(
      projectedItems.reduce(
        (timeline, item) => mergeRunTimelineItems(timeline, [item]),
        [] as typeof projectedItems
      )
    ).toMatchObject([
      {
        kind: 'commentary',
        itemId: 'commentary-1',
        text: 'I’ll inspect the ledger first.',
        status: 'completed',
      },
    ])

    const completedEvent = lifecycleEvents.find((event) => event.event === 'assistant_message')
    expect(completedEvent).toBeDefined()
    const completedOnlyProjection = projectRuntimeEvent(
      completedEvent!,
      createRuntimeEventProjectionState()
    )
    expect(completedOnlyProjection.effects).toMatchObject([
      {
        type: 'run_timeline_item',
        item: {
          kind: 'commentary',
          itemId: 'commentary-1',
          text: 'I’ll inspect the ledger first.',
          status: 'completed',
        },
      },
    ])
  })

  it('keeps matched skills and verification in stream order around commentary and tools', () => {
    const orderedEvents = parseJson<RuntimeStreamEvent[]>(`
      [
        {
          "event": "retrieval",
          "run_id": "run-ordered-activity",
          "sequence": 1,
          "source": "skill",
          "query": "analyze finances",
          "items": [
            {
              "provenance": {
                "provenance_id": "skill-finance-manager",
                "source_kind": "skill",
                "title": "finance-manager",
                "snippet": "Finance analysis protocol.",
                "locator": {
                  "uri": "skill://finance-manager",
                  "path": null,
                  "record_key": null,
                  "start_char": null,
                  "end_char": null
                },
                "metadata": {}
              },
              "score": 1
            }
          ],
          "duration_ms": 1
        },
        {
          "event": "assistant_message",
          "run_id": "run-ordered-activity",
          "sequence": 2,
          "node": "synthesis",
          "item_id": "message-ordered-1",
          "phase": "commentary",
          "text": "I’ll inspect the ledger."
        },
        {
          "event": "tool_call",
          "run_id": "run-ordered-activity",
          "sequence": 3,
          "node": "synthesis",
          "call_id": "call-ordered-1",
          "tool_name": "ledger_read",
          "arguments": {}
        },
        {
          "event": "tool_result",
          "run_id": "run-ordered-activity",
          "sequence": 4,
          "node": "synthesis",
          "call_id": "call-ordered-1",
          "tool_name": "ledger_read",
          "status": "success",
          "summary": "Ledger loaded.",
          "output": {},
          "provenance": [],
          "evidence": [],
          "artifacts": [],
          "duration_ms": 1
        },
        {
          "event": "verification",
          "run_id": "run-ordered-activity",
          "sequence": 5,
          "node": "verification",
          "verifier": "guardian",
          "status": "flagged",
          "summary": "One claim needs review.",
          "provenance": [],
          "evidence": [],
          "claims": [],
          "issues": []
        }
      ]
    `)
    let state = createRuntimeEventProjectionState()
    const effects: RuntimeEventProjectionEffect[] = []

    orderedEvents.forEach((event) => {
      const projection = projectRuntimeEvent(event, state)
      state = projection.state
      effects.push(...projection.effects)
    })

    const timelineItems = effects
      .filter((effect) => effect.type === 'run_timeline_item')
      .map((effect) => effect.item)
    expect(timelineItems).toMatchObject([
      { kind: 'activity', step: { action: 'Matched 1 skill' } },
      { kind: 'commentary', text: 'I’ll inspect the ledger.' },
      { kind: 'tool', callId: 'call-ordered-1', step: { action: 'Calling ledger_read' } },
      { kind: 'tool', callId: 'call-ordered-1', step: { action: 'Completed ledger_read' } },
      { kind: 'verification', step: { action: 'Verification flagged' } },
    ])
    expect(effects).not.toContainEqual(
      expect.objectContaining({
        type: 'thinking_chunks',
        chunks: expect.arrayContaining([
          expect.objectContaining({ action: 'Verification flagged' }),
        ]),
      })
    )
  })

  it('projects a full live runtime event sequence into UI effects and state', () => {
    let state = createRuntimeEventProjectionState()
    const effects: RuntimeEventProjectionEffect[] = []
    const terminals: Array<'completed' | 'failed'> = []

    events.forEach((event, index) => {
      const projection = projectRuntimeEvent(event, state, {
        timestamp: 1000 + index,
        elapsedMs: index * 10,
      })
      state = projection.state
      effects.push(...projection.effects)
      if (projection.terminal) {
        terminals.push(projection.terminal)
      }
    })

    expect(effects.map((effect) => effect.type)).toEqual([
      'thinking_chunks',
      'sources',
      'run_timeline_item',
      'run_timeline_item',
      'run_timeline_item',
      'tool_permission',
      'run_timeline_item',
      'tool_permission',
      'run_timeline_item',
      'run_timeline_item',
      'proposal_group',
      'artifacts',
      'sources',
      'facts',
      'run_timeline_item',
      'sources',
      'facts',
      'artifacts',
      'sources',
      'run_timeline_item',
      'answer_delta',
      'sources',
      'facts',
      'run_timeline_item',
      'assistant_done',
    ])
    expect(terminals).toEqual(['completed'])
    expect(state.hasCommittedParts).toBe(true)
    expect(state.streamedMarkdown).toBe('Runway is stable.')
    expect(state.collectedFacts.map((fact) => fact.id)).toEqual(['q_tool', 'q_final'])
    expect(state.collectedSources).toEqual([
      {
        url: 'https://example.com/runway',
        title: 'Runway source',
        source_type: 'web',
      },
    ])
    expect(state.collectedArtifacts.map((item) => item.artifact_id)).toEqual([
      'artifact-1',
      'artifact-2',
    ])
    expect(state.collectedProposalGroups).toHaveLength(1)

    const timelineItems = effects
      .filter((effect) => effect.type === 'run_timeline_item')
      .map((effect) => effect.item)
    expect(timelineItems).toMatchObject([
      {
        kind: 'commentary',
        itemId: 'message-1',
        text: 'I’ll inspect the ledger before calculating runway.',
      },
      { kind: 'tool', callId: 'call-1', toolName: 'quant_get_balance' },
      {
        kind: 'permission',
        callId: 'call-permission-1',
        permission: { status: 'pending' },
      },
      {
        kind: 'permission',
        callId: 'call-permission-1',
        permission: { status: 'allowed' },
      },
      { kind: 'tool', callId: 'call-proposal-1', toolName: 'propose_transaction' },
      {
        kind: 'proposal',
        groupId: 'proposal-group-1',
      },
      {
        kind: 'verification',
        itemId: 'run-projector-1:6',
        status: 'passed',
        summary: 'Claims verified.',
      },
      {
        kind: 'final_answer',
        itemId: 'answer:run-projector-1',
        text: 'Runway is stable.',
        status: 'streaming',
      },
      {
        kind: 'final_answer',
        itemId: 'answer:run-projector-1',
        text: 'Runway is stable.',
        status: 'completed',
      },
    ])
    expect(timelineItems).not.toContainEqual(expect.objectContaining({ kind: 'artifact' }))

    const permissions = effects.filter((effect) => effect.type === 'tool_permission')
    expect(permissions).toMatchObject([
      {
        permission: {
          callId: 'call-permission-1',
          toolName: 'remember',
          status: 'pending',
        },
      },
      {
        permission: {
          callId: 'call-permission-1',
          toolName: 'remember',
          status: 'allowed',
        },
      },
    ])

    const reasoningEffects = effects.filter((effect) => effect.type === 'reasoning_text')
    expect(reasoningEffects).toEqual([])

    const done = effects.find((effect) => effect.type === 'assistant_done')
    expect(done).toMatchObject({
      interactionId: 'run-projector-1',
      parts: [
        { type: 'text', text: 'Runway is stable. ' },
        { type: 'proposal_ref', group_id: 'proposal-group-1' },
      ],
      facts: expect.arrayContaining([
        expect.objectContaining({ id: 'q_tool' }),
        expect.objectContaining({ id: 'q_final' }),
      ]),
      sources: [
        {
          url: 'https://example.com/runway',
          title: 'Runway source',
          source_type: 'web',
        },
      ],
      artifacts: expect.arrayContaining([
        expect.objectContaining({ artifact_id: 'artifact-1' }),
        expect.objectContaining({ artifact_id: 'artifact-2' }),
      ]),
      proposalGroups: [expect.objectContaining({ group_id: 'proposal-group-1' })],
      usage: {
        input_tokens: 10,
        output_tokens: 20,
        reasoning_tokens: 128,
      },
      durationMs: 90,
    })
  })

  it('routes visible tools only to the ordered run timeline', () => {
    const visible = parseJson<RuntimeStreamEvent>(`
      {
        "event": "tool_call",
        "run_id": "run-tool",
        "sequence": 1,
        "call_id": "call-visible",
        "tool_name": "ledger_read",
        "arguments": {}
      }
    `)
    const hidden = parseJson<RuntimeStreamEvent>(`
      {
        "event": "tool_call",
        "run_id": "run-tool",
        "sequence": 2,
        "call_id": "call-hidden",
        "tool_name": "fact_citation",
        "arguments": {},
        "display": {
          "user_facing_name": "Fact Citation",
          "group": "runtime",
          "collapse_kind": "default",
          "result_kind": "text",
          "transparent_wrapper": false,
          "render_grouped": false,
          "hidden": true,
          "state": "running"
        }
      }
    `)

    const visibleProjection = projectRuntimeEvent(visible, createRuntimeEventProjectionState())
    expect(visibleProjection.effects).toMatchObject([
      { type: 'run_timeline_item', item: { kind: 'tool', callId: 'call-visible' } },
    ])
    expect(visibleProjection.effects).not.toContainEqual(
      expect.objectContaining({ type: 'thinking_chunks' })
    )

    const hiddenProjection = projectRuntimeEvent(hidden, visibleProjection.state)
    expect(hiddenProjection.effects).toEqual([])
  })

  it('projects permission and question lifecycles from semantic display metadata', () => {
    const permissionRequest = parseJson<RuntimeStreamEvent>(`
      {
        "event": "tool_permission_request",
        "run_id": "run-permission",
        "sequence": 1,
        "call_id": "call-permission",
        "tool_name": "remember",
        "arguments": { "note": "Save this." },
        "reason": "Approval required."
      }
    `)
    const permissionResolved = parseJson<RuntimeStreamEvent>(`
      {
        "event": "tool_permission_resolved",
        "run_id": "run-permission",
        "sequence": 2,
        "call_id": "call-permission",
        "tool_name": "remember",
        "decision": "allow",
        "reason": "Approved."
      }
    `)
    const questionRequest = parseJson<RuntimeStreamEvent>(`
      {
        "event": "tool_permission_request",
        "run_id": "run-permission",
        "sequence": 3,
        "call_id": "call-question",
        "tool_name": "clarify_user",
        "display": {
          "schema_version": 2,
          "user_facing_name": "Questions",
          "group": "chat",
          "collapse_kind": "default",
          "result_kind": "approval",
          "transparent_wrapper": false,
          "render_grouped": false,
          "hidden": false,
          "state": "ask",
          "capability_kind": "action",
          "interaction_kind": "question",
          "activity_surface": "interaction",
          "result_surface": "interaction"
        },
        "arguments": {
          "questions": [
            {
              "question_id": "question-account",
              "header": "Account",
              "question": "Which account?",
              "multiSelect": false,
              "options": [
                { "label": "Checking", "description": "Primary account" },
                { "label": "Savings", "description": "Reserve account" }
              ]
            }
          ]
        }
      }
    `)
    const questionToolCall = parseJson<RuntimeStreamEvent>(`
      {
        "event": "tool_call",
        "run_id": "run-permission",
        "sequence": 3,
        "call_id": "call-question",
        "tool_name": "clarify_user",
        "arguments": {},
        "display": {
          "schema_version": 2,
          "user_facing_name": "Questions",
          "group": "chat",
          "collapse_kind": "default",
          "result_kind": "approval",
          "transparent_wrapper": false,
          "render_grouped": false,
          "hidden": false,
          "state": "running",
          "capability_kind": "action",
          "interaction_kind": "question",
          "activity_surface": "interaction",
          "result_surface": "interaction"
        }
      }
    `)
    const questionResult = parseJson<RuntimeStreamEvent>(`
      {
        "event": "tool_result",
        "run_id": "run-permission",
        "sequence": 4,
        "call_id": "call-question",
        "tool_name": "clarify_user",
        "status": "success",
        "display": {
          "schema_version": 2,
          "user_facing_name": "Questions",
          "group": "chat",
          "collapse_kind": "default",
          "result_kind": "approval",
          "transparent_wrapper": false,
          "render_grouped": false,
          "hidden": false,
          "state": "success",
          "capability_kind": "action",
          "interaction_kind": "question",
          "activity_surface": "interaction",
          "result_surface": "interaction"
        },
        "output": { "answers_by_id": { "question-account": "Checking" } },
        "provenance": [],
        "evidence": [],
        "artifacts": []
      }
    `)

    let state = createRuntimeEventProjectionState()
    const requestProjection = projectRuntimeEvent(permissionRequest, state)
    state = requestProjection.state
    const resolvedProjection = projectRuntimeEvent(permissionResolved, state)
    state = resolvedProjection.state
    const questionToolProjection = projectRuntimeEvent(questionToolCall, state)
    state = questionToolProjection.state
    const questionProjection = projectRuntimeEvent(questionRequest, state)
    state = questionProjection.state
    const questionResultProjection = projectRuntimeEvent(questionResult, state)

    expect(
      [
        ...requestProjection.effects,
        ...resolvedProjection.effects,
        ...questionToolProjection.effects,
        ...questionProjection.effects,
        ...questionResultProjection.effects,
      ]
        .filter((effect) => effect.type === 'run_timeline_item')
        .map((effect) => effect.item)
    ).toMatchObject([
      {
        kind: 'permission',
        callId: 'call-permission',
        permission: { status: 'pending', arguments: { note: 'Save this.' } },
      },
      {
        kind: 'permission',
        callId: 'call-permission',
        permission: { status: 'allowed' },
      },
      {
        kind: 'ask_question',
        callId: 'call-question',
        permission: { status: 'pending' },
      },
      {
        kind: 'ask_question',
        callId: 'call-question',
        permission: {
          status: 'allowed',
          arguments: { answers: { 'question-account': 'Checking' } },
        },
      },
    ])
    expect(questionToolProjection.effects).toEqual([])
    expect(questionResultProjection.effects).toContainEqual({
      type: 'tool_permission',
      permission: expect.objectContaining({
        callId: 'call-question',
        arguments: { answers: { 'question-account': 'Checking' } },
      }),
    })
  })

  it('does not infer a question interaction from the legacy tool name', () => {
    const projection = projectRuntimeEvent(
      parseJson<RuntimeStreamEvent>(`
        {
          "event": "tool_permission_request",
          "run_id": "run-permission",
          "sequence": 1,
          "call_id": "call-question-name-only",
          "tool_name": "ask_user_question",
          "arguments": {}
        }
      `),
      createRuntimeEventProjectionState()
    )

    expect(projection.effects).toContainEqual({
      type: 'run_timeline_item',
      item: expect.objectContaining({
        kind: 'permission',
        callId: 'call-question-name-only',
      }),
    })
  })

  it('projects terminal failures as ordered error items before the failure commit', () => {
    const projection = projectRuntimeEvent(
      parseJson<RuntimeStreamEvent>(`
        {
          "event": "run_failed",
          "run_id": "run-error",
          "sequence": 4,
          "error": {
            "code": "provider_error",
            "message": "Provider is unavailable.",
            "retryable": true
          }
        }
      `),
      createRuntimeEventProjectionState()
    )

    expect(projection.effects).toMatchObject([
      {
        type: 'run_timeline_item',
        item: {
          kind: 'error',
          itemId: 'error:run-error',
          message: 'Provider is unavailable.',
          retryable: true,
        },
      },
      { type: 'run_failed', errorMessage: 'Provider is unavailable.' },
    ])
    expect(projection.terminal).toBe('failed')
  })
})

describe('runtimeEventProjector globalSeq dedup (p0-global-seq, VES-168)', () => {
  const answerDelta = parseJson<RuntimeStreamEvent>(`
    {
      "event": "answer_delta",
      "run_id": "run-seq",
      "sequence": 0,
      "format": "markdown",
      "delta": "Hi",
      "visibility": "user"
    }
  `)

  it('never dedups the SSE path (no globalSeq) and leaves maxSeenGlobalSeq at 0', () => {
    // Baseline: the event always produces its answer_delta effect when no
    // global cursor is supplied — the dedup branch must not engage.
    const first = projectRuntimeEvent(answerDelta, createRuntimeEventProjectionState(), {})
    expect(first.effects).toEqual([
      {
        type: 'run_timeline_item',
        item: {
          kind: 'final_answer',
          itemId: 'answer:run-seq',
          text: 'Hi',
          status: 'streaming',
        },
      },
      { type: 'answer_delta', delta: 'Hi' },
    ])
    expect(first.startedThinking).toBe(true)
    expect(first.state.maxSeenGlobalSeq).toBe(0)

    // Replaying the same cursor-free event (a low/0 cursor would otherwise
    // collide) is still applied — SSE has no global cursor to dedup against.
    const second = projectRuntimeEvent(answerDelta, first.state, {})
    expect(second.effects).toEqual([
      {
        type: 'run_timeline_item',
        item: {
          kind: 'final_answer',
          itemId: 'answer:run-seq',
          text: 'HiHi',
          status: 'streaming',
        },
      },
      { type: 'answer_delta', delta: 'Hi' },
    ])
    expect(second.state.maxSeenGlobalSeq).toBe(0)
  })

  it('advances maxSeenGlobalSeq for a WS event with globalSeq > maxSeenGlobalSeq', () => {
    const projection = projectRuntimeEvent(answerDelta, createRuntimeEventProjectionState(), {
      globalSeq: 5,
    })
    expect(projection.effects).toEqual([
      {
        type: 'run_timeline_item',
        item: {
          kind: 'final_answer',
          itemId: 'answer:run-seq',
          text: 'Hi',
          status: 'streaming',
        },
      },
      { type: 'answer_delta', delta: 'Hi' },
    ])
    expect(projection.startedThinking).toBe(true)
    expect(projection.state.maxSeenGlobalSeq).toBe(5)
  })

  it('projects a WS event whose globalSeq was already folded in as a NOOP', () => {
    const advanced = projectRuntimeEvent(answerDelta, createRuntimeEventProjectionState(), {
      globalSeq: 5,
    }).state
    expect(advanced.maxSeenGlobalSeq).toBe(5)

    // Equal cursor → duplicate → NOOP with the input state returned by reference.
    const equal = projectRuntimeEvent(answerDelta, advanced, { globalSeq: 5 })
    expect(equal.effects).toEqual([])
    expect(equal.terminal).toBeNull()
    expect(equal.startedThinking).toBe(false)
    expect(equal.state).toBe(advanced)

    // Lower cursor → duplicate → NOOP, maxSeenGlobalSeq unchanged.
    const lower = projectRuntimeEvent(answerDelta, advanced, { globalSeq: 3 })
    expect(lower.effects).toEqual([])
    expect(lower.terminal).toBeNull()
    expect(lower.startedThinking).toBe(false)
    expect(lower.state).toBe(advanced)
    expect(lower.state.maxSeenGlobalSeq).toBe(5)
  })
})
