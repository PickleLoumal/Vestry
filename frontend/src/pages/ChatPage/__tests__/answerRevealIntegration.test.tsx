import { attributedAnswerFixture } from '@/test/attributedAnswerFixture'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen } from '@testing-library/react'
import type { AttributedAnswer, MaterializedToolEvidence } from '@vestry/runtime-contracts'
import { useSyncExternalStore } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { StructuredStrategistRow } from '../StructuredStrategistRow'
import { ChatTranscriptStore } from '../chatTranscriptStore'
import type { ChatMessage } from '../types'

vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => ({
    me: {
      id: 'reveal-user',
      timezone: 'Asia/Hong_Kong',
      capabilities: { financialMissions: false },
    },
  }),
}))
beforeEach(() => {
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
})

const SESSION_ID = 'reveal-batch-session'
const RUN_ID = 'reveal-batch-run'
const ANSWER_ITEM_ID = 'reveal-batch-answer'
const HASH = 'a'.repeat(64)

const formattedAnswer = (): AttributedAnswer => ({
  document: {
    schema_version: 2,
    document_id: 'formatted-document',
    revision: 1,
    visibility: 'user',
    blocks: [
      {
        type: 'heading',
        block_id: 'formatted-heading',
        level: 2,
        inlines: [
          { type: 'text', node_id: 'formatted-heading-text', text: 'Cash runway', marks: [] },
        ],
      },
      {
        type: 'paragraph',
        block_id: 'formatted-strong',
        inlines: [
          {
            type: 'text',
            node_id: 'formatted-strong-text',
            text: 'Strong position',
            marks: ['strong'],
          },
        ],
      },
      {
        type: 'list',
        block_id: 'formatted-list',
        ordered: false,
        start: null,
        items: [
          {
            item_id: 'formatted-list-item',
            blocks: [
              {
                type: 'paragraph',
                block_id: 'formatted-link-paragraph',
                inlines: [
                  {
                    type: 'link',
                    node_id: 'formatted-link',
                    href: 'https://example.com/market',
                    text: 'Market guide',
                    title: null,
                    marks: [],
                  },
                ],
              },
            ],
          },
        ],
      },
      {
        type: 'paragraph',
        block_id: 'formatted-value-paragraph',
        inlines: [
          { type: 'text', node_id: 'formatted-value-prefix', text: 'Available ', marks: [] },
          {
            type: 'evidence_value',
            node_id: 'formatted-value',
            mention_id: 'formatted-mention',
            evidence_id: 'formatted-evidence',
            claim_id: 'formatted-claim',
            edge_id: 'formatted-edge',
            marks: [],
          },
        ],
      },
    ],
    plain_text: 'Cash runway\nStrong position\nMarket guide\nAvailable HKD 40,000',
    digest: HASH,
  },
  attribution: {
    schema_version: 4,
    graph_id: 'formatted-graph',
    run_id: RUN_ID,
    session_id: SESSION_ID,
    document_id: 'formatted-document',
    revision: 1,
    sources: [
      {
        source_id: 'formatted-source',
        source_kind: 'ledger',
        title: 'Cash accounts',
        source_revision: 'ledger:1',
        captured_at: '2026-08-16T00:00:00Z',
        uri: '/accounts',
        content_hash: HASH,
        metadata: {},
      },
    ],
    evidence: [
      {
        evidence_id: 'formatted-evidence',
        origin_run_id: RUN_ID,
        origin_call_id: 'formatted-call',
        tool_name: 'ledger_accounts_read',
        source: 'ledger',
        kind: 'fact',
        label: 'Available cash',
        display_value: 'HKD 40,000',
        quantity: null,
        literal: null,
        source_revision: 'ledger:1',
        locator: 'accounts.cash',
        captured_at: '2026-08-16T00:00:00Z',
        confidence: 1,
        source_authority: 'current_run_live',
        presentations: [],
        source_span_ids: ['formatted-evidence-span'],
        metadata: {},
      },
    ],
    evidence_spans: [
      {
        kind: 'structured',
        span_id: 'formatted-evidence-span',
        source_id: 'formatted-source',
        source_revision: 'ledger:1',
        locator: 'accounts.cash',
        record_key: 'cash',
      },
    ],
    claims: [
      {
        claim_id: 'formatted-claim',
        ordinal: 0,
        claim_text: 'Available HKD 40,000',
        answer_span_id: 'formatted-answer-span',
        claim_type: 'numeric',
        verifiability: 'verifiable',
        entity_scope: null,
        temporal_scope: null,
        polarity: 'positive',
      },
    ],
    answer_spans: [
      {
        span_id: 'formatted-answer-span',
        claim_id: 'formatted-claim',
        start: {
          block_id: 'formatted-value-paragraph',
          container_id: 'formatted-value-paragraph',
          leaf_id: 'formatted-value-prefix',
          utf8_offset: 0,
          affinity: 'before',
        },
        end: {
          block_id: 'formatted-value-paragraph',
          container_id: 'formatted-value-paragraph',
          leaf_id: 'formatted-value',
          utf8_offset: 10,
          affinity: 'after',
        },
        quote: 'Available HKD 40,000',
        quote_hash: HASH,
      },
    ],
    sentence_spans: [],
    citation_groups: [],
    edges: [
      {
        edge_id: 'formatted-edge',
        claim_id: 'formatted-claim',
        relation: 'supports',
        support_mode: 'direct',
        bindings: [
          {
            evidence_id: 'formatted-evidence',
            value_mention_ids: ['formatted-mention'],
            evidence_span_ids: ['formatted-evidence-span'],
            role: 'premise',
            necessity: 'necessary',
          },
        ],
        formula_id: null,
        confidence: 1,
        evaluator: 'deterministic',
        explanation: null,
      },
    ],
    assessments: [
      {
        assessment_id: 'formatted-assessment',
        claim_id: 'formatted-claim',
        status: 'verified_direct',
        edge_ids: ['formatted-edge'],
        confidence: 1,
        reason_codes: [],
        authoritative: true,
      },
    ],
    formulas: [],
    issues: [],
    metrics: [],
    graph_hash: HASH,
  },
})

