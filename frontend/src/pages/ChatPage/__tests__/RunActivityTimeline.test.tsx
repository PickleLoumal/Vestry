import { VqlEvidenceReader } from '../vqlEvidence'
import { nativeVqlPresentation, vqlActivity } from '../vqlActivity'
import { pluginActivityLabel } from '@/lib/pluginPresentation'
import { WebSearchActivity } from '../WebSearchActivity'
import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { MaterializedToolEvidence } from '@vestry/runtime-contracts'
import { beforeAll, describe, expect, it, vi } from 'vitest'

vi.mock('@/hooks/useReportingCurrency', () => ({
  useReportingCurrency: () => ({ currency: 'HKD' }),
}))

import { RunActivityTimeline } from '../RunActivityTimeline'
import { activePreparationLabel } from '../workActivity'
import { finishTimelineTools, mergeRunTimelineItems, runTimelineFromThinkingSteps, runtimeEventToRunTimelineItems } from '../chatStreamUtils'
import type { RunTimelineRenderContext } from '../RunActivityTimeline'
import { ThinkingBlock, ToolActivityRow } from '../ThinkingBlock'
import type { RunTimelineItem, WorkActivityItem } from '../types'

it('replays document receipts through the same activity descriptions as live results', async () => {
  const steps = [
    {tool: 'view_image', output: {image: {name: 'Ticket.png', width: 19, height: 7}}},
    {tool: 'spreadsheet_read', output: {name: 'Plan.xlsx', sheet: 'Travel', range: 'B4:C8', action: 'read'}},
  ].map(({tool, output}) => ({
    type: 'log' as const, agent: 'orchestrator', action: `Completed ${tool}`,
    metadata: {tool, call_id: tool, status: 'success', output},
  }))
  const view = (history: boolean) => <ThinkingBlock steps={history ? steps : []}
    runTimeline={history ? [] : steps.flatMap(({metadata}) => runtimeEventToRunTimelineItems({
      event: 'tool_result', call_id: metadata.tool, tool_name: metadata.tool, output: metadata.output,
      run_id: 'run', sequence: 1, status: 'success', summary: 'Tool completed', duration_ms: 1,
    } as Parameters<typeof runtimeEventToRunTimelineItems>[0]))} startTime={0} isComplete={history} collapseOnComplete={false} />
  for (const history of [false, true]) {
    const rendered = render(view(history))
    expect(screen.queryByText(/Completed (view_image|spreadsheet_read)/)).toBeNull()
    await userEvent.click(screen.getByRole('button', {name: 'Documents'}))
    for (const [title, detail] of [['Read Ticket.png', '19 × 7'],
      ['Read Plan.xlsx · Travel!B4:C8', 'B4:C8']]) {
      const row = screen.getAllByRole('button', {name: title}).at(-1)!
      if (row.getAttribute('aria-expanded') !== 'true') await userEvent.click(row)
      expect(screen.getByText(detail)).toBeVisible()
    }
    rendered.unmount()
  }
})

it.each([false, true])('describes recorded automation reads and discloses their targets (history=%s)', async history => {
  const cases = [
    { output: {action: 'list', automations: [{name: 'Weekly review'}], total: 3}, label: 'Searched automations', detail: 'Weekly review' },
    { output: {automation: {name: 'Weekly review', execution_config: {enabled_tool_names: ['vql_query']}}}, label: 'Read automation configuration · Weekly review', detail: 'VQL Query' },
    { output: {items: [{name: 'Ledger query', capability_kind: 'read'}], total: 1}, label: 'Searched available automation tools', detail: 'Ledger query' },
    { output: {action: 'skills', items: [], total: 0}, label: 'Searched available automation skills', detail: 'No results' },
    { output: {runs: [{id: 'run-123', status: 'completed'}], total: 15}, label: 'Read run history', detail: 'run-123' },
    { output: {content: 'Previous reconciliation'}, label: 'Read automation memory', detail: 'Previous reconciliation' },
  ]
  for (const {output, label, detail} of cases) {
    const metadata = {tool: 'automation_query', call_id: 'call-1', output, status: 'success', summary: 'Old pagination summary'}
    const rendered = render(<ThinkingBlock steps={history ? [{type: 'log', agent: 'orchestrator', action: metadata.summary, metadata}] : []}
      runTimeline={history ? [] : runtimeEventToRunTimelineItems({
        event: 'tool_result', run_id: 'run', sequence: 1, call_id: metadata.call_id, tool_name: metadata.tool,
        output, status: 'success', summary: metadata.summary, duration_ms: 1,
      } as Parameters<typeof runtimeEventToRunTimelineItems>[0])} startTime={0} isComplete={history} collapseOnComplete={false} />)
    await userEvent.click(screen.getByRole('button', {name: label}))
    const table = screen.getByRole('table')
    expect(table).toHaveClass('vestry-answer-table')
    expect(within(table).getByText(detail, {exact: false})).toBeVisible()
    if (output.action === 'list') expect(table).toHaveTextContent('Showing 1 of 3')
    if ('automation' in output) expect(table).not.toHaveTextContent('Weekly review')
    expect(table).not.toHaveTextContent(/0 \/ 0|1 \/ 1|vql_query/)
    expect(screen.queryByText(metadata.summary)).toBeNull()
    rendered.unmount()
  }
})

it.each([false, true])('shows a queued automation and its recorded run history in tables (history=%s)', async history => {
  const created = '2026-12-07T13:00:40.533189+00:00'
  const run = { id: 'run-1', status: 'queued', created_at: created }
  const calls = [
    { tool: 'automation_manage', arguments: {action: 'run_now'}, output: {summary: 'Queued Automation run.', run} },
    { tool: 'automation_query', arguments: {action: 'runs'}, output: {runs: [{...run, status: 'failed', error: 'Stopped by owner'}], total: 17} },
  ]
  const steps = calls.map(call => ({type: 'log' as const, agent: 'orchestrator', action: 'Tool completed',
    metadata: {...call, call_id: call.tool, status: 'success'}}))
  const timeline = steps.flatMap(({metadata}, sequence) => runtimeEventToRunTimelineItems({
    ...metadata, event: 'tool_result', run_id: 'run', sequence, tool_name: metadata.tool, duration_ms: 1,
  } as Parameters<typeof runtimeEventToRunTimelineItems>[0]))
  render(<ThinkingBlock steps={history ? steps : []} runTimeline={history ? [] : timeline}
    startTime={0} isComplete={history} collapseOnComplete={false}/>)
  await userEvent.click(screen.getByRole('button', {name: 'Automations'}))
  for (const title of ['Automation run · Queued', 'Read run history']) {
    await userEvent.click(screen.getByRole('button', {name: title}))
  }
  const [queued, runs] = screen.getAllByRole('table')
  const localTime = new Date(created).toLocaleString(navigator.language, {dateStyle: 'medium', timeStyle: 'short', timeZone: 'Asia/Hong_Kong'})
  expect(queued).toHaveTextContent('Queued')
  expect(queued).toHaveTextContent(localTime)
  expect(runs).toHaveTextContent('Showing 1 of 17')
  expect(runs).toHaveTextContent('Stopped by owner')
  expect(runs).not.toHaveTextContent(created)
})

