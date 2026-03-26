import { describe, expect, it } from 'vitest'

import { parseSseResponse } from './streaming'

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
  it('parses multiple Responses-native SSE frames including done without legacy fields', async () => {
    const seenEvents: string[] = []
    const seenRefs: string[] = []
    let donePayload: Record<string, unknown> | null = null

    await parseSseResponse(
      new Response(
        [
          'event: thinking',
          'data: {"reasoning_tokens":12}',
          '',
          'event: tool_start',
          'data: {"call_id":"call_1","tool_name":"quant_deep_scan","is_native":false}',
          '',
          'event: text',
          'data: {"text":"Runway is "}',
          '',
          'event: approval',
          'data: {"proposal_id":"prop_123","action_type":"create_transaction","summary":"Record hotel","details":{"currency":"HKD"},"impact":{"cash_delta":-88.2}}',
          '',
          'event: source',
          'data: {"url":"https://example.com/report","title":"Runway report","source_type":"web"}',
          '',
          'event: ref',
          'data: {"fact_id":"q_001"}',
          '',
          'event: done',
          'data: {"response_id":"resp_123","parts":[{"type":"text","text":"Runway is "},{"type":"ref","fact_id":"q_001"}],"facts":[{"id":"q_001","source":"quant","kind":"metric","label":"Runway","numeric_value":7.5,"display_value":"7.5 months","unit":"months","currency":null,"query_timestamp":"2026-03-23T00:00:00Z","tool_name":"quant_runway","api_endpoint":null,"field_path":null,"raw_fields":null,"url":null,"calculation_method":"cash / burn","confidence":1,"fact_scope":"user_financial","group":"runway","display_order":0}],"sources":[{"url":"https://example.com/report","title":"Runway report","source_type":"web"}],"approvals":[{"proposal_id":"prop_123","action_type":"create_transaction","summary":"Record hotel","details":{"currency":"HKD"},"impact":{"cash_delta":-88.2}}],"usage":{"input_tokens":12,"output_tokens":8,"reasoning_tokens":3},"duration_ms":250,"formulas":{},"formula_fact_ids":{}}',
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
        },
        onRef: (payload) => {
          seenRefs.push(payload.fact_id)
        },
        onDone: (payload) => {
          donePayload = payload as Record<string, unknown>
        },
      }
    )

    expect(seenEvents).toEqual(['thinking', 'tool_start', 'text', 'approval', 'source', 'ref', 'done'])
    expect(seenRefs).toEqual(['q_001'])
    expect(donePayload).toMatchObject({
      response_id: 'resp_123',
      duration_ms: 250,
    })
    expect(donePayload).not.toBeNull()
    expect(donePayload && 'stream_version' in donePayload).toBe(false)
    expect(donePayload && 'markdown_compat' in donePayload).toBe(false)
  })

  it('processes an unterminated final text SSE frame at EOF without losing utf-8 text', async () => {
    const payloadText = 'tail €'
    const frame = `event: text\ndata: {"text":"${payloadText}"}`
    const prefix = 'event: text\ndata: {"text":"tail '
    const chunks = splitEncoded(frame, encoder.encode(prefix).length + 1)
    const seenEvents: string[] = []

    await parseSseResponse(buildResponseFromChunks(chunks, 'text/event-stream'), {
      onEvent: (event) => {
        seenEvents.push((event as { event: string; data: { text?: string } }).data.text ?? '')
      },
    })

    expect(seenEvents).toEqual([payloadText])
  })
})
