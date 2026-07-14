import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { RunActivityTimeline } from '../RunActivityTimeline'
import type { RunTimelineItem } from '../types'

vi.mock('@/components/widgets', () => ({
  Markdown: ({ content }: { content: string }) => <div>{content}</div>,
}))

type ToolItem = Extract<RunTimelineItem, { kind: 'tool' }>

const tool = ({
  callId,
  label,
  collapseKind,
  state = 'success',
  executionGroup,
  toolName = `tool_${callId}`,
  userFacingName = `Tool ${callId}`,
}: {
  callId: string
  label: string | null
  collapseKind: 'default' | 'search' | 'read' | 'list' | 'skill'
  state?: 'running' | 'success' | 'error'
  executionGroup?: ToolItem['executionGroup']
  toolName?: string
  userFacingName?: string
}): ToolItem => ({
  kind: 'tool',
  callId,
  toolName,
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
      display: {
        user_facing_name: userFacingName,
        group: 'runtime',
        collapse_kind: collapseKind,
        result_kind: 'text',
        transparent_wrapper: false,
        render_grouped: false,
        hidden: false,
        state,
        label,
        tag: null,
        artifact_ref: null,
      },
    },
  },
})

const renderTimelineItem = (item: Exclude<RunTimelineItem, { kind: 'commentary' }>) =>
  item.kind === 'tool' ? (
    <div data-testid={`tool-row-${item.callId}`}>
      {item.callId}:{item.step.action}:{String(item.step.metadata?.duration_ms ?? '')}
    </div>
  ) : null

