import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import './ToolPermissionCard.testSupport'
import { ToolPermissionCard } from '../ToolPermissionCard'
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

    expect(screen.getByRole('heading', { name: 'Netflix' })).toBeInTheDocument()
    expect(screen.queryByText('Update subscription sub_netflix')).not.toBeInTheDocument()
  })

  it('shows the executed next due date instead of the historical billing anchor', () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-07-21T04:00:00Z'))
    try {
      const group = buildSubscriptionChangeProposalGroup()
      const item = group.items[1]
      group.status = 'approved'
      item.status = 'approved'
      const currentSubscription = {
        ...(item.current_revision.details.current_subscription as Record<string, unknown>),
      }
      currentSubscription.billing_anchor_date = '2026-06-03'
      item.current_revision.details = {
        ...item.current_revision.details,
        after: { amount: 200 },
      }
      item.current_revision.details.current_subscription = currentSubscription
      const executionResult: Record<string, unknown> = {}
      executionResult.next_due_date = '2026-08-03'
      executionResult.billing_anchor_date = '2026-06-03'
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
      expect(screen.queryByText('7 weeks ago')).not.toBeInTheDocument()
    } finally {
      vi.useRealTimers()
    }
  })

  it('renders approved as a full-width status pill below the proposal card', () => {
    const group = buildSubscriptionChangeProposalGroup()
    group.status = 'approved'
    group.items = group.items.map((item) => ({ ...item, status: 'approved' }))

    render(<ToolPermissionCard proposalGroup={group} messageId={42} canAct={false} />)

    const statusPill = screen.getByRole('status', { name: 'Approved' })
    expect(statusPill).toHaveAttribute('data-slot', 'proposal-approved-bar')
    expect(statusPill).toHaveClass('w-full', 'rounded-full', 'bg-emerald-50')
    expect(statusPill).not.toHaveClass('border')
    const actionRegion = statusPill.closest('[data-slot="proposal-decision-pills"]')
    expect(actionRegion).not.toBeNull()
    expect(actionRegion?.previousElementSibling).not.toBeNull()
    expect(actionRegion?.previousElementSibling).not.toContainElement(statusPill)
  })

  it('does not label a legacy billing anchor as the next due date', () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-07-21T04:00:00Z'))
    try {
      const group = buildSubscriptionChangeProposalGroup()
      const item = group.items[1]
      const currentSubscription = {
        ...(item.current_revision.details.current_subscription as Record<string, unknown>),
      }
      currentSubscription.billing_anchor_date = '2026-06-03'
      item.current_revision.details = {
        ...item.current_revision.details,
        after: { amount: 200 },
      }
      item.current_revision.details.current_subscription = currentSubscription
      group.items = [item]

      render(
        <ToolPermissionCard
          proposalGroup={group}
          messageId={42}
          canAct
          onApproveProposalGroup={vi.fn()}
          onRejectProposalGroup={vi.fn()}
          onEditProposalGroupItem={vi.fn()}
        />
      )

      expect(screen.queryByText('Next due')).not.toBeInTheDocument()
      expect(screen.queryByText('7 weeks ago')).not.toBeInTheDocument()
    } finally {
      vi.useRealTimers()
    }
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

    expect(screen.getAllByRole('button', { name: 'Edit subscription' })).toHaveLength(2)
    expect(screen.getByRole('heading', { name: 'Disney+' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Spotify' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'iCloud' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Old app' })).toBeInTheDocument()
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

    await user.click(screen.getAllByRole('button', { name: 'Edit subscription' })[0])
    expect(screen.queryByDisplayValue('https://www.disneyplus.com')).not.toBeInTheDocument()

    const tagSelect = screen
      .getAllByRole('combobox')
      .find((trigger) => trigger.textContent?.includes('固定支出'))
    expect(tagSelect).toBeDefined()
    await user.click(tagSelect as HTMLElement)
    await user.click(await screen.findByRole('option', { name: '日常开支' }))
    await user.click(screen.getByRole('button', { name: 'Save' }))

    expect(onEditProposalGroupItem).toHaveBeenCalledWith(
      42,
      'grp_subscription',
      'itm_create_subscription',
      7,
      {
        tags: ['日常开支'],
      }
    )
  })

  it('sends update subscription edits as a nested backend patch', () => {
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

    fireEvent.click(screen.getAllByRole('button', { name: 'Edit subscription' })[1])
    fireEvent.change(screen.getByDisplayValue('25'), {
      target: { value: '30' },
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
          billing_anchor_date: '2026-05-15',
        },
      }
    )
  })

  it('does not offer an Active editable field on update subscription edits', () => {
    // Even when an `active` change is present in the revision (legacy payloads),
    // the update card must not surface an Active editing control — pause/resume
    // own the active toggle (VES-171).
    const group = buildSubscriptionChangeProposalGroup()
    const updateItem = group.items[1]
    const updatePayload = updateItem.current_revision.payload as Record<string, unknown>
    const updateDetails = updateItem.current_revision.details as Record<string, unknown>
    updatePayload.patch = { ...(updatePayload.patch as object), active: false }
    updateDetails.after = { ...(updateDetails.after as object), active: false }
    // Isolate the update item so the pause/resume cards (which legitimately show an
    // "Active" status diff in read mode) cannot satisfy the assertion below.
    group.items = [updateItem]

    render(
      <ToolPermissionCard
        proposalGroup={group}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    fireEvent.click(screen.getByRole('button', { name: 'Edit subscription' }))

    expect(screen.queryByText('Active')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Active' })).not.toBeInTheDocument()
  })

  it('preserves untouched update subscription patch fields when editing one field', () => {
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

    fireEvent.click(screen.getAllByRole('button', { name: 'Edit subscription' })[1])
    fireEvent.change(screen.getByDisplayValue('25'), {
      target: { value: '30' },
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
          billing_anchor_date: '2026-05-15',
        },
      }
    )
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
    // Account change still renders before → after; category surfaces as a (highlighted)
    // resulting badge only, so the old category label is intentionally not shown.
    expect(normalizedText).toContain('汇丰One')
    expect(normalizedText).toContain('信用卡')
    expect(normalizedText).toContain('•••• 4821')
    expect(normalizedText).toContain('旅行')
    expect(container.querySelector('[data-card-network="visa"]')).not.toBeNull()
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
})
