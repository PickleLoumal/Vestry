import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { MaterializedToolEvidence } from '@vestry/runtime-contracts'
import { beforeAll, describe, expect, it, vi } from 'vitest'

vi.mock('@/hooks/useReportingCurrency', () => ({
  useReportingCurrency: () => ({ currency: 'HKD' }),
}))

import { ChatScrollLayoutProvider } from '../ChatScrollLayoutContext'
import { RunActivityTimeline } from '../RunActivityTimeline'
import type { RunTimelineRenderContext } from '../RunActivityTimeline'
import { ToolActivityRow, webSearchActivityAction } from '../ThinkingBlock'
import { ThinkingTimelineRow } from '../ThinkingTimelineRow'
import type { RunTimelineItem, WorkActivityItem } from '../types'

it('does not rerender an unchanged timeline when its parent clock ticks', () => {
  const items: RunTimelineItem[] = [
    {
      kind: 'thinking',
      itemId: 'reason-1',
      text: 'Reasoning',
      completedAtMs: null,
    },
  ]
  const renderItem = vi.fn(() => <span>Reasoning</span>)
  const { rerender } = render(
    <RunActivityTimeline items={items} active messageScopeId="clock" renderItem={renderItem} />
  )
  renderItem.mockClear()
  for (let tick = 0; tick < 10; tick++) {
    rerender(
      <RunActivityTimeline items={items} active messageScopeId="clock" renderItem={renderItem} />
    )
  }
  expect(renderItem).not.toHaveBeenCalled()
  rerender(
    <RunActivityTimeline
      items={[{ ...items[0], text: 'New reasoning' } as RunTimelineItem]}
      active
      messageScopeId="clock"
      renderItem={renderItem}
    />
  )
  expect(renderItem).toHaveBeenCalledTimes(1)
})

it('rerenders only the changed tail of a long active timeline', () => {
  const history: RunTimelineItem[] = Array.from({ length: 100 }, (_, index) => ({
    kind: 'thinking',
    itemId: `past-${index}`,
    text: `Past reasoning ${index}`,
    completedAtMs: 1,
  }))
  const renderItem = vi.fn((item: RunTimelineItem) => (
    <span>{item.kind === 'thinking' ? item.text : ''}</span>
  ))
  const timeline = (text: string) => (
    <RunActivityTimeline
      items={[...history, { kind: 'thinking', itemId: 'tail', text, completedAtMs: null }]}
      active
      messageScopeId="long"
      renderItem={renderItem}
    />
  )
  const { rerender } = render(timeline('First'))
  renderItem.mockClear()
  for (let index = 0; index < 20; index++) rerender(timeline(`Tail ${index}`))
  expect(renderItem).toHaveBeenCalledTimes(20)
  expect(
    renderItem.mock.calls.every(([item]) => item.kind === 'thinking' && item.itemId === 'tail')
  ).toBe(true)
  expect(screen.getByText('Past reasoning 0')).toBeInTheDocument()
  expect(screen.getByText('Past reasoning 99')).toBeInTheDocument()
  expect(screen.getByText('Tail 19')).toBeInTheDocument()
})

type ToolItem = Extract<RunTimelineItem, { kind: 'tool' }>

const tool = ({
  callId,
  label,
  collapseKind,
  capabilityKind = 'analysis',
  state = 'success',
  executionGroup,
  toolName = `tool_${callId}`,
  userFacingName = `Tool ${callId}`,
}: {
  callId: string
  label: string | null
  collapseKind: 'default' | 'search' | 'read' | 'list' | 'skill'
  capabilityKind?: 'skill' | 'read' | 'search' | 'command' | 'analysis' | 'action'
  state?: 'running' | 'success' | 'error'
  executionGroup?: ToolItem['executionGroup']
  toolName?: string
  userFacingName?: string
}): ToolItem => {
  const display = {
    schema_version: 2 as const,
    user_facing_name: userFacingName,
    group: 'runtime',
    collapse_kind: collapseKind,
    result_kind: 'text' as const,
    transparent_wrapper: false,
    render_grouped: false,
    hidden: false,
    state,
    label,
    tag: null,
    artifact_ref: null,
    capability_kind: capabilityKind,
    interaction_kind: 'none' as const,
    activity_surface: 'work' as const,
    result_surface: 'work' as const,
  }
  return {
    kind: 'tool',
    callId,
    toolName,
    display,
    ...(executionGroup ? { executionGroup } : {}),
    step: {
      type: 'log',
      agent: 'orchestrator',
      action: state === 'running' ? `Calling ${toolName}` : `Completed ${toolName}`,
      metadata: {
        tool: toolName,
        call_id: callId,
        status: state === 'running' ? undefined : state,
        duration_ms: state === 'running' ? undefined : 12,
        display,
      },
    },
  }
}

const renderTimelineItem = (
  item: Exclude<RunTimelineItem, { kind: 'commentary' }>,
  context: RunTimelineRenderContext
) =>
  item.kind === 'tool' ? (
    <div data-testid={`tool-row-${item.callId}`}>
      {context.leadingVisual}
      {item.callId}:{item.step.action}:{String(item.step.metadata?.duration_ms ?? '')}
    </div>
  ) : null

const webSearch = ({
  itemId,
  status,
  query,
  action = 'search',
  url = null,
  pattern = null,
  sources = [],
  error = null,
}: {
  itemId: string
  status: WorkActivityItem['status']
  query: string
  action?: NonNullable<WorkActivityItem['details']>['action']
  url?: string | null
  pattern?: string | null
  sources?: NonNullable<WorkActivityItem['details']>['sources']
  error?: string | null
}): WorkActivityItem => ({
  kind: 'work_activity',
  itemId,
  activityKey: 'web_search',
  status,
  durationMs: status === 'started' ? null : 25,
  metadata: {},
  details: {
    schema_version: 1,
    action,
    query,
    queries: [query],
    url,
    pattern,
    sources,
    error,
  },
})

