import { describe, expect, it, vi } from 'vitest'

import { ToolDisplayPayloadSchema, normalizeToolDisplay, parseSseResponse } from './sse'

const encoder = new TextEncoder()

const buildResponseFromChunks = (chunks: Uint8Array[], contentType: string) =>
  new Response(
    new ReadableStream<Uint8Array>({
      start(controller) {
        for (const chunk of chunks) {
          controller.enqueue(chunk)
        }
        controller.close()
      },
    }),
    {
      status: 200,
      headers: {
        'Content-Type': contentType,
      },
    }
  )

const splitEncoded = (input: string, splitAt: number): Uint8Array[] => {
  const encoded = encoder.encode(input)
  return [encoded.slice(0, splitAt), encoded.slice(splitAt)]
}

describe('stream parsers', () => {
  it('preserves strict v2 tool semantics and explicitly adapts legacy v1 displays', () => {
    const v2 = ToolDisplayPayloadSchema.parse({
      schema_version: 2,
      user_facing_name: 'Ledger recent spending',
      group: 'ledger',
      capability_kind: 'read',
      interaction_kind: 'none',
      activity_surface: 'work',
      result_surface: 'work',
      collapse_kind: 'read',
      result_kind: 'text',
      state: 'success',
      future_transport_field: 'preserved',
    })

    expect(v2).toMatchObject({
      schema_version: 2,
      capability_kind: 'read',
      interaction_kind: 'none',
      activity_surface: 'work',
      result_surface: 'work',
      future_transport_field: 'preserved',
    })
    expect(
      ToolDisplayPayloadSchema.safeParse({
        ...v2,
        result_surface: undefined,
      }).success
    ).toBe(false)

    const legacy = normalizeToolDisplay({
      user_facing_name: 'Legacy tool',
      group: 'legacy',
      collapse_kind: 'default',
      result_kind: 'text',
      state: 'success',
    })
    expect(legacy).toMatchObject({
      schema_version: 1,
      user_facing_name: 'Legacy tool',
      group: 'legacy',
      capability_kind: 'legacy_unknown',
      interaction_kind: 'none',
      activity_surface: 'work',
      result_surface: 'work',
    })
    expect(
      normalizeToolDisplay({
        user_facing_name: 'Legacy ledger read',
        group: 'ledger',
        collapse_kind: 'read',
        result_kind: 'text',
        state: 'success',
      })
    ).toMatchObject({
      schema_version: 1,
      capability_kind: 'read',
      interaction_kind: 'none',
      activity_surface: 'work',
      result_surface: 'work',
    })
    expect(
      normalizeToolDisplay({
        user_facing_name: 'Legacy proposal',
        group: 'proposal',
        collapse_kind: 'default',
        result_kind: 'approval',
        state: 'success',
      })
    ).toMatchObject({
      schema_version: 1,
      capability_kind: 'action',
      interaction_kind: 'proposal',
      activity_surface: 'work',
      result_surface: 'interaction',
    })
    expect(normalizeToolDisplay({ schema_version: 2, state: 'success' })).toBeNull()
  })

  it('parses optional parallel execution metadata on tool calls and results', async () => {
    const onToolCall = vi.fn()
    const onToolResult = vi.fn()

    await parseSseResponse(
      new Response(
        [
          'event: tool_call',
          'data: {"event":"tool_call","run_id":"run_parallel","sequence":1,"node":"tools","call_id":"call_1","tool_name":"ledger_read","arguments":{},"execution_group":{"id":"parallel_1","mode":"parallel","index":0,"size":2}}',
          '',
          'event: tool_result',
          'data: {"event":"tool_result","run_id":"run_parallel","sequence":2,"node":"tools","call_id":"call_1","tool_name":"ledger_read","status":"success","summary":"Ledger loaded.","output":{},"provenance":[],"evidence":[],"artifacts":[],"duration_ms":12,"execution_group":{"id":"parallel_1","mode":"parallel","index":0,"size":2}}',
          '',
        ].join('\n'),
        {
          status: 200,
          headers: { 'Content-Type': 'text/event-stream' },
        }
      ),
      { onToolCall, onToolResult }
    )

    expect(onToolCall).toHaveBeenCalledWith(
      expect.objectContaining({
        execution_group: { id: 'parallel_1', mode: 'parallel', index: 0, size: 2 },
      })
    )
    expect(onToolResult).toHaveBeenCalledWith(
      expect.objectContaining({
        execution_group: { id: 'parallel_1', mode: 'parallel', index: 0, size: 2 },
      })
    )
  })

  it('parses and dispatches the complete assistant commentary lifecycle', async () => {
    const onAssistantMessageStarted = vi.fn()
    const onAssistantMessageDelta = vi.fn()
    const onAssistantMessage = vi.fn()
    const seenEvents: string[] = []

    await parseSseResponse(
      new Response(
        [
          'event: assistant_message_started',
          'data: {"event":"assistant_message_started","run_id":"run_123","sequence":1,"node":"synthesis","item_id":"msg_1","phase":"commentary","output_index":2}',
          '',
          'event: assistant_message_delta',
          'data: {"event":"assistant_message_delta","run_id":"run_123","sequence":2,"node":"synthesis","item_id":"msg_1","phase":"commentary","output_index":2,"delta":"I’ll inspect "}',
          '',
          'event: assistant_message_delta',
          'data: {"event":"assistant_message_delta","run_id":"run_123","sequence":3,"node":"synthesis","item_id":"msg_1","phase":"commentary","output_index":2,"delta":" \\n"}',
          '',
          'event: assistant_message',
          'data: {"event":"assistant_message","run_id":"run_123","sequence":4,"node":"synthesis","item_id":"msg_1","phase":"commentary","output_index":2,"text":"I’ll inspect the ledger first."}',
          '',
        ].join('\n'),
        {
          status: 200,
          headers: { 'Content-Type': 'text/event-stream' },
        }
      ),
      {
        onEvent: (event) => seenEvents.push(event.event),
        onAssistantMessageStarted,
        onAssistantMessageDelta,
        onAssistantMessage,
      }
    )

    expect(seenEvents).toEqual([
      'assistant_message_started',
      'assistant_message_delta',
      'assistant_message_delta',
      'assistant_message',
    ])
    expect(onAssistantMessageStarted).toHaveBeenCalledWith(
      expect.objectContaining({ item_id: 'msg_1', output_index: 2 })
    )
    expect(onAssistantMessageDelta).toHaveBeenNthCalledWith(
      1,
      expect.objectContaining({ item_id: 'msg_1', delta: 'I’ll inspect ' })
    )
    expect(onAssistantMessageDelta).toHaveBeenNthCalledWith(
      2,
      expect.objectContaining({ item_id: 'msg_1', delta: ' \n' })
    )
    expect(onAssistantMessage).toHaveBeenCalledWith(
      expect.objectContaining({ item_id: 'msg_1', text: 'I’ll inspect the ledger first.' })
    )
  })

  it('parses runtime SSE frames and preserves the completed output envelope', async () => {
    const seenEvents: string[] = []
    let completedPayload: Record<string, unknown> | null = null
    let toolResultDisplay: Record<string, unknown> | null = null

    await parseSseResponse(
      new Response(
        [
          'event: run_started',
          'data: {"event":"run_started","run_id":"run_123","sequence":0,"node":"bootstrap","graph":"vestry_langgraph","input":"How is my runway?","thread_id":"session-1","assistant_id":null,"metadata":{"surface":"chat"}}',
          '',
          'event: phase',
          'data: {"event":"phase","run_id":"run_123","sequence":1,"node":"planning","phase":"planning","status":"completed","message":"Prepared retrieval-first execution plan.","metadata":{"strategy":"retrieval_first"}}',
          '',
          'event: retrieval',
          'data: {"event":"retrieval","run_id":"run_123","sequence":2,"node":"retrieval","source":"web","query":"runway context","items":[{"provenance":{"provenance_id":"prov_web_1","source_kind":"web","title":"Runway report","snippet":"Cash balance divided by burn.","locator":{"uri":"https://example.com/report","path":"body","record_key":"runway","start_char":0,"end_char":24},"metadata":{"publisher":"Example"}},"score":0.82}],"duration_ms":14}',
          '',
          'event: assistant_message',
          'data: {"event":"assistant_message","run_id":"run_123","sequence":3,"node":"synthesis","item_id":"msg_1","phase":"commentary","text":"I’ll check the ledger before calculating runway."}',
          '',
          'event: tool_call',
          'data: {"event":"tool_call","run_id":"run_123","sequence":4,"node":"tool_execution","call_id":"call_1","tool_name":"context_preflight","arguments":{"selected_context_items":1},"display":{"user_facing_name":"Context Preflight","group":"runtime","collapse_kind":"default","result_kind":"text","transparent_wrapper":false,"render_grouped":false,"state":"running","label":"Calling Context Preflight"}}',
          '',
          'event: tool_result',
          'data: {"event":"tool_result","run_id":"run_123","sequence":5,"node":"tool_execution","call_id":"call_1","tool_name":"context_preflight","status":"success","summary":"Prepared retrieved context for synthesis.","display":{"user_facing_name":"Context Preflight","group":"runtime","collapse_kind":"default","result_kind":"text","transparent_wrapper":false,"render_grouped":false,"state":"success","label":"Prepared retrieved context for synthesis."},"output":{"selected_context_items":1},"provenance":[{"provenance_id":"prov_web_1","source_kind":"web","title":"Runway report","snippet":"Cash balance divided by burn.","locator":{"uri":"https://example.com/report","path":"body","record_key":"runway","start_char":0,"end_char":24},"metadata":{"publisher":"Example"}}],"evidence":[{"record_id":"evidence_runway","kind":"metric","label":"Runway","summary":"Runway remains healthy.","value":{"months":7.5},"confidence":1,"provenance_ids":["prov_web_1"],"metadata":{"unit":"months"}}],"artifacts":[],"duration_ms":42}',
          '',
          'event: answer_delta',
          'data: {"event":"answer_delta","run_id":"run_123","sequence":6,"node":"synthesis","format":"markdown","delta":"## Runway\\n\\nHealthy."}',
          '',
          'event: verification',
          'data: {"event":"verification","run_id":"run_123","sequence":7,"node":"verification","verifier":"guardian","status":"flagged","summary":"Deterministic post-answer verification is not yet implemented.","provenance":[{"provenance_id":"prov_web_1","source_kind":"web","title":"Runway report","snippet":"Cash balance divided by burn.","locator":{"uri":"https://example.com/report","path":"body","record_key":"runway","start_char":0,"end_char":24},"metadata":{"publisher":"Example"}}],"issues":[{"severity":"info","message":"Verification remains advisory for now.","evidence_id":"evidence_runway"}],"evidence":[{"record_id":"evidence_runway","kind":"metric","label":"Runway","summary":"Runway remains healthy.","value":{"months":7.5},"confidence":1,"provenance_ids":["prov_web_1"],"metadata":{"unit":"months"}}]}',
          '',
          'event: run_completed',
          'data: {"event":"run_completed","run_id":"run_123","sequence":8,"node":null,"output":{"answer":{"format":"markdown","text":"## Runway\\n\\nHealthy."},"evidence":{"records":[{"record_id":"evidence_runway","kind":"metric","label":"Runway","summary":"Runway remains healthy.","value":{"months":7.5},"confidence":1,"provenance_ids":["prov_web_1"],"metadata":{"unit":"months"}}],"provenance":[{"provenance_id":"prov_web_1","source_kind":"web","title":"Runway report","snippet":"Cash balance divided by burn.","locator":{"uri":"https://example.com/report","path":"body","record_key":"runway","start_char":0,"end_char":24},"metadata":{"publisher":"Example"}}]},"artifacts":[],"usage":{"input_tokens":12,"output_tokens":8,"reasoning_tokens":3},"duration_ms":250}}',
          '',
        ].join('\n'),
        {
          status: 200,
          headers: {
            'Content-Type': 'text/event-stream',
          },
        }
      ),
      {
        onEvent: (event) => {
          seenEvents.push((event as { event: string }).event)
          if ((event as { event: string }).event === 'tool_result') {
            toolResultDisplay = (event as { display?: Record<string, unknown> }).display ?? null
          }
        },
        onRunCompleted: (payload) => {
          completedPayload = payload as Record<string, unknown>
        },
      }
    )

    expect(seenEvents).toEqual([
      'run_started',
      'phase',
      'retrieval',
      'assistant_message',
      'tool_call',
      'tool_result',
      'answer_delta',
      'verification',
      'run_completed',
    ])
    expect(completedPayload).toMatchObject({
      output: {
        answer: {
          text: '## Runway\n\nHealthy.',
        },
        duration_ms: 250,
      },
    })
    expect(completedPayload).not.toBeNull()
    expect(completedPayload && 'parts' in completedPayload).toBe(false)
    expect(completedPayload && 'facts' in completedPayload).toBe(false)
    expect(toolResultDisplay).toMatchObject({
      user_facing_name: 'Context Preflight',
      label: 'Prepared retrieved context for synthesis.',
    })
  })

  it('processes an unterminated final answer_delta SSE frame at EOF without losing utf-8 text', async () => {
    const payloadText = 'tail €'
    const frame = `event: answer_delta\ndata: {"event":"answer_delta","run_id":"run_123","sequence":4,"node":"synthesis","format":"markdown","delta":"${payloadText}"}`
    const prefix =
      'event: answer_delta\ndata: {"event":"answer_delta","run_id":"run_123","sequence":4,"node":"synthesis","format":"markdown","delta":"tail '
    const chunks = splitEncoded(frame, encoder.encode(prefix).length + 1)
    const seenEvents: string[] = []

    await parseSseResponse(buildResponseFromChunks(chunks, 'text/event-stream'), {
      onAnswerDelta: (event) => {
        seenEvents.push(event.delta)
      },
    })

    expect(seenEvents).toEqual([payloadText])
  })

  it('parses terminal run_failed payloads', async () => {
    let failurePayload: Record<string, unknown> | null = null

    await parseSseResponse(
      new Response(
        [
          'event: run_failed',
          'data: {"event":"run_failed","run_id":"run_123","sequence":8,"node":"synthesis","error":{"code":"SYNTHESIS_FAILED","message":"Synthesis returned no answer text.","retryable":false,"details":{"phase":"synthesis"}}}',
          '',
        ].join('\n'),
        {
          status: 200,
          headers: { 'Content-Type': 'text/event-stream' },
        }
      ),
      {
        onRunFailed: (payload) => {
          failurePayload = payload as Record<string, unknown>
        },
      }
    )

    expect(failurePayload).toMatchObject({
      event: 'run_failed',
      error: {
        code: 'SYNTHESIS_FAILED',
        message: 'Synthesis returned no answer text.',
        retryable: false,
      },
    })
  })

  it('ignores malformed frames and still delivers later artifact and failure events', async () => {
    const seenEvents: string[] = []

    await parseSseResponse(
      new Response(
        [
          'event: answer_delta',
          'data: {"event":"answer_delta","run_id":"run_123","sequence":4,"node":"synthesis","format":"markdown","delta":"unterminated"',
          '',
          'event: artifact',
          'data: {"event":"artifact","run_id":"run_123","sequence":5,"node":"tool_execution","provenance":[],"artifact":{"artifact_id":"artifact_1","kind":"json","title":"Selected context","mime_type":"application/json","data":{"selected_context_items":1},"provenance_ids":[],"metadata":{}}}',
          '',
          'event: run_failed',
          'data: {"event":"run_failed","run_id":"run_123","sequence":6,"node":"synthesis","error":{"code":"SYNTHESIS_FAILED","message":"No answer.","retryable":false,"details":{}}}',
          '',
        ].join('\n'),
        {
          status: 200,
          headers: { 'Content-Type': 'text/event-stream' },
        }
      ),
      {
        onEvent: (event) => {
          seenEvents.push(event.event)
        },
      }
    )

    expect(seenEvents).toEqual(['artifact', 'run_failed'])
  })

  it('reports validation errors and continues parsing later valid frames', async () => {
    const onValidationError = vi.fn()
    const seenEvents: string[] = []

    await parseSseResponse(
      new Response(
        [
          'event: run_started',
          'data: {"event":"run_started","run_id":"","sequence":0,"node":"bootstrap","graph":"vestry_langgraph","input":"bad"}',
          '',
          'event: run_failed',
          'data: {"event":"run_failed","run_id":"run_123","sequence":1,"node":"synthesis","error":{"code":"SYNTHESIS_FAILED","message":"No answer.","retryable":false,"details":{}}}',
          '',
        ].join('\n'),
        {
          status: 200,
          headers: { 'Content-Type': 'text/event-stream' },
        }
      ),
      {
        onValidationError,
        onEvent: (event) => {
          seenEvents.push(event.event)
        },
      }
    )

    expect(onValidationError).toHaveBeenCalledOnce()
    expect(seenEvents).toEqual(['run_failed'])
  })

  it('rejects blank run_started input and blank completed answer text', async () => {
    const onValidationError = vi.fn()
    const seenEvents: string[] = []

    await parseSseResponse(
      new Response(
        [
          'event: run_started',
          'data: {"event":"run_started","run_id":"run_123","sequence":0,"node":"bootstrap","graph":"vestry_langgraph","input":"   "}',
          '',
          'event: run_completed',
          'data: {"event":"run_completed","run_id":"run_123","sequence":1,"node":null,"output":{"answer":{"format":"markdown","text":"   "},"evidence":{"records":[],"provenance":[]},"artifacts":[],"usage":null,"duration_ms":10}}',
          '',
          'event: run_failed',
          'data: {"event":"run_failed","run_id":"run_123","sequence":2,"node":"synthesis","error":{"code":"SYNTHESIS_FAILED","message":"No answer.","retryable":false,"details":{}}}',
          '',
        ].join('\n'),
        {
          status: 200,
          headers: { 'Content-Type': 'text/event-stream' },
        }
      ),
      {
        onValidationError,
        onEvent: (event) => {
          seenEvents.push(event.event)
        },
      }
    )

    expect(onValidationError).toHaveBeenCalledTimes(2)
    expect(seenEvents).toEqual(['run_failed'])
  })

  it('rejects duplicate evidence ids and unknown provenance links in runtime envelopes', async () => {
    const onValidationError = vi.fn()
    const seenEvents: string[] = []

    await parseSseResponse(
      new Response(
        [
          'event: tool_result',
          'data: {"event":"tool_result","run_id":"run_123","sequence":1,"node":"tool_execution","call_id":"call_1","tool_name":"context_preflight","status":"success","summary":"bad linkage","output":null,"provenance":[{"provenance_id":"prov_web_1","source_kind":"web","title":"Runway report","snippet":null,"locator":{"uri":"https://example.com/report"},"metadata":{}}],"evidence":[{"record_id":"evidence_runway","kind":"metric","label":"Runway","summary":"Runway remains healthy.","value":{"months":7.5},"confidence":1,"provenance_ids":["prov_missing"],"metadata":{"unit":"months"}},{"record_id":"evidence_runway","kind":"metric","label":"Runway duplicate","summary":"Duplicate id.","value":{"months":7.1},"confidence":1,"provenance_ids":["prov_web_1"],"metadata":{"unit":"months"}}],"artifacts":[],"duration_ms":42}',
          '',
          'event: run_failed',
          'data: {"event":"run_failed","run_id":"run_123","sequence":2,"node":"synthesis","error":{"code":"SYNTHESIS_FAILED","message":"No answer.","retryable":false,"details":{}}}',
          '',
        ].join('\n'),
        {
          status: 200,
          headers: { 'Content-Type': 'text/event-stream' },
        }
      ),
      {
        onValidationError,
        onEvent: (event) => {
          seenEvents.push(event.event)
        },
      }
    )

    expect(onValidationError).toHaveBeenCalledOnce()
    const [error] = onValidationError.mock.calls[0] ?? []
    expect(error?.issues?.map((issue: { message: string }) => issue.message)).toEqual(
      expect.arrayContaining([
        'Evidence record "evidence_runway" references unknown provenance "prov_missing"',
        'Duplicate record_id "evidence_runway"',
      ])
    )
    expect(seenEvents).toEqual(['run_failed'])
  })

  it('throws on referential validation failures when fail-closed parsing is enabled', async () => {
    await expect(
      parseSseResponse(
        new Response(
          [
            'event: verification',
            'data: {"event":"verification","run_id":"run_123","sequence":1,"node":"verification","verifier":"guardian","status":"flagged","summary":"bad linkage","provenance":[{"provenance_id":"prov_web_1","source_kind":"web","title":"Runway report","snippet":null,"locator":{"uri":"https://example.com/report"},"metadata":{}}],"issues":[{"severity":"warning","message":"Unknown evidence link.","evidence_id":"missing-evidence"}],"evidence":[{"record_id":"evidence_runway","kind":"metric","label":"Runway","summary":"Runway remains healthy.","value":{"months":7.5},"confidence":1,"provenance_ids":["prov_web_1"],"metadata":{"unit":"months"}}]}',
            '',
          ].join('\n'),
          {
            status: 200,
            headers: { 'Content-Type': 'text/event-stream' },
          }
        ),
        {
          throwOnValidationError: true,
        }
      )
    ).rejects.toThrow(/unknown evidence/i)
  })

  it('parses reasoning_delta events and delivers delta text to onReasoningDelta', async () => {
    const deltas: string[] = []
    const seenEvents: string[] = []

    await parseSseResponse(
      new Response(
        [
          'event: reasoning_delta',
          'data: {"event":"reasoning_delta","run_id":"run_123","sequence":1,"node":"synthesis","delta":"I need to check"}',
          '',
          'event: reasoning_delta',
          'data: {"event":"reasoning_delta","run_id":"run_123","sequence":2,"node":"synthesis","delta":" the ledger first."}',
          '',
          'event: run_failed',
          'data: {"event":"run_failed","run_id":"run_123","sequence":3,"node":"synthesis","error":{"code":"SYNTHESIS_FAILED","message":"No answer.","retryable":false,"details":{}}}',
          '',
        ].join('\n'),
        {
          status: 200,
          headers: { 'Content-Type': 'text/event-stream' },
        }
      ),
      {
        onReasoningDelta: (payload) => {
          deltas.push(payload.delta)
        },
        onEvent: (event) => {
          seenEvents.push(event.event)
        },
      }
    )

    expect(seenEvents).toEqual(['reasoning_delta', 'reasoning_delta', 'run_failed'])
    expect(deltas).toEqual(['I need to check', ' the ledger first.'])
  })

  it('parses reasoning events and delivers token count to onReasoning', async () => {
    let tokenCount = 0
    const seenEvents: string[] = []

    await parseSseResponse(
      new Response(
        [
          'event: reasoning',
          'data: {"event":"reasoning","run_id":"run_123","sequence":1,"node":"synthesis","reasoning_tokens":512}',
          '',
          'event: run_failed',
          'data: {"event":"run_failed","run_id":"run_123","sequence":2,"node":"synthesis","error":{"code":"SYNTHESIS_FAILED","message":"No answer.","retryable":false,"details":{}}}',
          '',
        ].join('\n'),
        {
          status: 200,
          headers: { 'Content-Type': 'text/event-stream' },
        }
      ),
      {
        onReasoning: (payload) => {
          tokenCount = payload.reasoning_tokens
        },
        onEvent: (event) => {
          seenEvents.push(event.event)
        },
      }
    )

    expect(seenEvents).toEqual(['reasoning', 'run_failed'])
    expect(tokenCount).toBe(512)
  })

  it('rejects reasoning_delta with missing delta field', async () => {
    const onValidationError = vi.fn()
    const seenEvents: string[] = []

    await parseSseResponse(
      new Response(
        [
          'event: reasoning_delta',
          'data: {"event":"reasoning_delta","run_id":"run_123","sequence":1,"node":"synthesis"}',
          '',
          'event: run_failed',
          'data: {"event":"run_failed","run_id":"run_123","sequence":2,"node":"synthesis","error":{"code":"SYNTHESIS_FAILED","message":"No answer.","retryable":false,"details":{}}}',
          '',
        ].join('\n'),
        {
          status: 200,
          headers: { 'Content-Type': 'text/event-stream' },
        }
      ),
      {
        onValidationError,
        onEvent: (event) => {
          seenEvents.push(event.event)
        },
      }
    )

    expect(onValidationError).toHaveBeenCalledOnce()
    expect(seenEvents).toEqual(['run_failed'])
  })

  it('propagates callback failures instead of swallowing them as parse errors', async () => {
    await expect(
      parseSseResponse(
        new Response(
          [
            'event: run_failed',
            'data: {"event":"run_failed","run_id":"run_123","sequence":8,"node":"synthesis","error":{"code":"SYNTHESIS_FAILED","message":"Boom","retryable":false,"details":{}}}',
            '',
          ].join('\n'),
          {
            status: 200,
            headers: { 'Content-Type': 'text/event-stream' },
          }
        ),
        {
          onRunFailed: () => {
            throw new Error('Boom')
          },
        }
      )
    ).rejects.toThrow('Boom')
  })
})
