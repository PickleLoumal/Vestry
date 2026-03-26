import { describe, expect, it } from 'vitest'

import { parseSseResponse, parseStreamingResponse } from './streaming'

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
  it('parses multiple Responses-native SSE frames including reasoning, tools, approval, source, and ref', async () => {
    const seenEvents: string[] = []
    const seenRefs: string[] = []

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
      }
    )

    expect(seenEvents).toEqual(['thinking', 'tool_start', 'text', 'approval', 'source', 'ref'])
    expect(seenRefs).toEqual(['q_001'])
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

  it('processes an unterminated final NDJSON line at EOF without losing utf-8 text', async () => {
    const payloadText = 'tail €'
    const line = `{"type":"text_stream","content":"${payloadText}"}`
    const prefix = '{"type":"text_stream","content":"tail '
    const chunks = splitEncoded(line, encoder.encode(prefix).length + 1)
    const seen: string[] = []

    await parseStreamingResponse(buildResponseFromChunks(chunks, 'application/x-ndjson'), {
      onTextStream: (payload) => {
        seen.push(payload.content)
      },
    })

    expect(seen).toEqual([payloadText])
  })
})