const renderWebSearchItem = (
  item: Exclude<RunTimelineItem, { kind: 'commentary' }>,
  context: RunTimelineRenderContext
) => {
  if (item.kind !== 'work_activity' || item.activityKey !== 'web_search') return null
  return (
    <div data-testid={`web-search-${item.itemId}`}>
      <ToolActivityRow
        step={{
          type: 'log',
          agent: 'orchestrator',
          action: webSearchActivityAction(item),
          metadata: { activity_key: item.activityKey, status: item.status },
        }}
        isActive={context.isActive && item.status === 'started'}
        webSearchDetails={item.details}
        leadingVisual={context.leadingVisual}
      />
    </div>
  )
}

beforeAll(() => {
  Object.defineProperty(window, 'matchMedia', {
    configurable: true,
    value: vi.fn((query: string) => ({
      matches: false,
      media: query,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    })),
  })
  Object.defineProperty(HTMLElement.prototype, 'animate', {
    configurable: true,
    value: vi.fn(() => ({ cancel: vi.fn() })),
  })
})

describe('RunActivityTimeline tool groups', () => {
  it('resolves commentary value markers from the owning run evidence', () => {
    const evidence = {
      model_ref: 'v58',
      handle: {
        alias: `e_${'a'.repeat(20)}`,
        evidence_id: 'income-total',
        display_value: '39,822.40 HKD',
      },
      item: {
        evidence_id: 'income-total',
        display_value: '39,822.40 HKD',
        label: 'Total Income',
        metadata: {},
        quantity: null,
        literal: null,
        presentations: [],
        source_span_ids: ['income-total-span'],
      },
    } as unknown as MaterializedToolEvidence

    render(
      <RunActivityTimeline
        messageScopeId="message-commentary-evidence"
        renderItem={renderTimelineItem}
        liveEvidence={[evidence]}
        items={[
          {
            kind: 'commentary',
            itemId: 'commentary-with-evidence',
            text: '8 月至今收入已经到 [39,822.40 HKD](value:v58)。',
            completedAtMs: 1,
          },
        ]}
      />
    )

    expect(screen.getByText('39,822.40 HKD')).toHaveAttribute('data-evidence-id', 'income-total')
    expect(screen.queryByText('[value:v58]')).not.toBeInTheDocument()
  })

  it('keeps parallel native searches standalone and preserves first-seen order', () => {
    render(
      <RunActivityTimeline
        active
        messageScopeId="message-native-searches"
        renderItem={renderWebSearchItem}
        items={[
          webSearch({
            itemId: 'search-1',
            status: 'started',
            query: 'market outlook',
          }),
          webSearch({
            itemId: 'search-2',
            status: 'started',
            query: 'Hang Seng outlook',
          }),
        ]}
      />
    )

    expect(screen.queryByTestId('work-activity-group')).not.toBeInTheDocument()
    expect(screen.getAllByTestId(/^web-search-/).map((row) => row.dataset.testid)).toEqual([
      'web-search-search-1',
      'web-search-search-2',
    ])
    expect(screen.getByRole('button', { name: 'Searching: market outlook' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Searching: Hang Seng outlook' })).toBeInTheDocument()
  })

  it('updates one native-search item in place from started to terminal', () => {
    const { rerender } = render(
      <RunActivityTimeline
        active
        messageScopeId="message-native-search-stable"
        renderItem={renderWebSearchItem}
        items={[
          webSearch({
            itemId: 'search-stable',
            status: 'started',
            query: 'market outlook',
          }),
        ]}
      />
    )
    const originalRow = screen.getByTestId('web-search-search-stable')

    rerender(
      <RunActivityTimeline
        messageScopeId="message-native-search-stable"
        renderItem={renderWebSearchItem}
        items={[
          webSearch({
            itemId: 'search-stable',
            status: 'completed',
            query: 'market outlook',
            sources: [{ url: 'https://example.com/result', title: 'Market result' }],
          }),
        ]}
      />
    )

    expect(screen.getByTestId('web-search-search-stable')).toBe(originalRow)
    expect(screen.getAllByTestId('web-search-search-stable')).toHaveLength(1)
    expect(screen.getByRole('button', { name: 'Searched 1 source' })).toBeInTheDocument()
  })

  it('renders completed native-search source count, links, and typed details', async () => {
    const user = userEvent.setup()
    render(
      <RunActivityTimeline
        messageScopeId="message-native-search-complete"
        renderItem={renderWebSearchItem}
        items={[
          webSearch({
            itemId: 'search-complete',
            status: 'completed',
            query: 'latest market outlook',
            action: 'find_in_page',
            url: 'https://example.org/report',
            pattern: 'earnings guidance',
            sources: [
              {
                url: 'https://example.com/markets',
                title: 'Market outlook',
                published_at: '2026-08-23T08:00:00Z',
                source: 'Example Markets',
              },
              {
                url: 'https://example.net/hsi',
                title: 'Hang Seng closes higher',
                published_at: '2026-08-22',
                source: 'Example Finance',
              },
            ],
          }),
        ]}
      />
    )

    const toggle = screen.getByRole('button', { name: 'Searched 2 sources' })
    await user.click(toggle)

    expect(screen.getByRole('columnheader', { name: 'Title' })).toBeInTheDocument()
    expect(screen.getByRole('columnheader', { name: 'Date' })).toBeInTheDocument()
    expect(screen.getByRole('columnheader', { name: 'Source' })).toBeInTheDocument()
    expect(screen.queryByText('latest market outlook')).not.toBeInTheDocument()
    expect(screen.queryByText('find in page')).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Market outlook' })).toHaveAttribute(
      'href',
      'https://example.com/markets'
    )
    expect(screen.getByRole('link', { name: 'Hang Seng closes higher' })).toHaveAttribute(
      'href',
      'https://example.net/hsi'
    )
    expect(screen.getByText('2026-08-23')).toBeInTheDocument()
    expect(screen.getByText('2026-08-22')).toBeInTheDocument()
    expect(screen.getByText('Example Markets')).toBeInTheDocument()
    expect(screen.getByText('Example Finance')).toBeInTheDocument()
  })

  it('renders structured custom web-search results instead of query placeholders', async () => {
    const user = userEvent.setup()
    render(
      <ToolActivityRow
        step={{
          type: 'log',
          agent: 'orchestrator',
          action: 'Completed web_search',
          metadata: {
            tool: 'web_search',
            status: 'success',
            display: {
              schema_version: 2,
              user_facing_name: 'Web Search',
              group: 'web',
              capability_kind: 'search',
              interaction_kind: 'none',
              activity_surface: 'work',
              result_surface: 'work',
              collapse_kind: 'search',
              result_kind: 'table',
              transparent_wrapper: false,
              render_grouped: false,
              hidden: false,
              state: 'success',
            },
            output: {
              query: 'Hong Kong to Norway flights',
              content: null,
              truncated: false,
              sources: [
                {
                  title: 'December flight fares',
                  url: 'https://travel.example/flights',
                  published_at: '2026-08-23T08:00:00Z',
                  source: 'travel.example',
                  snippet: 'Observed round-trip fares.',
                },
              ],
            },
          },
        }}
      />
    )

    await user.click(screen.getByRole('button', { name: /Searched Web Search/i }))
    expect(screen.getByRole('link', { name: 'December flight fares' })).toHaveAttribute(
      'href',
      'https://travel.example/flights'
    )
    expect(screen.getByText('2026-08-23')).toBeInTheDocument()
    expect(screen.getByText('travel.example')).toBeInTheDocument()
    expect(screen.queryByText('Hong Kong to Norway flights')).not.toBeInTheDocument()
    expect(screen.queryByText('Result details unavailable')).not.toBeInTheDocument()
  })

  it('renders a failed native search as Failed and exposes the provider error', async () => {
    const user = userEvent.setup()
    render(
      <RunActivityTimeline
        messageScopeId="message-native-search-failed"
        renderItem={renderWebSearchItem}
        items={[
          webSearch({
            itemId: 'search-failed',
            status: 'failed',
            query: 'market outlook',
            error: 'Search provider unavailable',
          }),
        ]}
      />
    )

    const toggle = screen.getByRole('button', {
      name: 'Failed web search: Search provider unavailable',
    })
    await user.click(toggle)
    expect(screen.getByText('Search provider unavailable')).toBeInTheDocument()
  })

  it('coalesces a resolved permission into its tool execution lifecycle', () => {
    const completedTool = tool({
      callId: 'dream-commit',
      label: 'Completed Dream profile commit',
      collapseKind: 'default',
      capabilityKind: 'action',
      toolName: 'dream_profile_commit',
      userFacingName: 'Dream profile commit',
    })
    const permission: RunTimelineItem = {
      kind: 'permission',
      callId: 'dream-commit',
      permission: {
        callId: 'dream-commit',
        toolName: 'dream_profile_commit',
        arguments: {},
        decision: 'allow',
        status: 'allowed',
      },
    }
    render(
      <RunActivityTimeline
        messageScopeId="message-permission-tool-lifecycle"
        items={[permission, completedTool]}
        renderItem={(item) => (
          <div data-testid={`lifecycle-${item.kind}`}>
            {item.kind === 'permission'
              ? 'Authorized'
              : item.kind === 'tool'
                ? item.step.action
                : ''}
          </div>
        )}
      />
    )

    expect(screen.queryByTestId('lifecycle-permission')).not.toBeInTheDocument()
    expect(screen.getByTestId('lifecycle-tool')).toHaveTextContent('Completed dream_profile_commit')
  })

  it('centers the collapsed group chevron against the summary line', () => {
    render(
      <RunActivityTimeline
        messageScopeId="message-centered-summary"
        renderItem={renderTimelineItem}
        items={[
          tool({
            callId: 'analysis-1',
            label: 'Loaded first tool',
            collapseKind: 'default',
          }),
          tool({
            callId: 'analysis-2',
            label: 'Loaded second tool',
            collapseKind: 'default',
          }),
        ]}
      />
    )

    const toggle = screen.getByRole('button', { name: /Loaded 2 tools/i })
    expect(toggle).toHaveClass('vcw-group-header')
    expect(toggle.querySelector('[data-tool-group-summary]')).toHaveClass(
      'vcw-group-summary-with-icon'
    )
  })

  it('collapses adjacent completed tools into one expandable group', async () => {
    const user = userEvent.setup()
    render(
      <RunActivityTimeline
        messageScopeId="message-consecutive-tools"
        renderItem={renderTimelineItem}
        items={[
          tool({
            callId: 'command-1',
            label: 'Ran first command',
            collapseKind: 'default',
            capabilityKind: 'command',
          }),
          tool({
            callId: 'command-2',
            label: 'Ran second command',
            collapseKind: 'default',
            capabilityKind: 'command',
          }),
          tool({
            callId: 'read-1',
            label: 'Read ledger',
            collapseKind: 'read',
            capabilityKind: 'read',
          }),
        ]}
      />
    )

    const toggle = screen.getByRole('button', {
      name: /Ran 2 commands, read 1 book/i,
    })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    const group = screen.getByTestId('consecutive-tool-group-command-1')
    expect(group).toHaveAttribute('data-run-timeline-item', 'tool_group')

    await user.click(toggle)

    const panelId = toggle.getAttribute('aria-controls')
    const panel = panelId ? document.getElementById(panelId) : null
    if (!panel) {
      throw new Error('Expected the consecutive tool group panel')
    }
    expect(panel).not.toHaveAttribute('hidden')
    expect(
      within(panel)
        .getAllByTestId(/^tool-row-/)
        .map((row) => row.dataset.testid)
    ).toEqual(['tool-row-command-1', 'tool-row-command-2', 'tool-row-read-1'])
  })

  it('coordinates preparation-group disclosure animations with the transcript scroll owner', async () => {
    const user = userEvent.setup()
    const beginLayoutChange = vi.fn()
    const finishLayoutChange = vi.fn()

    render(
      <ChatScrollLayoutProvider coordinator={{ beginLayoutChange, finishLayoutChange }}>
        <RunActivityTimeline
          messageScopeId="message-preparation-layout-change"
          renderItem={renderTimelineItem}
          items={[
            {
              kind: 'work_activity',
              itemId: 'work:run-1:preparing',
              activityKey: 'preparing',
              status: 'completed',
              durationMs: 25,
              metadata: {},
            },
          ]}
        />
      </ChatScrollLayoutProvider>
    )

    await user.click(screen.getByRole('button', { name: 'Prepared model analysis' }))

    expect(beginLayoutChange).toHaveBeenCalledTimes(1)
    expect(beginLayoutChange).toHaveBeenCalledWith(
      expect.objectContaining({
        source: 'timeline-group',
        action: 'expand',
        timelineKind: 'work_activity_group',
      })
    )
    await waitFor(() => expect(finishLayoutChange).toHaveBeenCalledTimes(1))
  })

  it('keeps context compaction outside the preparation activity group', () => {
    const { container } = render(
      <RunActivityTimeline
        messageScopeId="message-context-compaction"
        items={[
          {
            kind: 'work_activity',
            itemId: 'work:run-1:preparing',
            activityKey: 'preparing',
            status: 'completed',
            metadata: {},
          },
          {
            kind: 'context_compaction',
            itemId: 'context-compaction:run-1:cw_1',
            source: 'automatic',
            status: 'completed',
            durationMs: 42,
          },
        ]}
        renderItem={(item) =>
          item.kind === 'context_compaction' ? <span>Optimized the conversation</span> : null
        }
      />
    )

    const group = container.querySelector('[data-run-timeline-item="work_activity_group"]')
    const compaction = container.querySelector('[data-run-timeline-item="context_compaction"]')
    expect(group).toBeInTheDocument()
    expect(compaction).toHaveTextContent('Optimized the conversation')
    expect(group).not.toContainElement(compaction)
  })

  it('coordinates grouped-tool disclosure animations with the transcript scroll owner', async () => {
    const user = userEvent.setup()
    const beginLayoutChange = vi.fn()
    const finishLayoutChange = vi.fn()

    render(
      <ChatScrollLayoutProvider coordinator={{ beginLayoutChange, finishLayoutChange }}>
        <RunActivityTimeline
          messageScopeId="message-tool-group-layout-change"
          renderItem={renderTimelineItem}
          items={[
            tool({
              callId: 'layout-1',
              label: 'Read accounts',
              collapseKind: 'read',
            }),
            tool({
              callId: 'layout-2',
              label: 'Read transactions',
              collapseKind: 'read',
            }),
          ]}
        />
      </ChatScrollLayoutProvider>
    )

    await user.click(screen.getByRole('button', { name: 'Loaded 2 tools' }))

    expect(beginLayoutChange).toHaveBeenCalledTimes(1)
    expect(beginLayoutChange).toHaveBeenCalledWith(
      expect.objectContaining({
        source: 'timeline-group',
        action: 'expand',
        timelineKind: 'tool_group',
      })
    )
    await waitFor(() => expect(finishLayoutChange).toHaveBeenCalledTimes(1))
  })

  it('keeps a live serial tool group open between calls and collapses when the run settles', () => {
    const completedItems = [
      tool({
        callId: 'read-1',
        label: 'Read accounts',
        collapseKind: 'read',
        capabilityKind: 'read',
      }),
      tool({
        callId: 'search-1',
        label: 'Searched transactions',
        collapseKind: 'search',
        capabilityKind: 'search',
      }),
    ]
    const { rerender } = render(
      <RunActivityTimeline
        active
        messageScopeId="message-serial-tools"
        renderItem={renderTimelineItem}
        items={completedItems}
      />
    )

    expect(screen.getByRole('button', { name: /Read 1 book, searched 1 source/i })).toHaveAttribute(
      'aria-expanded',
      'true'
    )

    rerender(
      <RunActivityTimeline
        active
        messageScopeId="message-serial-tools"
        renderItem={renderTimelineItem}
        items={[
          ...completedItems,
          tool({
            callId: 'command-1',
            label: 'Calling report generator',
            collapseKind: 'default',
            capabilityKind: 'command',
            state: 'running',
          }),
        ]}
      />
    )

    expect(screen.getByRole('button', { name: /Running Tool command-1/i })).toHaveAttribute(
      'aria-expanded',
      'true'
    )

    rerender(
      <RunActivityTimeline
        messageScopeId="message-serial-tools"
        renderItem={renderTimelineItem}
        items={[
          ...completedItems,
          tool({
            callId: 'command-1',
            label: 'Ran report generator',
            collapseKind: 'default',
            capabilityKind: 'command',
          }),
        ]}
      />
    )

    expect(
      screen.getByRole('button', {
        name: /Read 1 book, searched 1 source, ran 1 command/i,
      })
    ).toHaveAttribute('aria-expanded', 'false')
  })

  it('renders one live serial tool directly, then coordinates promotion when a second arrives', () => {
    const beginLayoutChange = vi.fn()
    const finishLayoutChange = vi.fn()
    const first = tool({
      callId: 'clarification-first',
      label: 'Loading expenses',
      collapseKind: 'default',
      capabilityKind: 'analysis',
      state: 'running',
    })
    const { rerender } = render(
      <ChatScrollLayoutProvider coordinator={{ beginLayoutChange, finishLayoutChange }}>
        <RunActivityTimeline
          active
          messageScopeId="message-clarification-resume"
          renderItem={renderTimelineItem}
          items={[first]}
        />
      </ChatScrollLayoutProvider>
    )

    expect(
      screen.queryByTestId('consecutive-tool-group-clarification-first')
    ).not.toBeInTheDocument()
    expect(screen.getByTestId('tool-row-clarification-first')).toBeInTheDocument()
    expect(screen.queryByText('Loading 1 tool')).not.toBeInTheDocument()

    rerender(
      <ChatScrollLayoutProvider coordinator={{ beginLayoutChange, finishLayoutChange }}>
        <RunActivityTimeline
          active
          messageScopeId="message-clarification-resume"
          renderItem={renderTimelineItem}
          items={[
            { ...first, step: { ...first.step, action: 'Loaded expenses' } },
            tool({
              callId: 'clarification-second',
              label: 'Reading transactions',
              collapseKind: 'read',
              capabilityKind: 'read',
              state: 'running',
            }),
          ]}
        />
      </ChatScrollLayoutProvider>
    )

    const promotedGroup = screen.getByTestId('consecutive-tool-group-clarification-first')
    expect(within(promotedGroup).getAllByTestId(/^tool-row-/)).toHaveLength(2)
    expect(beginLayoutChange).toHaveBeenCalledWith(
      expect.objectContaining({
        source: 'timeline-group',
        action: 'auto-expand',
        timelineKind: 'tool_group',
      })
    )
  })

  it('marks only the latest running item active and ignores stale or terminal rows', () => {
    const activityById = new Map<string, boolean>()
    const preparing: RunTimelineItem = {
      kind: 'work_activity',
      itemId: 'work:run-1:preparing',
      activityKey: 'preparing',
      status: 'started',
      durationMs: null,
      metadata: {},
    }
    const completedTool = tool({
      callId: 'completed',
      label: 'Completed tool',
      collapseKind: 'default',
    })
    const thinking: RunTimelineItem = {
      kind: 'thinking',
      itemId: 'thinking-1',
      text: '',
      completedAtMs: null,
    }

    render(
      <RunActivityTimeline
        active
        messageScopeId="message-active-item"
        items={[preparing, completedTool, thinking]}
        renderItem={(item, context) => {
          const id = item.kind === 'tool' ? item.callId : 'itemId' in item ? item.itemId : item.kind
          activityById.set(id, context.isActive)
          return null
        }}
      />
    )

    expect(activityById).toEqual(
      new Map([
        ['work:run-1:preparing', false],
        ['completed', false],
        ['thinking-1', true],
      ])
    )
  })

  it('keeps an unfinished thinking disclosure open while a tool owns foreground activity', () => {
    const thinking: RunTimelineItem = {
      kind: 'thinking',
      itemId: 'thinking-before-tool',
      text: 'Inspecting the relevant records',
      completedAtMs: null,
    }
    const renderThinkingAndTools = (
      item: Exclude<RunTimelineItem, { kind: 'commentary' }>,
      context: RunTimelineRenderContext
    ) => {
      if (item.kind === 'thinking') {
        return <ThinkingTimelineRow item={item} runActive={context.timelineActive} />
      }
      if (item.kind === 'tool') {
        return <div data-testid={`tool-${item.callId}`}>{item.toolName}</div>
      }
      return null
    }

    const { rerender } = render(
      <RunActivityTimeline
        active
        messageScopeId="message-thinking-tool-handoff"
        items={[thinking]}
        renderItem={renderThinkingAndTools}
      />
    )

    expect(screen.getByRole('button', { name: 'Thinking' })).toHaveAttribute(
      'aria-expanded',
      'true'
    )

    rerender(
      <RunActivityTimeline
        active
        messageScopeId="message-thinking-tool-handoff"
        items={[
          thinking,
          tool({
            callId: 'foreground-tool',
            label: 'Calling ledger',
            collapseKind: 'read',
            capabilityKind: 'read',
            state: 'running',
          }),
        ]}
        renderItem={renderThinkingAndTools}
      />
    )

    expect(screen.getByRole('button', { name: 'Thinking' })).toHaveAttribute(
      'aria-expanded',
      'true'
    )

    rerender(
      <RunActivityTimeline
        messageScopeId="message-thinking-tool-handoff"
        items={[
          thinking,
          tool({
            callId: 'foreground-tool',
            label: 'Read ledger',
            collapseKind: 'read',
            capabilityKind: 'read',
          }),
        ]}
        renderItem={renderThinkingAndTools}
      />
    )

    expect(screen.getByRole('button', { name: 'Thinking' })).toHaveAttribute(
      'aria-expanded',
      'false'
    )
  })

  it('collapses sealed preparation and serial-tool groups while later work continues', () => {
    const startedActivity: RunTimelineItem = {
      kind: 'work_activity',
      itemId: 'work:run-1:preparing',
      activityKey: 'preparing',
      status: 'started',
      durationMs: null,
      metadata: {},
    }
    const commentary: RunTimelineItem = {
      kind: 'commentary',
      itemId: 'commentary-before-tools',
      phase: 'commentary',
      text: 'Checking the requested transactions.',
      completedAtMs: 10,
    }
    const thinking: RunTimelineItem = {
      kind: 'thinking',
      itemId: 'thinking-after-tools',
      text: '',
      completedAtMs: null,
    }
    const runningTools = Array.from({ length: 4 }, (_, index) =>
      tool({
        callId: `analysis-${index + 1}`,
        label: `Loading analysis ${index + 1}`,
        collapseKind: 'default',
        capabilityKind: 'analysis',
        state: 'running',
      })
    )

    const { rerender } = render(
      <RunActivityTimeline
        active
        messageScopeId="message-sealed-groups"
        items={[startedActivity, commentary, ...runningTools, thinking]}
        renderItem={renderTimelineItem}
      />
    )

    expect(screen.getByTestId('work-activity-group').querySelector('button')).toHaveAttribute(
      'aria-expanded',
      'true'
    )
    expect(
      screen.getByTestId('consecutive-tool-group-analysis-1').querySelector('button')
    ).toHaveAttribute('aria-expanded', 'true')

    rerender(
      <RunActivityTimeline
        active
        messageScopeId="message-sealed-groups"
        items={[
          { ...startedActivity, status: 'completed', durationMs: 12 },
          commentary,
          ...runningTools.map((item) =>
            tool({
              callId: item.callId,
              label: `Loaded ${item.callId}`,
              collapseKind: 'default',
              capabilityKind: 'analysis',
            })
          ),
          thinking,
        ]}
        renderItem={renderTimelineItem}
      />
    )

    expect(screen.getByRole('button', { name: 'Prepared model analysis' })).toHaveAttribute(
      'aria-expanded',
      'false'
    )
    expect(screen.getByRole('button', { name: 'Loaded 4 tools' })).toHaveAttribute(
      'aria-expanded',
      'false'
    )
  })

  it('moves activity past a completed parallel group to the latest streaming thought', () => {
    const activityById = new Map<string, boolean>()
    const first = tool({
      callId: 'parallel-first',
      label: 'First parallel tool',
      collapseKind: 'default',
      executionGroup: { id: 'group-1', mode: 'parallel', size: 2, index: 0 },
    })
    const second = tool({
      callId: 'parallel-second',
      label: 'Second parallel tool',
      collapseKind: 'default',
      executionGroup: { id: 'group-1', mode: 'parallel', size: 2, index: 1 },
    })
    const thinking: RunTimelineItem = {
      kind: 'thinking',
      itemId: 'thinking-after-tools',
      text: '',
      completedAtMs: null,
    }

    render(
      <RunActivityTimeline
        active
        messageScopeId="message-completed-parallel-tools"
        items={[first, second, thinking]}
        renderItem={(item, context) => {
          const id = item.kind === 'tool' ? item.callId : 'itemId' in item ? item.itemId : item.kind
          activityById.set(id, context.isActive)
          return null
        }}
      />
    )

    expect(activityById.get('thinking-after-tools')).toBe(true)
  })

  it('renders a homogeneous typed skill batch as learned skills even when legacy presentation hints disagree', async () => {
    const user = userEvent.setup()
    render(
      <RunActivityTimeline
        messageScopeId="message-skills"
        renderItem={renderTimelineItem}
        items={['finance-manager', 'Budget reallocation', 'net-worth'].map((skillName, index) =>
          tool({
            callId: `skill-${index}`,
            label: null,
            collapseKind: index === 0 ? 'read' : 'skill',
            capabilityKind: 'skill',
            toolName: 'Skill',
            userFacingName: skillName,
            executionGroup: {
              id: 'parallel-skills',
              mode: 'parallel',
              index,
              size: 3,
            },
          })
        )}
      />
    )

    const toggle = screen.getByRole('button', { name: /Learned 3 skills/i })
    expect(toggle).not.toHaveTextContent(/Ran 3 tools/i)
    expect(toggle.querySelector('[data-tool-group-summary]')).toBeInTheDocument()
    expect(toggle.querySelector('[data-tool-group-summary-icon]')).toBeInTheDocument()

    await user.click(toggle)
    const panel = document.getElementById(toggle.getAttribute('aria-controls')!)
    expect(panel?.querySelector('[data-tool-group-child-icon]')).toBeInTheDocument()
  })

  it('does not call a mixed Skill batch tools in its fallback summary', () => {
    render(
      <RunActivityTimeline
        messageScopeId="message-mixed-skill"
        renderItem={renderTimelineItem}
        items={[
          tool({
            callId: 'skill-1',
            label: null,
            collapseKind: 'skill',
            capabilityKind: 'skill',
            toolName: 'Skill',
            userFacingName: 'finance-manager',
            executionGroup: {
              id: 'parallel-skill-command',
              mode: 'parallel',
              index: 0,
              size: 2,
            },
          }),
          tool({
            callId: 'command-1',
            label: 'Ran diagnostics',
            collapseKind: 'default',
            capabilityKind: 'command',
            toolName: 'Bash',
            userFacingName: 'Terminal command',
            executionGroup: {
              id: 'parallel-skill-command',
              mode: 'parallel',
              index: 1,
              size: 2,
            },
          }),
        ]}
      />
    )

    const toggle = screen.getByRole('button', {
      name: /Learned 1 skill, ran 1 command/i,
    })
    expect(toggle).not.toHaveTextContent(/Ran 2 tools/i)
    expect(toggle.querySelector('[data-tool-group-summary]')).toBeInTheDocument()
    expect(toggle.querySelector('[data-tool-group-summary-icon]')).toBeInTheDocument()
  })

  it('collapses a completed parallel group and expands every call in original order', async () => {
    const user = userEvent.setup()
    render(
      <RunActivityTimeline
        messageScopeId="message-1"
        renderItem={renderTimelineItem}
        items={[
          tool({
            callId: 'call-1',
            label: 'Searched accounts',
            collapseKind: 'search',
            capabilityKind: 'search',
            executionGroup: {
              id: 'parallel-1',
              mode: 'parallel',
              index: 0,
              size: 2,
            },
          }),
          tool({
            callId: 'call-2',
            label: 'Searched transactions',
            collapseKind: 'search',
            capabilityKind: 'search',
            executionGroup: {
              id: 'parallel-1',
              mode: 'parallel',
              index: 1,
              size: 2,
            },
          }),
        ]}
      />
    )

    const toggle = screen.getByRole('button', {
      name: /Searched 2 sources/i,
    })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    const panelId = toggle.getAttribute('aria-controls')
    expect(panelId).toBeTruthy()
    expect(document.getElementById(panelId!)).not.toBeInTheDocument()
    expect(screen.getByTestId('parallel-tool-group-parallel-1')).toHaveAttribute(
      'data-run-timeline-item',
      'tool_group'
    )
    expect(toggle.querySelector('[data-tool-group-summary]')).toBeInTheDocument()
    expect(toggle.querySelector('[data-tool-group-summary-icon]')).toBeInTheDocument()

    await user.click(toggle)

    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    const panel = document.getElementById(panelId!)
    expect(panel).toBeInTheDocument()
    expect(panel?.querySelector('[data-tool-group-child-icon]')).toBeInTheDocument()
    const visibleRows = within(panel!)
    expect(visibleRows.getByTestId('tool-row-call-1')).toHaveTextContent(
      'call-1:Completed tool_call-1:12'
    )
    expect(visibleRows.getByTestId('tool-row-call-2')).toHaveTextContent(
      'call-2:Completed tool_call-2:12'
    )
  })

  it('defaults an active mixed group open and preserves an explicit user choice after completion', async () => {
    const user = userEvent.setup()
    const activeItems: RunTimelineItem[] = [
      tool({
        callId: 'read-1',
        label: 'Calling Ledger',
        collapseKind: 'read',
        capabilityKind: 'read',
        state: 'running',
        userFacingName: 'Ledger',
        executionGroup: {
          id: 'parallel-mixed',
          mode: 'parallel',
          index: 0,
          size: 2,
        },
      }),
      tool({
        callId: 'search-1',
        label: 'Calling Market Search',
        collapseKind: 'search',
        capabilityKind: 'search',
        state: 'success',
        executionGroup: {
          id: 'parallel-mixed',
          mode: 'parallel',
          index: 1,
          size: 2,
        },
      }),
    ]
    const { rerender } = render(
      <RunActivityTimeline
        messageScopeId="message-1"
        renderItem={renderTimelineItem}
        items={activeItems}
      />
    )

    const toggle = screen.getByRole('button', {
      name: /Reading Ledger/i,
    })
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    expect(toggle.querySelector('[data-tool-group-active]')).toBeInTheDocument()
    expect(toggle.querySelector('[data-tool-group-summary-icon]')).toBeInTheDocument()
    const panel = document.getElementById(toggle.getAttribute('aria-controls')!)
    expect(panel?.querySelector('[data-tool-group-child-icon]')).toBeInTheDocument()

    await user.click(toggle)
    await user.click(toggle)
    expect(toggle).toHaveAttribute('aria-expanded', 'true')

    rerender(
      <RunActivityTimeline
        messageScopeId="message-1"
        renderItem={renderTimelineItem}
        items={[
          tool({
            callId: 'read-1',
            label: 'Read ledger',
            collapseKind: 'read',
            capabilityKind: 'read',
            executionGroup: {
              id: 'parallel-mixed',
              mode: 'parallel',
              index: 0,
              size: 2,
            },
          }),
          tool({
            callId: 'search-1',
            label: 'Searched market',
            collapseKind: 'search',
            capabilityKind: 'search',
            executionGroup: {
              id: 'parallel-mixed',
              mode: 'parallel',
              index: 1,
              size: 2,
            },
          }),
        ]}
      />
    )

    expect(screen.getByRole('button', { name: /Read 1 book, searched 1 source/i })).toHaveAttribute(
      'aria-expanded',
      'true'
    )
  })

  it('collapses a completed parallel group when there is no user override', () => {
    const active = tool({
      callId: 'call-1',
      label: 'Calling Account Search',
      collapseKind: 'search',
      capabilityKind: 'search',
      state: 'running',
      userFacingName: 'Account Search',
      executionGroup: {
        id: 'parallel-auto',
        mode: 'parallel',
        index: 0,
        size: 2,
      },
    })
    const { rerender } = render(
      <RunActivityTimeline
        messageScopeId="message-1"
        renderItem={renderTimelineItem}
        items={[active]}
      />
    )
    expect(screen.getByRole('button', { name: /Searching Account Search/i })).toHaveAttribute(
      'aria-expanded',
      'true'
    )

    rerender(
      <RunActivityTimeline
        messageScopeId="message-1"
        renderItem={renderTimelineItem}
        items={[
          tool({
            callId: 'call-1',
            label: 'Searched accounts',
            collapseKind: 'search',
            capabilityKind: 'search',
            executionGroup: {
              id: 'parallel-auto',
              mode: 'parallel',
              index: 0,
              size: 2,
            },
          }),
          tool({
            callId: 'call-2',
            label: 'Searched transactions',
            collapseKind: 'search',
            capabilityKind: 'search',
            executionGroup: {
              id: 'parallel-auto',
              mode: 'parallel',
              index: 1,
              size: 2,
            },
          }),
        ]}
      />
    )

    expect(screen.getByRole('button', { name: /Searched 2 sources/i })).toHaveAttribute(
      'aria-expanded',
      'false'
    )
  })

  it('uses non-tool items as group boundaries and groups adjacent sequential tools', () => {
    const grouped = (callId: string, index: number): ToolItem =>
      tool({
        callId,
        label: `Searched ${callId}`,
        collapseKind: 'search',
        capabilityKind: 'search',
        executionGroup: {
          id: 'parallel-boundary',
          mode: 'parallel',
          index,
          size: 2,
        },
      })
    const { container, rerender } = render(
      <RunActivityTimeline
        messageScopeId="message-1"
        renderItem={renderTimelineItem}
        items={[
          grouped('first-a', 0),
          grouped('first-b', 1),
          {
            kind: 'commentary',
            itemId: 'boundary',
            phase: 'commentary',
            text: 'Boundary',
            completedAtMs: 1,
          },
          grouped('second-a', 0),
          grouped('second-b', 1),
        ]}
      />
    )

    expect(container.querySelectorAll('[data-parallel-tool-group]')).toHaveLength(2)

    rerender(
      <RunActivityTimeline
        messageScopeId="message-1"
        renderItem={renderTimelineItem}
        items={[
          tool({
            callId: 'legacy-1',
            label: 'Legacy one',
            collapseKind: 'default',
          }),
          tool({
            callId: 'sequential-1',
            label: 'Sequential one',
            collapseKind: 'default',
            executionGroup: {
              id: 'sequential',
              mode: 'sequential',
              index: 0,
              size: 2,
            },
          }),
        ]}
      />
    )

    expect(container.querySelector('[data-parallel-tool-group]')).not.toBeInTheDocument()
    expect(container.querySelectorAll('[data-run-timeline-item="tool"]')).toHaveLength(0)
    expect(container.querySelector('[data-consecutive-tool-group]')).toBeInTheDocument()
  })

  it('seals incomplete historical groups at later timeline boundaries', () => {
    const { container } = render(
      <RunActivityTimeline
        messageScopeId="message-incomplete-history"
        renderItem={renderTimelineItem}
        items={[
          tool({
            callId: 'visible-only',
            label: 'Read expenses',
            collapseKind: 'read',
            capabilityKind: 'read',
            executionGroup: {
              id: 'parallel-with-hidden-member',
              mode: 'parallel',
              index: 0,
              size: 2,
            },
          }),
          {
            kind: 'commentary',
            itemId: 'after-group',
            phase: 'commentary',
            text: 'The visible work is complete.',
            completedAtMs: 1,
          },
        ]}
      />
    )

    expect(screen.queryByRole('button', { name: /Running 2 tools/i })).not.toBeInTheDocument()
    expect(container.querySelector('[data-parallel-tool-group]')).not.toBeInTheDocument()
    expect(screen.getByTestId('tool-row-visible-only')).toBeInTheDocument()
  })

  it('uses the observed visible count when a historical group is sealed', () => {
    render(
      <RunActivityTimeline
        messageScopeId="message-partial-history"
        renderItem={renderTimelineItem}
        items={[
          tool({
            callId: 'visible-a',
            label: 'Searched accounts',
            collapseKind: 'search',
            capabilityKind: 'search',
            executionGroup: {
              id: 'parallel-three-with-hidden-member',
              mode: 'parallel',
              index: 0,
              size: 3,
            },
          }),
          tool({
            callId: 'visible-b',
            label: 'Searched transactions',
            collapseKind: 'search',
            capabilityKind: 'search',
            executionGroup: {
              id: 'parallel-three-with-hidden-member',
              mode: 'parallel',
              index: 1,
              size: 3,
            },
          }),
          {
            kind: 'verification',
            itemId: 'verification-after-group',
            verifier: 'guardian',
            status: 'passed',
            summary: 'Verified.',
            step: {
              type: 'log',
              agent: 'guardian',
              action: 'Verification passed',
            },
          },
        ]}
      />
    )

    expect(screen.getByRole('button', { name: /Searched 2 sources/i })).toHaveAttribute(
      'aria-expanded',
      'false'
    )
    expect(screen.queryByRole('button', { name: /Running 3 tools/i })).not.toBeInTheDocument()
  })

  it('summarizes mixed capability metadata without reading labels or tool names', async () => {
    const user = userEvent.setup()
    render(
      <RunActivityTimeline
        messageScopeId="message-semantic-mix"
        renderItem={renderTimelineItem}
        items={[
          tool({
            callId: 'analysis-1',
            label: 'Read expenses',
            collapseKind: 'read',
            capabilityKind: 'analysis',
            toolName: 'ledger_recent_spending_read',
            executionGroup: {
              id: 'semantic-mix',
              mode: 'parallel',
              index: 0,
              size: 2,
            },
          }),
          tool({
            callId: 'read-1',
            label: 'Loaded expense model',
            collapseKind: 'default',
            capabilityKind: 'read',
            toolName: 'quant_get_expenses',
            executionGroup: {
              id: 'semantic-mix',
              mode: 'parallel',
              index: 1,
              size: 2,
            },
          }),
        ]}
      />
    )

    const toggle = screen.getByRole('button', {
      name: /Loaded 1 tool, read 1 book/i,
    })
    expect(toggle.querySelector('[data-tool-group-summary]')).toBeInTheDocument()
    expect(toggle.querySelector('[data-tool-group-summary-verb]')).toHaveTextContent('Loaded')
    expect(toggle.querySelector('[data-tool-group-summary-icon]')).toBeInTheDocument()
    await user.click(toggle)
    const panel = document.getElementById(toggle.getAttribute('aria-controls')!)
    expect(panel).not.toHaveClass('pl-6')
    expect(panel?.querySelector('[data-tool-group-child-icon]')).toBeInTheDocument()
  })
})