describe('RunActivityTimeline parallel tool groups', () => {
  it('renders a homogeneous Skill batch as learned skills, including legacy read metadata', async () => {
    const user = userEvent.setup()
    render(
      <RunActivityTimeline
        messageScopeId="message-skills"
        renderItem={renderTimelineItem}
        items={['finance-manager', 'Travel budget & affordability', 'net-worth'].map(
          (skillName, index) =>
            tool({
              callId: `skill-${index}`,
              label: null,
              collapseKind: index === 0 ? 'read' : 'skill',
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
    expect(toggle.querySelector('[data-tool-group-summary-icon="skill"]')).toBeInTheDocument()

    await user.click(toggle)
    const panel = document.getElementById(toggle.getAttribute('aria-controls')!)
    expect(panel?.querySelectorAll('[data-tool-group-child-icon="skill"]')).toHaveLength(3)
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
            toolName: 'Skill',
            userFacingName: 'finance-manager',
            executionGroup: { id: 'parallel-skill-command', mode: 'parallel', index: 0, size: 2 },
          }),
          tool({
            callId: 'command-1',
            label: 'Ran diagnostics',
            collapseKind: 'default',
            toolName: 'Bash',
            userFacingName: 'Terminal command',
            executionGroup: { id: 'parallel-skill-command', mode: 'parallel', index: 1, size: 2 },
          }),
        ]}
      />
    )

    const toggle = screen.getByRole('button', { name: /Completed 2 activities/i })
    expect(toggle).not.toHaveTextContent(/Ran 2 tools/i)
    expect(toggle.querySelector('[data-tool-group-summary-icon="tool"]')).toBeInTheDocument()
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
            executionGroup: { id: 'parallel-1', mode: 'parallel', index: 0, size: 2 },
          }),
          tool({
            callId: 'call-2',
            label: 'Searched transactions',
            collapseKind: 'search',
            executionGroup: { id: 'parallel-1', mode: 'parallel', index: 1, size: 2 },
          }),
        ]}
      />
    )

    const toggle = screen.getByRole('button', {
      name: /Searched accounts and transactions/i,
    })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    const panelId = toggle.getAttribute('aria-controls')
    expect(panelId).toBeTruthy()
    const panel = document.getElementById(panelId!)
    expect(panel).toHaveAttribute('hidden')
    expect(screen.getByTestId('parallel-tool-group-parallel-1')).toHaveAttribute(
      'data-run-timeline-item',
      'tool_group'
    )
    expect(toggle.querySelector('[data-tool-group-summary-icon="search"]')).toBeInTheDocument()

    await user.click(toggle)

    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    expect(panel).not.toHaveAttribute('hidden')
    const visibleRows = within(panel!)
    expect(visibleRows.getByTestId('tool-row-call-1')).toHaveTextContent(
      'call-1:Completed tool_call-1:12'
    )
    expect(visibleRows.getByTestId('tool-row-call-2')).toHaveTextContent(
      'call-2:Completed tool_call-2:12'
    )
    expect(panel?.querySelectorAll('[data-tool-group-child-icon="search"]')).toHaveLength(2)
  })

  it('defaults an active mixed group open and preserves an explicit user choice after completion', async () => {
    const user = userEvent.setup()
    const activeItems: RunTimelineItem[] = [
      tool({
        callId: 'read-1',
        label: 'Calling Ledger',
        collapseKind: 'read',
        state: 'running',
        executionGroup: { id: 'parallel-mixed', mode: 'parallel', index: 0, size: 2 },
      }),
      tool({
        callId: 'search-1',
        label: 'Calling Market Search',
        collapseKind: 'search',
        state: 'success',
        executionGroup: { id: 'parallel-mixed', mode: 'parallel', index: 1, size: 2 },
      }),
    ]
    const { rerender } = render(
      <RunActivityTimeline
        messageScopeId="message-1"
        renderItem={renderTimelineItem}
        items={activeItems}
      />
    )

    const toggle = screen.getByRole('button', { name: /Running 2 tools/i })
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    expect(toggle.querySelector('[data-tool-group-summary-icon="tool"]')).toBeInTheDocument()
    const panel = document.getElementById(toggle.getAttribute('aria-controls')!)
    expect(panel?.querySelector('[data-tool-group-child-icon="read"]')).toBeInTheDocument()
    expect(panel?.querySelector('[data-tool-group-child-icon="search"]')).toBeInTheDocument()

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
            executionGroup: { id: 'parallel-mixed', mode: 'parallel', index: 0, size: 2 },
          }),
          tool({
            callId: 'search-1',
            label: 'Searched market',
            collapseKind: 'search',
            executionGroup: { id: 'parallel-mixed', mode: 'parallel', index: 1, size: 2 },
          }),
        ]}
      />
    )

    expect(screen.getByRole('button', { name: /Ran 2 tools/i })).toHaveAttribute(
      'aria-expanded',
      'true'
    )
  })

  it('auto-collapses on completion only when the user has not chosen a state', () => {
    const active = tool({
      callId: 'call-1',
      label: 'Calling Account Search',
      collapseKind: 'search',
      state: 'running',
      executionGroup: { id: 'parallel-auto', mode: 'parallel', index: 0, size: 2 },
    })
    const { rerender } = render(
      <RunActivityTimeline
        messageScopeId="message-1"
        renderItem={renderTimelineItem}
        items={[active]}
      />
    )
    expect(screen.getByRole('button', { name: /Calling Account Search/i })).toHaveAttribute(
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
            executionGroup: { id: 'parallel-auto', mode: 'parallel', index: 0, size: 2 },
          }),
          tool({
            callId: 'call-2',
            label: 'Searched transactions',
            collapseKind: 'search',
            executionGroup: { id: 'parallel-auto', mode: 'parallel', index: 1, size: 2 },
          }),
        ]}
      />
    )

    expect(
      screen.getByRole('button', { name: /Searched accounts and transactions/i })
    ).toHaveAttribute('aria-expanded', 'false')
  })

  it('uses non-tool items as group boundaries and keeps legacy or sequential tools as rows', () => {
    const grouped = (callId: string, index: number): ToolItem =>
      tool({
        callId,
        label: `Searched ${callId}`,
        collapseKind: 'search',
        executionGroup: { id: 'parallel-boundary', mode: 'parallel', index, size: 2 },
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
          tool({ callId: 'legacy-1', label: 'Legacy one', collapseKind: 'default' }),
          tool({
            callId: 'sequential-1',
            label: 'Sequential one',
            collapseKind: 'default',
            executionGroup: { id: 'sequential', mode: 'sequential', index: 0, size: 2 },
          }),
        ]}
      />
    )

    expect(container.querySelector('[data-parallel-tool-group]')).not.toBeInTheDocument()
    expect(container.querySelectorAll('[data-run-timeline-item="tool"]')).toHaveLength(2)
  })
})
