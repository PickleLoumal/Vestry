import type { RuntimeStreamEvent } from '@/shared/api/streaming'
import { describe, expect, it } from 'vitest'
import {
  type RuntimeEventProjectionEffect,
  createRuntimeEventProjectionState,
  projectRuntimeEvent,
} from '../runtimeEventProjector'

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
      'thinking_chunks',
      'thinking_chunks',
      'tool_permission',
      'thinking_chunks',
      'tool_permission',
      'thinking_chunks',
      'proposal_group',
      'artifacts',
      'sources',
      'facts',
      'thinking_chunks',
      'sources',
      'facts',
      'thinking_chunks',
      'reasoning_text',
      'thinking_chunks',
      'artifacts',
      'sources',
      'answer_delta',
      'thinking_chunks',
      'sources',
      'facts',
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
    expect(reasoningEffects).toEqual([
      { type: 'reasoning_text', text: 'Checking the final answer.' },
    ])

    const done = effects.find((effect) => effect.type === 'assistant_done')
    expect(done).toMatchObject({
      interactionId: 'run-projector-1',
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
    expect(first.effects).toEqual([{ type: 'answer_delta', delta: 'Hi' }])
    expect(first.startedThinking).toBe(true)
    expect(first.state.maxSeenGlobalSeq).toBe(0)

    // Replaying the same cursor-free event (a low/0 cursor would otherwise
    // collide) is still applied — SSE has no global cursor to dedup against.
    const second = projectRuntimeEvent(answerDelta, first.state, {})
    expect(second.effects).toEqual([{ type: 'answer_delta', delta: 'Hi' }])
    expect(second.state.maxSeenGlobalSeq).toBe(0)
  })

  it('advances maxSeenGlobalSeq for a WS event with globalSeq > maxSeenGlobalSeq', () => {
    const projection = projectRuntimeEvent(answerDelta, createRuntimeEventProjectionState(), {
      globalSeq: 5,
    })
    expect(projection.effects).toEqual([{ type: 'answer_delta', delta: 'Hi' }])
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
