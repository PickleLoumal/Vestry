import { createHash } from 'node:crypto'
import { readFileSync, writeFileSync } from 'node:fs'
import { performance } from 'node:perf_hooks'
import { ChatWsClient } from '@/shared/api/ws'
import { expect, it, vi } from 'vitest'
import { ChatTranscriptStore } from '../chatTranscriptStore'

// Opt-in private fixture: canonical wire records from the actual local DB.
// The conversation itself must never be checked into the repository.
const fixturePath = process.env.VESTRY_CHAT_HISTORY_FIXTURE

it.skipIf(!fixturePath)(
  'preserves the entire transcript through the real wire decoder',
  () => {
    vi.useFakeTimers()
    try {
      if (!fixturePath) throw new Error('Private history fixture is required')
      const dataset = JSON.parse(readFileSync(fixturePath, 'utf8'))
      const run = (frames: Array<{ seq: number }>) => {
        const store = new ChatTranscriptStore()
        let violations = 0
        const client = new ChatWsClient({
          onCanonicalNotification: (notification, seq) =>
            store.ingestCanonical(dataset.thread, notification, seq),
          onSidecarEnvelope: (envelope) => store.ingestSidecarEnvelope(dataset.thread, envelope),
          onProtocolViolation: (error, runId, seq) => {
            violations++
            store.reportProtocolViolation(dataset.thread, runId, error.message, seq)
          },
          onReplayComplete: (seq) => store.completeReplay(dataset.thread, seq),
        })
        store.beginReplay(dataset.thread)
        const start = performance.now()
        // Invoke the production inbound boundary without connecting a test socket.
        const receive = (value: unknown) =>
          (client as unknown as { handleMessage(data: string): void }).handleMessage(
            JSON.stringify(value)
          )
        for (const frame of frames) receive(frame)
        receive({ method: 'vestry/replay/completed', params: { seq: frames.at(-1)?.seq ?? 0 } })
        const elapsedMs = performance.now() - start
        const snapshot = store.getSnapshot(dataset.thread)
        const digest = createHash('sha256').update(JSON.stringify(snapshot)).digest('hex')
        store.clearAll()
        return { elapsedMs, digest, violations, messages: snapshot.messages.length }
      }
      const original = run(dataset.original)
      const compact = run(dataset.compact)
      const result = {
        originalMs: original.elapsedMs,
        compactMs: compact.elapsedMs,
        originalFrames: dataset.original.length,
        compactFrames: dataset.compact.length,
        messages: original.messages,
        equal: original.digest === compact.digest,
        originalViolations: original.violations,
        compactViolations: compact.violations,
      }
      if (process.env.VESTRY_CHAT_HISTORY_RESULT)
        writeFileSync(process.env.VESTRY_CHAT_HISTORY_RESULT, JSON.stringify(result, null, 2))
      expect(result.equal).toBe(true)
      expect(compact.violations).toBe(original.violations)
    } finally {
      vi.useRealTimers()
    }
  },
  120000
)
