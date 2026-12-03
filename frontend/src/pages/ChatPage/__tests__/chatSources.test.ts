import { describe, expect, it, vi } from 'vitest'
import { collectChatSources } from '../chatSources'
import type { ChatMessage } from '../types'

describe('conversation source projection', () => {
  const message = {
    attribution: {
      sources: [
        {
          uri: 'https://example.com/article',
          title: 'web_search',
          metadata: { tool_name: 'web_search' },
        },
      ],
      evidence: [
        {
          source: 'web',
          tool_name: 'web_search',
          label: 'Actual article title',
          metadata: { url: 'https://example.com/article' },
        },
      ],
    },
  } as unknown as ChatMessage

  it('does not reparse unchanged messages when the active message streams', () => {
    const readUrl = vi.fn(() => 'https://example.com/history')
    const history = Array.from({ length: 100 }, () => ({
      attribution: {
        sources: [
          {
            get uri() {
              return readUrl()
            },
            title: 'History',
          },
        ],
        evidence: [],
      },
    })) as unknown as ChatMessage[]
    collectChatSources(history)
    readUrl.mockClear()
    for (let index = 0; index < 10; index += 1) {
      const active = {
        attribution: {
          sources: [{ uri: `https://example.com/live-${index}`, title: `Live ${index}` }],
          evidence: [],
        },
      } as unknown as ChatMessage
      expect(collectChatSources([...history, active]).map((entry) => entry.title)).toEqual([
        'History',
        `Live ${index}`,
      ])
    }
    expect(readUrl).not.toHaveBeenCalled()
    expect(collectChatSources([])).toEqual([])
    expect(
      collectChatSources([
        {
          ...history[0],
          attribution: { ...history[0].attribution!, sources: [] },
        },
      ])
    ).toEqual([])
  })

  it('reads the page title already present in evidence rather than the tool label', () => {
    expect(collectChatSources([message])).toEqual([
      { url: 'https://example.com/article', domain: 'example.com', title: 'Actual article title' },
    ])
  })
  it('retains sources without evidence and does not overwrite a page title with a tool name', () => {
    const titled = {
      attribution: {
        sources: [
          {
            uri: 'https://example.com/article',
            title: 'Page title',
            metadata: { tool_name: 'web_search' },
          },
        ],
        evidence: [],
      },
    } as unknown as ChatMessage
    const toolOnly = { ...message, attribution: { ...message.attribution!, evidence: [] } }
    expect(collectChatSources([titled, toolOnly])[0].title).toBe('Page title')
    expect(collectChatSources([toolOnly])[0].title).toBeNull()
  })
  it('includes provider search results before the answer graph arrives', () => {
    const live = {
      runTimeline: [
        {
          kind: 'work_activity',
          activityKey: 'web_search',
          details: { sources: [{ url: 'https://example.com/live', title: 'Live page' }] },
        },
      ],
    } as unknown as ChatMessage
    expect(collectChatSources([live])[0].title).toBe('Live page')
  })
  it('excludes internal evidence locations and deduplicates web URLs', () => {
    const internal = {
      attribution: {
        sources: [
          { uri: 'ledger://accounts', title: 'Accounts' },
          { uri: 'javascript:alert(1)', title: 'Script' },
        ],
        evidence: [],
      },
    } as unknown as ChatMessage
    expect(collectChatSources([message, message, internal])).toHaveLength(1)
  })
  it('opens the captured passage even if the topic was read again after an edit', () => {
    const path = 'knowledge/topics/food.md'
    const memory = {
      memoryCitation: { entries: [{ path, line_start: 11, line_end: 11, evidence_id: 'cited', note: 'Preference' }], rollout_ids: [] },
      attribution: { sources: [], evidence: [{
        source: 'document', evidence_id: 'cited', origin_call_id: 'old', label: 'Food', display_value: 'Original preference.',
        metadata: { path, start_line_number: 11, end_line_number: 11 },
      }] },
      runTimeline: [{ kind: 'tool', toolName: 'memories_read', callId: 'new', details: { status: 'success', output: { path, content: 'Changed preference.' } } }],
    } as unknown as ChatMessage
    expect(collectChatSources([memory])[0]).toMatchObject({ title: 'Food', body: 'Original preference.' })
  })
  it('projects memory topics and original chats through the same deduplicated source list', () => {
    const memory = {
      memoryCitation: {
        entries: [
          {
            path: 'knowledge/projects/research.md',
            note: 'Research topic',
            line_start: 10,
            line_end: 12,
          },
          {
            path: 'knowledge/projects/research.md',
            note: 'Research topic',
            line_start: 14,
            line_end: 15,
          },
          { path: 'sessions/original.jsonl', note: 'Source', line_start: 2, line_end: 2 },
        ],
        rollout_ids: ['original'],
      },
    } as unknown as ChatMessage
    const sources = collectChatSources([memory, memory])
    expect(sources).toEqual([
      {
        url: '/memory?topic=projects%2Fresearch',
        domain: 'Memory',
        title: 'Research topic',
        kind: 'memory',
        referenceId: 'projects/research',
      },
      {
        url: '/chat?session=original',
        domain: 'Past conversation',
        title: null,
        kind: 'conversation',
        referenceId: 'original',
      },
    ])
  })
  it('retains the actual title and body read for an answer after the topic is forgotten', () => {
    const cited = {
      memoryCitation: {
        entries: [{ path: 'knowledge/projects/test.md', note: 'Marker source' }],
        rollout_ids: [],
      },
      runTimeline: [
        {
          kind: 'tool',
          toolName: 'memories_save_page',
          details: {
            status: 'success',
            output: {
              id: 'projects/test',
              title: 'E2E Memory Atlas',
              body: 'The test marker is amber-47.',
            },
          },
        },
      ],
    } as unknown as ChatMessage
    expect(collectChatSources([cited])[0]).toMatchObject({
      title: 'E2E Memory Atlas',
      body: 'The test marker is amber-47.',
    })
  })
})


it('opens a Gmail document source as the matching message preview', () => {
  const url = 'https://mail.google.com/mail/u/0/#all/1'
  const message = { attribution: { sources: [], evidence: [{
    source: 'document', label: 'Mailbox update', metadata: { plugin: 'gmail', url },
  }] } } as unknown as ChatMessage

  expect(collectChatSources([message])).toEqual([{
    url, domain: 'Gmail', kind: 'gmail', title: 'Mailbox update',
    gmail: expect.objectContaining({ id: '1', subject: 'Mailbox update', url }),
  }])
  expect(message.attribution?.evidence[0].source).toBe('document')
})
