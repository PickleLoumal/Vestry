import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, render } from '@testing-library/react'
import { createClientTextAnswer } from '@vestry/runtime-contracts'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AttributedAnswerRenderer } from '@/components/widgets/AttributedAnswerRenderer'
import { createRevealProjection } from '@/components/widgets/answerRevealProjection'
import type { CanonicalChatNotification, ChatTurnWire } from '@/shared/api/ws'
import { ChatTranscriptStore } from '../chatTranscriptStore'
import { mergeRunTimelineItems } from '../chatStreamUtils'
import { createMessageProjection } from '../chatMessageProjection'
import type { ChatMessage, RunTimelineItem } from '../types'

beforeEach(() =>
  vi.stubGlobal(
    'matchMedia',
    vi.fn((query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      addListener: vi.fn(),
      removeListener: vi.fn(),
      dispatchEvent: vi.fn(),
    }))
  )
)
afterEach(() => {
  cleanup()
  vi.useRealTimers()
})

const turn = (status: ChatTurnWire['status']): CanonicalChatNotification => ({
  type: status === 'inProgress' ? 'turn/started' : 'turn/completed',
  threadId: 'thread',
  turn: {
    id: 'turn',
    items: [],
    itemsView: 'full',
    error: null,
    status,
    startedAt: 1,
    completedAt: status === 'inProgress' ? null : 2,
    durationMs: status === 'inProgress' ? null : 1000,
  },
})
const start: CanonicalChatNotification[] = [
  turn('inProgress'),
  {
    type: 'item/started',
    threadId: 'thread',
    turnId: 'turn',
    startedAtMs: 1,
    item: {
      type: 'userMessage',
      id: 'user',
      clientId: null,
      content: [{ type: 'text', text: 'Question' }],
    },
  },
  {
    type: 'item/started',
    threadId: 'thread',
    turnId: 'turn',
    startedAtMs: 2,
    item: {
      type: 'agentMessage',
      id: 'answer',
      text: '',
      phase: 'final_answer',
    },
  },
]
const commentary = (index: number, text = `${index}`): RunTimelineItem => ({
  kind: 'commentary',
  itemId: `c${index}`,
  phase: 'commentary',
  text,
  completedAtMs: null,
})

