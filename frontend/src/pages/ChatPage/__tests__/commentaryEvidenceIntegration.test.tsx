import { AttributedAnswerRenderer } from '@/components/widgets/AttributedAnswerRenderer'
import { parseRuntimeStreamEvent } from '@/shared/api/streaming'
import type { CanonicalChatNotification, ChatTurnWire } from '@/shared/api/ws'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, render } from '@testing-library/react'
import type { MaterializedToolEvidence } from '@vestry/runtime-contracts'
import { MemoryRouter } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { RunActivityTimeline } from '../RunActivityTimeline'
import { StreamingAgentMessage } from '../StreamingAgentMessage'
import { ChatTranscriptStore } from '../chatTranscriptStore'

vi.mock('@/hooks/useReportingCurrency', () => ({
  useReportingCurrency: () => ({ currency: 'HKD' }),
}))

const evidence: MaterializedToolEvidence[] = ['21,000 HKD', '17,000 HKD'].map((display, index) => ({
  model_ref: `v${index + 1}`,
  handle: {
    alias: `e_${String(index + 1).repeat(20)}`,
    evidence_id: `budget-${index + 1}`,
    display_value: display,
  },
  item: {
    evidence_id: `budget-${index + 1}`,
    origin_run_id: 'turn-1',
    origin_call_id: 'budget-read',
    tool_name: 'budget_read',
    source: 'ledger',
    kind: 'fact',
    label: index === 0 ? 'Budget total' : 'Category total',
    display_value: display,
    quantity: null,
    literal: null,
    source_revision: 'ledger-v1',
    locator: `budget.total.${index + 1}`,
    captured_at: null,
    confidence: 1,
    source_authority: 'current_run_live',
    presentations: [],
    source_span_ids: [`budget-${index + 1}:span:1`],
    metadata: {},
  },
}))

const renderAnswer = (markdown: string) =>
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        <AttributedAnswerRenderer
          source={{
            kind: 'preview',
            itemId: 'answer-1',
            revealOrigin: 'immediate',
            markdown,
            liveEvidence: evidence,
          }}
        />
      </MemoryRouter>
    </QueryClientProvider>
  )

afterEach(() => {
  cleanup()
  vi.useRealTimers()
})

