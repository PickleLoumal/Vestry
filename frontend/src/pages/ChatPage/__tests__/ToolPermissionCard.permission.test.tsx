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

    render(<ToolPermissionCard permission={permission} onDecision={vi.fn()} />)

    expect(screen.queryByText('Authorized')).not.toBeInTheDocument()
    expect(screen.getByText('Memorised').parentElement).toHaveClass('inline-flex')
    expect(screen.getAllByText('花呗逾期状态与用户态度')).toHaveLength(1)
    expect(screen.getByText(/花呗账单自 2026-04-08 起逾期/)).toBeInTheDocument()
    expect(screen.getByText('Why:')).toBeInTheDocument()
    expect(screen.getByText('How to apply:')).toBeInTheDocument()
    expect(screen.queryByText('Memory update')).not.toBeInTheDocument()
    expect(screen.queryByText('Tool permission')).not.toBeInTheDocument()
    expect(screen.queryByText('95% confidence')).not.toBeInTheDocument()
    expect(screen.queryByText('User approved the action.')).not.toBeInTheDocument()
    expect(screen.queryByText('Notes')).not.toBeInTheDocument()
    expect(screen.queryByText('Field')).not.toBeInTheDocument()
    expect(screen.queryByText('Value')).not.toBeInTheDocument()
    expect(screen.queryByText('Body')).not.toBeInTheDocument()
    expect(screen.queryByText('Title')).not.toBeInTheDocument()
    expect(screen.queryByText('Memory Type')).not.toBeInTheDocument()
    expect(screen.queryByText('Financial state')).not.toBeInTheDocument()
    expect(screen.queryByText('financial_state')).not.toBeInTheDocument()
    expect(screen.queryByText('Policy match · user-decision')).not.toBeInTheDocument()
  })

  it('renders trusted Automation confirmation context before creation', () => {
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

    render(<ToolPermissionCard permission={permission} onDecision={vi.fn()} />)

    expect(screen.getByText('Create Automation')).toBeInTheDocument()
    expect(screen.getByText('Cron 0 9 * * 1-5 · Asia/Hong_Kong')).toBeInTheDocument()
    expect(screen.getByText(/2026-07-13T01:00:00\+00:00/)).toBeInTheDocument()
    expect(screen.getByText('xai · grok-4.3-latest')).toBeInTheDocument()
    expect(screen.getByText('Current user only (user-1)')).toBeInTheDocument()
    expect(screen.getByText('ledger_read')).toBeInTheDocument()
    expect(screen.getByText('ledger_read · invoke · current user')).toBeInTheDocument()
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument()
  })
})
