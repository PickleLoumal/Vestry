import { act, fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import './ToolPermissionCard.testSupport'
import { buildSubscriptionDisplayModel } from '@/components/tool-permission/ToolPermissionCard/subscription/displayModel'
import { ToolPermissionCard } from './ProposalCardHarness'
import {
  buildSubscriptionChangeProposalGroup,
  buildSubscriptionRefChangeProposalGroup,
  setupToolPermissionCardMocks,
} from './ToolPermissionCard.testSupport'

describe('ToolPermissionCard.subscription', () => {
  beforeEach(setupToolPermissionCardMocks)

  it('renders subscription names instead of the raw UUID summary', () => {
    render(
      <ToolPermissionCard
        proposalGroup={buildSubscriptionChangeProposalGroup()}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    fireEvent.click(screen.getByRole('tab', { name: 'Netflix' }))
    expect(screen.getByRole('heading', { name: 'Netflix' })).toBeInTheDocument()
    expect(screen.queryByText('Update subscription sub_netflix')).not.toBeInTheDocument()
  })

  it('cycles approved subscriptions with the shared wheel control and wraps around', () => {
    vi.useFakeTimers()
    try {
      const group = buildSubscriptionChangeProposalGroup()
      group.status = 'approved'
      group.items = group.items.slice(0, 2).map((item) => ({ ...item, status: 'approved' }))
      render(<ToolPermissionCard proposalGroup={group} messageId={42} canAct={false} />)
      const wheelTarget = screen.getByRole('heading', { name: 'Disney+' })
      fireEvent.wheel(wheelTarget, { deltaY: 30 })
      expect(screen.getByRole('heading', { name: 'Netflix' })).toBeInTheDocument()
      expect(screen.queryByRole('heading', { name: 'Disney+' })).not.toBeInTheDocument()
      act(() => vi.advanceTimersByTime(300))
      fireEvent.wheel(screen.getByRole('heading', { name: 'Netflix' }), { deltaY: 30 })
      expect(screen.getByRole('heading', { name: 'Disney+' })).toBeInTheDocument()
      expect(screen.queryByRole('button', { name: 'Edit subscription' })).not.toBeInTheDocument()
      expect(screen.getByTestId('proposal-composer-actions')).toBeEmptyDOMElement()
    } finally {
      vi.useRealTimers()
    }
  })

  it('approves the subscription group after switching the visible card', async () => {
    const group = buildSubscriptionChangeProposalGroup()
    group.items = group.items.slice(0, 2)
    const onApprove = vi.fn()
    const onApproveItem = vi.fn()
    render(
      <ToolPermissionCard
        proposalGroup={group}
        messageId={42}
        canAct
        onApproveProposalGroup={onApprove}
        onApproveProposalGroupItem={onApproveItem}
        onRejectProposalGroup={vi.fn()}
      />
    )
    fireEvent.click(screen.getByRole('tab', { name: 'Netflix' }))
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Approve all: Apply 2 subscription changes · Create Disney+ · Update Netflix' }))
    })
    expect(onApprove).toHaveBeenCalledWith(42, group.group_id, group.version)
    expect(onApproveItem).not.toHaveBeenCalled()
  })

  it('keeps the active subscription draft until editing is cancelled', () => {
    render(
      <ToolPermissionCard
        proposalGroup={buildSubscriptionChangeProposalGroup()}
        messageId={42}
        canAct
        onEditProposalGroupItem={vi.fn()}
      />
    )
    fireEvent.click(screen.getByRole('button', { name: 'Edit subscription' }))
    const nameInput = screen.getByDisplayValue('Disney+')
    fireEvent.change(nameInput, { target: { value: 'Disney family' } })
    const nextTab = screen.getByRole('tab', { name: 'Netflix' })
    expect(nextTab).toBeDisabled()
    fireEvent.click(nextTab)
    fireEvent.wheel(nameInput, { deltaY: 30 })
    expect(screen.getByDisplayValue('Disney family')).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'Disney+' })).toHaveAttribute('aria-selected', 'true')
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(nextTab).toBeEnabled()
    fireEvent.click(nextTab)
    expect(screen.getByRole('heading', { name: 'Netflix' })).toBeInTheDocument()
  })

  it('shows a new subscription next due before approval and keeps it after approval', () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-10-06T04:00:00Z'))
    try {
      const group = buildSubscriptionChangeProposalGroup()
      const item = group.items[0]
      group.items = [item]
      item.current_revision.details = {
        ...item.current_revision.details,
        next_due_date: '2026-10-06',
      }
      const { rerender } = render(
        <ToolPermissionCard proposalGroup={group} messageId={42} canAct />
      )
      expect(screen.getByText('Next due')).toBeInTheDocument()
      expect(screen.getByText('Today')).toBeInTheDocument()

      rerender(
        <ToolPermissionCard
          proposalGroup={{
            ...group,
            status: 'approved',
            items: [
              {
                ...item,
                status: 'approved',
                execution_result: { next_due_date: '2026-10-06' },
              },
            ],
          }}
          messageId={42}
          canAct={false}
        />
      )
      expect(screen.getByText('Next due')).toBeInTheDocument()
      expect(screen.getByText('Today')).toBeInTheDocument()
    } finally {
      vi.useRealTimers()
    }
  })

  it('shows the executed canonical next due date', () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-07-21T04:00:00Z'))
    try {
      const group = buildSubscriptionChangeProposalGroup()
      const item = group.items[1]
      group.status = 'approved'
      item.status = 'approved'
      item.current_revision.details = {
        ...item.current_revision.details,
        after: { amount: 200 },
      }
      const executionResult: Record<string, unknown> = {}
      executionResult.next_due_date = '2026-08-03'
      item.execution_result = executionResult
      group.items = [item]

      render(
        <ToolPermissionCard
          proposalGroup={group}
          messageId={42}
          canAct={false}
          onApproveProposalGroup={vi.fn()}
          onRejectProposalGroup={vi.fn()}
          onEditProposalGroupItem={vi.fn()}
        />
      )

      expect(screen.getByText('In 13 days')).toBeInTheDocument()
    } finally {
      vi.useRealTimers()
    }
  })

  it('keeps hydrated approved proposals read-only without a second decision surface', () => {
    const group = buildSubscriptionChangeProposalGroup()
    group.status = 'approved'
    group.items = group.items.map((item) => ({ ...item, status: 'approved' }))
    render(<ToolPermissionCard proposalGroup={group} messageId={42} canAct={false} />)
    expect(screen.getByTestId('proposal-composer-actions')).toBeEmptyDOMElement()
    expect(screen.queryByRole('button', { name: /Approve|Reject/ })).not.toBeInTheDocument()
  })

  it('offers edit controls only for create and update subscription changes', () => {
    render(
      <ToolPermissionCard
        proposalGroup={buildSubscriptionChangeProposalGroup()}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    for (const name of ['Disney+', 'Netflix', 'Spotify', 'iCloud']) {
      fireEvent.click(screen.getByRole('tab', { name }))
      expect(screen.getByRole('heading', { name })).toBeInTheDocument()
      expect(screen.getAllByRole('button', { name: 'Edit subscription' })).toHaveLength(1)
    }
    fireEvent.click(screen.getByRole('tab', { name: 'Old app' }))
    expect(screen.getByRole('heading', { name: 'Old app' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Edit subscription' })).not.toBeInTheDocument()
  })

  it('lets create subscription edits save selected tags without surfacing source URL', async () => {
    const user = userEvent.setup()
    const onEditProposalGroupItem = vi.fn()
    render(
      <ToolPermissionCard
        proposalGroup={buildSubscriptionChangeProposalGroup()}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={onEditProposalGroupItem}
      />
    )

    await user.click(screen.getByRole('button', { name: 'Edit subscription' }))
    expect(screen.queryByDisplayValue('https://www.disneyplus.com')).not.toBeInTheDocument()

    const tagSelect = screen
      .getAllByRole('combobox')
      .find((trigger) => trigger.textContent?.includes('Fixed Expenses'))
    expect(tagSelect).toBeDefined()
    await user.click(tagSelect as HTMLElement)
    await user.click(await screen.findByRole('option', { name: 'Daily Expenses' }))
    await user.click(screen.getByRole('button', { name: 'Save' }))

    expect(onEditProposalGroupItem).toHaveBeenCalledWith(
      42,
      'grp_subscription',
      'itm_create_subscription',
      7,
      {
        tags: ['Daily Expenses'],
      }
    )
  })

  it('sends update subscription metadata edits as the canonical nested patch', () => {
    const onEditProposalGroupItem = vi.fn()
    render(
      <ToolPermissionCard
        proposalGroup={buildSubscriptionChangeProposalGroup()}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={onEditProposalGroupItem}
      />
    )

    fireEvent.click(screen.getByRole('tab', { name: 'Netflix' }))
    fireEvent.click(screen.getByRole('button', { name: 'Edit subscription' }))
    fireEvent.change(screen.getByDisplayValue(/"amount": 25/), {
      target: { value: '{"amount":30}' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    expect(onEditProposalGroupItem).toHaveBeenCalledWith(
      42,
      'grp_subscription',
      'itm_update_subscription',
      7,
      {
        patch: {
          amount: 30,
        },
      }
    )
  })

  it('edits lifecycle state through the same subscription update', () => {
    const group = buildSubscriptionChangeProposalGroup()
    const updateItem = group.items[1]
    group.items = [updateItem]

    const onEdit = vi.fn()
    render(
      <ToolPermissionCard
        proposalGroup={group}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={onEdit}
      />
    )

    fireEvent.click(screen.getByRole('button', { name: 'Edit subscription' }))

    expect(screen.getByText('Active')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('checkbox'))
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    expect(onEdit).toHaveBeenCalledWith(42, group.group_id, updateItem.item_id, group.version, {
      active: false,
    })
  })

  it('renders resume and the new start date in one card from the complete preview', () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-09-09T04:00:00Z'))
    try {
      const group = buildSubscriptionChangeProposalGroup()
      const item = group.items[1]
      group.items = [item]
      item.current_revision.details = {
        current_subscription: {
          name: 'railway',
          amount: 5,
          currency: 'USD',
          active: false,
          next_due_date: '2026-07-29',
        },
        before: {
          active: false,
          schedule: { frequency: 'monthly', subscription_date: '2026-07-29' },
          next_due_date: '2026-07-29',
        },
        after: {
          active: true,
          schedule: { frequency: 'monthly', subscription_date: '2026-09-09' },
          next_due_date: '2026-09-09',
        },
      }
      render(<ToolPermissionCard proposalGroup={group} messageId={42} canAct />)
      expect(screen.getAllByRole('heading', { name: 'railway' })).toHaveLength(1)
      expect(screen.getByText('Paused → Active')).toBeInTheDocument()
      expect(screen.getByText('Today')).toBeInTheDocument()
      expect(screen.getByText('Subscription date')).toBeInTheDocument()
      expect(screen.getByText('2026-09-09')).toBeInTheDocument()
      expect(screen.queryByText('6 weeks ago')).not.toBeInTheDocument()
    } finally {
      vi.useRealTimers()
    }
  })

  it('keeps an approved future cadence visible and uses each amount currency', () => {
    const item = buildSubscriptionChangeProposalGroup().items[1]
    item.status = 'approved'
    item.current_revision.details = {
      current_subscription: { amount: '5', currency: 'USD' },
      before: { amount: '5', currency: 'USD' },
      after: {
        amount: '40',
        currency: 'HKD',
        schedule: { frequency: 'yearly', subscription_date: '2026-09-15' },
      },
    }
    item.execution_result = {
      amount: '40',
      currency: 'HKD',
      schedule: { frequency: 'monthly', subscription_date: '2026-07-29' },
    }
    expect(buildSubscriptionDisplayModel(item).hero).toEqual({
      before: '5 USD',
      after: '40 HKD',
      cadence: '/year',
    })
  })

  it('preserves an explicit null next due instead of resurrecting the old date', () => {
    const group = buildSubscriptionChangeProposalGroup()
    const item = group.items[1]
    group.items = [item]
    item.current_revision.details = {
      current_subscription: { name: 'railway', next_due_date: '2026-07-29', active: true },
      after: { next_due_date: null },
    }
    render(<ToolPermissionCard proposalGroup={group} messageId={42} canAct />)
    expect(screen.queryByText('Next due')).not.toBeInTheDocument()
  })

  it('renders subscription account and category as names, not raw UUIDs', () => {
    const { container } = render(
      <ToolPermissionCard
        proposalGroup={buildSubscriptionRefChangeProposalGroup()}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    const normalizedText = (container.textContent ?? '').replace(/\s+/g, ' ')
    expect(normalizedText).toContain('汇丰One')
    expect(normalizedText).toContain('信用卡')
    expect(normalizedText).toContain('•••• 4821')
    expect(normalizedText).toContain('旅行')
    expect(container.querySelector('[data-card-thumbnail] img')).not.toBeNull()
    expect(normalizedText).not.toContain('aaaaaaaa-1111-1111-1111-111111111111')
    expect(normalizedText).not.toContain('aaaaaaaa-2222-2222-2222-222222222222')
    expect(normalizedText).not.toContain('cccccccc-1111-1111-1111-111111111111')
    expect(normalizedText).not.toContain('cccccccc-2222-2222-2222-222222222222')
  })

  it('renders subscription update diffs and delete guardrails', () => {
    const { container } = render(
      <ToolPermissionCard
        proposalGroup={buildSubscriptionChangeProposalGroup()}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    const normalizedText = (container.textContent ?? '').replace(/\s+/g, ' ')
    expect(normalizedText).toContain('Netflix')
    expect(normalizedText).toContain('18 HKD')
    expect(normalizedText).toContain('25 HKD')
    expect(normalizedText).toContain('Old app')
    expect(normalizedText).toContain(
      'It does not delete historical transactions or journal entries.'
    )
  })

  it('does not render unchanged subscription fields as diffs', () => {
    const group = buildSubscriptionChangeProposalGroup()
    const updateItem = group.items[1]
    updateItem.current_revision.details = {
      ...updateItem.current_revision.details,
      before: { amount: 18, currency: 'HKD' },
      after: { amount: 36, currency: 'HKD' },
    }
    updateItem.current_revision.payload = {
      ...updateItem.current_revision.payload,
      patch: { amount: 36, currency: 'HKD' },
    }
    group.items = [updateItem]

    render(<ToolPermissionCard proposalGroup={group} messageId={42} canAct />)

    expect(screen.getByText('18 HKD')).toBeInTheDocument()
    expect(screen.getByLabelText('36 HKD')).toBeInTheDocument()
    expect(screen.queryByText('Currency')).not.toBeInTheDocument()
  })
})
