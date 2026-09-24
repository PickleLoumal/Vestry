import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import './ToolPermissionCard.testSupport'
import { ToolPermissionCard } from './ProposalCardHarness'
import { buildProposalGroup, setupToolPermissionCardMocks } from './ToolPermissionCard.testSupport'

function categoryGroup(action = 'update') {
  const group = buildProposalGroup()
  group.kind = 'category_change'
  group.title = 'Category change'
  group.items[0].action_type = 'category_change'
  group.items[0].current_revision = {
    ...group.items[0].current_revision,
    summary: 'Move Coffee',
    payload: { change: { action, category_id: 'coffee', parent_id: 'daily' } },
    details: {
      before: {
        name: 'Coffee',
        full_path: 'Dining / Coffee',
        type: 'expense',
        parent_id: 'dining',
      },
      after: { name: 'Coffee', full_path: 'Daily / Coffee', type: 'expense', parent_id: 'daily' },
      affected_categories: ['Coffee', 'Dining', 'Daily'],
      budget_reset_from: '2026-09',
    },
  }
  return group
}

describe('Category proposal review', () => {
  beforeEach(setupToolPermissionCardMocks)

  it.each(['approved', 'rejected'])(
    'replaces the edit action with the %s badge in the category row',
    (status) => {
      const group = categoryGroup()
      const props = {
        proposalGroup: group,
        messageId: 42,
        canAct: true,
        onEditProposalGroupItem: vi.fn(),
        onApproveProposalGroup: vi.fn(),
        onRejectProposalGroup: vi.fn(),
      }
      const { rerender } = render(<ToolPermissionCard {...props} />)
      const transcript = screen.getByTestId('proposal-transcript')
      const row = within(transcript).getByRole('button', { name: 'Edit category' }).parentElement
      fireEvent.click(screen.getByRole('button', { name: 'Edit category' }))
      rerender(
        <ToolPermissionCard
          {...props}
          proposalGroup={{
            ...group,
            status,
            items: group.items.map((item) => ({ ...item, status })),
          }}
        />
      )

      const badge = within(transcript).getByRole('status', {
        name: status === 'approved' ? 'Approved' : 'Rejected',
      })
      expect(badge.parentElement).toBe(row)
      expect(badge).toHaveClass('rounded-full')
      expect(within(transcript).getAllByRole('status')).toHaveLength(1)
      expect(
        within(transcript).queryByRole('button', { name: 'Edit category' })
      ).not.toBeInTheDocument()
      expect(within(transcript).queryByLabelText('Name')).not.toBeInTheDocument()
    }
  )

  it('keeps only pending categories editable in a partially approved group', () => {
    const group = categoryGroup()
    group.status = 'partially_approved'
    group.items = [
      { ...group.items[0], status: 'approved' },
      { ...group.items[0], item_id: 'pending-item' },
    ]
    render(
      <ToolPermissionCard
        proposalGroup={group}
        messageId={42}
        canAct
        onEditProposalGroupItem={vi.fn()}
      />
    )

    const transcript = screen.getByTestId('proposal-transcript')
    expect(within(transcript).getByRole('status', { name: 'Approved' })).toBeInTheDocument()
    expect(within(transcript).getAllByRole('button', { name: 'Edit category' })).toHaveLength(1)
    const dock = screen.getByTestId('proposal-composer-actions')
    expect(within(dock).getByRole('img', { name: 'Categories' })).toBeInTheDocument()
    expect(dock).toHaveTextContent('Vestry would like to update your categories.')
    expect(dock).toHaveTextContent('Update: Daily / Coffee')
    expect(dock).not.toHaveTextContent('apply this proposal')
  })

  it('identifies each new root or child category in its floating approval', () => {
    const root = categoryGroup('create')
    root.items[0].current_revision.details.after = {
      name: '探索',
      full_path: '探索',
      type: 'expense',
      parent_id: null,
    }
    const props = {
      messageId: 42,
      canAct: true,
      onApproveProposalGroup: vi.fn(),
      onRejectProposalGroup: vi.fn(),
    }
    const child = categoryGroup('create')
    child.group_id = 'grp_2'
    child.items[0].current_revision.details.after = {
      name: '数码',
      full_path: '购物 / 数码',
      type: 'expense',
      parent_id: 'shopping',
    }
    render(
      <>
        <ToolPermissionCard {...props} proposalGroup={root} />
        <ToolPermissionCard {...props} proposalGroup={child} />
      </>
    )
    const docks = screen.getAllByTestId('proposal-composer-actions')
    expect(docks).toHaveLength(2)
    expect(docks[0]).toHaveTextContent('Add: 探索')
    expect(docks[1]).toHaveTextContent('Add: 购物 / 数码')
  })

  it('updates the floating label when the reviewed category revision changes', () => {
    const group = categoryGroup('create')
    const props = { proposalGroup: group, messageId: 42, canAct: true }
    const { rerender } = render(<ToolPermissionCard {...props} />)
    const dock = screen.getByTestId('proposal-composer-actions')
    expect(dock).toHaveTextContent('Add: Daily / Coffee')

    const revised = structuredClone(group)
    revised.version += 1
    revised.items[0].current_revision.details.after = {
      name: 'Tea',
      full_path: 'Daily / Tea',
      type: 'expense',
      parent_id: 'daily',
    }
    rerender(<ToolPermissionCard {...props} proposalGroup={revised} />)
    expect(dock).toHaveTextContent('Add: Daily / Tea')
    expect(dock).not.toHaveTextContent('Daily / Coffee')
  })

  it('shows the reviewed budget reset and submits only edited category fields', async () => {
    const onEdit = vi.fn().mockResolvedValue(undefined)
    render(
      <ToolPermissionCard
        proposalGroup={categoryGroup()}
        messageId={42}
        canAct
        onEditProposalGroupItem={onEdit}
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
      />
    )
    expect(screen.getByText(/Clear category budgets from 2026-09/)).toBeInTheDocument()
    expect(screen.queryByText(/Existing transactions retain/)).not.toBeInTheDocument()
    expect(
      within(screen.getByTestId('proposal-transcript')).queryByRole('button', { name: 'Approve' })
    ).not.toBeInTheDocument()
    expect(screen.getByTestId('proposal-composer-actions')).toContainElement(
      screen.getByRole('button', { name: 'Approve' })
    )
    fireEvent.click(screen.getByRole('button', { name: 'Edit category', exact: true }))
    expect(screen.getByRole('button', { name: 'Approve' })).toBeDisabled()
    expect(screen.queryByLabelText('Notes')).not.toBeInTheDocument()
    expect(screen.queryByLabelText('Color')).not.toBeInTheDocument()
    expect(screen.queryByLabelText('Order')).not.toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Tea' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    await waitFor(() =>
      expect(onEdit).toHaveBeenCalledWith(42, 'grp_1', 'itm_1', 3, { change: { name: 'Tea' } })
    )
  })
  it('edits the original tree in place and submits the selected parent ID', async () => {
    const onEdit = vi.fn().mockResolvedValue(undefined)
    const { container } = render(
      <ToolPermissionCard
        proposalGroup={categoryGroup('create')}
        messageId={42}
        canAct
        onEditProposalGroupItem={onEdit}
      />
    )
    const tree = screen.getByLabelText('Proposed category')
    const connector = tree.querySelector('[data-category-connector]')
    fireEvent.click(screen.getByRole('button', { name: 'Edit category' }))
    expect(screen.getByLabelText('Proposed category')).toBe(tree)
    expect(tree.querySelector('[data-category-connector]')).toBe(connector)
    expect(tree).toContainElement(screen.getByLabelText('Name'))
    expect(tree).toContainElement(screen.getByText('New'))
    expect(screen.queryByLabelText('Type')).not.toBeInTheDocument()
    const parent = screen.getByRole('button', { name: 'Parent category' })
    expect(parent).toHaveClass('border-dashed')
    fireEvent.click(parent)
    fireEvent.click(screen.getByRole('button', { name: '餐饮' }))
    expect(parent).toHaveTextContent('餐饮')
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Tea' } })
    fireEvent.keyDown(screen.getByLabelText('Name'), { key: 'Enter' })
    await waitFor(() =>
      expect(onEdit).toHaveBeenCalledWith(42, 'grp_1', 'itm_1', 3, {
        change: { name: 'Tea', parent_id: 'cat_food' },
      })
    )
    expect(container.querySelectorAll('[data-category-connector]')).toHaveLength(1)
  })

  it('can clear a parent and cancel an inline edit without submitting it', async () => {
    const onEdit = vi.fn().mockResolvedValue(undefined)
    render(
      <ToolPermissionCard
        proposalGroup={categoryGroup()}
        messageId={42}
        canAct
        onEditProposalGroupItem={onEdit}
      />
    )
    fireEvent.click(screen.getByRole('button', { name: 'Edit category' }))
    fireEvent.click(screen.getByRole('button', { name: 'Parent category' }))
    fireEvent.click(screen.getByRole('button', { name: 'No parent' }))
    fireEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    await waitFor(() =>
      expect(onEdit).toHaveBeenCalledWith(42, 'grp_1', 'itm_1', 3, { change: { parent_id: null } })
    )
    fireEvent.click(screen.getByRole('button', { name: 'Edit category' }))
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Not saved' } })
    fireEvent.keyDown(screen.getByLabelText('Name'), { key: 'Escape' })
    expect(screen.queryByLabelText('Name')).not.toBeInTheDocument()
    expect(onEdit).toHaveBeenCalledTimes(1)
    expect(screen.queryByText('Not saved')).not.toBeInTheDocument()
  })

  it('edits a root name inline without adding an empty parent row', () => {
    const group = categoryGroup('create')
    group.items[0].current_revision.payload.change = {
      action: 'create',
      name: 'Coffee',
      category_type: 'expense',
    }
    group.items[0].current_revision.details.after = {
      name: 'Coffee',
      full_path: 'Coffee',
      parent_id: null,
      type: 'expense',
    }
    render(
      <ToolPermissionCard
        proposalGroup={group}
        messageId={42}
        canAct
        onEditProposalGroupItem={vi.fn()}
      />
    )
    fireEvent.click(screen.getByRole('button', { name: 'Edit category' }))
    const tree = screen.getByLabelText('Proposed category')
    expect(tree).toContainElement(screen.getByLabelText('Name'))
    expect(tree.querySelector('[data-category-connector]')).toBeNull()
    expect(screen.queryByRole('button', { name: 'Parent category' })).not.toBeInTheDocument()
  })

  it('presents archive semantics without an editable delete target', () => {
    render(
      <ToolPermissionCard
        proposalGroup={categoryGroup('delete')}
        messageId={42}
        canAct
        onEditProposalGroupItem={vi.fn()}
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
      />
    )
    expect(screen.getByRole('img', { name: 'Remove category' })).toBeInTheDocument()
    expect(screen.queryByText(/Referenced categories/)).not.toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'Edit category', exact: true })
    ).not.toBeInTheDocument()
  })
})

