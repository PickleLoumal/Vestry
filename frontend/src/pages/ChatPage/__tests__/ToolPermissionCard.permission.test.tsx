import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { ToolPermissionCard } from '../ToolPermissionCard'
import type { ToolPermissionState } from '../types'

vi.mock('@/hooks/useProfileTimezone', () => ({
  useProfileTimezone: () => 'Asia/Hong_Kong',
}))

describe('ToolPermissionCard.permission', () => {
  it('renders authorization requests and forwards decisions', () => {
    const onDecision = vi.fn()
    const permission: ToolPermissionState = {
      callId: 'call_1',
      toolName: 'propose_transaction',
      arguments: { amount: 450, currency: 'CNY', description: 'Visa fee' },
      decision: 'ask',
      status: 'pending',
      reason: 'Needs approval',
      matchedRule: 'manual_review',
    }

    render(<ToolPermissionCard permission={permission} onDecision={onDecision} />)

    expect(screen.getByText('Authorization request')).toBeInTheDocument()
    expect(screen.getByText('Pending approval')).toBeInTheDocument()
    expect(screen.getByText('Needs approval')).toBeInTheDocument()
    expect(screen.getByText(/Policy match/)).toHaveTextContent('manual_review')

    fireEvent.click(screen.getByRole('button', { name: 'Authorize' }))
    expect(onDecision).toHaveBeenCalledWith('call_1', true)
  })

  it('renders memory writes as a compact intermediate authorization', () => {
    const onDecision = vi.fn()
    const permission: ToolPermissionState = {
      callId: 'call_memory_pending',
      toolName: 'remember',
      arguments: {
        memory_type: 'financial_state',
        title: 'Personal financial preference',
        body: 'Keep this preference available for future guidance.',
      },
      decision: 'ask',
      status: 'pending',
      reason: 'Memory updates require your approval.',
      matchedRule: 'memory-write-confirmation',
    }

    render(<ToolPermissionCard permission={permission} onDecision={onDecision} />)

    expect(screen.getByText('Vestry Agent would like to update your memory.')).toBeInTheDocument()
    expect(
      screen.queryByText('Keep this preference available for future guidance.')
    ).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Authorize' }))
    expect(onDecision).toHaveBeenCalledWith('call_memory_pending', true)
  })

  it('renders memory update permissions by payload shape instead of a field table', () => {
    const memoryArguments = Object.fromEntries([
      ['memory_type', 'financial_state'],
      ['title', '花呗逾期状态与用户态度'],
      [
        'body',
        '花呗账单自 2026-04-08 起逾期，应还约 CNY 3,075.66。用户明确表示对此逾期"无所谓"，不视为需要优先处理的风险。Why: 用户认为花呗逾期对其整体财务无实质影响。How to apply: 在财务分析中不再将花呗逾期列为 P0 风险或征信红线，除非用户主动询问。',
      ],
      ['confidence', 0.95],
    ])
    const permission: ToolPermissionState = {
      callId: 'call_memory',
      toolName: 'Skill',
      arguments: memoryArguments,
      decision: 'allow',
      status: 'allowed',
      reason: 'User approved the action.',
      matchedRule: 'user-decision',
    }

    const { container } = render(
      <ToolPermissionCard permission={permission} onDecision={vi.fn()} />
    )

    expect(container).toBeEmptyDOMElement()
    expect(screen.queryByText('Title')).not.toBeInTheDocument()
    expect(screen.queryByText('Memory Type')).not.toBeInTheDocument()
    expect(screen.queryByText('Financial state')).not.toBeInTheDocument()
    expect(screen.queryByText('financial_state')).not.toBeInTheDocument()
    expect(screen.queryByText('Policy match · user-decision')).not.toBeInTheDocument()
  })

  it('renders Automation changes as a compact authorization row', () => {
    const onDecision = vi.fn(() => new Promise<void>(() => undefined))
    const permission: ToolPermissionState = {
      callId: 'call_automation',
      toolName: 'automation_manage',
      arguments: {
        action: 'create',
        name: 'Morning brief',
        instruction: 'Review upcoming obligations.',
        triggers: {
          version: 1,
          root: {
            kind: 'schedule',
            schedule: {
              kind: 'cron',
              expression: '0 9 * * 1-5',
              timezone: 'Asia/Hong_Kong',
            },
          },
        },
        first_run_at: '2026-07-13T01:00:00+00:00',
        provider: 'xai',
        model: 'grok-4.3-latest',
        authorization_scope: 'Current user only (user-1)',
        enabled_tool_names: ['ledger_read'],
      },
      decision: 'ask',
      status: 'pending',
      reason: 'Review this Automation change before it is applied.',
      matchedRule: 'automation-mutation-confirmation',
    }

    render(<ToolPermissionCard permission={permission} onDecision={onDecision} />)

    expect(screen.getByText('Vestry would like to create an automation.')).toBeInTheDocument()
    expect(screen.getByText('Morning brief')).toHaveClass('text-zinc-400')
    expect(screen.queryByText('Cron 0 9 * * 1-5 · Asia/Hong_Kong')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Authorize' }))

    expect(onDecision).toHaveBeenCalledWith('call_automation', true)
    expect(screen.getByRole('button', { name: 'Authorize' })).toBeDisabled()
    expect(screen.queryByText('Authorizing…')).not.toBeInTheDocument()
  })
})
