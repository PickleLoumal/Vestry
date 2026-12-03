import { vqlActivity } from '../vqlActivity'
import { pluginActivityLabel } from '@/lib/pluginPresentation'
import { WebSearchActivity } from '../WebSearchActivity'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { MaterializedToolEvidence } from '@vestry/runtime-contracts'
import { beforeAll, describe, expect, it, vi } from 'vitest'

vi.mock('@/hooks/useReportingCurrency', () => ({
  useReportingCurrency: () => ({ currency: 'HKD' }),
}))

import { RunActivityTimeline } from '../RunActivityTimeline'
import type { RunTimelineRenderContext } from '../RunActivityTimeline'
import { ToolActivityRow } from '../ThinkingBlock'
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
      <WebSearchActivity item={item} active={context.isActive} />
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
    expect(screen.getByText('market outlook')).toBeInTheDocument()
    expect(screen.getByText('Hang Seng outlook')).toBeInTheDocument()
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
    expect(screen.getByRole('button', { name: 'Searched market outlook' })).toBeInTheDocument()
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

    const toggle = screen.getByRole('button', { name: 'Found earnings guidance' })
    await user.click(toggle)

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
    expect(screen.queryByText(/2026-08-23/)).not.toBeInTheDocument()
    expect(screen.queryByText(/2026-08-22/)).not.toBeInTheDocument()
    expect(screen.getByText(/example.com/)).toBeInTheDocument()
    expect(screen.getByText(/example.net/)).toBeInTheDocument()
  })

  it('replays a recorded page read using its URL instead of the old transport label', () => {
    const url = 'https://www.ird.gov.hk/example'
    render(<ToolActivityRow
      step={{ type: 'log', agent: 'orchestrator', action: 'Read page (HTTP None)', metadata: {
        tool: 'web_fetch', status: 'success', summary: 'Read page (HTTP None)',
        output: { url, title: 'Tax guidance', status_code: 200 }
      } }}
    />)
    expect(screen.getByText(url)).toBeInTheDocument()
    expect(screen.getByText('Read')).toBeInTheDocument()
    expect(screen.queryByText(/HTTP None/)).not.toBeInTheDocument()
  })

  it('shows the supplied URL and the retrieval failure in the existing web activity', async () => {
    const user = userEvent.setup()
    const url = 'https://www.ird.gov.hk/example'
    const reason = 'The retrieval service is rate-limited.'
    render(<ToolActivityRow
      step={{ type: 'log', agent: 'orchestrator', action: 'web_search', metadata: { tool: 'web_search' } }}
      details={{ status: 'error', arguments: { url }, output: { error: true, summary: reason } }}
    />)
    await user.click(screen.getByRole('button', { name: `Could not read ${url}` }))
    expect(screen.getByRole('alert')).toHaveTextContent(reason)
    expect(screen.queryByText(/HTTP None/)).not.toBeInTheDocument()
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

    await user.click(screen.getByRole('button', { name: /Searched Hong Kong to Norway flights/i }))
    expect(screen.getByRole('link', { name: 'December flight fares' })).toHaveAttribute(
      'href',
      'https://travel.example/flights'
    )
    expect(screen.queryByText(/2026-08-23/)).not.toBeInTheDocument()
    expect(screen.getByText(/travel.example/)).toBeInTheDocument()
    expect(screen.getByText('Hong Kong to Norway flights')).toBeInTheDocument()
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
      name: 'Search failed market outlook',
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


















})