describe('commentary and answer evidence parity', () => {
  it('renders a fact with its source label on both streaming surfaces', () => {
    const markdown = '[fact:v1]。'
    const commentary = render(
      <StreamingAgentMessage markdown={markdown} isStreaming={false} liveEvidence={evidence} />
    )
    expect(commentary.container.textContent).toBe('Budget total: 21,000 HKD。')
    expect(commentary.container.querySelector('[data-evidence-id="budget-1"]')).not.toBeNull()
    commentary.unmount()
    const answer = renderAnswer(markdown)
    expect(answer.container.textContent).toBe('Budget total: 21,000 HKD。')
    expect(answer.container.querySelector('[data-evidence-id="budget-1"]')).not.toBeNull()
  })

  it.each([true, false])('renders the same evidence in Markdown (streaming=%s)', (isStreaming) => {
    const markdown = [
      '## 预算 [value:v1]',
      '',
      '- 当前方案总额 **[value:v1]**，已核对 [cite:v1, v2]。',
      '',
      '| 类别 | 金额 |',
      '| --- | --- |',
      '| 分类额度 | [value:v2] |',
      '',
      '> 显式金额 [21,000 HKD](value:v1)。',
    ].join('\n')
    const commentary = render(
      <StreamingAgentMessage
        markdown={markdown}
        isStreaming={isStreaming}
        liveEvidence={evidence}
      />
    )
    const visible = commentary.container.textContent
    const values = [...commentary.container.querySelectorAll('[data-evidence-id]')].map((node) => [
      node.getAttribute('data-evidence-id'),
      node.textContent,
    ])
    expect(values).toEqual([
      ['budget-1', '21,000 HKD'],
      ['budget-1', '21,000 HKD'],
      ['budget-2', '17,000 HKD'],
      ['budget-1', '21,000 HKD'],
    ])
    expect(commentary.container.querySelectorAll('sup')).toHaveLength(1)
    expect(commentary.container.querySelector('sup')).toHaveTextContent('2')
    expect(commentary.container.textContent).not.toMatch(/\[(value|cite):/)
    commentary.unmount()

    const answer = renderAnswer(markdown)
    // Markdown renderers may retain different inter-block newline text nodes.
    expect(answer.container.textContent?.replace(/\n/g, '')).toBe(visible?.replace(/\n/g, ''))
    expect(
      [...answer.container.querySelectorAll('[data-evidence-id]')].map((node) => [
        node.getAttribute('data-evidence-id'),
        node.textContent,
      ])
    ).toEqual(values)
    expect(answer.container.querySelector('sup')).toHaveTextContent('2')
  })

  it('keeps authored values pending and hides unresolved reference-only markers on both surfaces', () => {
    const markdown =
      '金额 [99 HKD](value:v1)；缺失 [value:v99] [cite:v99]；保留 [7 HKD](value:v99)。'
    const commentary = render(
      <StreamingAgentMessage markdown={markdown} isStreaming={false} liveEvidence={evidence} />
    )
    const visible = commentary.container.textContent
    expect(visible).toContain('99 HKD')
    expect(visible).toContain('7 HKD')
    expect(visible).not.toContain('21,000 HKD')
    expect(visible).not.toContain('v99')
    expect(commentary.container.querySelector('[data-evidence-id="budget-1"]')).toHaveAttribute(
      'data-claim-status',
      'pending'
    )
    commentary.unmount()
    expect(renderAnswer(markdown).container.textContent).toBe(visible)
  })

  it('resolves a marker split across deltas and a late evidence frontier without losing the amount on completion', () => {
    vi.useFakeTimers()
    const { container, rerender } = render(<StreamingAgentMessage markdown="当前方案总额 [val" />)
    const update = (markdown: string, liveEvidence = evidence, isStreaming = true) => {
      rerender(
        <StreamingAgentMessage
          markdown={markdown}
          liveEvidence={liveEvidence}
          isStreaming={isStreaming}
        />
      )
      act(() => {
        vi.advanceTimersByTime(16)
      })
    }
    update('当前方案总额 [value:v', [])
    expect(container.textContent).toBe('当前方案总额')
    update('当前方案总额 [value:v1]。', [])
    expect(container.textContent).toBe('当前方案总额 。')
    update('当前方案总额 [value:v1]。')
    expect(container.textContent).toBe('当前方案总额 21,000 HKD。')
    expect(container.querySelector('sup')).toBeNull()
    update('当前方案总额 [value:v1]。', evidence, false)
    expect(container.textContent).toBe('当前方案总额 21,000 HKD。')
    expect(container.querySelector('[data-streaming-agent-message]')).toBeNull()
  })
})

const turnFrame = (completed: boolean): CanonicalChatNotification => {
  const turn: ChatTurnWire = {
    id: 'turn-1',
    items: [],
    itemsView: 'full',
    error: null,
    status: completed ? 'completed' : 'inProgress',
    startedAt: 1,
    completedAt: completed ? 2 : null,
    durationMs: completed ? 1000 : null,
  }
  return { type: completed ? 'turn/completed' : 'turn/started', threadId: 'thread-1', turn }
}

describe('commentary evidence history replay', () => {
  it('renders the same amounts and citations after canonical replay and replica restoration', () => {
    vi.useFakeTimers()
    const live = new ChatTranscriptStore()
    const replay = new ChatTranscriptStore()
    const replica = new ChatTranscriptStore()
    const markdown = '当前方案总额 [value:v1]，其中类别额度合计 [value:v2]。[cite:v1,v2]'
    replay.beginReplay('thread-1')
    for (const store of [live, replay]) {
      store.ingestCanonical('thread-1', turnFrame(false), 1)
      store.ingestSidecarEnvelope('thread-1', {
        globalSeq: 2,
        event: parseRuntimeStreamEvent({
          event: 'evidence_frontier_updated',
          run_id: 'turn-1',
          sequence: 1,
          frontier_version: 1,
          frontier_size: 2,
          cause_call_id: 'budget-read',
          added: evidence,
          proof_status: 'available',
          proof_attempts: 1,
          proof_error_type: null,
        }),
      })
      store.ingestCanonical(
        'thread-1',
        {
          type: 'item/started',
          threadId: 'thread-1',
          turnId: 'turn-1',
          startedAtMs: 3,
          item: { type: 'agentMessage', id: 'commentary-1', text: '', phase: 'commentary' },
        },
        3
      )
      store.ingestCanonical(
        'thread-1',
        {
          type: 'item/agentMessage/delta',
          threadId: 'thread-1',
          turnId: 'turn-1',
          itemId: 'commentary-1',
          delta: markdown,
        },
        4
      )
      store.ingestCanonical(
        'thread-1',
        {
          type: 'item/completed',
          threadId: 'thread-1',
          turnId: 'turn-1',
          completedAtMs: 5,
          item: {
            type: 'agentMessage',
            id: 'commentary-1',
            text: markdown,
            phase: 'commentary',
            status: 'completed',
          },
        },
        5
      )
      store.ingestCanonical('thread-1', turnFrame(true), 6)
    }
    replay.completeReplay('thread-1', 6)
    act(() => {
      vi.runAllTimers()
    })
    replica.importReplica('thread-1', replay.exportReplica('thread-1'))

    try {
      for (const store of [live, replay, replica]) {
        const message = store.getSnapshot('thread-1').messages[0]
        expect(message.liveEvidence).toHaveLength(2)
        expect(message.runTimeline).toEqual(live.getSnapshot('thread-1').messages[0].runTimeline)
        const { container, unmount } = render(
          <RunActivityTimeline
            messageScopeId={String(message.id)}
            items={message.runTimeline ?? []}
            liveEvidence={message.liveEvidence}
            renderItem={() => null}
          />
        )
        expect(container.textContent).toBe(
          '当前方案总额 21,000 HKD，其中类别额度合计 17,000 HKD。2'
        )
        expect(container.querySelectorAll('[data-evidence-id]')).toHaveLength(2)
        expect(container.querySelector('sup')).toHaveTextContent('2')
        unmount()
      }
    } finally {
      for (const store of [live, replay, replica]) store.clearAll()
    }
  })
})
