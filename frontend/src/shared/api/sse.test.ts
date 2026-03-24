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
  it('parses multiple SSE frames including log and ref', async () => {
    const seenLogs: Array<{ agent: string; action: string }> = []
    const seenRefs: string[] = []

    await parseSseResponse(
      new Response(
        [
          'event: log',
          'data: {"type":"log","agent":"strategist","action":"Synthesizing response","elapsed_ms":12}',
          '',
          'event: ref',
          'data: {"fact_id":"fact_0001"}',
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
        onLog: (payload) => {
          seenLogs.push({ agent: payload.agent, action: payload.action })
        },
        onRef: (payload) => {
          seenRefs.push(payload.fact_id)
        },
      }
    )

    expect(seenLogs).toEqual([
      {
        agent: 'strategist',
        action: 'Synthesizing response',
      },
    ])
    expect(seenRefs).toEqual(['fact_0001'])
  })

  it('processes an unterminated final SSE frame at EOF without losing utf-8 text', async () => {
    const payloadText = 'tail €'
    const frame = `event: delta\ndata: {"text":"${payloadText}"}`
    const prefix = 'event: delta\ndata: {"text":"tail '
    const chunks = splitEncoded(frame, encoder.encode(prefix).length + 1)
    const seen: string[] = []

    await parseSseResponse(buildResponseFromChunks(chunks, 'text/event-stream'), {
      onDelta: (payload) => {
        seen.push(payload.text)
      },
    })

    expect(seen).toEqual([payloadText])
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
