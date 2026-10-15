import { readFileSync } from 'node:fs'
import { runInNewContext } from 'node:vm'
import { resolve } from 'node:path'
import ts from 'typescript'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router'
import { act, cleanup, render } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ChatTranscriptStore } from '../chatTranscriptStore'
import { mergeRunTimelineItems } from '../chatStreamUtils'
import { createMessageProjection } from '../chatMessageProjection'
import { createRevealProjection } from '@/components/widgets/answerRevealProjection'
import { AttributedAnswerRenderer } from '@/components/widgets/AttributedAnswerRenderer'
import type { AttributedAnswerSource } from '@/components/widgets/AttributedAnswerRenderer'
import type { ChatMessage, RunTimelineItem } from '../types'
import type { CanonicalChatNotification } from '@/shared/api/ws'
import { ChatTranscriptStore as BeforeStore } from '../../../../../artifacts/chat-pure-performance-20261012/reference/chatTranscriptStore'
import { mergeRunTimelineItems as beforeMerge } from '../../../../../artifacts/chat-pure-performance-20261012/reference/chatStreamUtils'
import { AttributedAnswerRenderer as BeforeRenderer } from '../../../../../artifacts/chat-pure-performance-20261012/reference/AttributedAnswerRenderer'
import { answer } from '../../../../../artifacts/chat-pure-performance-20261012/reference/answerFixture'
import { flow, canonicalTurn } from '../../../../../artifacts/chat-pure-performance-20261012/reference/streamFixture'

afterEach(() => { cleanup(); vi.useRealTimers() })
const plain = (value: unknown) => JSON.parse(JSON.stringify(value))
const observableCheckpoint = (value: unknown) => JSON.parse(JSON.stringify(value, (key, item) => {
  // Projector ownership/order indexes are additive recovery metadata. The
  // differential still compares every observable row, cursor and publication.
  if (['projectionVersion', 'materializationId', 'turnRows', 'detachedTurns', 'itemFirstSequence', 'timelineFirstSequence'].includes(key)) return undefined
  return item
}))