describe('production transcript and render performance contracts', () => {
  it.each(['completed', 'interrupted', 'failed'] as const)(
    'keeps canonical live, replay and replica outcomes equivalent on %s',
    (status) => {
      vi.useFakeTimers()
      const live = new ChatTranscriptStore(),
        replay = new ChatTranscriptStore(),
        follower = new ChatTranscriptStore()
      live.reset('thread')
      const events = [...start]
      for (let index = 0; index < 180; index++)
        events.push({
          type: 'item/agentMessage/delta',
          threadId: 'thread',
          turnId: 'turn',
          itemId: 'answer',
          delta: `${index} `,
        })
      events.push(turn(status))
      const published = vi.fn()
      live.subscribeSession('thread', published)
      events.forEach((event, index) => {
        live.ingestCanonical('thread', event, index + 1)
        vi.advanceTimersByTime(1)
      })
      vi.runAllTimers()
      const snapshot = live.getSnapshot('thread')
      expect(snapshot).toMatchObject({
        isProcessing: false,
        activeRunId: null,
        lastRunOutcome: status,
      })
      expect(snapshot.messages.map((row) => row.role)).toEqual(['user', 'strategist'])
      expect(snapshot.messages[1].content).toBe(
        Array.from({ length: 180 }, (_, index) => `${index} `).join('')
      )
      expect(published.mock.calls.length).toBeLessThan(events.length / 2)
      replay.beginReplay('thread')
      events.forEach((event, index) => replay.ingestCanonical('thread', event, index + 1))
      replay.completeReplay('thread', events.length)
      expect(replay.getSnapshot('thread')).toEqual(snapshot)
      follower.importReplica('thread', live.exportReplica('thread'))
      expect(follower.getSnapshot('thread')).toEqual(snapshot)
      for (const store of [live, replay, follower]) store.clearAll()
    }
  )

  it('preserves positions, immutable inputs, removal and terminal work state during batch folding', () => {
    const original = Array.from({ length: 1000 }, (_, index) => commentary(index))
    let result = original
    const special = [
      { kind: 'thinking', itemId: 't', text: 'visible', completedAtMs: null },
      { kind: 'thinking', itemId: 't', text: '', completedAtMs: 2 },
      {
        kind: 'work_activity',
        itemId: 'analysis',
        activityKey: 'analysis',
        status: 'started',
        metadata: { a: 1 },
      },
      {
        kind: 'work_activity',
        itemId: 'analysis',
        activityKey: 'analysis',
        status: 'completed',
        metadata: { b: 2 },
      },
      { kind: 'context_compaction', itemId: 'compact', status: 'completed' },
      { kind: 'context_compaction', itemId: 'compact', status: 'started' },
    ] as RunTimelineItem[]
    for (let round = 0; round < 30; round++) {
      const batch = Array.from({ length: 33 }, (_, index) =>
        commentary((index * 53 + round) % 1000, `update${round}-${index}`)
      )
      result = mergeRunTimelineItems(result, [...batch, ...special])
      expect(result.slice(0, 1000).map((item) => ('itemId' in item ? item.itemId : ''))).toEqual(
        original.map((item) => ('itemId' in item ? item.itemId : ''))
      )
      for (const update of batch)
        expect(result.find((item) => 'itemId' in item && item.itemId === update.itemId)).toBe(
          update
        )
      expect(result.some((item) => item.kind === 'thinking')).toBe(false)
      expect(result.find((item) => item.kind === 'work_activity')).toMatchObject({
        status: 'completed',
        metadata: { a: 1, b: 2 },
      })
      expect(result.find((item) => item.kind === 'context_compaction')).toMatchObject({
        status: 'completed',
      })
    }
    expect(original[0]).toEqual(commentary(0))
    const duplicate = commentary(1)
    expect(
      mergeRunTimelineItems([commentary(1), duplicate, commentary(2)], [commentary(1, 'updated')])
    ).toEqual([commentary(1, 'updated'), duplicate, commentary(2)])
  })

  it('visits timeline keys once per batch instead of rescanning historical prefixes for each delta', () => {
    let reads = 0
    const items = Array.from({ length: 1000 }, (_, index) => ({
      ...commentary(index),
      get itemId() {
        reads++
        return `c${index}`
      },
    })) as RunTimelineItem[]
    const updates = Array.from({ length: 33 }, (_, index) => commentary(999, `after${index}`))
    const result = mergeRunTimelineItems(items, updates)
    expect(result[999]).toEqual(commentary(999, 'after32'))
    expect(result[0]).toBe(items[0])
    expect(reads).toBeLessThan(1500)
    // Negative control: the previous per-event findIndex shape visits 33,000 keys.
    reads = 0
    for (const update of updates)
      items.findIndex((item) => 'itemId' in item && item.itemId === update.itemId)
    expect(reads).toBe(33000)
  })

  it('reuses unchanged activity positions across frames without sharing edits between snapshots', () => {
    let oldKeyReads = 0
    const prefix = Array.from({ length: 500 }, (_, index) => ({
      ...commentary(index),
      get itemId() { oldKeyReads++; return `c${index}` },
    })) as RunTimelineItem[]
    const original = mergeRunTimelineItems([], prefix)
    let live = mergeRunTimelineItems(original, [commentary(500, 'first')])
    const replay = mergeRunTimelineItems(original, [commentary(501, 'another turn')])
    oldKeyReads = 0
    for (let index = 0; index < 50; index++) {
      live = mergeRunTimelineItems(live, [commentary(500, String(index))])
    }
    expect(oldKeyReads).toBe(0)
    expect(live.at(-1)).toEqual(commentary(500, '49'))
    const removed = mergeRunTimelineItems(live, [commentary(0, '')])
    const corrected = mergeRunTimelineItems(removed, [commentary(499, 'correction')])
    expect(corrected[498]).toEqual(commentary(499, 'correction'))
    expect(replay).toHaveLength(501)
    expect(replay[0]).toBe(prefix[0])
    expect(replay.at(-1)).toEqual(commentary(501, 'another turn'))
    expect(original).toHaveLength(500)
  })

  it('keeps derivations stable for text-only updates and invalidates actual dependencies', () => {
    const select = createMessageProjection(['id', 'role', 'toolPermissions'] as const)
    const message = {
      id: 1,
      role: 'strategist',
      content: 'one',
      toolPermissions: [],
    } as unknown as ChatMessage
    const first = select([message])
    expect(select([{ ...message, content: 'two' }])).toBe(first)
    expect(select([{ ...message, toolPermissions: [{}] } as ChatMessage])).not.toBe(first)
    expect(select([])).toEqual([])
    expect(select([message])).toEqual(first)
  })

  it('preserves clipping boundaries and zero-width nodes without repeatedly walking unseen suffixes', () => {
    type Block = { text: string; structural?: boolean }
    const blocks: Block[] = [
      { text: 'hello' },
      { text: '', structural: true },
      { text: 'world' },
      { text: '', structural: true },
    ]
    const clip = (block: Block, budget: { remaining: number }) => {
      const text = block.text.slice(0, budget.remaining)
      budget.remaining -= text.length
      return text || block.structural ? { ...block, text } : null
    }
    const optimized = createRevealProjection(blocks, clip)
    for (const cursor of [0, 1, 5, 6, 10, 100, 0, 7]) {
      const budget = { remaining: cursor }
      expect(optimized(cursor)).toEqual(blocks.map((block) => clip(block, budget)).filter(Boolean))
    }
    let visits = 0
    const many = createRevealProjection(
      Array.from({ length: 10000 }, () => 'x'.repeat(100)),
      (value, budget) => {
        visits++
        const result = value.slice(0, budget.remaining)
        budget.remaining -= result.length
        return result || null
      }
    )
    many(12)
    visits = 0
    expect(many(24)).toEqual(['x'.repeat(24)])
    expect(visits).toBe(1)
  })

  it('keeps one styled answer surface through preview, full canonical publication and remount', () => {
    vi.useFakeTimers()
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const text = 'Available cash is HKD 40,000. Keep six months liquid.'
    const answer = createClientTextAnswer({
      text,
      documentId: 'answer-doc',
      runId: 'turn',
      sessionId: 'thread',
    })
    const wrapper = ({ children }: { children: React.ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    )
    const ui = render(
      <AttributedAnswerRenderer
        source={{
          kind: 'preview',
          itemId: 'answer',
          revealOrigin: 'live',
          markdown: text,
          liveEvidence: [],
        }}
      />,
      { wrapper }
    )
    const surface = ui.container.querySelector('[data-answer-item="answer"]')!
    const classes = surface.className
    for (const ms of [16, 16, 32, 64, 128]) act(() => vi.advanceTimersByTime(ms))
    ui.rerender(
      <AttributedAnswerRenderer
        source={{ kind: 'canonical', itemId: 'answer', revealOrigin: 'live', ...answer }}
      />
    )
    act(() => vi.advanceTimersByTime(5000))
    expect(ui.container.querySelectorAll('[data-answer-item="answer"]')).toHaveLength(1)
    expect(ui.container.querySelector('[data-answer-item="answer"]')).toBe(surface)
    expect(surface).toHaveClass(...classes.split(' ').filter(Boolean))
    expect(surface).toHaveTextContent(text)
    ui.unmount()
    const remount = render(
      <AttributedAnswerRenderer
        source={{ kind: 'canonical', itemId: 'answer', revealOrigin: 'immediate', ...answer }}
      />,
      { wrapper }
    )
    expect(remount.container.querySelector('[data-answer-item="answer"]')).toHaveTextContent(text)
    client.clear()
  })
})