describe('mixed tool summaries', () => {
  it('names native query selections, described relations and committed batch actions', () => {
    const build = (toolName: string, args: Record<string, unknown>) => {
      const entry = tool({ callId: toolName, toolName, state:'success', label:null, collapseKind:'default' })
      entry.details = {status:'success', arguments: args, output: {}}
      return entry
    }
    render(<RunActivityTimeline active={false} messageScopeId="native-vql" items={[
      build('vql_query', {domain:'transaction', where: [{field:'transaction_date', value:'2026-12-02'}]}),
      build('vql_describe', {domain:'transaction', view:'classification'}),
      build('vql_write', {commands:[{domain:'account', action:'update'}, {domain:'transaction', action:'insert'}]}),
    ]} renderItem={renderTimelineItem}/>)
    expect(screen.getByRole('button', {name:/queried.*2026-12-02.*transactions.*read vql schema transactions classification.*executed vql accounts update, transactions insert/i})).toBeVisible()
  })

  it('counts failed calls without reporting a successful query or a Gmail request', () => {
    const query = tool({ callId: 'query', toolName: 'analysis_exec', collapseKind: 'default', label: null, state: 'error' })
    query.details = { status: 'error', output: { status: 'failed', vql_activity: [{ operation: 'query' }] } }
    const gmail = tool({ callId: 'mail', toolName: 'gmail_search_emails', collapseKind: 'search', label: null, state: 'error' })
    render(<RunActivityTimeline active={false} messageScopeId="failed-group"
      items={[query, gmail]} renderItem={renderTimelineItem} />)
    expect(screen.getByRole('button', { name: '2 tool calls failed' })).toBeInTheDocument()
  })

  it('keeps a completed read and a later command failure from the same tool call', () => {
    const report = tool({callId:'report', toolName:'analysis_exec', state:'error', label:null, collapseKind:'default'})
    report.details = {status:'error', output:{
      status:'failed', vql_activity:[
        {operation:'query',completed:true,queries:[{domain:'transaction'}]},
        {operation:'write',completed:false,targets:['payment.pay_statement']},
      ],
    }}
    const next = tool({callId:'inspect',toolName:'analysis_exec', label:null, collapseKind:'default'})
    next.details = {status:'success',output:{status:'succeeded'}}
    render(<RunActivityTimeline active={false} messageScopeId="read-before-failure"
      items={[report,next]} renderItem={renderTimelineItem}/>)
    expect(screen.getByRole('button',{name:'Queried Transactions, command failed, ran a command'})).toBeVisible()
  })

  it('separates a successful read from a failed report in the same activity group', () => {
    const command = (callId: string, status: 'succeeded' | 'failed', target: string) => {
      const item = tool({callId, toolName:'analysis_exec', label:null, collapseKind:'default', capabilityKind:'command'})
      item.details = {status:'success', output:{
        status, vql_activity:[{operation:'query', targets:[target]}],
      }}
      return item
    }
    render(<RunActivityTimeline active={false} messageScopeId="partial-success"
      items={[command('read','succeeded','transaction'),command('report','failed','budget.definition')]}
      renderItem={renderTimelineItem}/>)
    expect(screen.getByRole('button', { name: /queried .*transactions, command failed/i })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /queried .*budgets/i })).not.toBeInTheDocument()
  })

  it.each([
    ['messages_search_messages', 'Messages', 'Searching messages'],
    ['gmail_search_emails', 'Gmail', 'Searching emails'],
  ])('keeps the %s summary readable after a long query finishes', async (toolName, name, runningLabel) => {
    const user = userEvent.setup()
    const query = tool({
      callId: 'ledger', toolName: 'analysis_exec', label: null,
      collapseKind: 'default', capabilityKind: 'command',
    })
    query.details = {
      status: 'success',
      output: {
        status: 'succeeded',
        vql_activity: [{
          operation: 'query',
          queries: [
            { name: 'defaults', domain: 'transaction', view: 'defaults', parameters: { query: '八达通充值' } },
            { name: 'tags', domain: 'transaction', view: 'suggested_tags', parameters: { query: '八达通充值' } },
            { name: 'accounts', domain: 'account', view: 'default', parameters: {} },
          ],
        }],
      },
    }
    const plugin = (state: 'running' | 'success') => tool({
      callId: 'plugin', toolName, label: null, collapseKind: 'search',
      capabilityKind: 'search', state,
    })
    const timeline = (state: 'running' | 'success') => (
      <RunActivityTimeline
        active={state === 'running'}
        messageScopeId="mixed-summary"
        items={[query, plugin(state)]}
        renderItem={renderTimelineItem}
      />
    )
    const { rerender } = render(timeline('running'))
    const header = screen.getByRole('button', { name: runningLabel })
    expect(header).toHaveTextContent(runningLabel)

    rerender(timeline('success'))
    const label = `Queried Transactions defaults (八达通充值); Transactions suggested tags (八达通充值); Accounts, used ${name}`
    expect(screen.getByRole('button', { name: label })).toBe(header)
    expect(header.textContent).toBe(label)
    expect(header.querySelector('img')).toBeNull()
    expect(header).toHaveAttribute('aria-expanded', 'false')

    await user.click(header)
    expect(header).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getAllByTestId(/^tool-row-/).map(row => row.dataset.testid)).toEqual([
      'tool-row-ledger', 'tool-row-plugin',
    ])
    expect(screen.getAllByAltText(`${name} plugin icon`)).toHaveLength(1)
  })

  it.each([
    ['messages_search_messages', 'Messages'],
    ['gmail_search_emails', 'Gmail'],
  ])('shows one leading logo for a group belonging to %s', (toolName, name) => {
    render(<RunActivityTimeline
      messageScopeId="shared-plugin"
      items={['first', 'second'].map(callId => tool({
        callId, toolName, label: null, collapseKind: 'search', capabilityKind: 'search',
      }))}
      renderItem={renderTimelineItem}
    />)
    const header = screen.getByRole('button', { name: `Used ${name}` })
    expect(header.textContent).toBe(`Used ${name}`)
    expect(within(header).getAllByAltText(`${name} plugin icon`)).toHaveLength(1)
  })
})