it.each([false, true])('keeps receipt targets, search limits and group failures across replay (history=%s)', async history => {
  for (const failedFirst of [false, true]) {
    const success = tool({callId:'found', toolName:'spreadsheet_read', state:'success',
      label:'Read Wrong.xlsx', collapseKind:'read', capabilityKind:'read'})
    success.display = {...success.display!, label_source:'model'}
    const failure = tool({callId:'error', toolName:'spreadsheet_read', state:'error',
      label:null, collapseKind:'read', capabilityKind:'read'})
    const empty = tool({callId:'empty', toolName:'spreadsheet_read', state:'success',
      label:null, collapseKind:'read', capabilityKind:'read'})
    const outputs: Record<string, Record<string, unknown>> = {
      found:{action:'search', name:'Actual.xlsx', sheet:'Paris', range:'A1:B5', query:'fare', cell_count:1, truncated:true},
      empty:{action:'search', name:'Actual.xlsx', sheet:'Paris', range:'B8:C9', query:'fare', cell_count:0, truncated:false},
      error:{message:'Could not open file'},
    }
    const calls = failedFirst ? [failure, empty, success] : [success, empty, failure]
    const steps = calls.map(i => ({...i.step, metadata:{...i.step.metadata, display:i.display, output:outputs[i.callId]}}))
    const live = calls.flatMap(i => runtimeEventToRunTimelineItems({event:'tool_result', run_id:'run',
      sequence:1, call_id:i.callId, tool_name:i.toolName, output:outputs[i.callId], status:i.display!.state,
      display:i.display, summary:'Tool completed', duration_ms:1} as Parameters<typeof runtimeEventToRunTimelineItems>[0]))
    const view = render(<ThinkingBlock steps={history ? steps : []} runTimeline={history ? [] : live}
      startTime={0} isComplete={history} collapseOnComplete={false}/>)
    await userEvent.click(screen.getByRole('button', {name:'Documents'}))
    for (const [area, detail] of [['A1:B5','1 match · truncated'], ['B8:C9','0 matches']]) {
      await userEvent.click(screen.getByRole('button', {name:'Searched Actual.xlsx · Paris!' + area}))
      await waitFor(() => expect(screen.getByText(new RegExp(detail))).toBeVisible())
    }
    expect(screen.queryByText('Read Wrong.xlsx')).toBeNull()
    view.unmount()
  }
})

it('uses the same selection title for relation shorthand and its normalized program', () => {
  const dates = [
    { field: 'transaction_date', op: 'gte', value: '2026-11-01' },
    { field: 'transaction_date', op: 'lte', value: '2026-11-30' },
    { field: 'transaction_type', op: 'eq', value: 'expense' },
  ]
  const where = [...dates, { field: 'category', op: 'is_null' }]
  const aggregates = [{ name: 'total', op: 'sum', field: 'amount' }, { name: 'n', op: 'count', field: 'amount' }]
  const selection = { where, aggregates }
  const canonical = { queries: [{ name: 'source', domain: 'transaction', view: 'default' }],
    views: [{ name: 'selected', source: 'source', ...selection }] }
  for (const args of [{ domain: 'transaction', ...selection }, { program: canonical }]) {
    expect(nativeVqlPresentation('vql_query', args, {}, 'success').label)
      .toBe('Queried Expenses')
  }
  const ids = ['d940e6ab-057d-4ce7-b3b8-11c66746e4e9']
  const alternatives = ['Lane Crawford', 'Cova', '松本清'].map(value => ({ field: 'description', op: 'contains', value }))
  const args = { domain: 'transaction', where: [{ op: 'or', predicates: alternatives }, { field: 'transaction_id', op: 'in', value: ids }] }
  expect(nativeVqlPresentation('vql_query', args, {}, 'success').label)
    .toBe('Queried Transactions')
})

it('names the published calculation and leaves intermediate expressions in its detail', () => {
  const args = {program: {metrics: [
    {name: 'total', expression: 'x + y'}, {name: 'savings_rate', expression: 'total / income'},
  ], outputs: ['savings_rate']}}
  expect(nativeVqlPresentation('vql_query', args, {}, 'success').label).toBe('Calculated savings rate')
})

it.each([false, true])('keeps the memory action when a phase groups sixteen receipts (history=%s)', async history => {
  const scope = { schema_version: 2, group:'memory', group_title:{running:'Reviewing memory', completed:'Reviewed memory'},
    capability_kind:'read', user_facing_name:'List memory', interaction_kind:'none', activity_surface:'work', result_surface:'work',
    state:'success', collapse_kind:'list', result_kind:'text' }
  const steps = ['update_running_summary', ...Array<string>(16).fill('memories_list')].map((name,i) => ({
    type:'log' as const, agent:'orchestrator', action:'Tool completed', metadata:{
      tool:name, call_id:`call-${i}`, status:'success', duration_ms:1,
      display:i ? scope : { ...scope, hidden:true }, arguments:i ? {} : {running:'Checking topics'},
      output:i ? {entries:[]} : {running:'Checking topics'},
    },
  }))
  const live = steps.flatMap(({metadata}, i) => runtimeEventToRunTimelineItems({
    event:'tool_result', sequence:i + 1, run_id:'memory', call_id:metadata.call_id, tool_name:metadata.tool,
    status:'success', arguments:metadata.arguments, display:metadata.display, summary:'Tool completed', output:metadata.output, duration_ms:1,
  } as Parameters<typeof runtimeEventToRunTimelineItems>[0]))
  const items = history ? runTimelineFromThinkingSteps(steps) : live
  render(<RunActivityTimeline items={items} active={!history} messageScopeId="memory" renderItem={renderTimelineItem} />)
  const header = screen.getByRole('button', {name:'Checking topics'})
  await userEvent.click(header)
  expect(screen.getAllByTestId(/^tool-row-/)).toHaveLength(16)
})

it('distinguishes a rejected batch from a failed execution and counts each action', () => {
  const revise = { domain: 'transaction', action: 'revise' }
  const args = { commands: [revise, {domain: 'transaction', action: 'insert'}, ...Array(5).fill(revise)] }
  const title = 'Transactions revise × 6, Transactions insert'
  expect(nativeVqlPresentation('vql_write', args, {}, 'error', {execution_state: 'not_started'}).label)
    .toBe(title + ' · not started')
  expect(nativeVqlPresentation('vql_write', args, {}, 'error').label).toBe(title + ' · failed')
})