describe('pure performance: differential behavior against saved worktree', () => {
  it.each(['completed', 'interrupted', 'failed'] as const)('preserves every publication/time, checkpoint and replay on %s', (status) => {
    vi.useFakeTimers()
    vi.setSystemTime(1_800_000_000_000)
    const before = new BeforeStore()
    const after = new ChatTranscriptStore()
    const published = [[], []] as unknown[][]
    const stores = [before, after]
    for (const store of stores) { store.beginReplay('thread-1'); store.completeReplay('thread-1', 0) }
    stores.forEach((store, index) => store.subscribe(() => published[index].push({ at: Date.now(), state: plain(store.getSnapshot('thread-1')) })))
    let seq = 0
    const send = (event: CanonicalChatNotification) => {
      seq += 1
      for (const store of stores) store.ingestCanonical('thread-1', event, seq)
      expect(plain(after.getSnapshot('thread-1'))).toEqual(plain(before.getSnapshot('thread-1')))
    }
    flow().slice(0, 6).forEach(send)
    send({ type: 'item/started', threadId: 'thread-1', turnId: 'turn-1', startedAtMs: 2,
      item: { type: 'agentMessage', id: 'commentary-perf', phase: 'commentary', text: '', status: 'inProgress' } } as CanonicalChatNotification)
    for (let index = 0; index < 180; index += 1) {
      send({ type: 'item/agentMessage/delta', threadId: 'thread-1', turnId: 'turn-1', itemId: 'commentary-perf', delta: ` ${index}` } as CanonicalChatNotification)
      if (index % 9 === 0) send({ ...flow()[3], delta: ' reasoning' } as CanonicalChatNotification)
      if (index % 11 === 0) send({ ...flow()[5], delta: ' answer' } as CanonicalChatNotification)
      if (index % 17 === 0) {
        expect(observableCheckpoint(after.exportReplica('thread-1'))).toEqual(observableCheckpoint(before.exportReplica('thread-1')))
      }
      vi.advanceTimersByTime(index % 5)
    }
    send(canonicalTurn('turn/completed', status))
    vi.runAllTimers()
    expect(published[1]).toEqual(published[0])
    const follower = new ChatTranscriptStore()
    const beforeFollower = new BeforeStore()
    follower.importReplica('thread-1', after.exportReplica('thread-1'))
    beforeFollower.importReplica('thread-1', before.exportReplica('thread-1'))
    expect(plain(follower.getSnapshot('thread-1'))).toEqual(plain(beforeFollower.getSnapshot('thread-1')))
    expect(follower.getSnapshot('thread-1').messages).not.toHaveLength(0)
    beforeFollower.clearAll()
    for (const store of stores) store.clearAll()
    follower.clearAll()
  })

  it('preserves batch folding, removal, work matching, permissions and duplicate key semantics', () => {
    const item = (index: number): RunTimelineItem => ({ kind: 'commentary', itemId: `c${index}`, phase: 'commentary', text: `${index}`, completedAtMs: null })
    let before: RunTimelineItem[] = Array.from({ length: 1000 }, (_, i) => item(i))
    let after = before
    const special = [
      { kind: 'thinking', itemId: 't', text: 'visible', completedAtMs: null },
      { kind: 'thinking', itemId: 't', text: '', completedAtMs: 2 },
      { kind: 'work_activity', itemId: 'start', activityKey: 'analysis', status: 'started', metadata: { a: 1 } },
      { kind: 'work_activity', itemId: 'finish', activityKey: 'analysis', status: 'completed', metadata: { b: 2 } },
      { kind: 'context_compaction', itemId: 'compact', status: 'completed' },
      { kind: 'context_compaction', itemId: 'compact', status: 'started' },
    ] as RunTimelineItem[]
    for (let round = 0; round < 30; round += 1) {
      const batch = [...Array.from({ length: 33 }, (_, i) => ({ ...item((i * 53 + round) % 1000), text: `update${round}-${i}` })), ...special]
      before = beforeMerge(before, batch)
      after = mergeRunTimelineItems(after, batch)
      expect(after).toEqual(before)
    }
    const duplicates = [item(1), item(1), item(2)]
    expect(mergeRunTimelineItems(duplicates, [item(1)])).toEqual(beforeMerge(duplicates, [item(1)]))
    expect(duplicates[0].text).toBe('1')
  })

  it('reduces actual timeline key visits without changing the merged result', () => {
    const measure = (merge: typeof mergeRunTimelineItems) => {
      let reads = 0
      const items = Array.from({ length: 1000 }, (_, index) => ({
        kind: 'commentary', phase: 'commentary', text: 'before', completedAtMs: null,
        get itemId() { reads += 1; return `item-${index}` },
      })) as RunTimelineItem[]
      const updates = Array.from({ length: 33 }, (_, index) => ({
        kind: 'commentary', phase: 'commentary', itemId: 'item-999', text: `after${index}`, completedAtMs: null,
      })) as RunTimelineItem[]
      const result = merge(items, updates)
      return { reads, result }
    }
    const before = measure(beforeMerge)
    const after = measure(mergeRunTimelineItems)
    expect(after.result).toEqual(before.result)
    expect(after.reads).toBeLessThan(before.reads / 10)
    console.info('timeline-key-visits', JSON.stringify({ before: before.reads, after: after.reads }))
  })

  it('keeps derivations stable for text-only updates and invalidates actual dependencies', () => {
    const select = createMessageProjection(['id', 'role', 'toolPermissions'] as const)
    const message = { id: 1, role: 'strategist', content: 'one', toolPermissions: [] } as unknown as ChatMessage
    const first = select([message])
    expect(select([{ ...message, content: 'two' }])).toBe(first)
    const changed = select([{ ...message, toolPermissions: [{}] } as ChatMessage])
    expect(changed).not.toBe(first)
    expect(select([])).toEqual([])
    expect(select([message])).toEqual(first)
  })

  it('preserves every clipping cursor including zero-width nodes while avoiding repeated suffix walks', () => {
    const source = readFileSync(resolve('../artifacts/chat-pure-performance-20261012/baseline/frontend/src/components/widgets/AttributedAnswerRenderer.tsx'), 'utf8')
    const chunk = source.slice(source.indexOf('const takeVisible ='), source.indexOf('const initialRevealState ='))
    const context = { LIVE_EVIDENCE_MARKER: /\[(value|cite):([^\]\n]+)\]/gi, evidenceDisplayValue: (value: { display_value?: string } | undefined) => value?.display_value ?? '' }
    const clip = runInNewContext(ts.transpileModule(`${chunk}\nclipCanonicalBlocksWithBudget`, { compilerOptions: { target: ts.ScriptTarget.ES2022 } }).outputText, context)
    const blocks = [...answer.document.blocks,
      { type: 'paragraph', inlines: [{ type: 'hard_break' }, { type: 'evidence_value', evidence_id: 'empty' }] },
      { type: 'table', header: [{ inlines: [{ type: 'text', text: 'head' }] }], rows: [[{ inlines: [{ type: 'soft_break' }, { type: 'text', text: 'body' }] }]] },
    ]
    const evidence = new Map([['empty', { display_value: '' }]])
    const sizes = new Map([['cg_cash', 1]])
    const optimized = createRevealProjection(blocks, (block, budget) => clip([block], evidence, sizes, budget)[0] ?? null)
    for (const cursor of [...Array.from({ length: 200 }, (_, i) => i), 0, 1, 70, 13]) {
      expect(plain(optimized(cursor))).toEqual(plain(clip(blocks, evidence, sizes, { remaining: cursor })))
    }
    let visits = 0
    const many = createRevealProjection(Array.from({ length: 10000 }, () => 'x'.repeat(100)), (value, budget) => {
      visits += 1
      const result = value.slice(0, budget.remaining)
      budget.remaining -= result.length
      return result || null
    })
    many(12)
    visits = 0
    expect(many(24)).toEqual(['x'.repeat(24)])
    expect(visits).toBe(1)
  })

  it('preserves rendered structure and styles at the same reveal times and preview/canonical boundary', () => {
    const capture = (Renderer: typeof AttributedAnswerRenderer) => {
      vi.useFakeTimers()
      vi.setSystemTime(1_800_000_000_000)
      const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
      const wrapper = ({ children }: { children: React.ReactNode }) => <QueryClientProvider client={client}><MemoryRouter>{children}</MemoryRouter></QueryClientProvider>
      const preview = (markdown: string): AttributedAnswerSource => ({ kind: 'preview', itemId: 'same-answer', revealOrigin: 'live', markdown, liveEvidence: [] })
      const markdown = `## Cash runway\n\nAvailable cash is **HKD 40,000**.\n\n> - Keep six months liquid.\n\n| A | B |\n|---|---|\n| one | two |\n\n${'More text. '.repeat(40)}`
      const ui = render(<Renderer source={preview(markdown)} />, { wrapper })
      const snapshots: string[] = []
      const sample = () => snapshots.push(ui.container.innerHTML.replace(/«[^»]+»/g, 'ID').replace(/radix-[^" ]+/g, 'RADIX'))
      sample()
      for (const ms of [16, 16, 32, 64, 128]) { act(() => vi.advanceTimersByTime(ms)); sample() }
      ui.rerender(<Renderer source={preview(`${markdown}\n\nTail`)} />)
      act(() => vi.advanceTimersByTime(16)); sample()
      ui.rerender(<Renderer source={{ kind: 'canonical', itemId: 'same-answer', revealOrigin: 'live', ...answer }} />)
      sample()
      for (const ms of [16, 32, 128, 1000]) { act(() => vi.advanceTimersByTime(ms)); sample() }
      ui.unmount(); client.clear(); vi.clearAllTimers(); vi.useRealTimers()
      return snapshots
    }
    expect(capture(AttributedAnswerRenderer)).toEqual(capture(BeforeRenderer))
  })
})