describe('Gmail plugin activities', () => {
  it('hides discovery and keeps each Gmail call once, with a logo through completion and failure', () => {
    const discovery = tool({ callId: 'discover-gmail', toolName: 'tool_search',
      userFacingName: 'Tool Search', label: null, collapseKind: 'search', capabilityKind: 'search' })
    const gmail = (state: 'running' | 'success' | 'error') => tool({
      callId: 'gmail-search', toolName: 'gmail_search_emails', userFacingName: 'Gmail · search emails',
      label: null, collapseKind: 'read', capabilityKind: 'read', state,
    })
    const renderPlugin = (item: Exclude<RunTimelineItem, { kind: 'commentary' }>, context: RunTimelineRenderContext) =>
      item.kind === 'tool' ? <ToolActivityRow step={item.step} isActive={context.isActive}
        leadingVisual={context.leadingVisual} /> : null
    const timeline = (state: 'running' | 'success' | 'error') => <RunActivityTimeline
      items={[discovery, gmail(state)]} active={state === 'running'} messageScopeId="gmail"
      renderItem={renderPlugin} />
    const { container, rerender } = render(timeline('running'))
    expect(screen.getAllByText('Searching emails')).toHaveLength(1)
    expect(screen.getAllByAltText('Gmail plugin icon')).toHaveLength(1)
    expect(screen.queryByText('Tool Search')).not.toBeInTheDocument()
    expect(container.querySelector('[data-consecutive-tool-group]')).toBeNull()
    expect(container.textContent).not.toContain('gmail_search_emails')
    rerender(timeline('success'))
    expect(screen.getAllByText('Searched emails')).toHaveLength(1)
    expect(screen.queryByText('Searching emails')).not.toBeInTheDocument()
    expect(screen.getAllByAltText('Gmail plugin icon')).toHaveLength(1)
    rerender(timeline('error'))
    expect(screen.getAllByText('Failed to search emails')).toHaveLength(1)
    expect(screen.queryByText('Searched emails')).not.toBeInTheDocument()
  })
})


it('shows the Gmail activity label before display metadata arrives', () => {
  render(<ToolActivityRow isActive step={{ type: 'log', agent: 'orchestrator',
    action: 'Running gmail_search_emails', metadata: { tool: 'gmail_search_emails',
      call_id: 'early-gmail', arguments: { query: 'in:inbox' } } }} />)
  expect(screen.getByRole('button', {name: 'Searching emails "in:inbox"'})).toBeInTheDocument()
  expect(screen.queryByText('Running gmail_search_emails')).not.toBeInTheDocument()
})