describe('Category card content ablation', () => {
  beforeEach(setupToolPermissionCardMocks)

  it.each([null, 'daily'])(
    'renders only the proposed category tree for creation (parent %s)',
    (parentId) => {
      const group = categoryGroup('create')
      group.summary = 'Review category changes and affected budget allocations before approving.'
      group.items[0].current_revision.details = {
        after: {
          name: 'Coffee',
          full_path: parentId ? 'Daily / Coffee' : 'Coffee',
          parent_id: parentId,
          type: 'expense',
          color: '#abcdef',
        },
        affected_categories: [],
        budget_reset_from: null,
      }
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
      const transcript = screen.getByTestId('proposal-transcript')
      expect(within(transcript).getAllByText('Coffee')).toHaveLength(1)
      expect(within(transcript).getByText('New')).toHaveClass('rounded-md', 'border-0')
      const categoryRow = within(transcript).getByText('Coffee').parentElement
      expect(categoryRow).toContainElement(within(transcript).getByText('New'))
      if (parentId) {
        expect(within(transcript).getByTestId('category-parent-pill')).not.toHaveTextContent('New')
      }
      expect(transcript).not.toHaveTextContent(
        /Proposal|Memo|Review category|Result:|expense|Existing transactions/
      )
      expect(transcript.querySelector('[data-category-connector]') !== null).toBe(Boolean(parentId))
      expect(
        transcript.querySelector(`[data-category-marker="${parentId ? 'label' : 'group'}"]`)
      ).not.toBeNull()
      expect(screen.getByRole('button', { name: 'Edit category' })).toHaveTextContent('')
      expect(screen.queryByText(/Clear category budgets/)).not.toBeInTheDocument()
    }
  )

  it('preserves the category tree and approval when generated narrative fields are removed', async () => {
    const group = categoryGroup('create')
    group.items[0].current_revision.details.before = null
    group.items[0].current_revision.details.affected_categories = []
    group.items[0].current_revision.details.budget_reset_from = null
    const approve = vi.fn()
    const props = {
      proposalGroup: group,
      messageId: 42,
      canAct: true,
      onApproveProposalGroup: approve,
      onRejectProposalGroup: vi.fn(),
    }
    const { rerender } = render(<ToolPermissionCard {...props} />)
    const tree = screen.getByTestId('proposal-transcript').innerHTML
    rerender(
      <ToolPermissionCard
        {...props}
        proposalGroup={{
          ...group,
          summary: '',
          items: group.items.map((item) => ({
            ...item,
            current_revision: { ...item.current_revision, summary: '' },
          })),
        }}
      />
    )
    expect(screen.getByTestId('proposal-transcript').innerHTML).toBe(tree)
    fireEvent.click(screen.getByRole('button', { name: 'Approve' }))
    await waitFor(() => expect(approve).toHaveBeenCalledWith(42, 'grp_1', 3))
  })

  it('keeps failed approval retryable and sends the same reviewed group and version', async () => {
    const approve = vi
      .fn()
      .mockRejectedValueOnce(new Error('Please retry'))
      .mockResolvedValueOnce(undefined)
    render(
      <ToolPermissionCard
        proposalGroup={categoryGroup()}
        messageId={42}
        canAct
        onApproveProposalGroup={approve}
        onRejectProposalGroup={vi.fn()}
      />
    )
    fireEvent.click(screen.getByRole('button', { name: 'Approve' }))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Approve' })).toBeEnabled())
    fireEvent.click(screen.getByRole('button', { name: 'Approve' }))
    await waitFor(() => expect(approve).toHaveBeenCalledTimes(2))
    expect(screen.queryByText('Approved')).not.toBeInTheDocument()
    expect(approve.mock.calls).toEqual([
      [42, 'grp_1', 3],
      [42, 'grp_1', 3],
    ])
  })
})