it('does not rerender an unchanged timeline when its parent clock ticks', () => {
  const items: RunTimelineItem[] = [
    {
      kind: 'error',
      itemId: 'reason-1',
      message: 'Reasoning',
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
      items={[{ ...items[0], message: 'New message' } as RunTimelineItem]}
      active
      messageScopeId="clock"
      renderItem={renderItem}
    />
  )
  expect(renderItem).toHaveBeenCalledTimes(1)
})

it('uses an iconless group heading for reasoning and leaves no entry on replay', () => {
  // Saved versions can still contain the old Markdown field.
  const summary = { kind: 'reasoning_summary' as const, itemId: 'thought', text: '**Checking dates**', completedAtMs: null }
  const view = (items: RunTimelineItem[], active: boolean) =>
    <RunActivityTimeline items={items} active={active} messageScopeId="thought" renderItem={() => null} />
  const {container, rerender} = render(view([summary], true))
  const heading = screen.getByRole('status', {name: 'Thinking'})
  expect(heading.closest('[data-work-entry]')).toHaveAttribute('data-work-enter')
  expect(heading).not.toHaveAttribute('aria-controls')
  expect(heading.querySelector('[data-tool-icon-slot]')).toHaveAttribute('data-has-icon', 'false')
  expect(container).not.toHaveTextContent('Checking dates')
  const commentary: RunTimelineItem = {kind: 'commentary', itemId: 'progress', phase: 'commentary',
    text: 'Checking the statement.', completedAtMs: 2}
  rerender(view([summary, commentary], true))
  expect(screen.getByText('Checking the statement.')).toBeVisible()
  expect(container.querySelector('.vcw-activity-group')).toBeNull()
  rerender(view([summary, commentary, {...summary, itemId:'later', completedAtMs:3}], false))
  expect(container.querySelectorAll('[data-run-timeline-item]')).toHaveLength(1)
  expect(container).not.toHaveTextContent(/Thought|Thinking|Checking dates/)
})

it('rerenders only the changed tail of a long active timeline', () => {
  const history: RunTimelineItem[] = Array.from({ length: 100 }, (_, index) => ({
    kind: 'error',
    itemId: `past-${index}`,
    message: `Past message ${index}`,
  }))
  const renderItem = vi.fn((item: RunTimelineItem) => (
    <span>{item.kind === 'error' ? item.message : ''}</span>
  ))
  const timeline = (text: string) => (
    <RunActivityTimeline
      items={[...history, { kind: 'error', itemId: 'tail', message: text }]}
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
    renderItem.mock.calls.every(([item]) => item.kind === 'error' && item.itemId === 'tail')
  ).toBe(true)
  expect(screen.getByText('Past message 0')).toBeInTheDocument()
  expect(screen.getByText('Past message 99')).toBeInTheDocument()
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

it('fades a batched commentary and keeps the entering tool row when it becomes a group', () => {
  const view = (items: RunTimelineItem[], active = true) => (
    <RunActivityTimeline items={items} active={active} messageScopeId="entry" renderItem={renderTimelineItem} />
  )
  const message: RunTimelineItem = {
    kind: 'commentary', itemId: 'update', phase: 'commentary', text: 'Checking balances.', completedAtMs: 1,
  }
  const skill = tool({ callId: 'plan', toolName: 'Skill', label: 'Learned financial planning', collapseKind: 'skill' })
  const read = tool({ callId: 'balance', label: 'Reading balances', collapseKind: 'read', state: 'running' })
  const live = render(view([]))
  live.rerender(view([message, skill]))
  const commentary = screen.getByText(message.text).closest('[data-run-timeline-item]')
  const entry = screen.getByTestId('tool-row-plan').closest('[data-work-entry]')
  expect(commentary).toHaveAttribute('data-work-enter')
  expect(entry).toHaveAttribute('data-work-enter')

  live.rerender(view([message, skill, read]))
  expect(live.container.querySelector('[data-tool-activity-group]')).toBe(entry)
  expect(screen.getByText(message.text).closest('[data-run-timeline-item]')).toBe(commentary)
  expect(entry).toHaveAttribute('data-work-enter')
  live.unmount()

  const history = render(view([message, skill, read], false))
  expect(history.container.querySelector('[data-work-enter], .vcw-step-enter')).toBeNull()
})

it('keeps an independently expanded receipt mounted through a reasoning interval', () => {
  const skill = tool({callId:'skill', toolName:'Skill', label:'Read skill', collapseKind:'skill'})
  const summary: RunTimelineItem = {kind:'reasoning_summary', itemId:'review', completedAtMs:null}
  const view = (items: RunTimelineItem[]) => <RunActivityTimeline items={items} active messageScopeId="standalone"
    renderItem={() => <details><summary>Skill</summary>Finance manager</details>} />
  const {container, rerender} = render(view([skill]))
  const detail = container.querySelector('details')!
  detail.open = true
  rerender(view([skill, summary]))
  expect(screen.getByRole('status', {name:'Thinking'}).querySelector('[data-status-current]'))
    .toHaveClass('vestry-status-ink-live')
  expect(container.querySelector('details')).toBe(detail)
  expect(detail.open).toBe(true)
  rerender(view([skill, {...summary, completedAtMs:1}]))
  expect(screen.queryByRole('status', {name:'Thinking'})).toBeNull()
  expect(container.querySelector('details')).toBe(detail)
  expect(detail.open).toBe(true)
})

it('settles compaction in its open work group and preserves the following commentary boundary', () => {
  const first = tool({ callId: 'read', label: 'Read ledger', collapseKind: 'read' })
  const next = tool({ callId: 'follow-up', label: 'Search ledger', collapseKind: 'read' })
  const compaction = { kind: 'context_compaction', itemId: 'compact', source: 'automatic' } as const
  const commentary = { kind: 'commentary', itemId: 'update', phase: 'commentary',
    text: 'Found the totals.', completedAtMs: 10 } as const
  const view = (status: 'started' | 'completed', tail: RunTimelineItem[]) =>
    <RunActivityTimeline items={[first, { ...compaction, status }, ...tail]} active messageScopeId="compaction"
      renderItem={(item, context) => item.kind === 'context_compaction'
        ? <span data-testid="compaction-receipt">{item.status}</span> : renderTimelineItem(item, context)} />
  const { container, rerender } = render(view('started', []))
  const group = container.querySelector('[data-tool-activity-group]')!
  const toggle = within(group as HTMLElement).getByRole('button')
  act(() => toggle.click())
  const receipt = within(group as HTMLElement).getByTestId('compaction-receipt')
  expect(receipt).toHaveTextContent('started')
  rerender(view('completed', [commentary, next]))
  expect(toggle).toHaveAttribute('aria-expanded', 'true')
  expect(receipt).toHaveTextContent('completed')
  const message = screen.getByText('Found the totals.').closest('[data-run-timeline-item]')
  expect(group.nextElementSibling).toBe(message)
  expect(message?.nextElementSibling).toHaveAttribute('data-step-call', 'follow-up')
})

it('keeps calls with their starting phase when commentary arrives', async () => {
  const phase = (callId: string, running: string, completed: string) => {
    const item = tool({ callId, toolName: 'update_running_summary', label: null, collapseKind: 'default' })
    item.display = { ...item.display!, hidden: true }
    item.details = { status: 'success', arguments: { running, completed } }
    return item
  }
  const call = (callId: string, completedAtMs: number) => {
    const item = tool({ callId, label: callId, collapseKind: 'read' })
    item.details = { status: 'success', completedAtMs, output: { ok: true } }
    return item
  }
  const items = mergeRunTimelineItems([], [
    phase('stage-a', 'Checking the ledger', 'Checked the ledger'),
    call('read', 80),
    { kind: 'reasoning_summary', itemId: 'public', completedAtMs: 85 },
    call('pending', 180),
    { kind: 'commentary', itemId: 'progress', text: 'I found the receipt.', phase: 'commentary', startedAtMs: 100, completedAtMs: 102 },
    call('reconcile', 190),
    phase('stage-b', 'Checking the ledger', 'Checked the ledger'),
    call('audit', 200),
  ])
  const {container} = render(<RunActivityTimeline items={items} messageScopeId="phase-order" renderItem={renderTimelineItem} />)
  const rows = [...container.querySelector('[data-run-activity-timeline]')!.children]
  expect(rows).toHaveLength(4)
  expect(rows[1]).toHaveTextContent('I found the receipt.')
  const headers = screen.getAllByRole('button', { name: 'Checking the ledger' })
  expect(headers).toEqual([rows[0], rows[2], rows[3]].map(row => row.querySelector('button')))
  for (const header of headers) act(() => header.click())
  await waitFor(() => expect(within(rows[0] as HTMLElement).getByTestId('tool-row-read')).toBeVisible())
  expect(within(rows[0] as HTMLElement).queryByText('Thought')).toBeNull()
  expect(within(rows[0] as HTMLElement).getAllByTestId(/tool-row-/).map(el => el.dataset.testid)).toEqual(['tool-row-read', 'tool-row-pending'])
  expect(within(rows[2] as HTMLElement).getAllByTestId(/tool-row-/).map(el => el.dataset.testid)).toEqual(['tool-row-reconcile'])
  expect(within(rows[3] as HTMLElement).getByTestId('tool-row-audit')).toBeVisible()
  expect(container.textContent).not.toContain('update_running_summary')
})

it('shows the completed receipt through the pause until the next summary arrives', () => {
  vi.useFakeTimers()
  try {
    const running = tool({ callId: 'wait', toolName: 'vql_query', label: null, collapseKind: 'read', state: 'running' })
    running.details = { status: 'inProgress', arguments: { domain: 'account' } }
    const done: ToolItem = {
      ...running, display: { ...running.display!, state: 'success' },
      details: { ...running.details, status: 'success', output: { items: { accounts: { rows: [{ name: 'Savings' }] } } } },
    }
    const view = (items: RunTimelineItem[]) => (
      <RunActivityTimeline items={items} active messageScopeId="pause" renderItem={renderTimelineItem} />
    )
    const { container, rerender } = render(view([running]))
    const header = container.querySelector('button')!
    const originalLabel = header.getAttribute('aria-label')
    expect(originalLabel).toBe('Ledger')
    rerender(view([done]))
    act(() => vi.advanceTimersByTime(4999))
    expect(header).toHaveAccessibleName('Ledger')
    act(() => vi.advanceTimersByTime(2100))
    expect(container.querySelector('button')).toBe(header)
    expect(header).toHaveAccessibleName('Ledger')
    expect(container.querySelector('[data-run-waiting]')).toBeNull()
    rerender(view([done, { kind: 'reasoning_summary', itemId: 'next', completedAtMs: null }]))
    expect(screen.getByRole('button', { name: 'Thinking' })).toBe(header)
    expect(header.querySelector('[data-status-current]')).toHaveClass('vestry-status-ink-live')
    expect(screen.queryByRole('region', { name: 'Reasoning summary' })).toBeNull()
  } finally {
    vi.useRealTimers()
  }
})

it('uses one focusable heading across a query, a public summary and a calculation', () => {
  vi.useFakeTimers()
  try {
    const query = tool({ callId: 'accounts', toolName: 'vql_query', label: null, collapseKind: 'read' })
    query.details = { status: 'success', arguments: { domain: 'account' }, output: { items: { accounts: { columns: { name: {} }, rows: [{ name: 'Savings' }] } } } }
    const summary: RunTimelineItem = { kind: 'reasoning_summary', itemId: 'review',
      completedAtMs: null }
    const calc = tool({ callId: 'calc', toolName: 'vql_query', label: null, collapseKind: 'read', state: 'running' })
    calc.details = { status: 'inProgress', arguments: { program: { metrics: [{ name: 'net', expression: 'x - y' }], outputs: ['net'] } } }
    const view = (items: RunTimelineItem[], active = true) =>
      <RunActivityTimeline items={items} active={active} messageScopeId="handoff" renderItem={renderTimelineItem} />
    const { container, rerender } = render(view([query]))
    const header = container.querySelector('button')!
    const ink = header.querySelector('[data-status-current]')
    rerender(view([query, summary]))
    expect(header).toHaveAccessibleName('Thinking')
    expect(screen.queryByRole('region')).toBeNull()
    header.focus()
    const completed = { ...summary, completedAtMs: 1 }
    rerender(view([query, completed, calc]))
    act(() => vi.advanceTimersByTime(3550))
    expect(screen.getByRole('button', { name: 'Ledger' })).toBe(header)
    expect(header.querySelector('[data-status-current]')).toBe(ink)
    expect(header).toHaveFocus()
    expect(header).toHaveAccessibleName('Ledger')
    expect(screen.queryByRole('region')).toBeNull()
    rerender(view([query, completed, calc], false))
    expect(screen.queryByRole('button', { name: 'Thought' })).toBeNull()
    act(() => header.click())
    expect(screen.getAllByTestId(/tool-row-/).map(node => node.dataset.testid)).toEqual(['tool-row-accounts', 'tool-row-calc'])
    expect(screen.queryByText('Thought')).toBeNull()
  } finally {
    vi.useRealTimers()
  }
})

it.each([true, false])('keeps the current status on the group button while preserving its open state (%s)', async (open) => {
  const phase = tool({callId:'phase', toolName:'update_running_summary', label:null, collapseKind:'default'})
  phase.display = {...phase.display!, hidden:true}
  phase.details = {status:'success', arguments:{running:'Reading preferences', completed:'Reviewed finances'}}
  const call = (name: string, label: string) => {
    const item = tool({callId:name, toolName:'vql_query', label, collapseKind:'read'})
    item.display = {...item.display!, label_source:'model'}
    item.details = {status:'success', arguments:{domain:'account'}}
    return item
  }
  const calls = [phase,call('net','Checked net worth'),call('budget','Checked budgets')]
  const view = (items: RunTimelineItem[], active = true) => <RunActivityTimeline items={items}
    active={active} messageScopeId="phase-progress" renderItem={renderTimelineItem}/>
  const {container,rerender} = render(view(calls))
  const header = screen.getByRole('button',{name:'Reading preferences'})
  await userEvent.click(header)
  if (open) await userEvent.click(header)
  const first = screen.queryByTestId('tool-row-net')
  const ink = header.querySelector('[data-status-current]')
  header.focus()
  const summary = {kind:'reasoning_summary' as const,itemId:'summary',text:'Reviewing the balance.',completedAtMs:null}
  for(const text of [summary.text, summary.text + ' Comparing the budget.']){
    const legacySummary = {...summary, text}
    rerender(view([...calls,legacySummary]))
    expect(screen.getByRole('button',{name:'Thinking'})).toBe(header)
    expect(header.querySelector('[data-status-current]')).toBe(ink)
    expect(header).toHaveFocus()
    expect(header).toHaveAttribute('aria-expanded',String(open))
    expect(screen.queryByTestId('tool-row-net')).toBe(first)
    expect(screen.queryByText(text)).toBeNull()
    expect(header.querySelector('[data-tool-icon-slot]')).toHaveAttribute('data-has-icon','false')
    expect(container.querySelectorAll('[data-tool-activity-group]')).toHaveLength(1)
  }
  const final = [...calls,{...summary,completedAtMs:3},call('debt','Checked liabilities')]
  rerender(view(final))
  await waitFor(() => expect(header).toHaveAccessibleName('Reading preferences'), { timeout: 1500 })
  expect(screen.queryByTestId('tool-row-net')).toBe(first)
  if (open) {
    expect(first?.closest('[data-run-timeline-item]')).not.toHaveClass('vcw-step-enter')
    expect(screen.getByTestId('tool-row-debt').closest('[data-run-timeline-item]')).toHaveClass('vcw-step-enter')
  }
  rerender(view(final,false))
  expect(screen.getByRole('button',{name:'Reading preferences'})).toBe(header)
  expect(header).toHaveAttribute('aria-expanded',String(open))
  if (!open) {
    await userEvent.click(header)
    await waitFor(() => expect(screen.getByTestId('tool-row-debt')).toBeVisible())
    expect(container.querySelector('.vcw-step-enter')).toBeNull()
  }
})

it('keeps a replayed completed tool visible during the wait and removes the waiting status at the terminal event', () => {
  vi.useFakeTimers()
  try {
    const done = tool({ callId: 'replay', toolName: 'vql_query', label: null, collapseKind: 'read' })
    done.details = { status: 'success', arguments: { domain: 'account' } }
    const view = (active: boolean) => (
      <RunActivityTimeline items={[done]} active={active} messageScopeId="replay-pause" renderItem={renderTimelineItem} />
    )
    const { container, rerender } = render(view(true))
    const header = container.querySelector('button')!
    act(() => vi.advanceTimersByTime(4999))
    expect(container.querySelector('[data-run-waiting]')).toBeNull()
    act(() => vi.advanceTimersByTime(1))
    expect(container.querySelector('[data-run-waiting]')).toBeNull()
    expect(header).toHaveAccessibleName('Ledger')
    rerender(view(false))
    expect(container.querySelector('[data-run-waiting]')).toBeNull()
    expect(container.querySelector('button')).toBe(header)
  } finally {
    vi.useRealTimers()
  }
})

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
  metadata: { display: {
    schema_version: 2, user_facing_name: 'Web Search', group: 'web', capability_kind: 'search',
    interaction_kind: 'none', activity_surface: 'work', result_surface: 'work',
    collapse_kind: 'search', result_kind: 'table', transparent_wrapper: false, render_grouped: false,
    state: status === 'started' ? 'running' : status === 'completed' ? 'success' : 'error',
  } },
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

  it('groups native work without a model phase and preserves first-seen order', async () => {
    const user = userEvent.setup()
    const { container } = render(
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

    const group = container.querySelector('[data-tool-activity-group]')!
    expect(group).toBeInTheDocument()
    const heading = within(group as HTMLElement).getByRole('button', {name: 'Web research'})
    expect(heading).toHaveAttribute('aria-expanded', 'false')
    await user.click(heading)
    expect(within(group as HTMLElement).getAllByTestId(/^web-search-/).map((row) => row.dataset.testid)).toEqual([
      'web-search-search-1',
      'web-search-search-2',
    ])
    expect(screen.getByText('Searching market outlook')).toBeInTheDocument()
    await waitFor(() => {
      expect(within(screen.getByTestId('web-search-search-2')).getByText('Searching Hang Seng outlook')).toBeVisible()
    })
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
    expect(screen.getByText(`Read ${url}`)).toBeInTheDocument()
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
    expect(screen.getByText('Searched Hong Kong to Norway flights')).toBeInTheDocument()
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

















  it.each([true, false])('omits private reasoning from live and historical tool activity (%s)', active => {
    const renderItem = vi.fn(() => <span>private model reasoning</span>)
    render(<RunActivityTimeline active={active} messageScopeId="hidden-reasoning"
      items={[{kind: 'thinking', itemId: 'thought', text: 'private model reasoning', completedAtMs: active ? null : 1}]}
      renderItem={renderItem} />)
    expect(renderItem).not.toHaveBeenCalled()
    expect(screen.queryByText('private model reasoning')).not.toBeInTheDocument()
  })

  it('keeps completed parallel tools inactive during private reasoning', () => {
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

    expect(activityById.has('thinking-after-tools')).toBe(false)
  })


















})


describe('mixed tool summaries', () => {
  it.each(['live','saved'] as const)('opens the selected content of grouped native %s calls', async (mode) => {
    const user = userEvent.setup()
    const resultId = 'a'.repeat(32)
    const values = { description:'Museum ticket', amount:'867.49 HKD', currency:'HKD', transaction_date:'2026-05-10', source_account:'Travel card', category:'旅行', 'reporting_amount.amount':'867.49 HKD', 'reporting_amount.currency':'HKD' }
    const fields = {...values, source_id:'private id', notes:'null'}
    const read = vi.fn(async (refs: string[]) => Object.fromEntries(refs.map(ref => [
      ref, {item: {display_value: values[ref.split('/').pop() as keyof typeof values]}},
    ])) as Record<string, MaterializedToolEvidence>)
    const query = (id: string, name: string, args: unknown, output: unknown, error?: string) => {
      const entry = tool({callId: id, toolName: name, label:null, collapseKind:'read', state:error ? 'error' : 'success'})
      const summary = error ?? `Completed ${name}`
      const status = error ? 'error' : 'success'
      if (mode === 'saved') Object.assign(entry.step.metadata!, {arguments: args, output, summary, status})
      else entry.details = {status, arguments: args, output, summary}
      return entry
    }
    const items = [
      query('read','vql_query',{domain:'transaction',where:[{field:'description',op:'contains',value:'梵蒂冈'}]}, {
        protocol:'vql/1',items:{selected:{result_id:resultId,columns:fields,row_count:{value:'1'}}}}),
      query('empty','vql_query',{domain:'transaction',where:[{field:'description',op:'contains',value:'卢浮宫'}]},
        {items:{selected:{columns:fields,row_count:0}}}),
      query('schema','vql_describe',{domain:'transaction',action:'insert'}, {commands:{'transaction.insert':{
        action:'insert', meaning:'Internal schema documentation',parameters:{properties:{rows:{type:'array',items:{$ref:'#/$defs/Row'}}},
        $defs:{Row:{properties:{transaction_date:{},amount:{},currency:{},source_account_id:{}}}}}}}}),
      query('failed','vql_query',{domain:'account'}, {}, "Invalid VQL plan: views.0.columns.1: Unknown VQL field 'account_type' in source (account.default); available: id, name; views.0.columns.2: Unknown VQL field 'default_currency' in source (account.default)"),
    ]
    const {container} = render(<VqlEvidenceReader.Provider value={{read, owner:read, version:1, awaitingFrontier:false}}><RunActivityTimeline items={items} active={false} messageScopeId="native"
      renderItem={item => item.kind === 'tool' && <ToolActivityRow step={item.step} toolName={item.toolName} details={item.details} />} /></VqlEvidenceReader.Provider>)
    const group = screen.getByRole('button', { name: 'Ledger' })
    expect(group).toHaveAttribute('aria-expanded', 'false')
    expect(container.querySelector('[data-vql-activity]')).toBeNull()
    expect(read).not.toHaveBeenCalled()
    expect(screen.queryByText('No matches')).not.toBeInTheDocument()
    await user.click(group)
    await user.click(screen.getAllByRole('button',{name:'Queried Transactions'}).at(-1)!)
    await waitFor(() => expect(screen.getByText('No matches')).toBeVisible())
    await user.click(screen.getAllByRole('button',{name:'Queried Transactions'}).at(-2)!)
    await waitFor(() => expect(screen.getByText('Museum ticket')).toBeVisible())
    expect(screen.getAllByText('867.49 HKD')).toHaveLength(1)
    expect(read.mock.calls[0][0]).not.toContain(`vql://results/${resultId}#/rows/0/source_id`)
    expect(screen.queryByText(/entry fields|unknown fields|account_type|default_currency/)).not.toBeInTheDocument()
    expect(container.querySelectorAll('[data-vql-activity]')).toHaveLength(2)
    expect(container.textContent).not.toMatch(/Completed vql|Internal schema|Invalid VQL|available:|Previous|Next|Rows 1|private id/)
  })

  it('renders calculated VQL outputs in one code card without a second relations table', async () => {
    const metric = tool({callId: 'mixed', toolName: 'vql_query', label: null, collapseKind: 'read'})
    const args = {program: {metrics: [{name: 'net', expression: 'income - cost'}, {name: 'share', expression: 'net / income'}],
      outputs: ['share', 'net', 'accounts']}}
    metric.details = {status: 'success', arguments: args, output: {items: {
      net: {columns: {value: {}}, rows: [{value: '23 HKD'}]},
      accounts: {columns: {name: {}}, rows: [{name: 'Cash account'}]},
      share: {columns: {value: {}}, rows: [{value: '10%'}]},
    }}}
    const {container} = render(<RunActivityTimeline items={[metric]} messageScopeId="calculation"
      renderItem={item => item.kind === 'tool' && <ToolActivityRow step={item.step} details={item.details} toolName={item.toolName} />} />)
    await userEvent.click(screen.getByRole('button', {name:'Ledger'}))
    await userEvent.click(screen.getByRole('button', {name:/Calculated/}))
    const card = container.querySelector('[data-analysis-command-surface]')!
    expect(card).toHaveTextContent('VQL')
    expect(card).toHaveTextContent('net = income - cost')
    expect(card).toHaveTextContent('share = net / income')
    expect(card.querySelector('[data-analysis-command-output]')).toHaveTextContent('share = 10%net = 23 HKD')
    expect(container.querySelectorAll('[data-analysis-command-surface]')).toHaveLength(1)
    expect(screen.queryByText('Cash account')).toBeNull()
    expect(container.querySelector('[data-vql-scroll]')).toBeNull()
    expect(screen.queryByText('Value')).toBeNull()
  })

  it('keeps the focused header, selection and open result when a second query joins', async () => {
    const user = userEvent.setup()
    const accounts = tool({callId:'accounts', toolName:'vql_query', label:null, collapseKind:'read'})
    accounts.details = {status:'success', arguments:{domain:'account'}, output:{items:{
      listed:{columns:{name:{}}, rows:[{name:'Savings'}]},
    }}}
    const match = tool({callId:'booking', toolName:'vql_query', label:null, collapseKind:'read', state:'running'})
    match.details = {status:'inProgress', arguments:{domain:'transaction', view:'defaults', parameters:{query:'Coffee'}}}
    const view = (items: ToolItem[], active: boolean) => <RunActivityTimeline items={items} active={active}
      messageScopeId="group-progress" renderItem={item => item.kind === 'tool' &&
        <ToolActivityRow step={item.step} toolName={item.toolName} details={item.details} />} />
    const {container, rerender} = render(view([accounts], true))
    const group = screen.getByRole('button', {name:'Ledger'})
    expect(container.querySelector('[data-tool-activity-group]')).toContainElement(group)
    const single = screen.getByRole('button', {name:'Queried Accounts'})
    await user.click(single)
    await waitFor(() => expect(screen.getByText('Savings')).toBeVisible())
    const result = screen.getByText('Savings')
    expect(result.closest('[data-step-call]')).toHaveAttribute('data-step-call', 'accounts')
    const range = document.createRange()
    range.selectNodeContents(result)
    const selection = window.getSelection()!
    selection.removeAllRanges()
    selection.addRange(range)
    const icon = group.querySelector('[data-tool-icon-slot] svg')
    rerender(view([accounts, match], true))
    expect(group).toHaveAccessibleName('Ledger')
    expect(single).toHaveFocus()
    expect(group).toHaveAttribute('aria-expanded', 'true')
    expect(group.querySelector('[data-tool-icon-slot] svg')).toBe(icon)
    expect(screen.getByText('Savings')).toBe(result)
    expect(selection.toString()).toBe('Savings')
    selection.removeAllRanges()
    group.focus()
    await user.keyboard('{Enter}')
    expect(group).toHaveAttribute('aria-expanded', 'false')
    await user.keyboard('{Enter}')
    await waitFor(() => expect(screen.getByRole('button', {name:'Queried Accounts'})).toBeVisible())
    rerender(view([accounts, {...match, details:{...match.details, status:'success'}}], false))
    expect(group).toHaveAttribute('aria-expanded', 'true')
    expect(group).toHaveAccessibleName('Ledger')
    expect(within(group.parentElement!.querySelector<HTMLElement>('.vcw-activity-steps')!).getByText('Matched “Coffee”')).toBeVisible()
  })

  it.each([
    { result: { columns: { name: {} }, rows: [{ name: 'Savings' }] }, text: 'Savings', failed: false },
    { result: { availability: 'unavailable', columns: { name: {} }, row_count: 1 }, text: 'Result unavailable', failed: false },
    { result: {}, text: 'Account lookup failed', failed: true },
  ])('keeps the result and detail rail on the owning call for $text', async ({ result, text, failed }) => {
    const entry = tool({ callId: 'account', toolName: 'vql_query', label: null, collapseKind: 'read', state: failed ? 'error' : 'success' })
    entry.details = {
      status: failed ? 'error' : 'success', arguments: { domain: 'account' },
      ...(failed ? { error: text } : { output: { items: { account: result } } }),
    }
    render(<RunActivityTimeline items={[entry]} messageScopeId="direct-result"
      renderItem={item => item.kind === 'tool' && <ToolActivityRow step={item.step} toolName={item.toolName} details={item.details} />} />)
    if (!failed) await userEvent.click(screen.getByRole('button', { name: 'Ledger' }))
    await userEvent.click(screen.getByRole('button', { name: failed ? 'Accounts · failed' : 'Queried Accounts' }))
    const detail = (await screen.findByText(text)).closest('[data-vql-activity]')
    expect(detail).toBeInTheDocument()
    if ('rows' in result) {
      expect(detail?.querySelector('table')).toBeInTheDocument()
      expect(detail).not.toHaveClass('vcw-activity-detail-rail')
    } else {
      expect(detail).toHaveClass('vcw-activity-detail-rail')
    }
    expect(detail).toHaveAttribute('data-tool-result-open', 'true')
    expect(detail?.closest('[data-step-call]')).toHaveAttribute('data-step-call', 'account')
  })

  it('keeps parallel calls live across a commentary boundary until their own receipts arrive', () => {
    const call = (callId: string, toolName: string, action: string): ToolItem => {
      const item = tool({callId, toolName, label:null, state:'running', collapseKind:'read'})
      const display = {...item.display!, action_label:action,
        group_title:{running:'核对支出', completed:'已核对支出'}}
      return {...item, display,
        details:{status:'inProgress', arguments:toolName === 'vql_query' ? {domain:'transaction'} : {cmd:'python3 totals.py'}}}
    }
    const query = call('query', 'vql_query', '读取月度支出')
    const cmd = call('command', 'analysis_exec', '计算支出周期')
    const note: RunTimelineItem = {kind:'commentary', itemId:'note', phase:'commentary', text:'正在比较两段支出。', startedAtMs:1, completedAtMs:2}
    const view = (items: RunTimelineItem[]) => <ThinkingBlock steps={[]} runTimeline={items}
      isComplete={false} startTime={0} messageScopeId="parallel" />
    const {container, rerender} = render(view([query]))
    const row = container.querySelector('[data-step-call="query"]')!
    const live = '.vestry-status-ink-live'
    expect(screen.getByRole('button', {name:'核对支出'})).toHaveAttribute('aria-expanded', 'true')
    expect(row.querySelector(live)).toHaveTextContent('读取月度支出')
    rerender(view([query, note, cmd]))
    expect(container.querySelector('[data-step-call="query"]')).toBe(row)
    expect(row.querySelector(live)).toHaveTextContent('读取月度支出')
    expect(container.querySelector('[data-step-call="command"]')?.querySelector(live)).toHaveTextContent('计算支出周期')
    expect(container).not.toHaveTextContent(/outcome unknown/i)
    const done = {...query, details:{...query.details, status:'success' as const}}
    rerender(view([done, note, cmd]))
    expect(row.querySelector(live)).toBeNull()
    expect(row).toHaveTextContent('读取月度支出')
    expect(container.querySelector('[data-step-call="command"]')?.querySelector(live)).toBeInTheDocument()
  })

  it('summarizes repeated queries by subject and keeps every selection available', async () => {
    const user = userEvent.setup()
    const categories = ['Rent', 'Transit', 'Groceries', 'Travel', 'Fuel']
    const queries = categories.map(category => {
      const item = tool({callId:category, toolName:'vql_query', label:null, collapseKind:'read'})
      item.details = {status:'success', arguments:{domain:'transaction',
        where:[{field:'category', op:'eq', value:category}]}, output:{items:{
        matches:{columns:{name:{}}, rows:[{name:`Posted ${category}`}]},
      }}}
      return item
    })
    render(<RunActivityTimeline items={queries} messageScopeId="category-group"
      renderItem={item => item.kind === 'tool' &&
        <ToolActivityRow step={item.step} toolName={item.toolName} details={item.details}/>} />)
    const header = screen.getByRole('button', {name:'Ledger'})
    expect(screen.getAllByRole('button')).toEqual([header])
    await user.click(header)
    for (const [index, category] of categories.entries()) {
      await user.click(screen.getAllByRole('button', {name:'Queried Transactions'})[index])
      await waitFor(() => expect(screen.getByText(`Posted ${category}`)).toBeVisible())
      expect(screen.queryByText(`Transactions (${category})`)).toBeNull()
    }
  })

  it('keeps approval actions and actionable query failures separate from adjacent reads', async () => {
    const query = (id: string) => tool({callId:id, toolName:'vql_query', label:null, collapseKind:'read'})
    const denied = query('denied')
    denied.details = {status:'error', arguments:{domain:'account'}, error:'Account access was denied'}
    const approval = tool({callId:'confirm', label:'Review change', collapseKind:'default'})
    approval.display = {...approval.display!, interaction_kind:'permission', activity_surface:'interaction'}
    const {container} = render(<RunActivityTimeline items={[query('a'), denied, query('b'), approval, query('c')]}
      messageScopeId="tool-boundaries" renderItem={item => item.kind === 'tool' && (item.callId === 'denied'
        ? <ToolActivityRow step={item.step} toolName={item.toolName} details={item.details} />
        : <span>{item.callId}</span>)} />)
    expect(container.querySelectorAll('[data-tool-activity-group]')).toHaveLength(3)
    expect(screen.getByText('confirm')).toBeVisible()
    await userEvent.click(screen.getByRole('button', {name:'Accounts · failed'}))
    await waitFor(() => expect(screen.getByText('Account access was denied')).toBeVisible())
  })

  it('replaces a pending tool with its approval and keeps the denial once', () => {
    const call = tool({callId:'mail', toolName:'gmail_search_emails', label:null, collapseKind:'search', state:'running'})
    const request: Extract<RunTimelineItem, {kind:'permission'}> = {
      kind:'permission', callId:call.callId,
      permission:{callId:call.callId, toolName:call.toolName, arguments:{}, decision:'ask', status:'pending'},
    }
    const view = (items: RunTimelineItem[]) => <RunActivityTimeline items={items} active
      messageScopeId="approval" renderItem={item => item.kind === 'permission'
        ? <span>{item.permission.status}</span> : <span>tool result</span>} />
    const { rerender } = render(view([call, request]))
    expect(screen.getByText('pending')).toBeVisible()
    expect(screen.queryByText('tool result')).not.toBeInTheDocument()
    const denied: ToolItem = {...call, details:{status:'error', outcome:{
      schema_version:2, kind:'blocked', error_code:'tool_permission_denied',
      execution_state:'not_started', side_effect_state:'none', response_action:'continue_without_result',
    }}}
    rerender(view([denied, {...request, permission:{...request.permission, status:'denied', decision:'deny'}}]))
    expect(screen.getByText('denied')).toBeVisible()
    expect(screen.queryByText('tool result')).not.toBeInTheDocument()
  })

  it('uses the permission decision for a Gmail action that never executed', () => {
    const mail = tool({callId:'denied-mail', toolName:'gmail_search_emails', state:'error',
      label:null, collapseKind:'search', userFacingName:'Gmail search'})
    render(<ToolActivityRow step={{...mail.step, metadata:{...mail.step.metadata,
      display:{...mail.display, state:'deny', interaction_kind:'permission', result_kind:'approval'},
    }}} />)
    expect(screen.getByText('Denied Gmail search')).toBeVisible()
    expect(screen.queryByText(/searched emails|failed to search emails/i)).not.toBeInTheDocument()
  })

  it('shows a missing terminal receipt only inside its call details', async () => {
    const item = tool({callId:'old', toolName:'vql_query', label:null, state:'running', collapseKind:'read'})
    item.details = {status:'inProgress', arguments:{domain:'account'}}
    render(<RunActivityTimeline items={finishTimelineTools([item])!} messageScopeId="unknown-history"
      renderItem={item => item.kind === 'tool' && <ToolActivityRow step={item.step}
        toolName={item.toolName} details={item.details}/>} />)
    await userEvent.click(screen.getByRole('button', {name:'Ledger'}))
    const query = screen.getByRole('button', {name:'Accounts'})
    expect(screen.queryByText('outcome unknown')).toBeNull()
    await userEvent.click(query)
    await waitFor(() => expect(screen.getByText('outcome unknown')).toBeVisible())
    expect(query).toHaveAccessibleName('Accounts')
  })

  it.each([['account', 'Accounts'], ['transaction', 'Transactions']])(
    'updates the %s query title when the result arrives',
    async (domain, subject) => {
      const entry = tool({ callId: domain, toolName: 'vql_query', collapseKind: 'read', label: null })
      const props = { toolName: entry.toolName, step: entry.step }
      const args = { domain }
      const { rerender } = render(<ToolActivityRow {...props} details={{ status: 'inProgress', arguments: args }} />)
      expect(screen.getByText(`Querying ${subject}`)).toBeVisible()
      const output = { items: { selected: { columns: { name: {} }, rows: [{ name: 'Sample record' }] } } }
      rerender(<ToolActivityRow {...props} details={{ status: 'success', arguments: args, output }} />)
      const header = screen.getByRole('button', { name: `Queried ${subject}` })
      expect(header).toHaveAttribute('aria-expanded', 'false')
      expect(screen.queryByText('Sample record')).not.toBeInTheDocument()
      await userEvent.click(header)
      await waitFor(() => expect(screen.getByText('Sample record')).toBeVisible())
      rerender(<ToolActivityRow {...props} details={{ status: 'error', arguments: args, error: 'Query interrupted' }} />)
      expect(screen.getByRole('button', { name: `${subject} · failed` })).toBeVisible()
    }
  )

  it('names the match target once in the header and pairs each match with its confidence on expansion', async () => {
    const entry = tool({callId:'suggest', toolName:'vql_query', label:null, collapseKind:'read'})
    const row = {category_id:'20023d30-95e8-40cf-86c2-ded75e200aa7', category_path:'旅行', budget_tag:'Daily Expenses', top_category_confidence:'low', tag_confidence:'high'}
    entry.details = {status:'success', arguments:{domain:'transaction',view:'defaults', parameters:{query:'卢浮宫门票', transaction_type:'expense'}},
      output:{items:{selected:{row_count:{value:1},columns:Object.fromEntries(Object.keys(row).map(k => [k,{}])),rows:[row]}}}}
    const {container, rerender} = render(<ToolActivityRow toolName={entry.toolName} step={entry.step}
      details={{status:'inProgress', arguments:entry.details.arguments}} />)
    expect(screen.getByText('Matching “卢浮宫门票”')).toBeVisible()
    rerender(<ToolActivityRow toolName={entry.toolName} step={entry.step} details={entry.details}/>)
    const header = screen.getByRole('button',{name:'Matched “卢浮宫门票”'})
    expect(header).toHaveAttribute('aria-expanded','false')
    expect(container.textContent).not.toMatch(/旅行|Daily Expenses|confidence/)
    await userEvent.click(header)
    await waitFor(() => expect(screen.getByText('Category')).toBeVisible())
    expect(screen.getByText('旅行')).toContainElement(screen.getByLabelText('low confidence'))
    expect(screen.getByText('Daily Expenses')).toContainElement(screen.getByLabelText('high confidence'))
    expect(container.textContent).not.toMatch(/confidence|%/)
    const details = document.getElementById(header.getAttribute('aria-controls')!)
    expect(details).not.toHaveTextContent('卢浮宫门票')
    expect(container.textContent).not.toContain(row.category_id)
  })

  it('names the affected activities without reporting a successful query or a Gmail request', () => {
    const query = tool({ callId: 'query', toolName: 'analysis_exec', collapseKind: 'default', label: null, state: 'error' })
    query.details = { status: 'error', output: { status: 'failed', vql_activity: [{ operation: 'query' }] } }
    const gmail = tool({ callId: 'mail', toolName: 'gmail_search_emails', collapseKind: 'search', label: null, state: 'error' })
    render(<RunActivityTimeline active={false} messageScopeId="failed-group"
      items={[query, gmail]} renderItem={renderTimelineItem} />)
    expect(screen.getByRole('button', { name: 'Work' })).toHaveAttribute('aria-expanded', 'false')
  })

  it('keeps a failed command visible when a later command succeeds', async () => {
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
    const header = screen.getByRole('button',{name:'Analysis'})
    await userEvent.click(header)
    await waitFor(() => expect(screen.getByTestId('tool-row-report')).toBeVisible())
    expect(screen.getByTestId('tool-row-inspect')).toBeVisible()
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
    expect(screen.getByRole('button', { name: 'Analysis' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /queried .*budgets/i })).not.toBeInTheDocument()
  })

  it.each([
    ['messages_search_messages', 'Messages'],
    ['gmail_search_emails', 'Gmail'],
  ])('keeps the %s summary readable after a long query finishes', async (toolName, name) => {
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
    const header = screen.getByRole('button', { name: 'Work' })
    expect(header.querySelector('[data-status-current]')).toHaveClass('vestry-status-ink-live')

    rerender(timeline('success'))
    const label = 'Work'
    expect(screen.getByRole('button', { name: label })).toBe(header)
    expect(header.querySelector('[data-status-current]')).toHaveTextContent(label)
    expect(within(header).getByAltText(`${name} plugin icon`)).toBeVisible()
    expect(header).toHaveAttribute('aria-expanded', 'false')

    await user.click(header)
    expect(header).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getAllByTestId(/^tool-row-/).map(row => row.dataset.testid)).toEqual([
      'tool-row-ledger', 'tool-row-plugin',
    ])
    await waitFor(() => expect(within(header).getAllByAltText(`${name} plugin icon`)).toHaveLength(1))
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
    const label = name
    const header = screen.getByRole('button', { name: label })
    expect(header.textContent).toBe(label)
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
  const originalRow = container.querySelector('[data-run-timeline-item="tool"]')
  const originalLabel = originalRow?.querySelector('[data-status-current]')
  rerender(timeline([
    make('second', 1),
    {kind: 'commentary', itemId: 'between', phase: 'commentary', text: 'Checking the next source', completedAtMs: 1},
    make('first', 0),
  ]))
  expect(container.querySelector('[data-run-timeline-item="tool"]')).toBe(originalRow)
  expect(originalRow?.querySelector('[data-status-current]')).toBe(originalLabel)
  expect(screen.getByTestId('tool-row-second')).toHaveTextContent('Completed tool_second')
  expect(screen.getByTestId('tool-row-first')).toHaveTextContent('Completed tool_first')
  expect([...container.querySelectorAll('[data-run-timeline-item]')].map(row => row.getAttribute('data-run-timeline-item'))).toEqual(['tool', 'commentary', 'tool'])
  expect(container.querySelector('[data-parallel-tool-group]')).toBeNull()
  expect(screen.queryByText(/tasks completed/)).not.toBeInTheDocument()
  expect(screen.queryByRole('button')).not.toBeInTheDocument()
})

const stage = (activityKey: WorkActivityItem['activityKey'], status: WorkActivityItem['status']): WorkActivityItem =>
  ({ kind: 'work_activity', itemId: activityKey, activityKey, status, metadata: {} })

it('uses one noninteractive heading for startup and hands it directly to the first real work', () => {
  const preparing = stage('preparing', 'completed')
  const assembly = stage('assembling_context', 'started')
  const verification = stage('preparing_verification', 'started')
  const startTime = Date.now()
  const view = (items: RunTimelineItem[]) =>
    <ThinkingBlock steps={[]} runTimeline={items} startTime={startTime} isComplete={false} renderRunItem={renderTimelineItem} />
  const { container, rerender } = render(view([preparing, assembly, verification]))
  const heading = container.querySelector('[data-thinking-summary]')
  expect(heading).toHaveTextContent('Assembling analysis context')
  expect(screen.queryByRole('button')).not.toBeInTheDocument()
  const finishedVerification = { ...verification, status: 'completed' } as const
  rerender(view([preparing, assembly, finishedVerification]))
  expect(container.querySelector('[data-thinking-summary]')).toBe(heading)
  expect(heading).toHaveTextContent('Assembling analysis context')
  const done = [preparing, { ...assembly, status: 'completed' } as const, finishedVerification, stage('starting_analysis', 'completed')]
  rerender(view([...done, { kind: 'commentary', itemId: 'empty', phase: 'commentary', text: '', completedAtMs: 1 }]))
  expect(heading).toHaveTextContent('Working')
  expect(screen.queryByRole('button')).not.toBeInTheDocument()
  rerender(view([...done, tool({ callId: 'query', toolName: 'vql_query', label: 'Querying transactions', collapseKind: 'read', state: 'running' })]))
  expect(screen.getByTestId('tool-row-query')).toBeVisible()
  expect(container.querySelector('.vcw-group-header [data-status-current]')).toHaveClass('vestry-status-ink-live')
  expect(container.querySelector('[data-thinking-summary]')).toBeNull()
})

it('recognizes preparation from saved text logs without hiding a tool with the same display text', () => {
  const log = (action: string, metadata?: Record<string, unknown>) => ({
    type: 'log' as const, agent: 'orchestrator', action, metadata,
  })
  const items = runTimelineFromThinkingSteps([
    log('Assembling analysis context'), log('Preparing source verification'),
    log('Assembled analysis context'), log('Started model analysis'),
    log('Started model analysis', { tool: 'ledger_accounts_read', call_id: 'accounts', status: 'success', output: { count: 3 } }),
  ])
  expect(activePreparationLabel(items.slice(0, 2))).toBe('Assembling analysis context')
  expect(activePreparationLabel(items)).toBeUndefined()
  const { container } = render(<RunActivityTimeline items={items} messageScopeId="history" renderItem={renderTimelineItem} />)
  expect(screen.getByTestId('tool-row-accounts')).toBeVisible()
  expect(container.querySelectorAll('[data-run-timeline-item]')).toHaveLength(1)
})

it.each([true, false])('keeps preparation out of the transcript and passes its actual failure through (live %s)', (active) => {
  const prep = [stage('preparing', 'completed'), stage('assembling_context', 'started'), stage('starting_analysis', 'completed')]
  const query = tool({ callId: 'query', toolName: 'vql_query', label: 'Querying transactions', collapseKind: 'read', state: 'running' })
  const renderItem = vi.fn((item: RunTimelineItem) => <span>{item.kind === 'work_activity' ? item.activityKey : item.kind}</span>)
  const view = (items: RunTimelineItem[]) => (
    <RunActivityTimeline items={items} active={active} messageScopeId="prep" renderItem={renderItem} />
  )
  const { container, rerender } = render(view(prep))
  expect(container).toBeEmptyDOMElement()
  rerender(view([...prep, query]))
  expect(screen.getByRole('button', {name:'Ledger'})).toHaveAttribute('aria-expanded', String(active))
  expect(container).not.toHaveTextContent('outcome unknown')
  if (active) expect(container.querySelector('[data-step-call="query"]')).toBeVisible()
  rerender(view([...prep, stage('reviewing_context', 'failed'), stage('checking_evidence', 'completed')]))
  expect(screen.getByText('reviewing_context')).toBeVisible()
  expect(screen.getByText('checking_evidence')).toBeVisible()
  expect(screen.queryByText('starting_analysis')).not.toBeInTheDocument()
})

it.each(['running', 'inProgress', 'started'])('uses an explicit %s receipt to activate a legacy activity', (status) => {
  const step = (itemId: string, metadata: Record<string, unknown>): RunTimelineItem => ({
    kind: 'activity', itemId, step: { type: 'log', agent: 'orchestrator', action: 'Reviewing entries', metadata },
  })
  const renderItem = (item: RunTimelineItem, context: RunTimelineRenderContext) =>
    item.kind === 'activity' && <span data-testid={item.itemId} data-active={context.isActive} />
  render(<RunActivityTimeline items={[step('running', { status }), step('matched', {}), step('finished', { status: 'completed' })]}
    active messageScopeId="legacy" renderItem={renderItem} />)
  expect(screen.getByTestId('running')).toHaveAttribute('data-active', 'true')
  expect(screen.getByTestId('matched')).toHaveAttribute('data-active', 'false')
  expect(screen.getByTestId('finished')).toHaveAttribute('data-active', 'false')
})

it('summarizes actual actions without exposing scheduler counts', async () => {
  const user = userEvent.setup()
  render(<RunActivityTimeline messageScopeId="semantic" renderItem={renderTimelineItem} items={[
    tool({callId:'load',label:null,collapseKind:'default',capabilityKind:'analysis'}),
    tool({callId:'read',label:null,collapseKind:'read',capabilityKind:'read'}),
    tool({callId:'cmd',label:null,collapseKind:'default',capabilityKind:'command'}),
  ]}/>)
  const toggle = screen.getByRole('button',{name:'Work'})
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

describe('vestry-baseline: query activity', () => {
  const action = '核对本月支出'
  const args = { domain: 'financial', view: 'expenses', parameters: {
    start_date: '2026-12-01', end_date: '2026-12-08',
  } }
  const output = { items: { expenses: { columns: { name: {} }, rows: [{ name: 'Metro' }] } } }

  it.each(['live', 'history', 'late start', 'result only'])('keeps the action through %s delivery', async mode => {
    const base = tool({callId:'expenses', toolName:'vql_query', label:action, state:'running', collapseKind:'read'})
    const start = {...base, display:{...base.display!, label_source:'model' as const},
      details:{status:'inProgress' as const, arguments:args}}
    const result = {...base, display:{...base.display!, label:'Tool completed', state:'success' as const,
      ...(mode === 'result only' && {action_label:action})},
      details:{status:'success' as const, arguments:args, output}}
    const steps = [start, result].map(item => ({...item.step, metadata:{...item.step.metadata,
      ...item.details, display:item.display}}))
    const items = mode === 'history' ? runTimelineFromThinkingSteps(steps) :
      mergeRunTimelineItems([], mode === 'result only' ? [result] :
        mode === 'late start' ? [result, start] : [start, result])
    render(<RunActivityTimeline items={items} active={false} messageScopeId="baseline-expenses"
      renderItem={item => item.kind === 'tool' && <ToolActivityRow step={item.step}
        toolName={item.toolName} display={item.display} details={item.details}/>} />)
    await userEvent.click(screen.getByRole('button', {name:'Ledger'}))
    const heading = screen.getByRole('button', {name:action})
    expect(screen.queryByText('Metro')).toBeNull()
    await userEvent.click(heading)
    await waitFor(() => expect(screen.getByText('Metro')).toBeVisible())
    expect(screen.queryByText(/2026-12-01–2026-12-08/)).toBeNull()
  })

  it.each([['month'], ['category'], ['source_account', 'month']])(
    'opens grouped results directly for %s', async (...keys) => {
      const call = tool({callId:'grouped', toolName:'vql_query', label:null, collapseKind:'read'})
      const args = { program: { queries: [{ name:'tx', domain:'financial', view:'expenses',
        parameters:{start_date:'2026-01-01', end_date:'2026-10-31'} }],
        views:[{name:'grouped', source:'tx', group_by:keys}], outputs:['grouped'] } }
      render(<ToolActivityRow step={call.step} toolName={call.toolName} details={{
        status:'success', arguments:args, output,
      }}/>)
      await userEvent.click(screen.getByRole('button', {name:'Queried Expenses'}))
      const table = await screen.findByRole('table', {name:'Ledger query results'})
      expect(within(table).getByText('Metro')).toBeVisible()
      expect(screen.queryByText(/summary by|2026-01-01–2026-10-31/)).toBeNull()
    }
  )

  it('keeps missing, failed and empty receipts distinct', () => {
    const title = (status: 'success' | 'error' | 'unknown') =>
      nativeVqlPresentation('vql_query', args, {items:{expenses:{rows:[]}}}, status, undefined, action)
    expect(title('unknown').label).toBe(action)
    expect(title('error').label).toBe(action + ' · failed')
    expect(title('success').label).toBe(action)
    expect(title('success').emptyInHeader).toBe(false)
    expect(nativeVqlPresentation('vql_query', args, output, 'success').label).toBe('Queried Expenses')
  })
})