it('keeps scheduler batches flat with stable rows in first-seen order', () => {
  const make = (id: string, index: number, state: 'running' | 'success' = 'success') => tool({
    callId: id, label: id, collapseKind: 'default', state,
    executionGroup: {id: 'batch', mode: 'parallel', index, size: 2},
  })
  const timeline = (items: RunTimelineItem[], active = false) => <RunActivityTimeline
    items={items} active={active} messageScopeId="schedule" renderItem={renderTimelineItem}/>
  const {container, rerender} = render(timeline([make('second', 1, 'running')], true))
  const originalRow = screen.getByTestId('tool-row-second')
  rerender(timeline([
    make('second', 1),
    {kind: 'commentary', itemId: 'between', phase: 'commentary', text: 'Checking the next source', completedAtMs: 1},
    make('first', 0),
  ]))
  expect(screen.getByTestId('tool-row-second')).toBe(originalRow)
  expect(screen.getAllByTestId(/^tool-row-/).map(row => row.dataset.testid)).toEqual(['tool-row-second', 'tool-row-first'])
  expect([...container.querySelectorAll('[data-run-timeline-item]')].map(row => row.getAttribute('data-run-timeline-item'))).toEqual(['tool', 'commentary', 'tool'])
  expect(container.querySelector('[data-parallel-tool-group]')).toBeNull()
  expect(screen.queryByText(/tasks completed/)).not.toBeInTheDocument()
  expect(screen.queryByRole('button')).not.toBeInTheDocument()
})

it('retains checking and failure activities but drops completed preparation scaffolding', () => {
  const renderItem = vi.fn((item: Exclude<RunTimelineItem,{kind:'commentary'}>) => <span>{item.kind === 'work_activity' ? item.activityKey : item.kind}</span>)
  render(<RunActivityTimeline messageScopeId="prep" renderItem={renderItem} items={[
    {kind:'work_activity',itemId:'prep',activityKey:'preparing',status:'completed',durationMs:1,metadata:{}},
    {kind:'work_activity',itemId:'check',activityKey:'checking_evidence',status:'completed',durationMs:1,metadata:{}},
    {kind:'work_activity',itemId:'failure',activityKey:'assembling_context',status:'failed',durationMs:1,metadata:{}},
  ]}/> )
  expect(screen.queryByText('preparing')).not.toBeInTheDocument()
  expect(screen.getByText('checking_evidence')).toBeInTheDocument()
  expect(screen.getByText('assembling_context')).toBeInTheDocument()
})

it('summarizes actual actions without exposing scheduler counts', async () => {
  const user = userEvent.setup()
  render(<RunActivityTimeline messageScopeId="semantic" renderItem={renderTimelineItem} items={[
    tool({callId:'load',label:null,collapseKind:'default',capabilityKind:'analysis'}),
    tool({callId:'read',label:null,collapseKind:'read',capabilityKind:'read'}),
    tool({callId:'cmd',label:null,collapseKind:'default',capabilityKind:'command'}),
  ]}/>)
  const toggle = screen.getByRole('button',{name:'Called a tool, read Tool read, ran a command'})
  expect(toggle).toHaveAttribute('aria-expanded','false')
  expect(screen.queryByText(/tasks completed/)).not.toBeInTheDocument()
  await user.click(toggle)
  expect(screen.getAllByTestId(/^tool-row-/).map(row => row.dataset.testid)).toEqual(['tool-row-load','tool-row-read','tool-row-cmd'])
})

it('keeps web results compact and lets users reveal the remaining sources', async () => {
  const user = userEvent.setup()
  render(<WebSearchActivity active={false} item={webSearch({itemId:'many',status:'completed',query:'news',sources:
    Array.from({length:5},(_,index)=>({url:`https://example${index}.com/news`,title:`Source ${index}`}))
  })}/>)
  expect(screen.queryByRole('link')).not.toBeInTheDocument()
  await user.click(screen.getByRole('button',{name:'Searched news'}))
  expect(screen.getAllByRole('link')).toHaveLength(3)
  await user.click(screen.getByRole('button',{name:'+2 more'}))
  expect(screen.getAllByRole('link')).toHaveLength(5)
  expect(screen.queryByRole('button',{name:'+2 more'})).not.toBeInTheDocument()
})

it('labels a malformed historical plan and a local Gmail rejection', () => {
  const malformed = {
    vql_activity: [{ operation: 'query', queries: [{ view: { name: 'accounts' } }] }],
  }
  expect(vqlActivity(malformed)?.target).toBe('VQL')
  const rejected = { recovery: { code: 'search_required' } }
  expect(pluginActivityLabel('gmail_search_emails', 'error', {}, rejected))
    .toBe('Gmail tool was not active')
})