const completedTurn = {
  type: 'turn/completed' as const,
  threadId: SESSION_ID,
  turn: {
    id: RUN_ID,
    items: [],
    itemsView: 'notLoaded' as const,
    error: null,
    status: 'completed' as const,
    startedAt: 1,
    completedAt: 2,
    durationMs: 1_000,
  },
}

describe('live answer reveal integration', () => {
  afterEach(() => {
    vi.useRealTimers()
    vi.restoreAllMocks()
  })

  it('shows verification inside Working through the answer preview and completed replay', () => {
    const activity = {kind: 'work_activity', activityKey: 'checking_evidence', itemId: 'verify'} as const
    const msg: ChatMessage = {
      id: 1, role: 'strategist', content: 'Report preview', timestamp: '2026-12-05T00:00:00Z',
      isLoading: true, streamComplete: false, answerItemSequence: 4, latestWorkItemSequence: 2,
      runTimeline: [{...activity, status: 'started', metadata: {}}],
    }
    const client = new QueryClient()
    const view = (message: ChatMessage) => <QueryClientProvider client={client}>
      <StructuredStrategistRow msg={message} onToolPermissionDecision={vi.fn()} />
    </QueryClientProvider>
    const {container, rerender} = render(view(msg))
    const check = screen.getByText('Checking evidence').closest('[data-evidence-check]')!
    expect(check.closest('[data-work-phase]')).toHaveAttribute('data-work-phase', 'verifying')
    expect(check.closest('[inert]')).toBeNull()
    const receipt = {...activity, status: 'completed' as const, metadata: {checked_mention_count: 34, total_mention_count: 34}}
    rerender(view({...msg, runTimeline: [receipt]}))
    expect(check).toHaveTextContent('Checking evidence 34/34')
    expect(check).toHaveAttribute('data-evidence-check', 'started')
    const published = formattedAnswer()
    rerender(view({...msg, ...published, answerItemId: ANSWER_ITEM_ID, runTimeline: [receipt]}))
    expect(check).toHaveAttribute('data-evidence-check', 'completed')
    expect(container.querySelector('[data-answer-source]')).toHaveTextContent('Cash runway')
    rerender(view({...msg, ...published, answerItemId: ANSWER_ITEM_ID, streamComplete: true, isLoading: false, durationMs: 2000, runTimeline: [receipt]}))
    expect(container.querySelectorAll('[data-evidence-check]')).toHaveLength(1)
    expect(check.closest('[inert]')).not.toBeNull()
    fireEvent.click(screen.getByRole('button', {name: /^Worked for/}))
    expect(check.closest('[inert]')).toBeNull()
    expect(check.closest('[aria-label="Work timeline"]')).not.toBeNull()
    expect(check).toHaveTextContent('Evidence checked 34/34')
  })

  it.each([false, true])(
    'preserves the tool disclosure through repeated preview retractions (user opened: %s)',
    async (userOpened) => {
      vi.useFakeTimers()
      const store = new ChatTranscriptStore()
      store.ingestCanonical(
        SESSION_ID,
        {
          type: 'turn/started',
          threadId: SESSION_ID,
          turn: {
            ...completedTurn.turn,
            status: 'inProgress',
            startedAt: Math.floor(Date.now() / 1000) - 1,
            completedAt: null,
            durationMs: null,
          },
        },
        1
      )
      store.ingestCanonical(
        SESSION_ID,
        {
          type: 'item/started',
          threadId: SESSION_ID,
          turnId: RUN_ID,
          startedAtMs: 2,
          item: { type: 'reasoning', id: 'work', summary: [], content: [] },
        },
        2
      )
      store.ingestCanonical(
        SESSION_ID,
        {
          type: 'item/completed',
          threadId: SESSION_ID,
          turnId: RUN_ID,
          completedAtMs: 3,
          item: {
            type: 'reasoning',
            id: 'work',
            summary: ['Reviewing your question.'],
            content: [],
          },
        },
        3
      )
      const command = { type: 'commandExecution' as const, id: 'calculation', command: 'check totals', cwd: '/',
        status: 'completed' as const, durationMs: 10, exitCode: 0, aggregatedOutput: 'Balanced.' }
      store.ingestCanonical(SESSION_ID, {type:'item/completed', threadId:SESSION_ID, turnId:RUN_ID,
        completedAtMs:4, item:command}, 4)
      const getSnapshot = () => store.getSnapshot(SESSION_ID)
      const AnswerSurface = () => {
        const snapshot = useSyncExternalStore(store.subscribe, getSnapshot, getSnapshot)
        const message = snapshot.messages.find((candidate) => candidate.role === 'strategist')
        return message ? (
          <StructuredStrategistRow msg={message} onToolPermissionDecision={vi.fn()} />
        ) : null
      }
      const { container } = render(
        <QueryClientProvider client={new QueryClient()}>
          <AnswerSurface />
        </QueryClientProvider>
      )
      await act(async () => vi.advanceTimersByTime(100))
      const toolButton = container.querySelector<HTMLButtonElement>('[data-run-timeline-item="tool"] button')!
      if (userOpened) fireEvent.click(toolButton)

      for (let attempt = 0; attempt < 2; attempt += 1) {
        const itemId = `draft-${attempt}`
        const seq = 5 + attempt * 3
        act(() => {
          store.ingestCanonical(
            SESSION_ID,
            {
              type: 'item/started',
              threadId: SESSION_ID,
              turnId: RUN_ID,
              startedAtMs: seq,
              item: { type: 'agentMessage', id: itemId, text: '', phase: 'final_answer' },
            },
            seq
          )
          store.ingestCanonical(
            SESSION_ID,
            {
              type: 'item/agentMessage/delta',
              threadId: SESSION_ID,
              turnId: RUN_ID,
              itemId,
              delta: 'A provisional calculation that needs revision.',
            },
            seq + 1
          )
        })
        await act(async () => vi.advanceTimersByTime(100))
        const answeringPanel = container.querySelector('[data-thinking-panel]')
        expect(answeringPanel).toHaveAttribute('data-work-phase', 'answering')
        const outer = screen.getByRole('button', { name: /^Worked for/ })
        if (attempt === 0 && userOpened) fireEvent.click(outer)
        expect(outer).toHaveAttribute('aria-expanded', String(userOpened))
        expect(store.getSnapshot(SESSION_ID).messages[0]?.document).toBeNull()
        act(() =>
          store.ingestCanonical(
            SESSION_ID,
            {
              type: 'item/completed',
              threadId: SESSION_ID,
              turnId: RUN_ID,
              completedAtMs: seq + 2,
              item: {
                type: 'agentMessage',
                id: itemId,
                text: 'A provisional calculation that needs revision.',
                phase: 'final_answer',
                status: 'retracted',
              },
            },
            seq + 2
          )
        )
        await act(async () => vi.advanceTimersByTime(100))

        expect(store.getSnapshot(SESSION_ID).messages[0]).toMatchObject({
          content: '',
          isLoading: true,
          streamComplete: false,
        })
        expect(container.querySelector('[data-thinking-summary]')).toBeNull()
        expect(answeringPanel).toHaveAttribute('data-work-phase', 'working')
        expect(container.querySelector('[data-run-timeline-item="tool"] button')).toBe(toolButton)
        expect(toolButton).toHaveAttribute('aria-expanded', String(userOpened))
        const detail = document.getElementById(toolButton.getAttribute('aria-controls')!)
        if (userOpened) expect(detail).toBeVisible()
        else expect(detail).toBeNull()
        expect(
          container.querySelector('[aria-label="Work timeline"]')?.closest('.vcw-disclosure')
        ).toHaveAttribute('aria-hidden', 'false')
      }
      const answer = attributedAnswerFixture('Verified calculation', {
        runId: RUN_ID,
        sessionId: SESSION_ID,
      })
      act(() =>
        store.ingestSidecarEnvelope(SESSION_ID, {
          globalSeq: 11,
          event: {
            event: 'answer_document',
            run_id: RUN_ID,
            sequence: 1,
            node: null,
            document: answer.document,
            attribution: answer.attribution,
            final_response_identity: {
              response_id: 'verified-response',
              item_id: ANSWER_ITEM_ID,
              output_index: 0,
              provider_turn: 2,
              phase: 'final_answer',
            },
          },
        })
      )
      await act(async () => vi.advanceTimersByTime(100))
      const completedWork = screen.getByRole('button', { name: /^Worked for/ })
      expect(completedWork).toHaveAttribute('aria-expanded', String(userOpened))
      expect(container.querySelector('[data-answer-item]')?.textContent?.length).toBeGreaterThan(0)
      if (!userOpened) fireEvent.click(completedWork)
      expect(container.querySelector('[data-run-timeline-item="tool"] button')).toBe(toolButton)
      expect(toolButton).toHaveAttribute('aria-expanded', String(userOpened))
      if (!userOpened) fireEvent.click(toolButton)
      expect(screen.queryByText('Reviewing your question.')).toBeNull()
      expect(screen.queryByText('Thought')).toBeNull()
    }
  )

  it('uses original item order for an answer, subsequent work and an interrupted replay', async () => {
    vi.useFakeTimers()
    const store = new ChatTranscriptStore()
    const frames: Parameters<ChatTranscriptStore['ingestCanonical']>[1][] = []
    const emit = (item: (typeof frames)[number]) => {
      frames.push(item)
      act(() => store.ingestCanonical(SESSION_ID, item, frames.length))
    }
    const itemEvent = { threadId: SESSION_ID, turnId: RUN_ID }
    const getSnapshot = () => store.getSnapshot(SESSION_ID)
    const Row = () => {
      const snapshot = useSyncExternalStore(store.subscribe, getSnapshot, getSnapshot)
      const msg = snapshot.messages.find((row) => row.role === 'strategist')
      return msg ? <StructuredStrategistRow msg={msg} onToolPermissionDecision={vi.fn()} /> : null
    }
    const { container } = render(
      <QueryClientProvider client={new QueryClient()}>
        <Row />
      </QueryClientProvider>
    )
    const tick = () => act(async () => vi.advanceTimersByTime(64))
    const phase = () =>
      container.querySelector('[data-thinking-panel]')?.getAttribute('data-work-phase')
    const start = (id: string, text: string, phase: 'final_answer' | null) =>
      emit({
        ...itemEvent,
        type: 'item/started',
        startedAtMs: frames.length,
        item: { type: 'agentMessage', id, text, phase },
      })
    const delta = (itemId: string, text: string) =>
      emit({ ...itemEvent, type: 'item/agentMessage/delta', itemId, delta: text })
    const reason = { type: 'reasoning' as const, id: 'first-thought', content: [], summary: [] }
    emit({
      type: 'turn/started',
      threadId: SESSION_ID,
      turn: { ...completedTurn.turn, status: 'inProgress', completedAt: null, durationMs: null },
    })
    emit({ ...itemEvent, type: 'item/started', startedAtMs: 1, item: reason })
    start('unresolved', 'Draft without a phase', null)
    await tick()
    expect(phase()).toBe('working')
    start('final', ' ', 'final_answer')
    await tick()
    expect(phase()).toBe('working')
    delta('final', 'Three rows matched.')
    await tick()
    expect(getSnapshot().messages[0]?.answerItemSequence).toBe(4)
    // This completing snapshot belongs to the earlier reasoning window.
    emit({
      ...itemEvent,
      type: 'item/completed',
      completedAtMs: 5,
      item: { ...reason, summary: ['Checking totals.'] },
    })
    await tick()
    expect(phase()).toBeUndefined()
    expect(container).toHaveTextContent('Three rows matched.')
    expect(getSnapshot().messages[0]?.latestWorkItemSequence).toBe(2)
    const call = {
      type: 'dynamicToolCall' as const,
      id: 'second-query',
      callId: 'second-query',
      namespace: null,
      tool: 'vql_query',
      arguments: { query: { domain: 'account' } },
      status: 'inProgress' as const,
      success: null,
      output: null,
      contentItems: null,
      durationMs: null,
    }
    emit({ ...itemEvent, type: 'item/started', startedAtMs: 6, item: call })
    delta('final', ' More text from the same candidate.')
    await tick()
    expect(phase()).toBe('working')
    expect(getSnapshot().messages[0]?.latestWorkItemSequence).toBe(7)
    expect(getSnapshot().messages[0]?.document).toBeNull()
    emit({ ...completedTurn, turn: { ...completedTurn.turn, status: 'interrupted' } })
    await tick()
    expect(phase()).toBe('interrupted')
    expect(screen.queryByRole('button', { name: /^Worked for/ })).toBeNull()
    expect(screen.getByRole('region', { name: 'Work timeline' }).closest('.vcw-disclosure')).toHaveAttribute(
      'aria-hidden',
      'false'
    )
    expect(getSnapshot().messages[0]?.runTimeline?.map((item) => item.kind)).toEqual([
      'tool',
    ])
    const fresh = new ChatTranscriptStore()
    fresh.beginReplay(SESSION_ID)
    frames.forEach((frame, index) => fresh.ingestCanonical(SESSION_ID, frame, index + 1))
    fresh.completeReplay(SESSION_ID, frames.length)
    expect(fresh.getSnapshot(SESSION_ID).messages[0]).toMatchObject({
      turnOutcome: 'interrupted',
      answerItemSequence: 4,
      latestWorkItemSequence: 7,
    })
  })

  it.each(['permission', 'ask_question'] as const)(
    'keeps a pending %s accessible when a later answer is shown',
    (kind) => {
      const client = new QueryClient()
      const base: ChatMessage = {
        id: 1,
        role: 'strategist',
        content: 'Initial result',
        timestamp: '2026-09-17T01:07:19Z',
        isLoading: true,
        streamComplete: false,
        thinkingStartTime: Date.now() - 2_000,
        answerItemId: 'result',
        answerItemSequence: 8,
        latestWorkItemSequence: 2,
        runTimeline: [
          { kind: 'context_compaction', itemId: 'compaction', status: 'completed', source: 'automatic' },
        ],
      }
      const surface = (msg: ChatMessage) => (
        <QueryClientProvider client={client}>
          <StructuredStrategistRow msg={msg} onToolPermissionDecision={vi.fn()} />
        </QueryClientProvider>
      )
      const { rerender } = render(surface(base))
      const header = screen.getByRole('button', { name: 'Work details' })
      fireEvent.click(header)
      fireEvent.click(header)
      expect(header).toHaveAttribute('aria-expanded', 'false')
      const permission = {
        callId: 'decision',
        toolName: kind === 'permission' ? 'ledger_write' : 'ask_user_question',
        reason: 'Confirm the account.',
        arguments: {},
        status: 'pending' as const,
        decision: 'ask' as const,
      }
      rerender(surface({
        ...base,
        toolPermissions: [permission],
        runTimeline: [...base.runTimeline!, { kind, callId: permission.callId, permission }],
      }))
      expect(header).not.toBeInTheDocument()
      const work = screen.getByRole('region', { name: 'Work timeline' })
      expect(work.closest('.vcw-disclosure')).toHaveAttribute('aria-hidden', 'false')
      expect(work).toHaveTextContent(kind === 'permission' ? /ledger write/i : /question/i)
    }
  )

  it('returns to work as soon as a later user instruction is accepted', async () => {
    vi.useFakeTimers()
    const store = new ChatTranscriptStore()
    const client = new QueryClient()
    store.startLocalTurn(SESSION_ID, { requestId: 'first-user', query: 'Compare accounts.' })
    let sequence = 0
    const emit = (frame: Parameters<ChatTranscriptStore['ingestCanonical']>[1]) =>
      store.ingestCanonical(SESSION_ID, frame, ++sequence)
    const ids = { threadId: SESSION_ID, turnId: RUN_ID }
    const thought = { type: 'reasoning' as const, id: 'early-thought', summary: [], content: [] }
    emit({
      type: 'turn/started',
      threadId: SESSION_ID,
      turn: { ...completedTurn.turn, status: 'inProgress', completedAt: null, durationMs: null },
    })
    emit({ ...ids, type: 'item/started', startedAtMs: 2, item: thought })
    emit({
      ...ids,
      type: 'item/started',
      startedAtMs: 3,
      item: { type: 'agentMessage', id: 'comment', phase: 'commentary', text: 'Comparing accounts.' },
    })
    emit({
      ...ids,
      type: 'item/started',
      startedAtMs: 4,
      item: { type: 'agentMessage', id: 'draft', phase: 'final_answer', text: 'Found two accounts.' },
    })
    await act(async () => vi.advanceTimersByTime(64))
    const message = () => store.getSnapshot(SESSION_ID).messages.find((row) => row.role === 'strategist')!
    const surface = () => (
      <QueryClientProvider client={client}>
        <StructuredStrategistRow msg={message()} onToolPermissionDecision={vi.fn()} />
      </QueryClientProvider>
    )
    const { container, rerender } = render(surface())
    const phase = () => container.querySelector('[data-thinking-panel]')?.getAttribute('data-work-phase')
    expect(phase()).toBe('answering')
    emit({
      ...ids,
      type: 'item/started',
      startedAtMs: 5,
      item: {
        type: 'userMessage',
        id: 'steer',
        clientId: 'second-user',
        content: [{ type: 'text', text: 'Only compare savings accounts.' }],
      },
    })
    rerender(surface())
    expect(phase()).toBe('working')
    expect(screen.getByText('Only compare savings accounts.')).toBeVisible()
    emit({
      ...ids,
      type: 'item/completed',
      completedAtMs: 6,
      item: { ...thought, summary: ['Checking account types.'] },
    })
    emit({ ...ids, type: 'item/agentMessage/delta', itemId: 'draft', delta: ' More from the same draft.' })
    await act(async () => vi.advanceTimersByTime(64))
    rerender(surface())
    expect(phase()).toBe('working')
    expect(message().latestWorkItemSequence).toBe(5)
    expect(message().runTimeline?.map(item => item.kind)).toEqual([
      'commentary',
      'steering_user_message',
    ])
  })

  it('keeps the mounted reveal cursor from provisional deltas through canonical seal', async () => {
    vi.useFakeTimers()
    const store = new ChatTranscriptStore()
    const text = 'Already streaming before the provider has finished. '.repeat(30)
    const answer = attributedAnswerFixture(text, { runId: RUN_ID, sessionId: SESSION_ID })
    store.ingestCanonical(
      SESSION_ID,
      {
        type: 'turn/started',
        threadId: SESSION_ID,
        turn: { ...completedTurn.turn, status: 'inProgress', completedAt: null, durationMs: null },
      },
      1
    )
    const getSnapshot = () => store.getSnapshot(SESSION_ID)
    const Surface = () => {
      const snapshot = useSyncExternalStore(store.subscribe, getSnapshot, getSnapshot)
      const message = snapshot.messages.find((candidate) => candidate.role === 'strategist')
      return message ? (
        <StructuredStrategistRow msg={message} onToolPermissionDecision={vi.fn()} />
      ) : null
    }
    const { container } = render(
      <QueryClientProvider client={new QueryClient()}>
        <Surface />
      </QueryClientProvider>
    )
    act(() => {
      store.ingestCanonical(
        SESSION_ID,
        {
          type: 'item/started',
          threadId: SESSION_ID,
          turnId: RUN_ID,
          startedAtMs: 2,
          item: { type: 'agentMessage', id: ANSWER_ITEM_ID, text: '', phase: null },
        },
        2
      )
      store.ingestCanonical(
        SESSION_ID,
        {
          type: 'item/agentMessage/delta',
          threadId: SESSION_ID,
          turnId: RUN_ID,
          itemId: ANSWER_ITEM_ID,
          delta: text.slice(0, 80),
        },
        3
      )
    })
    await act(async () => vi.advanceTimersByTime(100))
    const article = container.querySelector(`article[data-answer-item="${ANSWER_ITEM_ID}"]`)
    expect(article).toHaveAttribute('data-answer-source', 'preview')
    expect(article?.textContent?.length).toBeGreaterThan(0)
    const before = article?.textContent ?? ''
    act(() => {
      store.ingestCanonical(
        SESSION_ID,
        {
          type: 'item/agentMessage/delta',
          threadId: SESSION_ID,
          turnId: RUN_ID,
          itemId: ANSWER_ITEM_ID,
          delta: text.slice(80),
        },
        4
      )
      store.ingestCanonical(
        SESSION_ID,
        {
          type: 'item/completed',
          threadId: SESSION_ID,
          turnId: RUN_ID,
          completedAtMs: 5,
          item: { type: 'agentMessage', id: ANSWER_ITEM_ID, text, phase: 'final_answer' },
        },
        5
      )
      store.ingestSidecarEnvelope(SESSION_ID, {
        globalSeq: 6,
        event: {
          event: 'answer_document',
          run_id: RUN_ID,
          sequence: 1,
          node: null,
          document: answer.document,
          attribution: answer.attribution,
          final_response_identity: {
            response_id: null,
            item_id: ANSWER_ITEM_ID,
            output_index: 0,
            provider_turn: 0,
            phase: 'final_answer',
          },
        },
      })
      store.ingestCanonical(SESSION_ID, completedTurn, 7)
    })
    expect(container.querySelector(`article[data-answer-item="${ANSWER_ITEM_ID}"]`)).toBe(article)
    expect(article).toHaveAttribute('data-answer-source', 'canonical')
    expect(article?.textContent).toContain(before)
    expect(article?.textContent?.length).toBeLessThan(text.length)
    await act(async () => vi.advanceTimersByTime(20_000))
    expect(article?.textContent).toBe(text)
    store.clearAll()
  })

  it('paints fast preview deltas while preserving the work panel through canonical publication', async () => {
    vi.useFakeTimers()
    const client = new QueryClient()
    const message: ChatMessage = {
      id: 1,
      role: 'strategist',
      content: '',
      timestamp: '2026-09-17T01:07:19Z',
      isLoading: true,
      streamComplete: false,
      thinkingStartTime: Date.now() - 83_000,
      runTimeline: [
        {
          kind: 'commentary',
          itemId: 'work',
          phase: 'commentary',
          completedAtMs: 1,
          text: 'Reviewing your question.',
        },
      ],
    }
    const surface = (msg: ChatMessage) => (
      <QueryClientProvider client={client}>
        <StructuredStrategistRow msg={msg} onToolPermissionDecision={vi.fn()} />
      </QueryClientProvider>
    )
    const { container, rerender } = render(surface(message))
    const work = screen.getByRole('region', { name: 'Work timeline' })
    expect(work).toHaveTextContent('Reviewing your question.')
    expect(screen.queryByRole('button', { name: /^Working/ })).not.toBeInTheDocument()

    for (let tick = 1; tick <= 125; tick += 1) {
      rerender(
        surface({
          ...message,
          answerItemId: ANSWER_ITEM_ID,
          answerRevealOrigin: 'live',
          content: 'The answer is ready. '.repeat(tick),
        })
      )
      await act(async () => vi.advanceTimersByTime(8))
      if (tick === 4) {
        expect(container.querySelector('[data-answer-item]')?.textContent?.length).toBeGreaterThan(
          0
        )
      }
    }

    expect(container.querySelector('[aria-label="Work timeline"]')).toBe(work)
    expect(container.querySelector('[data-answer-item]')?.textContent?.length).toBeGreaterThan(0)
    const answer = attributedAnswerFixture('The answer is ready. '.repeat(125))
    rerender(surface({ ...message, answerItemId: ANSWER_ITEM_ID, ...answer }))
    const history = screen.getByRole('button', { name: /^Worked for/ })
    expect(history).toHaveAttribute('aria-expanded', 'false')
    fireEvent.click(history)
    expect(screen.getByRole('region', { name: 'Work timeline' })).toBe(work)
  })

  it('paints a completed live answer in place after remount', async () => {
    vi.useFakeTimers()
    const store = new ChatTranscriptStore()
    const answer = formattedAnswer()

    store.ingestCanonical(
      SESSION_ID,
      {
        type: 'turn/started',
        threadId: SESSION_ID,
        turn: { ...completedTurn.turn, status: 'inProgress', completedAt: null, durationMs: null },
      },
      1
    )

    const getSnapshot = () => store.getSnapshot(SESSION_ID)
    const AnswerSurface = () => {
      const snapshot = useSyncExternalStore(store.subscribe, getSnapshot, getSnapshot)
      const message = snapshot.messages.find((candidate) => candidate.role === 'strategist')
      return message ? (
        <StructuredStrategistRow msg={message} onToolPermissionDecision={vi.fn()} />
      ) : null
    }
    const first = render(
      <QueryClientProvider client={new QueryClient()}>
        <AnswerSurface />
      </QueryClientProvider>
    )

    act(() => {
      store.ingestSidecarEnvelope(SESSION_ID, {
        globalSeq: 2,
        event: {
          event: 'answer_document',
          run_id: RUN_ID,
          sequence: 1,
          node: null,
          document: answer.document,
          attribution: answer.attribution,
          final_response_identity: {
            response_id: 'response-reveal-remount',
            item_id: ANSWER_ITEM_ID,
            output_index: 0,
            provider_turn: 0,
            phase: 'final_answer',
          },
        },
      })
      store.ingestCanonical(SESSION_ID, completedTurn, 3)
    })
    expect(store.getSnapshot(SESSION_ID).messages[0]).toMatchObject({
      answerItemId: ANSWER_ITEM_ID,
      answerRevealOrigin: 'immediate',
      streamComplete: true,
    })

    first.unmount()
    const remounted = render(
      <QueryClientProvider client={new QueryClient()}>
        <AnswerSurface />
      </QueryClientProvider>
    )
    const article = remounted.container.querySelector(
      `article[data-answer-item="${ANSWER_ITEM_ID}"]`
    )
    expect(article).toHaveAttribute('data-answer-source', 'canonical')
    expect(article).toHaveTextContent('Cash runway')
    expect(article).toHaveTextContent('Strong position')
    expect(article).toHaveTextContent('HKD 40,000')
  })

  it('does not paint a whole canonical answer when answer_document and terminal batch together', async () => {
    vi.useFakeTimers()
    const now = vi.spyOn(performance, 'now').mockReturnValue(0)
    const store = new ChatTranscriptStore()
    const answerText =
      'The live canonical answer is intentionally long enough to prove that the first visual frame is cursor-driven rather than painted as one complete block.'
    const answer = attributedAnswerFixture(answerText, {
      runId: RUN_ID,
      sessionId: SESSION_ID,
    })

    store.ingestCanonical(
      SESSION_ID,
      {
        type: 'turn/started',
        threadId: SESSION_ID,
        turn: { ...completedTurn.turn, status: 'inProgress', completedAt: null, durationMs: null },
      },
      1
    )

    const getSnapshot = () => store.getSnapshot(SESSION_ID)
    const AnswerSurface = () => {
      const snapshot = useSyncExternalStore(store.subscribe, getSnapshot, getSnapshot)
      const message = snapshot.messages.find((candidate) => candidate.role === 'strategist')
      return message ? (
        <StructuredStrategistRow msg={message} onToolPermissionDecision={vi.fn()} />
      ) : null
    }
    const { container } = render(
      <QueryClientProvider client={new QueryClient()}>
        <AnswerSurface />
      </QueryClientProvider>
    )

    act(() => {
      store.ingestSidecarEnvelope(SESSION_ID, {
        globalSeq: 2,
        event: {
          event: 'answer_document',
          run_id: RUN_ID,
          sequence: 1,
          node: null,
          document: answer.document,
          attribution: answer.attribution,
          final_response_identity: {
            response_id: 'response-reveal-batch',
            item_id: ANSWER_ITEM_ID,
            output_index: 0,
            provider_turn: 0,
            phase: 'final_answer',
          },
        },
      })
      store.ingestCanonical(SESSION_ID, completedTurn, 3)
    })

    const article = container.querySelector('article[data-answer-item="reveal-batch-answer"]')
    expect(store.getSnapshot(SESSION_ID).messages[0]).toMatchObject({
      answerItemId: ANSWER_ITEM_ID,
      answerRevealOrigin: 'immediate',
      isLoading: false,
      streamComplete: true,
    })
    expect(article).toHaveAttribute('data-answer-source', 'canonical')
    expect(article?.textContent).toBe(answerText.slice(0, 12))
    expect(article).not.toHaveTextContent(answerText)

    await act(async () => {
      vi.advanceTimersByTime(16)
    })
    expect(article?.textContent?.length).toBeGreaterThan(0)
    expect(article).not.toHaveTextContent(answerText)

    // A foreground long task delays the callback. It is not a hidden window,
    // and must advance by the same frame budget rather than expose the tail.
    const beforeDelayedFrame = article?.textContent?.length ?? 0
    now.mockReturnValue(1_000)
    await act(async () => vi.advanceTimersByTime(16))
    expect(article?.textContent?.length).toBeGreaterThan(beforeDelayedFrame)
    expect((article?.textContent?.length ?? 0) - beforeDelayedFrame).toBeLessThanOrEqual(48)
    expect(article).not.toHaveTextContent(answerText)
    await act(async () => vi.advanceTimersByTime(2_000))
    expect(article).toHaveTextContent(answerText)
  })

  it('keeps one visible surface through Markdown delta, plain completion, typed answer, and terminal', async () => {
    vi.useFakeTimers()
    const store = new ChatTranscriptStore()
    const answer = formattedAnswer()
    const markdown = [
      '## Cash runway',
      '',
      '**Strong position**',
      '',
      '- [Market guide](https://example.com/market)',
      '',
      'Available [HKD 40,000](value:v1)',
    ].join('\n')
    const liveEvidence: MaterializedToolEvidence = {
      model_ref: 'v1',
      handle: {
        alias: `e_${'c'.repeat(20)}`,
        evidence_id: 'formatted-evidence',
        display_value: 'HKD 40,000',
      },
      item: answer.attribution.evidence[0],
    }

    store.ingestCanonical(
      SESSION_ID,
      {
        type: 'turn/started',
        threadId: SESSION_ID,
        turn: { ...completedTurn.turn, status: 'inProgress', completedAt: null, durationMs: null },
      },
      1
    )
    store.ingestCanonical(
      SESSION_ID,
      {
        type: 'item/started',
        threadId: SESSION_ID,
        turnId: RUN_ID,
        startedAtMs: 1,
        item: {
          type: 'agentMessage',
          id: ANSWER_ITEM_ID,
          text: '',
          phase: 'final_answer',
        },
      },
      2
    )
    store.ingestSidecarEnvelope(SESSION_ID, {
      globalSeq: 3,
      event: {
        event: 'tool_result',
        run_id: RUN_ID,
        sequence: 1,
        node: null,
        call_id: 'formatted-call',
        tool_name: 'ledger_accounts_read',
        item_id: null,
        output_index: 0,
        provider_turn: 0,
        status: 'success',
        outcome: null,
        summary: null,
        output: { evidence: [liveEvidence] },
        artifacts: [],
        duration_ms: 1,
        display: null,
        execution_group: null,
      },
    })

    const getSnapshot = () => store.getSnapshot(SESSION_ID)
    const AnswerSurface = () => {
      const snapshot = useSyncExternalStore(store.subscribe, getSnapshot, getSnapshot)
      const message = snapshot.messages.find((candidate) => candidate.role === 'strategist')
      return message ? (
        <StructuredStrategistRow msg={message} onToolPermissionDecision={vi.fn()} />
      ) : null
    }
    const { container } = render(
      <QueryClientProvider client={new QueryClient()}>
        <AnswerSurface />
      </QueryClientProvider>
    )

    act(() => {
      store.ingestCanonical(
        SESSION_ID,
        {
          type: 'item/agentMessage/delta',
          threadId: SESSION_ID,
          turnId: RUN_ID,
          itemId: ANSWER_ITEM_ID,
          delta: markdown,
        },
        4
      )
    })
    for (let frame = 0; frame < 8; frame += 1) {
      await act(async () => vi.advanceTimersByTime(16))
    }
    const article = container.querySelector('article')
    const paragraph = container.querySelector(
      `[data-answer-structural-path="${ANSWER_ITEM_ID}.block.1"]`
    )
    const visibleAfterDelta = article?.textContent ?? ''
    expect(visibleAfterDelta.length).toBeGreaterThan(0)
    expect(article).toHaveAttribute('data-answer-source', 'preview')

    act(() => {
      store.ingestCanonical(
        SESSION_ID,
        {
          type: 'item/completed',
          threadId: SESSION_ID,
          turnId: RUN_ID,
          completedAtMs: 2,
          item: {
            type: 'agentMessage',
            id: ANSWER_ITEM_ID,
            text: answer.document.plain_text,
            phase: 'final_answer',
          },
        },
        5
      )
    })
    expect(store.getSnapshot(SESSION_ID).messages[0]?.content).toBe(markdown)
    expect(container.querySelector('article')).toBe(article)
    expect(article?.textContent).toBe(visibleAfterDelta)

    act(() => {
      store.ingestSidecarEnvelope(SESSION_ID, {
        globalSeq: 6,
        event: {
          event: 'answer_document',
          run_id: RUN_ID,
          sequence: 2,
          node: null,
          document: answer.document,
          attribution: answer.attribution,
          final_response_identity: {
            response_id: 'formatted-response',
            item_id: ANSWER_ITEM_ID,
            output_index: 0,
            provider_turn: 0,
            phase: 'final_answer',
          },
        },
      })
    })
    expect(container.querySelector('article')).toBe(article)
    expect(
      container.querySelector(`[data-answer-structural-path="${ANSWER_ITEM_ID}.block.1"]`)
    ).toBe(paragraph)
    expect(article).toHaveAttribute('data-answer-source', 'canonical')
    expect(article?.textContent).toBe(visibleAfterDelta)

    act(() => store.ingestCanonical(SESSION_ID, completedTurn, 7))
    expect(container.querySelector('article')).toBe(article)
    expect(article?.textContent).toBe(visibleAfterDelta)
    expect(store.getSnapshot(SESSION_ID).messages[0]).toMatchObject({
      isLoading: false,
      streamComplete: true,
    })
  })
})
