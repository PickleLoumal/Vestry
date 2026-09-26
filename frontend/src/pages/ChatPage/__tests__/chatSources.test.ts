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
})
